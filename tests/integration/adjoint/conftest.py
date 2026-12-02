import pathlib
import shutil

import pytest

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.params import cmaq_config, date_defn


@pytest.fixture
def daily_run_adjoint_config(au_test_config, openmethane_data):
    """
    Configure the adjoint as the daily run in the `openmethane` bundle ran it:
    initial and boundary conditions made from CAMS, the run's emissions and
    forcing, and one process, since the process count changes CMAQ's output
    at rounding level. Its outputs go under `STORE_PATH`.

    CMAQ reads the copies of ICON and BCON that `prepare_model` writes with the
    offsets added. The bundle's run is at the prior, where the offsets are 0, so
    these are its copies.
    """
    cmaq = openmethane_data / "cmaq" / "<YYYY-MM-DD>" / "d01"
    run_cmaq = openmethane_data / "daily-run" / "run-cmaq"
    au_test_config(
        ICON_FILE=cmaq / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=cmaq / "BCON.d01.au-test_v1.CH4only.nc",
        EMIS_FILE=run_cmaq / "emissions" / "emis.<YYYY-MM-DD>.nc",
        FORCE_FILE=run_cmaq / "force" / "ADJ_FORCE.<YYYYMMDD>.nc",
        NUM_PROC_COLS="1",
        NUM_PROC_ROWS="1",
    )
    day = date_defn.start_date
    for setting in ("icon_run_file", "bcon_run_file"):
        run_file = pathlib.Path(dt.replace_date(getattr(cmaq_config, setting), day))
        run_file.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(run_cmaq / run_file.parent.name / run_file.name, run_file)
