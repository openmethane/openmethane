"""Tests for downloading CAMS products."""

import datetime
import http.server
import pathlib
import threading
import types
import zipfile

import cdsapi
import numpy as np
import pytest
import xarray as xr
from click.testing import CliRunner
from scripts.cmaq_preprocess.download_cams_input import download_cams_input

from openmethane.cmaq_preprocess import cams_download
from openmethane.cmaq_preprocess.cams_download import (
    cut_inversion_to_domain,
    download_in_ranges,
    download_inversion,
    download_pressure_levels,
    forecasts_by_valid_time,
    months_in_range,
    padded_domain_bounds,
)
from openmethane.cmaq_preprocess.read_config_cmaq import load_config_from_env


class FakeResult:
    location = "https://ads.example/result.zip"
    content_length = 1


class FakeClient:
    """Records each request in place of the ADS"""

    def __init__(self):
        self.requests = []

    def retrieve(self, dataset, request):
        self.requests.append((dataset, request))
        return FakeResult()


@pytest.fixture
def domain_file(tmp_path):
    path = tmp_path / "domain.nc"
    xr.Dataset(coords={"lat": [-30.0, -20.0], "lon": [140.0, 150.0]}).to_netcdf(path)
    return path


@pytest.fixture
def ads_delivers(monkeypatch, tmp_path):
    """Make every range download deliver a zip of the given dataset"""

    def deliver(dataset: xr.Dataset):
        netcdf = tmp_path / "delivered.nc"
        dataset.to_netcdf(netcdf)

        def fake_download_in_ranges(url, destination, size):
            with zipfile.ZipFile(destination, "w") as archive:
                archive.write(netcdf, "data_plev.nc")

        monkeypatch.setattr(cams_download, "download_in_ranges", fake_download_in_ranges)

    return deliver


@pytest.fixture
def ads_eac4():
    """One day of EAC4, in the layout the ADS delivers"""
    times = np.datetime64("2024-12-07") + np.arange(0, 24, 3).astype("timedelta64[h]")
    return xr.Dataset(
        {
            "ch4_c": (
                ("valid_time", "pressure_level", "latitude", "longitude"),
                np.ones((8, 2, 3, 2)),
            )
        },
        coords={
            "valid_time": times.astype("datetime64[ns]"),
            "pressure_level": [1000.0, 500.0],
            "latitude": [-20.0, -25.0, -30.0],
            "longitude": [140.0, 145.0],
        },
    )


@pytest.fixture
def ads_forecasts():
    """Two daily 00Z forecasts with four leads, in the layout the ADS delivers

    Each value is the hour since the first forecast started, so it names its valid time.
    """
    reference_times = np.array(["2026-01-01", "2026-01-02"], dtype="datetime64[ns]")
    leads = np.array([0, 6, 12, 18], dtype="timedelta64[h]").astype("timedelta64[ns]")
    hours = (np.arange(2)[:, None] * 24 + np.arange(0, 24, 6)[None, :]).astype(float)
    return xr.Dataset(
        {
            "ch4": (
                ("forecast_period", "forecast_reference_time", "pressure_level", "latitude",
                 "longitude"),
                np.broadcast_to(hours.T[:, :, None, None, None], (4, 2, 2, 3, 2)).copy(),
                {"units": "kg kg**-1"},
            )
        },
        coords={
            "forecast_reference_time": reference_times,
            "forecast_period": leads,
            "valid_time": (
                ("forecast_reference_time", "forecast_period"),
                reference_times[:, None] + leads[None, :],
            ),
            "pressure_level": [1000.0, 500.0],
            "latitude": [-20.0, -20.1, -20.2],
            "longitude": [140.0, 140.1],
        },
    )  # fmt: skip


def test_months_in_range_spans_the_year_end():
    months = months_in_range(datetime.date(2023, 12, 30), datetime.date(2024, 2, 1))

    assert months == [(2023, 12), (2024, 1), (2024, 2)]


