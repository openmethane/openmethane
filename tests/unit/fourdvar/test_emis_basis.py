"""
The domain-mean emission basis: B = T_avg * profile, with prior multipliers that
reproduce the prior emissions, and a floored uncertainty so that a cell whose
prior is zero can still change.
"""

import numpy as np
import pytest

from openmethane.fourdvar.emis_basis import MIN_UNC, domain_mean_basis, floored_unc


def _prior():
    # 4 days, 2 x 3 cells: a constant cell, a cell varying day to day, a cell
    # zero on two days (a fire), and three cells zero throughout
    emis = np.zeros((4, 2, 3))
    emis[:, 0, 0] = 2.0
    emis[:, 0, 1] = [1.0, 2.0, 3.0, 6.0]
    emis[:, 0, 2] = [0.0, 0.0, 8.0, 4.0]
    return emis


def test_the_prior_multipliers_times_the_basis_are_the_prior():
    emis = _prior()

    basis, x_prior, t_avg = domain_mean_basis(emis, tday=4)

    assert t_avg == pytest.approx(emis.mean())
    assert x_prior.shape == (1, 2, 3)
    np.testing.assert_allclose(x_prior[0] * basis, emis, rtol=1e-12)


def test_the_multipliers_are_each_cells_mean_relative_to_the_domain_mean():
    emis = _prior()

    _, x_prior, t_avg = domain_mean_basis(emis, tday=4)

    np.testing.assert_allclose(x_prior[0], emis.mean(axis=0) / t_avg)
    # the domain mean of the multipliers is 1
    assert x_prior.mean() == pytest.approx(1.0)


def test_a_cell_zero_throughout_has_a_flat_basis_at_the_domain_mean():
    emis = _prior()

    basis, x_prior, t_avg = domain_mean_basis(emis, tday=4)

    zero = emis.sum(axis=0) == 0
    assert zero.sum() == 3
    np.testing.assert_array_equal(x_prior[0][zero], 0.0)
    np.testing.assert_allclose(basis[:, zero], t_avg)


def test_a_cell_zero_on_some_days_keeps_its_daily_profile():
    emis = _prior()

    basis, _, t_avg = domain_mean_basis(emis, tday=4)

    # mean 3, so the profile is 0, 0, 8/3, 4/3
    np.testing.assert_allclose(basis[:, 0, 2], t_avg * np.array([0.0, 0.0, 8 / 3, 4 / 3]))


def test_each_step_has_its_own_mean_and_profile():
    emis = _prior()

    basis, x_prior, t_avg = domain_mean_basis(emis, tday=2)

    assert x_prior.shape == (2, 2, 3)
    for step in range(2):
        days = slice(2 * step, 2 * step + 2)
        np.testing.assert_allclose(x_prior[step] * basis[days], emis[days], rtol=1e-12)
    # the fire cell is zero over the first step: flat there, profiled in the second
    assert x_prior[0, 0, 2] == 0
    np.testing.assert_allclose(basis[:2, 0, 2], t_avg)
    np.testing.assert_allclose(x_prior[1, 0, 2], 6.0 / t_avg)


def test_rejects_a_step_that_does_not_divide_the_days():
    with pytest.raises(ValueError, match="must divide"):
        domain_mean_basis(_prior(), tday=3)


def test_rejects_negative_or_all_zero_emissions():
    emis = _prior()
    emis[0, 0, 0] = -1.0
    with pytest.raises(ValueError, match="non-negative"):
        domain_mean_basis(emis, tday=4)
    with pytest.raises(ValueError, match="zero everywhere"):
        domain_mean_basis(np.zeros((4, 2, 3)), tday=4)


def test_the_uncertainty_is_a_fraction_of_the_prior_above_the_floor():
    x_prior = np.array([[[0.0, 0.05, 0.2], [1.0, 3.0, 0.0]]])

    unc = floored_unc(x_prior, 0.6, 0.1, None)

    np.testing.assert_allclose(unc, 0.6 * np.array([[[0.1, 0.1, 0.2], [1.0, 3.0, 0.1]]]))


def test_outside_the_floors_scope_a_zero_cell_is_held_at_zero():
    x_prior = np.array([[[0.0, 0.05, 0.2], [1.0, 3.0, 0.0]]])
    land = np.array([[True, False, True], [True, True, False]])

    unc = floored_unc(x_prior, 0.6, 0.1, land)

    expected = 0.6 * np.array([[[0.1, 0.05, 0.2], [1.0, 3.0, MIN_UNC]]])
    np.testing.assert_allclose(unc, expected)
    assert (unc > 0).all()


def test_the_floor_must_be_positive():
    with pytest.raises(ValueError, match="EMIS_UNC_FLOOR"):
        floored_unc(np.ones((1, 2, 3)), 0.6, 0.0, None)
