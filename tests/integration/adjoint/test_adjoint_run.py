"""Run the adjoint forward and backward on the daily run's inputs, and check what it writes.

A contract test: the structure checks say why reading the output would break,
and the comparison with the `openmethane` bundle's recordings says whether they need
regenerating (see "Open Methane test data" in docs/guides/testing.md).
"""

import os
import pathlib

import pytest

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.util import cmaq_handle
from openmethane.util.compare import IOAPI_ATTRIBUTES_IGNORED, compare_netcdf

OUTPUTS = {
    "conc": "conc_file",
    "aconc": "avg_conc_file",
    "cgrid": "last_grid_file",
    "lgrid": "conc_sense_file",
    "em_lgrid": "emis_sense_file",
    "bc_lgrid": "bcon_sense_file",
}
"""
The forward and backward runs' netCDF output that the 4D-Var step reads, by a
short name, as the `cmaq_config` setting that names it
"""


@pytest.mark.adjoint
def test_adjoint_run_matches_the_daily_run(
    daily_run_adjoint_config, openmethane_data, compare_dataset, compare_summary, request
):
    day = date_defn.start_date
    test_outputs = {
        name: pathlib.Path(dt.replace_date(getattr(cmaq_config, setting), day))
        for name, setting in OUTPUTS.items()
    }
    recorded_dir = openmethane_data / "daily-run" / "run-cmaq" / "output"

    cmaq_handle.run_fwd_single(day, is_first=True)
    # the forward run has to have written them for the CREATE_CHK test to mean anything
    assert os.listdir(cmaq_config.chk_path)
    cmaq_handle.run_bwd_single(day, is_first=True)

    for name, test_output in test_outputs.items():
        compare_dataset(test_output, basename=f"{request.node.name}_{name}")
    compare_summary(
        {
            f"{request.node.name}_summary_{name}": test_output
            for name, test_output in test_outputs.items()
        }
    )
    differences = {
        name: compare_netcdf(test_output, recorded_dir / test_output.name, IOAPI_ATTRIBUTES_IGNORED)
        for name, test_output in test_outputs.items()
    }
    assert not any(differences.values()), (
        "differs from the openmethane bundle's recordings:\n"
        + "\n".join(
            f"{name}: {difference}" for name, found in differences.items() for difference in found
        )
    )