def test_padded_domain_bounds_widens_each_edge_by_the_padding(tmp_path):
    domain_file = tmp_path / "domain.nc"
    xr.Dataset(coords={"lat": [-30.0, -20.0], "lon": [140.0, 150.0]}).to_netcdf(domain_file)

    bounds = padded_domain_bounds(domain_file, padding=1.5)

    assert bounds == (-31.5, -18.5, 138.5, 151.5)


@pytest.fixture
def inversion_month(tmp_path):
    """
    Write a month of the CAMS inversion, in the layout the ADS delivers

    A global grid with ascending latitude, every 6 hours of the month, with
    CH4 packed into int16 with the given offset, as each real month is packed
    with its own. Coarser than the real 1° grid to stay small. CH4 is
    `ch4` everywhere, and an `extra` variable stands in for those the cut
    leaves out.
    """

    def write(year: int, month: int, ch4: float, release: str = "v25r1") -> pathlib.Path:
        first = np.datetime64(f"{year:04d}-{month:02d}")
        times = np.arange(first, first + np.timedelta64(1, "M"), dtype="datetime64[D]")
        times = (times[:, None] + np.arange(0, 24, 6).astype("timedelta64[h]")).ravel()
        shape = (len(times), 2, 36, 72)
        dataset = xr.Dataset(
            {
                "CH4": (("time", "level", "latitude", "longitude"), np.full(shape, ch4)),
                "ps": (("time", "latitude", "longitude"), np.full(shape[:1] + shape[2:], 1e5)),
                "hyam": ("level", [0.0, 100.0]),
                "hybm": ("level", [1.0, 0.9]),
                "extra": (("time", "latitude", "longitude"), np.zeros(shape[:1] + shape[2:])),
            },
            coords={
                "time": times.astype("datetime64[ns]"),
                "level": [1, 2],
                "latitude": np.arange(-87.5, 90, 5),
                "longitude": np.arange(-177.5, 180, 5),
            },
            attrs={"release": release},
        )
        path = tmp_path / f"{year}-{month:02d}.nc"
        dataset.to_netcdf(
            path,
            encoding={
                "CH4": {
                    "dtype": "int16",
                    "add_offset": ch4,
                    "scale_factor": 1e-12,
                    "_FillValue": np.int16(-32767),
                }
            },
        )
        return path

    return write


def test_cut_inversion_keeps_the_padded_domain(tmp_path, domain_file, inversion_month):
    destination = tmp_path / "cut.nc"
    december = inversion_month(2022, 12, ch4=1.8e-6)

    cut_inversion_to_domain(
        [december], domain_file, datetime.date(2022, 12, 7), datetime.date(2022, 12, 7), destination
    )

    # The domain spans -30 to -20 and 140 to 150, padded by 3 degrees
    with xr.open_dataset(destination) as cut:
        assert cut["latitude"].values.tolist() == [-32.5, -27.5, -22.5, -17.5]
        assert cut["longitude"].values.tolist() == [137.5, 142.5, 147.5, 152.5]
        assert set(cut.data_vars) == {"CH4", "ps", "hyam", "hybm"}


def test_cut_inversion_keeps_the_step_after_the_last_day(tmp_path, domain_file, inversion_month):
    """The reader takes the latest CAMS step at or before each model time"""
    destination = tmp_path / "cut.nc"
    december = inversion_month(2022, 12, ch4=1.8e-6)

    cut_inversion_to_domain(
        [december], domain_file, datetime.date(2022, 12, 7), datetime.date(2022, 12, 8), destination
    )

    with xr.open_dataset(destination) as cut:
        times = cut["time"].values
    expected = np.datetime64("2022-12-07T00") + np.arange(0, 54, 6).astype("timedelta64[h]")
    assert times.tolist() == expected.astype("datetime64[ns]").tolist()


