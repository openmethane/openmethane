"""
Stage test of 4D-Var's cost and gradient over the `openmethane` bundle's
two-day monthly run, with the stub adjoint applying a linear model and its
exact transpose (see tests/stub_program.py).

Under a linear model the transforms between the unknowns and the simulated
observations are affine, so the cost is exactly quadratic in the unknowns,
and a central difference along any direction equals the gradient's
projection on it, whatever the step. A mismatch is a fault in our transforms,
the observation operator, the forcing or the cost.

Each kind of unknown is checked on its own, since the initial condition's
term is hundreds of times the others' and would hide an error in them.
"""

import numpy as np
import pytest

from openmethane.fourdvar import _main_driver, user_driver
from openmethane.fourdvar import datadef as d
from openmethane.fourdvar._transform import transform
from openmethane.fourdvar.params import input_defn

TOLERANCE = {
    # The ICON and BCON CMAQ reads are float32, and their values lie between 1
    # and 2 ppm, where float32 values are 1.2e-7 apart. An offset is the same in
    # every cell it covers, so it rounds the same way in all of them, by up to
    # 6e-8 ppm. The cost curves steeply along each offset, which turns that into
    # about 7e-6 of the gradient, whatever the step. A fault in our transforms
    # is orders of magnitude larger
    "initial condition": 1e-4,
    "boundary": 1e-4,
    # Emissions are float32 too, but multipliers vary between cells, so their
    # rounding cancels: measured 2e-9
    "emissions": 1e-6,
}


def unknowns(part: str, physical: d.PhysicalData) -> slice:
    """Where a kind of unknown is in the vector, for one species with ICON solved for"""
    assert input_defn.inc_icon and len(physical.spcs) == 1
    emissions = physical.nstep_emis * physical.nlays_emis * physical.nrows * physical.ncols
    return {
        "initial condition": slice(0, 1),
        "emissions": slice(1, 1 + emissions),
        "boundary": slice(1 + emissions, None),
    }[part]


@pytest.mark.parametrize("part", TOLERANCE)
def test_gradient_matches_central_differences(monthly_run, linear_adjoint, part):
    rng = np.random.default_rng(20221207)
    background = user_driver.get_background()
    prior = transform(background, d.UnknownData).get_vector()
    # Away from the prior, so the prior's own term in the cost has a gradient too
    point = prior + rng.normal(0.0, 0.5, prior.shape)
    direction = np.zeros(prior.shape)
    within = unknowns(part, background)
    direction[within] = 1.0 if part == "initial condition" else rng.normal(size=prior[within].shape)
    step = 1.0
    up = _main_driver.cost_func(point + step * direction)
    down = _main_driver.cost_func(point - step * direction)

    gradient = _main_driver.gradient_func(point)

    central = (up - down) / (2 * step)
    projection = float(gradient @ direction)
    assert projection != 0
    np.testing.assert_allclose(projection, central, rtol=TOLERANCE[part])
