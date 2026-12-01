import numpy as np
from scripts.cmaq_preprocess.make_prior import make_prior
from xarray import open_datatree


def test_make_prior(daily_run_data, tmpdir, compare_dataset, emission_template):
    expected_file = tmpdir / "prior.nc"
    make_prior(save_path=str(expected_file), emis_template=emission_template)

    assert expected_file.exists()

    ds = open_datatree(expected_file)

    assert ds.groups == ("/", "/emis", "/icon", "/bcon")

    assert ds["emis"].sizes == {"TSTEP": 1, "LAY": 1, "ROW": 10, "COL": 10}

    # one initial condition offset per species, prior 0 with ICON_UNC
    assert ds["icon"].attrs["units"] == "ppm"
    assert ds["icon"]["CH4"].shape == ()
    assert ds["icon"]["CH4"] == 0
    assert np.isclose(ds["icon"]["CH4_UNC"], 0.05)

    # the 10-cell test domain is shorter than a 1000 km segment, so one segment
    # per edge, by 4 equal-mass bands
    assert ds["bcon"].sizes == {"TSTEP": 1, "BCON": 16, "LAY": 32, "PERIM": 44}
    assert ds["bcon"].attrs["units"] == "ppm"
    assert (ds["bcon"]["CH4"] == 0).all()
    # BCON_UNC's default holds the offsets at 0
    assert np.allclose(ds["bcon"]["CH4_UNC"], 1e-9, rtol=1e-6, atol=0)

    compare_dataset(ds)