def test_cut_inversion_ends_at_the_last_step_of_a_month(tmp_path, domain_file, inversion_month):
    """A month's file stops at 18:00 on its last day, and the next month isn't fetched"""
    destination = tmp_path / "cut.nc"
    november = inversion_month(2022, 11, ch4=1.8e-6)

    cut_inversion_to_domain(
        [november],
        domain_file,
        datetime.date(2022, 11, 30),
        datetime.date(2022, 11, 30),
        destination,
    )

    with xr.open_dataset(destination) as cut:
        assert cut["time"].values[-1] == np.datetime64("2022-11-30T18", "ns")


def test_cut_inversion_joins_months_each_unpacked_with_its_own_scale(
    tmp_path, domain_file, inversion_month
):
    destination = tmp_path / "cut.nc"
    november = inversion_month(2022, 11, ch4=1.8e-6)
    december = inversion_month(2022, 12, ch4=1.9e-6)

    cut_inversion_to_domain(
        [november, december],
        domain_file,
        datetime.date(2022, 11, 30),
        datetime.date(2022, 12, 1),
        destination,
    )

    with xr.open_dataset(destination) as cut:
        assert cut["time"].values[0] == np.datetime64("2022-11-30T00", "ns")
        assert cut["time"].values[-1] == np.datetime64("2022-12-02T00", "ns")
        # December's values are 1e5 steps of November's packing from its offset, so
        # packing them with November's would overflow int16
        np.testing.assert_allclose(cut["CH4"].sel(time="2022-11-30").values, 1.8e-6, rtol=1e-6)
        np.testing.assert_allclose(cut["CH4"].sel(time="2022-12-01").values, 1.9e-6, rtol=1e-6)


def test_cut_inversion_records_the_product_and_release(tmp_path, domain_file, inversion_month):
    destination = tmp_path / "cut.nc"
    december = inversion_month(2022, 12, ch4=1.8e-6, release="v99r9")

    cut_inversion_to_domain(
        [december], domain_file, datetime.date(2022, 12, 7), datetime.date(2022, 12, 7), destination
    )

    with xr.open_dataset(destination) as cut:
        assert cut.attrs["cams_product"] == "inversion"
        assert cut.attrs["cams_release"] == "v99r9"


@pytest.fixture
def range_server():
    """Serve a payload to range requests, failing or dropping them as asked

    Responses stop after `bytes_per_response` bytes, as if the connection dropped.
    The first `failures[start]` requests for a range that begins at `start` get
    HTTP 503. Every requested start is recorded in `starts`, in order.
    """

    served = types.SimpleNamespace(
        payload=np.random.default_rng(0).bytes(3000),
        bytes_per_response=None,
        failures={},
        starts=[],
    )

    class RangeHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            start, end = (int(i) for i in self.headers["Range"].removeprefix("bytes=").split("-"))
            served.starts.append(start)
            if served.failures.get(start, 0) > 0:
                served.failures[start] -= 1
                self.send_error(503)
                return
            chunk = served.payload[start : end + 1]
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{len(served.payload)}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk[: served.bytes_per_response])
            self.close_connection = True

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RangeHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    served.url = f"http://127.0.0.1:{server.server_port}/file"
    yield served
    server.shutdown()
    server.server_close()


@pytest.fixture
def no_backoff(monkeypatch):
    monkeypatch.setattr(cams_download, "RANGE_BACKOFF_SECONDS", 0)


def test_download_in_ranges_reassembles_the_file(tmp_path, range_server):
    destination = tmp_path / "out.bin"

    download_in_ranges(
        range_server.url, destination, len(range_server.payload), connections=3, chunk_bytes=999
    )

    assert destination.read_bytes() == range_server.payload


