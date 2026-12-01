"""Check the adjoint runs make_template.py starts, and the templates it makes from them.

A stage test, with stub programs in place of the adjoint. The script does its
work when imported, so it runs as its own process, as in production.

Its backward run has zero forcing, so the stub replays the daily run's
recording of that run, and the templates are compared exactly with the
bundle's, which 4D-Var and post-processing read.
"""

# Runs our own script with fixed arguments
# ruff: noqa: S603
import os
import shutil
import subprocess
import sys

import xarray as xr

from openmethane.util.compare import (
    GLOBAL_ATTRIBUTES_IGNORED,
    IOAPI_ATTRIBUTES_IGNORED,
    compare_netcdf,
)


def test_makes_templates_from_one_forward_and_backward_run(
    au_test_config, stub_programs, tmp_path, root_dir, daily_run_data
):
    store = tmp_path / "store"
    output = store / "run-cmaq" / "output"
    conc = output / "CONC.20221207.nc"
    lgrid = output / "LGRID.bwd_CH4only.20221207.nc"
    templates = tmp_path / "templates"
    (templates / "record").mkdir(parents=True)
    shutil.copy(
        daily_run_data / "templates" / "record" / "emis_record_2022-12-07.nc",
        templates / "record",
    )
    au_test_config(TEMPLATE_DIR=templates)
    work_dir = tmp_path / "work"
    work_dir.mkdir()
    assert not conc.exists()
    assert not lgrid.exists()
    assert not (store / "run-cmaq" / "icon").exists()
    assert not (store / "run-cmaq" / "bcon").exists()

    subprocess.run(
        [sys.executable, root_dir / "scripts" / "cmaq_preprocess" / "make_template.py"],
        cwd=work_dir,
        check=True,
    )

    fwd, bwd = stub_programs()
    assert [fwd["program"], bwd["program"]] == ["ADJOINT_FWD", "ADJOINT_BWD"]

    # The forward run starts the day from a copy of ICON and reads a copy of
    # BCON, with the day's emissions copied from the template, and writes the
    # checkpoints the backward run replays. Each stub writes its output where
    # its environment says, so CONC was written here.
    mcip_day = daily_run_data / "mcip" / "2022-12-07" / "d01"
    run_icon = store / "run-cmaq" / "icon" / "ICON.nc"
    run_bcon = store / "run-cmaq" / "bcon" / "BCON.20221207.nc"
    assert fwd["env"]["CTM_STDATE"] == "2022341"
    assert fwd["env"]["INIT_GASC_1"] == str(run_icon)
    assert fwd["env"]["BNDY_GASC_1"] == str(run_bcon)
    xr.testing.assert_equal(xr.load_dataset(run_icon), xr.load_dataset(os.environ["ICON_FILE"]))
    xr.testing.assert_equal(xr.load_dataset(run_bcon), xr.load_dataset(os.environ["BCON_FILE"]))
    assert fwd["env"]["EMIS_1"] == str(store / "run-cmaq" / "emissions" / "emis.2022-12-07.nc")
    assert fwd["env"]["MET_CRO_3D"] == str(mcip_day / "METCRO3D_au-test_v1")
    assert fwd["env"]["CREATE_CHK"] == "T"
    assert fwd["env"]["CTM_CONC_1"] == f"{conc} -v"

    # The backward run reads the forward run's output, and forcing made from it
    assert bwd["env"]["CTM_CONC_FWD"] == fwd["env"]["CTM_CONC_1"]
    assert bwd["env"]["INIT_GASC_1"] == fwd["env"]["S_CGRID"]
    assert bwd["env"]["CTM_XFIRST_IN"] == fwd["env"]["CTM_XFIRST_OUT"]
    assert bwd["env"]["ADJ_FORCE"] == str(store / "run-cmaq" / "force" / "ADJ_FORCE.20221207.nc")
    assert bwd["env"]["ADJ_LGRID"] == f"{lgrid} -v"
    assert bwd["env"]["BNDY_GASC_1"] == str(run_bcon)
    assert bwd["env"]["ADJ_LGRID_BC"] == f"{output / 'BC.LGRID.bwd_CH4only.20221207.nc'} -v"

    # The templates hold the runs' output, compressed, and forcing of zero.
    # The backward run's output is that of the daily run's zero-forcing run.
    recorded = daily_run_data / "daily-run" / "run-cmaq"
    for template, run_output in (
        ("conc_template.nc", recorded / "output" / "CONC.20221207.nc"),
        ("sense_conc_template.nc", recorded / "zero-forcing" / "LGRID.bwd_CH4only.20221207.nc"),
        ("sense_emis_template.nc", recorded / "zero-forcing" / "EM.LGRID.bwd_CH4only.20221207.nc"),
        ("sense_bcon_template.nc", recorded / "zero-forcing" / "BC.LGRID.bwd_CH4only.20221207.nc"),
    ):
        xr.testing.assert_equal(xr.load_dataset(templates / template), xr.load_dataset(run_output))
    with xr.open_dataset(templates / "force_template.nc") as force:
        assert force["CH4"].shape == (25, 32, 10, 10)
        assert (force["CH4"] == 0).all()

    # The templates the daily run made. The sensitivities are copies of the
    # recorded run's output, so are equal to the last attribute; the CONC and
    # forcing templates come from a forward run of their own, so the times
    # IOAPI records differ.
    ignored = {
        "conc_template.nc": IOAPI_ATTRIBUTES_IGNORED,
        "force_template.nc": IOAPI_ATTRIBUTES_IGNORED,
        "sense_conc_template.nc": GLOBAL_ATTRIBUTES_IGNORED,
        "sense_emis_template.nc": GLOBAL_ATTRIBUTES_IGNORED,
        "sense_bcon_template.nc": GLOBAL_ATTRIBUTES_IGNORED,
    }
    assert {
        name: compare_netcdf(templates / name, daily_run_data / "templates" / name, attributes)
        for name, attributes in ignored.items()
    } == {name: [] for name in ignored}, "templates differ from the daily run's"

    # The forward run's output is cleaned up; the backward run's is left
    assert not conc.exists()
    assert lgrid.exists()
