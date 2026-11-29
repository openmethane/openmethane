"""Check the forward run run_daily_step.py starts, and the simulated observations it writes.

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

from openmethane.fourdvar.util.file_handle import load_list


def test_simulates_the_days_observations(
    au_test_config, stub_programs, tmp_path, root_dir, daily_run_data
):
    store = tmp_path / "store"
    (store / "input").mkdir(parents=True)
    for name in ("prior.nc", "test_obs.pic.gz"):
        shutil.copy(daily_run_data / "daily-run" / "input" / name, store / "input")
    # make_template.py, which runs first, leaves this folder behind
    (store / "run-cmaq" / "emissions").mkdir(parents=True)
    day = daily_run_data / "cmaq" / "<YYYY-MM-DD>" / "d01"
    au_test_config(
        ICON_FILE=day / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=day / "BCON.d01.au-test_v1.CH4only.nc",
    )
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    subprocess.run(
        [sys.executable, root_dir / "scripts" / "fourdvar" / "run_daily_step.py"],
        cwd=work_dir,
        check=True,
    )

    # One forward run from the day's ICON, on emissions made from the prior
    (fwd,) = stub_programs()
    assert fwd["program"] == "ADJOINT_FWD"
    assert fwd["env"]["CTM_STDATE"] == "2022341"
    assert fwd["env"]["INIT_GASC_1"] == str(
        daily_run_data / "cmaq" / "2022-12-07" / "d01" / "ICON.d01.au-test_v1.CH4only.nc"
    )
    assert fwd["env"]["EMIS_1"] == str(store / "run-cmaq" / "emissions" / "emis.2022-12-07.nc")
    assert (store / "run-cmaq" / "emissions" / "emis.2022-12-07.nc").is_file()

    # A finite simulated value for every observation; the first item of each
    # list is the domain
    observed = load_list(store / "input" / "test_obs.pic.gz")
    simulated = load_list(store / "simulobs.pic.gz")
    assert len(observed) > 1
    assert len(simulated) == len(observed)
    assert all(np.isfinite(obs["value"]) for obs in simulated[1:])