def test_download_in_ranges_resumes_a_dropped_range_from_the_last_byte(
    tmp_path, range_server, monkeypatch
):
    # each range needs more drops than RANGE_RETRIES allows attempts with no progress
    range_server.bytes_per_response = 100
    monkeypatch.setattr(cams_download, "RANGE_BLOCK_BYTES", 10)
    destination = tmp_path / "out.bin"

    download_in_ranges(
        range_server.url, destination, len(range_server.payload), connections=1, chunk_bytes=999
    )

    assert destination.read_bytes() == range_server.payload
    assert range_server.starts[:11] == [0, 100, 200, 300, 400, 500, 600, 700, 800, 900, 999]


def test_download_in_ranges_tries_a_stalled_range_again_after_the_others(
    tmp_path, range_server, no_backoff
):
    range_server.failures = {999: cams_download.RANGE_RETRIES}
    destination = tmp_path / "out.bin"

    download_in_ranges(
        range_server.url, destination, len(range_server.payload), connections=2, chunk_bytes=999
    )

    assert destination.read_bytes() == range_server.payload
    # the ranges that finished aren't fetched again
    assert sorted(set(range_server.starts)) == [0, 999, 1998, 2997]
    assert range_server.starts.count(999) == cams_download.RANGE_RETRIES + 1
    assert range_server.starts.count(0) == 1
    assert range_server.starts.count(1998) == 1
    assert range_server.starts.count(2997) == 1
    assert range_server.starts[-1] == 999


def test_download_in_ranges_fails_when_a_round_makes_no_progress(
    tmp_path, range_server, no_backoff
):
    range_server.failures = {0: 100, 999: 100}

    with pytest.raises(RuntimeError, match="made no progress: 2 byte ranges stalled"):
        download_in_ranges(
            range_server.url, tmp_path / "out.bin", 1998, connections=2, chunk_bytes=999
        )

    assert range_server.starts.count(0) == cams_download.RANGE_RETRIES
    assert range_server.starts.count(999) == cams_download.RANGE_RETRIES


def test_forecasts_by_valid_time_puts_each_lead_at_its_valid_time(ads_forecasts):
    flat = forecasts_by_valid_time(ads_forecasts)

    assert flat["ch4"].dims == ("valid_time", "pressure_level", "latitude", "longitude")
    expected_times = np.datetime64("2026-01-01") + np.arange(0, 48, 6).astype("timedelta64[h]")
    np.testing.assert_array_equal(flat["valid_time"].values, expected_times)
    np.testing.assert_array_equal(flat["ch4"].values[:, 0, 0, 0], np.arange(0, 48, 6))
    assert flat["ch4"].attrs["units"] == "kg kg**-1"


def test_eac4_is_requested_over_the_padded_domain(tmp_path, domain_file, ads_delivers, ads_eac4):
    ads_delivers(ads_eac4)
    client = FakeClient()

    download_pressure_levels(
        "eac4",
        datetime.date(2024, 12, 7),
        datetime.date(2024, 12, 7),
        tmp_path / "eac4.nc",
        domain_file,
        client=client,
    )

    # fmt: off
    assert client.requests == [(
        "cams-global-reanalysis-eac4",
        {
            "variable": "methane_chemistry",
            "pressure_level": [
                "1", "2", "3", "5", "7", "10", "20",
                "30", "50", "70", "100", "150", "200",
                "250", "300", "400", "500", "600", "700",
                "800", "850", "900", "925", "950", "1000",
            ],
            "date": "2024-12-07/2024-12-07",
            "time": [f"{hour:02d}:00" for hour in range(0, 24, 3)],
            "area": [-17.0, 137.0, -33.0, 153.0],
            "data_format": "netcdf_zip",
        },
    )]
    # fmt: on


def test_a_request_is_made_for_each_month(tmp_path, domain_file, ads_delivers, ads_eac4):
    ads_delivers(ads_eac4)
    client = FakeClient()

    download_pressure_levels(
        "eac4",
        datetime.date(2024, 11, 30),
        datetime.date(2024, 12, 2),
        tmp_path / "eac4.nc",
        domain_file,
        client=client,
    )

    assert [request["date"] for _, request in client.requests] == [
        "2024-11-30/2024-11-30",
        "2024-12-01/2024-12-02",
    ]


