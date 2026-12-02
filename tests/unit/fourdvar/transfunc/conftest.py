import pytest

from openmethane.fourdvar.datadef import PhysicalData
from openmethane.fourdvar.datadef.abstract._physical_abstract_data import PhysicalAbstractData
from openmethane.fourdvar.util import cmaq_io_files

PHYSICAL_PARAMS = (
    "tday_emis",
    "nstep_emis",
    "nlays_emis",
    "nrows",
    "ncols",
    "spcs",
    "emis_unc",
    "bcon_region",
    "nstep_bcon",
    "bcon_region_map",
    "bcon_step_start",
    "bcon_step_end",
    "bcon_unc",
    "icon_unc",
)


@pytest.fixture
def daily_run_prior(au_test_config, openmethane_data, monkeypatch):
    """
    The `openmethane` bundle's prior, configured as its daily run was: the day's
    staged ICON and BCON, and the forcing of its recorded gradient evaluation.

    Loading a prior sets the shapes shared by every PhysicalData class, and
    the file paths of the run are built once and kept, so both are cleared
    first and restored after the test.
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
    monkeypatch.setattr(cmaq_io_files, "all_files", {})
    monkeypatch.setattr(cmaq_io_files, "firsttime", True)
    for name in PHYSICAL_PARAMS:
        monkeypatch.setattr(PhysicalAbstractData, name, None)
    return PhysicalData.from_file(str(openmethane_data / "daily-run" / "input" / "prior.nc"))
