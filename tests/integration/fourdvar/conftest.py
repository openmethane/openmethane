import shutil

import pytest


@pytest.fixture
def monthly_run(au_test_config, fresh_fourdvar, openmethane_data, tmp_path):
    """
    The `openmethane` bundle's monthly run before its inversion, over
    2022-12-07 to 2022-12-08: the prior in multiplier space, both days'
    observations, and ICON and BCON after bias correction. Returns the store.
    """
    store = tmp_path / "store"
    (store / "input").mkdir(parents=True)
    shutil.copy(openmethane_data / "monthly-run" / "input" / "prior.nc", store / "input")
    # make_template.py, which runs first, leaves these folders behind
    for folder in ("emissions", "force"):
        (store / "run-cmaq" / folder).mkdir(parents=True)
    day = openmethane_data / "monthly-run" / "cmaq" / "<YYYY-MM-DD>" / "d01"
    au_test_config(
        END_DATE="2022-12-08",
        ICON_FILE=day / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=day / "BCON.d01.au-test_v1.CH4only.nc",
        OBS_FILE_GLOB=openmethane_data / "obs" / "test_obs_2022-12-*.pic.gz",
    )
    return store
