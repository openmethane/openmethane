"""
Check the ADS still serves CAMS as `cams_download` asks for it

Needs ADS credentials, from `~/.cdsapirc` or `CDSAPI_URL` and `CDSAPI_KEY`.
"""

import datetime

import numpy as np
import pytest
import xarray as xr

from openmethane.cmaq_preprocess.cams_download import (
    FORECASTS,
    INVERSION_DEFAULT_VERSION,
    download_in_ranges,
    download_pressure_levels,
    padded_domain_bounds,
    request_inversion_month,
)

# The ADS queues each request, which took 82 s when this was written
pytestmark = [pytest.mark.network, pytest.mark.slow]


def test_the_ads_serves_a_month_of_the_inversion_in_byte_ranges(tmp_path):
    """The month is a 2.2 GB global file, so only its first bytes are downloaded"""
    destination = tmp_path / "start.zip"

    result = request_inversion_month(2022, 12, INVERSION_DEFAULT_VERSION)
    download_in_ranges(result.location, destination, size=4)

    # A global month, so far larger than any domain's cut
    assert result.content_length > 1_000_000_000
    # A zip's signature, since retrieve_inversion_month unzips what it downloads
    assert destination.read_bytes() == b"PK\x03\x04"


def test_the_ads_serves_a_day_of_forecasts_over_the_domain(tmp_path, au_test_domain):
    """Daily runs after the inversion's latest release use the forecasts"""
    # Recent, as the daily runs fetch, three days back to leave time for publishing
    day = datetime.date.today() - datetime.timedelta(days=3)
    destination = tmp_path / "forecasts.nc"

    download_pressure_levels("forecasts", day, day, destination, au_test_domain)

    south, north, west, east = padded_domain_bounds(au_test_domain)
    with xr.open_dataset(destination) as saved:
        assert saved["ch4"].dims == ("valid_time", "pressure_level", "latitude", "longitude")
        expected_times = [
            np.datetime64(datetime.datetime.combine(day, datetime.time(hour)), "ns")
            for hour in (0, 6, 12, 18)
        ]
        assert list(saved["valid_time"].values) == expected_times
        assert len(saved["pressure_level"]) == len(FORECASTS.pressure_levels)
        # The ADS cuts to the nearest grid points, so within a grid step of the edges
        latitude = saved["latitude"].to_numpy()
        longitude = saved["longitude"].to_numpy()
        lat_step = np.abs(np.diff(latitude)).max()
        lon_step = np.abs(np.diff(longitude)).max()
        assert latitude.min() <= south + lat_step
        assert latitude.max() >= north - lat_step
        assert longitude.min() <= west + lon_step
        assert longitude.max() >= east - lon_step
        ch4 = saved["ch4"].to_numpy()
        assert np.isfinite(ch4).all()
        assert (ch4 > 0).all()
