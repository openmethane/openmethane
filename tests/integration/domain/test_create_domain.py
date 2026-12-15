"""Create an outer domain and a nest with the real geogrid, and check the result.

Needs WPS, so it only runs in the openmethane image. The first run downloads
WPS's low-resolution geography data and USGS land use with lakes, about
170 MB, so it is also `network`
(added in tests/conftest.py for `geog_cache`). The checks are of our glue: that
geogrid accepts the namelist, that each domain is the one the spec asked for,
and that the land and water fractions agree with geogrid's own land mask. They
don't check geogrid's output itself.
"""

import os
import pathlib

import numpy as np
import pytest
import xarray as xr
import yaml

from openmethane.domain.create import from_geogrid, link_needed_geography, prepare, run_geogrid
from openmethane.domain.geography import LOW_RES, USGS_LAKES, fetch_geography
from openmethane.util.download import DownloadFailed

pytestmark = pytest.mark.wrf

# A coastal outer domain around Sydney, and a nest at ratio 3, with USGS land
# use with lakes and WPS's low-resolution data for every other field.
SPEC = {
    "domains": [
        {
            "name": "sydney10km",
            "version": "v1",
            "projection": {
                "map_proj": "lambert",
                "ref_lat": -33.5,
                "ref_lon": 150.5,
                "truelat1": -15.0,
                "truelat2": -40.0,
                "stand_lon": 133.302,
            },
            "dx": 10000,
            "dy": 10000,
            "ncols": 35,
            "nrows": 35,
            "btrim": 1,
            "geog_data_res": "usgs_lakes+lowres",
        },
        {
            "name": "sydney3km",
            "version": "v1",
            "parent": "sydney10km",
            "parent_grid_ratio": 3,
            "parent_col_offset": 14,
            "parent_row_offset": 11,
            "parent_ncols": 6,
            "parent_nrows": 6,
            "geog_data_res": "usgs_lakes+lowres",
        },
    ]
}


@pytest.fixture(scope="session")
def geog_cache(pytestconfig) -> pathlib.Path:
    """
    The geography cache, holding WPS's low-resolution data and USGS land use
    with lakes, which are downloaded into the test cache on first use.
    """
    cache = pytestconfig.getoption("test_cache") / "geog"
    try:
        fetch_geography([LOW_RES, USGS_LAKES], cache)
    except DownloadFailed as error:
        pytest.fail(f"Couldn't fetch the geography data: {error}")
    return cache


@pytest.fixture
def spec_path(tmp_path) -> pathlib.Path:
    path = tmp_path / "sydney.yaml"
    path.write_text(yaml.safe_dump(SPEC))
    return path


def test_creates_a_nest_lined_up_with_its_parent(spec_path, geog_cache, tmp_path):
    work_dir = tmp_path / "work"
    output_dir = tmp_path / "domains"

    prepare(spec_path, work_dir)
    geog_data_path = link_needed_geography(work_dir, geog_cache)
    run_geogrid(work_dir, geog_data_path, pathlib.Path(os.environ["WPS_INSTALL_DIR"]))
    outer_path, nest_path = from_geogrid(work_dir, output_dir)

    with xr.open_dataset(outer_path) as outer, xr.open_dataset(nest_path) as nest:
        assert outer.sizes["x"] == 35
        assert nest.sizes["x"] == 6 * 3
        assert nest.attrs["parent_cmaq_col_offset"] == 14
        assert nest.attrs["parent_cmaq_row_offset"] == 11
        ratio = nest.attrs["wrf_parent_grid_ratio"]
        blocks = nest.sizes["x"] // ratio
        for axis, offset in (("x", 14), ("y", 11)):
            # Every ratio-th nest cell edge is the parent cell edge the offset
            # names. Each domain's grid is placed from its own single-precision
            # centre in geo_em, which is good to about a metre and a half.
            np.testing.assert_allclose(
                nest[f"{axis}_bounds"][::ratio, 0],
                outer[f"{axis}_bounds"][offset : offset + blocks, 0],
                rtol=0,
                atol=nest.attrs["wrf_dx"] / 1000,
            )
            np.testing.assert_allclose(
                nest[f"{axis}_bounds"][-1, 1],
                outer[f"{axis}_bounds"][offset + blocks - 1, 1],
                rtol=0,
                atol=nest.attrs["wrf_dx"] / 1000,
            )


def test_land_and_water_agree_with_geogrids_land_mask(spec_path, geog_cache, tmp_path):
    work_dir = tmp_path / "work"
    output_dir = tmp_path / "domains"

    prepare(spec_path, work_dir)
    geog_data_path = link_needed_geography(work_dir, geog_cache)
    run_geogrid(work_dir, geog_data_path, pathlib.Path(os.environ["WPS_INSTALL_DIR"]))
    outer_path, _ = from_geogrid(work_dir, output_dir)

    with xr.open_dataset(outer_path) as outer:
        land = outer["land_area_fraction"] - outer["inland_water_area_fraction"]
        # A coastal domain, so the check has land and sea to tell apart
        assert set(np.unique(outer["land_mask"])) == {0, 1}
        np.testing.assert_array_equal(outer["land_mask"], (land > 0.5).astype(np.int8))
