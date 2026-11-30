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
