"""Check the forward run bias_correct_cams.py starts, and that it shifts ICON and BCON.

A stage test, with stub programs in place of the adjoint. The script reads
its configuration when imported, so it runs as its own process, as in
production.
"""

# Runs our own script with fixed arguments
# ruff: noqa: S603
import shutil
import subprocess
import sys

import numpy as np
import xarray as xr


def test_shifts_icon_and_bcon_by_the_forward_runs_bias(
    au_test_config, stub_programs, tmp_path, root_dir, daily_run_data
):
    store = tmp_path / "store"
    (store / "input").mkdir(parents=True)
    shutil.copy(daily_run_data / "daily-run" / "input" / "prior.nc", store / "input")
    # make_template.py, which runs first, leaves this folder behind
    (store / "run-cmaq" / "emissions").mkdir(parents=True)
    # Copied, because bias correction edits them in place
    day = tmp_path / "cmaq" / "2022-12-07" / "d01"
    shutil.copytree(daily_run_data / "cmaq" / "2022-12-07" / "d01", day)
    icon = day / "ICON.d01.au-test_v1.CH4only.nc"
    bcon = day / "BCON.d01.au-test_v1.CH4only.nc"
    au_test_config(
        CTM_DIR=tmp_path / "cmaq",
        ICON_FILE=tmp_path / "cmaq" / "<YYYY-MM-DD>" / "d01" / icon.name,
        BCON_FILE=tmp_path / "cmaq" / "<YYYY-MM-DD>" / "d01" / bcon.name,
        OBS_FILE_GLOB=daily_run_data / "daily-run" / "input" / "test_obs.pic.gz",
    )
    before = {path: xr.load_dataset(path)["CH4"] for path in (icon, bcon)}
    # Bias correction writes a scratch file to the working directory
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    subprocess.run(
        [sys.executable, root_dir / "scripts" / "cmaq_preprocess" / "bias_correct_cams.py"],
        cwd=work_dir,
        check=True,
    )

    # One forward run from the prior, with no backward run to write checkpoints for
    (fwd,) = stub_programs()
    assert fwd["program"] == "ADJOINT_FWD"
    assert fwd["env"]["CREATE_CHK"] == "F"
    assert fwd["env"]["INIT_GASC_1"] == str(store / "run-cmaq" / "icon" / "ICON.nc")
    assert fwd["env"]["BNDY_GASC_1"] == str(store / "run-cmaq" / "bcon" / "BCON.20221207.nc")

    # Every value moves by the same amount, to float32 rounding of the
    # concentrations, about 1e-7 ppm
    shifts = [xr.load_dataset(path)["CH4"] - before[path] for path in (icon, bcon)]
    bias = float(shifts[0].mean())
    assert np.isfinite(bias)
    assert bias != 0
    for shift in shifts:
        np.testing.assert_allclose(shift, bias, rtol=0, atol=1e-6)
