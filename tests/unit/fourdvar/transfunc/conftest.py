import pytest

from openmethane.fourdvar.datadef import PhysicalData


@pytest.fixture
def daily_run_prior(au_test_config, fresh_fourdvar, openmethane_data):
    """
    The `openmethane` bundle's prior, configured as its daily run was: the day's
    staged ICON and BCON, and the forcing of its recorded gradient evaluation.
    """
    day = openmethane_data / "cmaq" / "<YYYY-MM-DD>" / "d01"
    au_test_config(
        ICON_FILE=day / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=day / "BCON.d01.au-test_v1.CH4only.nc",
        FORCE_FILE=openmethane_data
        / "daily-run"
        / "run-cmaq"
        / "force"
        / "ADJ_FORCE.<YYYYMMDD>.nc",
    )
    return PhysicalData.from_file(str(openmethane_data / "daily-run" / "input" / "prior.nc"))
