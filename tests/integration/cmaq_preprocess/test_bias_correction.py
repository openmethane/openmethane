"""
Stage test of the monthly run's bias correction, `bias_correct_cams.py`, with
stub programs in place of the adjoint, on the `openmethane` bundle's prior,
observations and ICON and BCON.

The corrected ICON and BCON are the monthly inversion's input, which no
test reads from the bundle, so there's no recording to compare them with.
Instead the bias is recomputed from the bundle's observations and the daily
run's simulated observations, which the stub's replayed forward run
reproduces exactly, and every cell is checked against the input shifted by it.

The script reads its configuration when imported, so it runs as its own
process, as in production.
"""

# Runs our own script with fixed arguments
# ruff: noqa: S603
import shutil
import subprocess
import sys

import numpy as np
import xarray as xr

from openmethane.fourdvar.util.file_handle import load_list
from openmethane.util.compare import compare_netcdf

PPM_TO_PPB = 1e3


def test_shifts_icon_and_bcon_by_the_forward_runs_bias(
    au_test_config, stub_programs, tmp_path, root_dir, openmethane_data
):
    store = tmp_path / "store"
    (store / "input").mkdir(parents=True)
    shutil.copy(openmethane_data / "daily-run" / "input" / "prior.nc", store / "input")
    # make_template.py, which runs first, leaves this folder behind
    (store / "run-cmaq" / "emissions").mkdir(parents=True)
    # Copied, because bias correction edits them in place
    inputs = openmethane_data / "cmaq" / "2022-12-07" / "d01"
    day = tmp_path / "cmaq" / "2022-12-07" / "d01"
    shutil.copytree(inputs, day)
    icon = day / "ICON.d01.au-test_v1.CH4only.nc"
    bcon = day / "BCON.d01.au-test_v1.CH4only.nc"
    obs_file = openmethane_data / "daily-run" / "input" / "test_obs.pic.gz"
    au_test_config(
        CTM_DIR=tmp_path / "cmaq",
        ICON_FILE=tmp_path / "cmaq" / "<YYYY-MM-DD>" / "d01" / icon.name,
        BCON_FILE=tmp_path / "cmaq" / "<YYYY-MM-DD>" / "d01" / bcon.name,
        OBS_FILE_GLOB=obs_file,
    )
    # The first item of each file is the domain. The mean observed column
    # minus the mean simulated one, as a concentration: the operator's weights
    # don't sum to exactly 1, so a shift of 1 ppm moves a column by their sum
    observed = load_list(obs_file)[1:]
    simulated = load_list(openmethane_data / "daily-run" / "simulobs.pic.gz")[1:]
    weight_sum = float(np.mean([sum(obs["weight_grid"].values()) for obs in observed]))
    bias = (
        float(np.mean(np.array([obs["value"] for obs in observed])))
        - np.array([obs["value"] for obs in simulated]).mean()
    ) / (PPM_TO_PPB * weight_sum)
    assert bias != 0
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

    for path in (icon, bcon):
        # Each value is shifted in float32, as the script adds the bias
        np.testing.assert_array_equal(
            xr.load_dataset(path)["CH4"], before[path] + bias, err_msg=path.name
        )
        # Only CH4 changes. Writing the file with xarray adds a NaN _FillValue
        assert [
            difference
            for difference in compare_netcdf(path, inputs / path.name)
            if not difference.startswith("variable CH4 values")
        ] == ["variable CH4 attribute _FillValue: nan != None"], path.name
