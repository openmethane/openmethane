"""Run the adjoint forward and backward on the daily run's inputs, and check what it writes.

A contract test: the structure checks say why reading the output would break,
and the comparison with the `daily_run` recordings says whether they need
regenerating (see "Daily run test data" in docs/guides/testing.md).
"""

import datetime
import os
import pathlib

import pytest

from openmethane.fourdvar.params import cmaq_config
from openmethane.fourdvar.util import cmaq_handle
from openmethane.wrf.compare import IOAPI_ATTRIBUTES_IGNORED, compare_netcdf

OUTPUTS = {
    "conc": "CONC.20221207.nc",
    "aconc": "ACONC.20221207.nc",
    "cgrid": "CGRID.20221207.nc",
    "lgrid": "LGRID.bwd_CH4only.20221207.nc",
    "em_lgrid": "EM.LGRID.bwd_CH4only.20221207.nc",
}
"""The forward and backward runs' netCDF output that the 4D-Var step reads, by a short name"""

DAY = datetime.date(2022, 12, 7)


@pytest.mark.adjoint
def test_adjoint_run_matches_the_daily_run(
    daily_run_adjoint_config, daily_run_data, compare_dataset, compare_summary, request
):
    output_path = pathlib.Path(cmaq_config.output_path)
    recorded_path = daily_run_data / "daily-run" / "run-cmaq" / "output"

    cmaq_handle.run_fwd_single(DAY, is_first=True)
    # the forward run has to have written them for the CREATE_CHK test to mean anything
    assert os.listdir(cmaq_config.chk_path)
    cmaq_handle.run_bwd_single(DAY, is_first=True)

    for name, file_name in OUTPUTS.items():
        compare_dataset(output_path / file_name, basename=f"{request.node.name}_{name}")
    compare_summary(
        {
            f"{request.node.name}_summary_{name}": output_path / file_name
            for name, file_name in OUTPUTS.items()
        }
    )
    differences = {
        name: compare_netcdf(
            output_path / file_name, recorded_path / file_name, IOAPI_ATTRIBUTES_IGNORED
        )
        for name, file_name in OUTPUTS.items()
    }
    assert not any(differences.values()), "differs from the daily_run recordings:\n" + "\n".join(
        f"{name}: {difference}" for name, found in differences.items() for difference in found
    )
