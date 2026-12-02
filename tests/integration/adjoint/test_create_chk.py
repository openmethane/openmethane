"""The forward model must produce the same concentrations without its checkpoints.

`cmaq_preprocess.bias.calculate_emissions_bias` suppresses the checkpoints to
avoid writing what nothing reads, which is only sound if CREATE_CHK does nothing
beyond skipping the writes.
"""

import os
import pathlib

import pytest

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.util import cmaq_handle
from openmethane.util.compare import IOAPI_ATTRIBUTES_IGNORED, compare_netcdf

CHK_PARAMS = (
    "chem_chk",
    "vdiff_chk",
    "aero_chk",
    "ha_rhoj_chk",
    "va_rhoj_chk",
    "hadv_chk",
    "vadv_chk",
    "emis_chk",
    "emist_chk",
    "cpl_chk",
)


def checkpoint_files(date):
    """The checkpoint files ADJOINT_FWD has written for a date."""
    paths = [dt.replace_date(getattr(cmaq_config, param), date) for param in CHK_PARAMS]
    return sorted(os.path.basename(path) for path in paths if os.path.isfile(path))


def test_setup_run_passes_create_chk_to_the_model(monkeypatch, au_test_config):
    monkeypatch.setattr(cmaq_config, "create_chk", True)
    assert cmaq_handle.setup_run()["CREATE_CHK"] == "T"

    monkeypatch.setattr(cmaq_config, "create_chk", False)
    assert cmaq_handle.setup_run()["CREATE_CHK"] == "F"


@pytest.mark.adjoint
def test_concentrations_are_unchanged_without_checkpoints(
    daily_run_adjoint_config, openmethane_data
):
    """
    The CONC field is what `transfunc.obs_operator` reads, so it has to match
    exactly the daily run's, which wrote checkpoints for its backward run.
    """
    day = date_defn.start_date
    conc_file = dt.replace_date(cmaq_config.conc_file, day)
    recorded = openmethane_data / "daily-run" / "run-cmaq" / "output" / pathlib.Path(conc_file).name

    with cmaq_handle.checkpointing_disabled():
        cmaq_handle.run_fwd_single(day, is_first=True)

    assert checkpoint_files(day) == []
    assert os.listdir(cmaq_config.chk_path) == []
    # suppressing a write cannot perturb the science, so any difference at all
    # means CREATE_CHK does more than skip writes
    assert compare_netcdf(conc_file, recorded, IOAPI_ATTRIBUTES_IGNORED) == []
