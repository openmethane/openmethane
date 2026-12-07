"""
These tests only check the linear model (tests/linear_adjoint.py) that
tests/stub_program.py runs in place of CMAQ's forward and adjoint programs:
that its backward run is the exact transpose of its forward run, for one day
and for two days chained together, and that it hands sensitivities from one
day to the previous as CMAQ's files do. Nothing in src/ runs here.

As long as these tests pass, a failure in the 4D-Var gradient tests points to
a problem in our transforms or in the wiring between the programs, not in the
model.

They use the dot-product test: perturbing the inputs x by dx and applying a
forcing y, the change in the forward run's concentrations dotted with y equals
dx dotted with the sensitivities the backward run gives, the first-order
Taylor expansion. That holds for every dx and y only if the backward run is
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
    d_initial = rng.normal(size=initial.shape)
    d_emissions = rng.normal(size=emissions.shape)
    d_bcon = rng.normal(size=bcon.shape)
    forcing = rng.normal(size=(NSTEP, NLAY, NROW, NCOL))

    baseline = linear_adjoint.forward(initial, emissions, bcon, every)
    perturbed = linear_adjoint.forward(
        initial + d_initial, emissions + d_emissions, bcon + d_bcon, every
    )
    lgrid, emission_sense, boundary_sense = linear_adjoint.backward(
        forcing, np.zeros((NLAY, NROW, NCOL)), nrec, every, NPERIM
    )

    # ADJ_LGRID leaves out each record's own forcing, so the sensitivity to the
    # initial grid adds the first record's
    linear_difference = (
        np.vdot(d_initial, lgrid[0] + forcing[0])
        + np.vdot(d_emissions, emission_sense)
        + np.vdot(d_bcon, boundary_sense)
    )
    np.testing.assert_allclose(
        np.vdot(perturbed - baseline, forcing), linear_difference, rtol=1e-12
    )


def test_backward_is_the_transpose_of_forward_over_two_days():
    """The second day starts from the first's last record, and hands back its LGRID"""
    rng = np.random.default_rng(2)
    initial = rng.normal(size=(NLAY, NROW, NCOL))
    emissions = rng.normal(size=(2, NSTEP, NLAY, NROW, NCOL))
    bcon = rng.normal(size=(2, 5, NLAY, NPERIM))
    d_initial = rng.normal(size=initial.shape)
    d_emissions = rng.normal(size=emissions.shape)
    d_bcon = rng.normal(size=bcon.shape)
    forcing = rng.normal(size=(2, NSTEP, NLAY, NROW, NCOL))
    # Not carried back; see the next test
    forcing[1, 0] = 0

    baseline_1 = linear_adjoint.forward(initial, emissions[0], bcon[0], 6)
    baseline_2 = linear_adjoint.forward(baseline_1[-1], emissions[1], bcon[1], 6)
    perturbed_1 = linear_adjoint.forward(
        initial + d_initial, emissions[0] + d_emissions[0], bcon[0] + d_bcon[0], 6
    )
    perturbed_2 = linear_adjoint.forward(
        perturbed_1[-1], emissions[1] + d_emissions[1], bcon[1] + d_bcon[1], 6
    )
    lgrid_2, emission_sense_2, boundary_sense_2 = linear_adjoint.backward(
        forcing[1], np.zeros((NLAY, NROW, NCOL)), 5, 6, NPERIM
    )
    lgrid_1, emission_sense_1, boundary_sense_1 = linear_adjoint.backward(
        forcing[0], lgrid_2[0], 5, 6, NPERIM
    )

    linear_difference = (
        np.vdot(d_initial, lgrid_1[0] + forcing[0, 0])
        + np.vdot(d_emissions[0], emission_sense_1)
        + np.vdot(d_emissions[1], emission_sense_2)
        + np.vdot(d_bcon[0], boundary_sense_1)
        + np.vdot(d_bcon[1], boundary_sense_2)
    )
    concentration_difference = np.vdot(perturbed_1 - baseline_1, forcing[0]) + np.vdot(
        perturbed_2 - baseline_2, forcing[1]
    )
    np.testing.assert_allclose(concentration_difference, linear_difference, rtol=1e-12)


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
