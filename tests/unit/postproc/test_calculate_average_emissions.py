import datetime

import numpy as np
import pytest

from openmethane.postproc.calculate_average_emissions import calculate_average_emissions

from .conftest import COLS, ROWS


def test_the_period_comes_from_the_records_dates(tmp_path, write_emis_record):
    # named so that file order and date order disagree
    write_emis_record("emis_a.nc", datetime.date(2022, 12, 8), np.ones((2, 1, ROWS, COLS)))
    write_emis_record("emis_b.nc", datetime.date(2022, 12, 7), np.ones((2, 1, ROWS, COLS)))

    _, _, start, end = calculate_average_emissions(
        posterior_multipliers=np.ones((ROWS, COLS)),
        template_dir=tmp_path / "templates",
    )

    assert start == datetime.datetime(2022, 12, 7)
    assert end == datetime.datetime(2022, 12, 9)


def test_the_period_runs_over_a_missing_day(tmp_path, write_emis_record):
    write_emis_record("emis_1.nc", datetime.date(2022, 12, 7), np.ones((2, 1, ROWS, COLS)))
    write_emis_record("emis_2.nc", datetime.date(2022, 12, 9), np.ones((2, 1, ROWS, COLS)))

    _, _, start, end = calculate_average_emissions(
        posterior_multipliers=np.ones((ROWS, COLS)),
        template_dir=tmp_path / "templates",
    )

    assert start == datetime.datetime(2022, 12, 7)
    assert end == datetime.datetime(2022, 12, 10)


def test_fails_without_records(tmp_path):
    (tmp_path / "templates" / "record").mkdir(parents=True)

    with pytest.raises(ValueError, match="no emission template files found"):
        calculate_average_emissions(
            posterior_multipliers=np.ones((ROWS, COLS)),
            template_dir=tmp_path / "templates",
        )


def test_the_posterior_scales_the_basis_and_the_prior_is_the_records(tmp_path, write_emis_record):
    # with EMIS_BASIS=domain_mean the multipliers scale the basis files, not the
    # records, while the prior stays the records' mean
    record = np.zeros((2, 1, ROWS, COLS))
    record[:, 0, 0, 0] = 6.0
    basis = np.full((2, 1, ROWS, COLS), 1.0)
    basis_dir = tmp_path / "templates" / "basis"
    for i, day in enumerate([datetime.date(2022, 12, 7), datetime.date(2022, 12, 8)]):
        write_emis_record(f"emis_record_{day}.nc", day, record)
        moved = write_emis_record(f"emis_basis_{day}.nc", day, basis * (i + 1))
        basis_dir.mkdir(exist_ok=True)
        moved.rename(basis_dir / moved.name)
    multipliers = np.full((ROWS, COLS), 2.0)

    posterior, prior, _, _ = calculate_average_emissions(
        posterior_multipliers=multipliers,
        template_dir=tmp_path / "templates",
        basis_glob="basis/emis_basis_*.nc",
    )

    # the basis means 1.5 everywhere, the records 6 in one cell and 0 elsewhere
    np.testing.assert_allclose(posterior / prior.max(), 2.0 * 1.5 / 6.0)
    assert (prior[0, 0] > 0) and (prior.ravel()[1:] == 0).all()


def test_fails_when_the_basis_and_records_differ_in_days(tmp_path, write_emis_record):
    write_emis_record("emis_record_a.nc", datetime.date(2022, 12, 7), np.ones((2, 1, ROWS, COLS)))
    (tmp_path / "templates" / "basis").mkdir()

    with pytest.raises(ValueError, match="emission basis files"):
        calculate_average_emissions(
            posterior_multipliers=np.ones((ROWS, COLS)),
            template_dir=tmp_path / "templates",
            basis_glob="basis/emis_basis_*.nc",
        )