def test_forecasts_are_requested_at_leads_of_the_00z_forecast(
    tmp_path, domain_file, ads_delivers, ads_forecasts
):
    ads_delivers(ads_forecasts)
    client = FakeClient()

    download_pressure_levels(
        "forecasts",
        datetime.date(2026, 1, 1),
        datetime.date(2026, 1, 2),
        tmp_path / "forecasts.nc",
        domain_file,
        client=client,
    )

    [(dataset, request)] = client.requests
    assert dataset == "cams-global-greenhouse-gas-forecasts"
    assert request["date"] == "2026-01-01/2026-01-02"
    assert request["leadtime_hour"] == ["0", "6", "12", "18"]
    assert request["pressure_level"][0] == "50"


def test_forecasts_are_saved_on_one_valid_time_axis(
    tmp_path, domain_file, ads_delivers, ads_forecasts
):
    ads_delivers(ads_forecasts)
    destination = tmp_path / "forecasts.nc"

    download_pressure_levels(
        "forecasts",
        datetime.date(2026, 1, 1),
        datetime.date(2026, 1, 2),
        destination,
        domain_file,
        client=FakeClient(),
    )

    with xr.open_dataset(destination) as saved:
        assert saved["ch4"].dims == ("valid_time", "pressure_level", "latitude", "longitude")
        assert len(saved["valid_time"]) == 8
        assert saved.attrs["cams_product"] == "forecasts"


def test_download_inversion_keeps_each_month_under_its_release(
    tmp_path, ads_delivers, inversion_month
):
    ads_delivers(xr.load_dataset(inversion_month(2022, 12, ch4=1.8e-6)))
    shared = tmp_path / "inversion"
    client = FakeClient()
    assert not shared.exists()

    monthly_files = download_inversion(
        datetime.date(2022, 12, 7), datetime.date(2022, 12, 7), "v25r1", shared, client=client
    )

    assert monthly_files == [shared / "inversion_v25r1" / "2022-12.nc"]
    assert len(client.requests) == 1
    # the hidden folder the zip was downloaded and extracted in is gone
    assert list((shared / "inversion_v25r1").iterdir()) == monthly_files
    with xr.open_dataset(monthly_files[0]) as month:
        assert month.attrs["release"] == "v25r1"


def test_download_inversion_reuses_a_month_already_downloaded(tmp_path, inversion_month):
    shared = tmp_path / "inversion"
    (shared / "inversion_v25r1").mkdir(parents=True)
    inversion_month(2022, 12, ch4=1.8e-6).rename(shared / "inversion_v25r1" / "2022-12.nc")
    client = FakeClient()

    monthly_files = download_inversion(
        datetime.date(2022, 12, 7), datetime.date(2022, 12, 7), "v25r1", shared, client=client
    )

    assert monthly_files == [shared / "inversion_v25r1" / "2022-12.nc"]
    assert client.requests == []


def test_download_inversion_never_reuses_another_release(tmp_path, ads_delivers, inversion_month):
    ads_delivers(xr.load_dataset(inversion_month(2022, 12, ch4=1.8e-6, release="v26r1")))
    shared = tmp_path / "inversion"
    (shared / "inversion_v25r1").mkdir(parents=True)
    inversion_month(2022, 12, ch4=1.8e-6).rename(shared / "inversion_v25r1" / "2022-12.nc")
    client = FakeClient()

    monthly_files = download_inversion(
        datetime.date(2022, 12, 7), datetime.date(2022, 12, 7), "v26r1", shared, client=client
    )

    assert monthly_files == [shared / "inversion_v26r1" / "2022-12.nc"]
    [(_, request)] = client.requests
    assert request["version"] == "v26r1"


