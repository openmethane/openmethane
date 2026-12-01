import pytest


@pytest.fixture
def daily_run_adjoint_config(au_test_config, daily_run_data):
    """
    Configure the adjoint as the daily run in the `daily_run` bundle ran it:
    initial and boundary conditions made from CAMS, the run's emissions and
    forcing, and one process, since the process count changes CMAQ's output
    at rounding level. Its outputs go under `STORE_PATH`.
    """
    cmaq = daily_run_data / "cmaq" / "<YYYY-MM-DD>" / "d01"
    run_cmaq = daily_run_data / "daily-run" / "run-cmaq"
    au_test_config(
        ICON_FILE=cmaq / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=cmaq / "BCON.d01.au-test_v1.CH4only.nc",
        EMIS_FILE=run_cmaq / "emissions" / "emis.<YYYY-MM-DD>.nc",
        FORCE_FILE=run_cmaq / "force" / "ADJ_FORCE.<YYYYMMDD>.nc",
        NUM_PROC_COLS="1",
        NUM_PROC_ROWS="1",
    )
