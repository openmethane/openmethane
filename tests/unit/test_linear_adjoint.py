"""
These tests only check the linear model (tests/linear_adjoint.py) that
tests/stub_program.py runs in place of CMAQ's forward and adjoint programs:
that its backward run is the exact transpose of its forward run, for one day
and for two days chained together, and that it hands sensitivities from one
day to the previous as CMAQ's files do. Nothing in src/ runs here.

As long as these tests pass, a failure in the 4D-Var gradient tests points to
a problem in our transforms or in the wiring between the programs, not in the
model.

They use the dot-product test: for any inputs x and forcing y, the forward
run's concentrations dotted with y equal x dotted with the sensitivities the
backward run gives. That holds for every x and y only if the backward run is
the transpose, so random values check it without worked expected outputs.
"""

import numpy as np
import pytest
from tests import linear_adjoint

NSTEP, NLAY, NROW, NCOL, NPERIM = 25, 3, 4, 5, 7


@pytest.mark.parametrize(("nrec", "every"), [(5, 6), (1, 0)])
def test_backward_is_the_transpose_of_forward(nrec, every):
    rng = np.random.default_rng(1)
    initial = rng.normal(size=(NLAY, NROW, NCOL))
    emissions = rng.normal(size=(NSTEP, NLAY, NROW, NCOL))
    bcon = rng.normal(size=(nrec, NLAY, NPERIM))
    forcing = rng.normal(size=(NSTEP, NLAY, NROW, NCOL))

    conc = linear_adjoint.forward(initial, emissions, bcon, every)
    lgrid, emission_sense, boundary_sense = linear_adjoint.backward(
        forcing, np.zeros((NLAY, NROW, NCOL)), nrec, every, NPERIM
    )

    # ADJ_LGRID leaves out each record's own forcing, so the sensitivity to the
    # initial grid adds the first record's
    linear_difference = (
        np.vdot(initial, lgrid[0] + forcing[0])
        + np.vdot(emissions, emission_sense)
        + np.vdot(bcon, boundary_sense)
    )
    np.testing.assert_allclose(np.vdot(conc, forcing), linear_difference, rtol=1e-12)


def test_backward_is_the_transpose_of_forward_over_two_days():
    """The second day starts from the first's last record, and hands back its LGRID"""
    rng = np.random.default_rng(2)
    initial = rng.normal(size=(NLAY, NROW, NCOL))
    emissions = rng.normal(size=(2, NSTEP, NLAY, NROW, NCOL))
    bcon = rng.normal(size=(2, 5, NLAY, NPERIM))
    forcing = rng.normal(size=(2, NSTEP, NLAY, NROW, NCOL))
    # Not carried back; see the next test
    forcing[1, 0] = 0

    first = linear_adjoint.forward(initial, emissions[0], bcon[0], 6)
    second = linear_adjoint.forward(first[-1], emissions[1], bcon[1], 6)
    lgrid_2, emission_sense_2, boundary_sense_2 = linear_adjoint.backward(
        forcing[1], np.zeros((NLAY, NROW, NCOL)), 5, 6, NPERIM
    )
    lgrid_1, emission_sense_1, boundary_sense_1 = linear_adjoint.backward(
        forcing[0], lgrid_2[0], 5, 6, NPERIM
    )

    linear_difference = (
        np.vdot(initial, lgrid_1[0] + forcing[0, 0])
        + np.vdot(emissions[0], emission_sense_1)
        + np.vdot(emissions[1], emission_sense_2)
        + np.vdot(bcon[0], boundary_sense_1)
        + np.vdot(bcon[1], boundary_sense_2)
    )
    concentrations = np.vdot(first, forcing[0]) + np.vdot(second, forcing[1])
    np.testing.assert_allclose(concentrations, linear_difference, rtol=1e-12)


def test_forcing_on_a_later_days_first_record_is_not_carried_back():
    """As with CMAQ's files: only the next day's LGRID, which leaves it out, is handed back"""
    rng = np.random.default_rng(3)
    initial = rng.normal(size=(NLAY, NROW, NCOL))
    emissions = np.zeros((2, NSTEP, NLAY, NROW, NCOL))
    bcon = np.zeros((2, 5, NLAY, NPERIM))
    forcing = np.zeros((2, NSTEP, NLAY, NROW, NCOL))
    forcing[1, 0] = rng.normal(size=(NLAY, NROW, NCOL))

    first = linear_adjoint.forward(initial, emissions[0], bcon[0], 6)
    second = linear_adjoint.forward(first[-1], emissions[1], bcon[1], 6)
    lgrid_2, _, _ = linear_adjoint.backward(forcing[1], np.zeros((NLAY, NROW, NCOL)), 5, 6, NPERIM)
    lgrid_1, _, _ = linear_adjoint.backward(forcing[0], lgrid_2[0], 5, 6, NPERIM)

    assert np.vdot(second, forcing[1]) != 0
    assert np.vdot(initial, lgrid_1[0] + forcing[0, 0]) == 0