def test_download_inversion_leaves_nothing_behind_when_a_download_fails(tmp_path, monkeypatch):
    def failing_download_in_ranges(url, destination, size):
        destination.write_bytes(b"PK")
        raise RuntimeError("downloading made no progress")

    monkeypatch.setattr(cams_download, "download_in_ranges", failing_download_in_ranges)
    shared = tmp_path / "inversion"

    with pytest.raises(RuntimeError, match="no progress"):
        download_inversion(
            datetime.date(2022, 12, 7),
            datetime.date(2022, 12, 7),
            "v25r1",
            shared,
            client=FakeClient(),
        )

    # so a later run downloads the month again rather than reading part of it
    assert list((shared / "inversion_v25r1").iterdir()) == []


def test_download_inversion_keeps_a_month_another_run_saved_first(
    tmp_path, monkeypatch, inversion_month
):
    shared = tmp_path / "inversion"
    saved_first = shared / "inversion_v25r1" / "2022-12.nc"
    ours = tmp_path / "ours.nc"
    xr.load_dataset(inversion_month(2022, 12, ch4=1.9e-6)).to_netcdf(ours)
    theirs = inversion_month(2022, 12, ch4=1.8e-6)

    def download_while_another_run_saves(url, destination, size):
        with zipfile.ZipFile(destination, "w") as archive:
            archive.write(ours, "inversion.nc")
        theirs.rename(saved_first)

    monkeypatch.setattr(cams_download, "download_in_ranges", download_while_another_run_saves)

    monthly_files = download_inversion(
        datetime.date(2022, 12, 7), datetime.date(2022, 12, 7), "v25r1", shared, client=FakeClient()
    )

    assert monthly_files == [saved_first]
    with xr.open_dataset(saved_first) as month:
        np.testing.assert_allclose(month["CH4"].values, 1.8e-6, rtol=1e-6)
    assert list((shared / "inversion_v25r1").iterdir()) == [saved_first]


@pytest.mark.parametrize("value", [None, ""])
def test_the_shared_inversion_folder_is_unset_by_default(au_test_config, value):
    au_test_config(CAMS_CACHE_PATH=value)

    config = load_config_from_env()

    assert config.cams_cache_path is None


def test_the_shared_inversion_folder_is_read_from_the_environment(au_test_config, tmp_path):
    au_test_config(CAMS_CACHE_PATH=str(tmp_path / "inversion"))

    config = load_config_from_env()

    assert config.cams_cache_path == tmp_path / "inversion"


def test_download_inversion_stops_on_a_month_from_another_release(tmp_path, inversion_month):
    shared = tmp_path / "inversion"
    (shared / "inversion_v25r1").mkdir(parents=True)
    misplaced = inversion_month(2022, 12, ch4=1.8e-6, release="v26r1")
    misplaced.rename(shared / "inversion_v25r1" / "2022-12.nc")

    with pytest.raises(RuntimeError, match="not the CAMS inversion v25r1"):
        download_inversion(
            datetime.date(2022, 12, 7),
            datetime.date(2022, 12, 7),
            "v25r1",
            shared,
            client=FakeClient(),
        )


def test_download_cams_input_cuts_a_month_from_the_shared_folder(
    au_test_config, tmp_path, monkeypatch, inversion_month
):
    shared = tmp_path / "inversion"
    (shared / "inversion_v25r1").mkdir(parents=True)
    inversion_month(2022, 12, ch4=1.8e-6).rename(shared / "inversion_v25r1" / "2022-12.nc")
    output = tmp_path / "cams.nc"
    au_test_config(CAMS_CACHE_PATH=str(shared), CAMS_FILE=str(output))
    client = FakeClient()
    monkeypatch.setattr(cdsapi, "Client", lambda: client)
    assert not output.exists()

    result = CliRunner().invoke(download_cams_input, ["-s", "2022-12-07", "-e", "2022-12-07"])

    assert result.exit_code == 0, result.output
    assert client.requests == []
    with xr.open_dataset(output) as cut:
        np.testing.assert_allclose(cut["CH4"].values, 1.8e-6, rtol=1e-6)
