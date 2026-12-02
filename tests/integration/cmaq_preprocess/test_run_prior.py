import netCDF4
import numpy as np
from scripts.cmaq_preprocess.make_prior import make_prior
from xarray import open_dataset, open_datatree

from openmethane.util.compare import GLOBAL_ATTRIBUTES_IGNORED, compare_netcdf


def test_make_prior(openmethane_data, tmp_path, compare_dataset, au_test_config):
    # The daily run builds the boundary map from the day's BCON made from
    # CAMS, named by a dated template
    dated = openmethane_data / "cmaq" / "<YYYY-MM-DD>" / "d01"
    au_test_config(
        ICON_FILE=dated / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=dated / "BCON.d01.au-test_v1.CH4only.nc",
    )
    bcon_file = openmethane_data / "cmaq" / "2022-12-07" / "d01" / "BCON.d01.au-test_v1.CH4only.nc"
    records = openmethane_data / "templates" / "record"
    # A subfolder, since tmp_path holds pytest-regressions' data folder
    prior_file = tmp_path / "input" / "prior.nc"
    map_file = tmp_path / "input" / "bcon_map.nc"
    assert not prior_file.exists()
    assert not map_file.exists()

    make_prior(
        save_path=str(prior_file), emis_template=str(records / "emis_record_<YYYY-MM-DD>.nc")
    )

    # Undecoded, so the step boundaries compare with the map's as seconds
    with open_datatree(prior_file, decode_times=False) as tree:
        ds = tree.load()
    assert ds.groups == ("/", "/emis", "/icon", "/bcon")

    # Emissions multipliers of 1 on the emissions record's grid, with an
    # uncertainty of 0.6
    with netCDF4.Dataset(records / "emis_record_2022-12-07.nc") as record:
        grid = (int(record.NROWS), int(record.NCOLS))
    assert ds["emis"].sizes == {"TSTEP": 1, "LAY": 1, "ROW": grid[0], "COL": grid[1]}
    np.testing.assert_array_equal(ds["emis"]["CH4"], 1)
    np.testing.assert_array_equal(ds["emis"]["CH4_UNC"], np.float32(0.6))

    # one initial condition offset per species, prior 0 with ICON_UNC
    assert ds["icon"].attrs["units"] == "ppm"
    assert ds["icon"]["CH4"].shape == ()
    assert ds["icon"]["CH4"] == 0
    assert ds["icon"]["CH4_UNC"] == np.float32(0.05)

    # BCON's layers and perimeter (its four edges and corners); the 10-cell
    # test domain is shorter than a 1000 km segment, so one segment per edge,
    # by 4 equal-mass bands
    with netCDF4.Dataset(bcon_file) as bcon:
        nlays, perim = int(bcon.NLAYS), 2 * (int(bcon.NROWS) + int(bcon.NCOLS)) + 4
    assert ds["bcon"].sizes == {"TSTEP": 1, "BCON": 16, "LAY": nlays, "PERIM": perim}
    assert ds["bcon"].attrs["units"] == "ppm"
    np.testing.assert_array_equal(ds["bcon"]["CH4"], 0)
    # BCON_UNC's default holds the offsets at 0
    np.testing.assert_array_equal(ds["bcon"]["CH4_UNC"], np.float32(1e-9))

    # The boundary regions, steps and uncertainties are the map's, which was
    # built from the configured BCON and written beside the prior
    with open_dataset(map_file, decode_times=False) as dataset:
        bcon_map = dataset.load()
    assert bcon_map.attrs["bcon_file"] == str(bcon_file)
    np.testing.assert_array_equal(ds["bcon"]["BCON_REGION"], bcon_map["BCON_REGION"])
    np.testing.assert_array_equal(ds["bcon"]["STEP_START"], bcon_map["STEP_START"])
    np.testing.assert_array_equal(ds["bcon"]["STEP_END"], bcon_map["STEP_END"])
    np.testing.assert_array_equal(ds["bcon"]["CH4_UNC"], bcon_map["BCON_UNC"].astype("f4"))

    compare_dataset(ds)

    # Both files equal what the 4D-Var step reads in the daily run. The map
    # names the BCON it was built from, a path where the bundle was made,
    # checked against the configured one above.
    recorded = openmethane_data / "daily-run" / "input"
    assert compare_netcdf(prior_file, recorded / "prior.nc") == []
    map_ignored = GLOBAL_ATTRIBUTES_IGNORED | {"bcon_file"}
    assert compare_netcdf(map_file, recorded / "bcon_map.nc", map_ignored) == []
