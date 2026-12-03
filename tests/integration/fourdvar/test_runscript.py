"""
Stage test of the monthly run's inversion, `runscript.py`, over the
`openmethane` bundle's two-day monthly run, with the stub adjoint applying a
linear model and its exact transpose (see tests/stub_program.py).

Under the linear model the cost is quadratic, so the minimiser should drive
the gradient close to zero. The test checks that the minimiser iterates, that
it drives the gradient close to zero, and what the run archives for the steps
after it.

The script reads its configuration when imported, so it runs as its own
process, as in production.
"""

# Runs our own script with fixed arguments
# ruff: noqa: S603
import pathlib
import subprocess
import sys

import netCDF4
import numpy as np

from openmethane.util.compare import compare_netcdf


def gradient_norms(path) -> dict[str, float]:
    with netCDF4.Dataset(path) as gradient:
        return {
            part: float(np.linalg.norm(gradient[part]["CH4"][:]))
            for part in ("icon", "emis", "bcon")
        }


def test_inversion_converges_and_archives_its_iterations(
    monthly_run, linear_adjoint, au_test_config, openmethane_data, root_dir, tmp_path
):
    au_test_config(PRIOR_FILE=openmethane_data / "monthly-run" / "prior" / "prior-emissions.nc")
    archive = monthly_run / "archive"
    assert not archive.exists()
    work_dir = tmp_path / "work"
    work_dir.mkdir()

    subprocess.run([sys.executable, root_dir / "runscript.py"], cwd=work_dir, check=True)

    # Each run archives to a folder of its own, which the steps after it find
    # through the link
    (folder,) = [path for path in archive.iterdir() if not path.is_symlink()]
    run = archive / "openmethane-latest"
    assert run.readlink() == pathlib.Path(folder.name)
    iterations = len(list(run.glob("iter*.ncf")))
    assert iterations > 1
    # Each iteration's state, gradient and simulated observations
    per_iteration = {
        name
        for i in range(1, iterations + 1)
        for name in (
            f"iter{i:04d}.ncf",
            f"gradient_iter{i:04d}.ncf",
            f"obs_lite_iter{i:04d}.pic.gz",
        )
    }
    assert {path.name for path in run.iterdir()} == {
        "prior.ncf",
        "observed.pickle",
        "simulobs_first_guess.pic.gz",
        "gradient_iter0000.ncf",  # the gradient at the prior
        *per_iteration,
        "posterior-multipliers.nc",
        "posterior-emissions.nc",
    }

    # The quadratic cost's gradient falls by orders of magnitude for every kind
    # of unknown: to at most 3e-4 of where it started. Rounding the offsets into
    # the float32 ICON and BCON stops it going much further
    first = gradient_norms(run / "gradient_iter0000.ncf")
    last = gradient_norms(run / f"gradient_iter{iterations:04d}.ncf")
    for part, norm in first.items():
        assert norm > 0, part
        assert last[part] < 1e-2 * norm, part

    # The posterior is the last iteration's state
    last_state = run / f"iter{iterations:04d}.ncf"
    assert compare_netcdf(run / "posterior-multipliers.nc", last_state) == []
