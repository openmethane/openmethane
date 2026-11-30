import datetime
import pathlib
from collections.abc import Callable

import numpy as np
import pytest
import xarray as xr

ROWS = 2
COLS = 3
"""Grid size of the synthetic domain, unequal so that swapped x and y show"""

CELL_SIZE = 10000.0

PRIOR_DAYS = [datetime.date(2022, 12, 7), datetime.date(2022, 12, 8), datetime.date(2022, 12, 9)]

SECTOR_DAY_FACTORS = [1.0, 2.0, 6.0]
"""
Each sector's emissions on each prior day, as a multiple of its first day's, so
the mean over the period is three times the first day's and equals no single day
"""


@pytest.fixture
def domain() -> xr.Dataset:
    """
    A small domain laid out like the domain files openmethane-prior publishes,
    which its prior emissions files copy and add to
    """
    x = 1_000_000.0 + CELL_SIZE * np.arange(COLS)
    y = -500_000.0 + CELL_SIZE * np.arange(ROWS)
    lon, lat = np.meshgrid(133.0 + 0.1 * np.arange(COLS), -25.0 + 0.1 * np.arange(ROWS))
    return xr.Dataset(
        coords={
            "x": ("x", x, {"standard_name": "projection_x_coordinate", "bounds": "x_bounds"}),
            "y": ("y", y, {"standard_name": "projection_y_coordinate", "bounds": "y_bounds"}),
        },
        data_vars={
            "x_bounds": (
                ("x", "cell_bounds"),
                np.stack([x - CELL_SIZE / 2, x + CELL_SIZE / 2], -1),
            ),
            "y_bounds": (
                ("y", "cell_bounds"),
                np.stack([y - CELL_SIZE / 2, y + CELL_SIZE / 2], -1),
            ),
            "lat": (("y", "x"), lat.astype("float32"), {"standard_name": "latitude"}),
            "lon": (("y", "x"), lon.astype("float32"), {"standard_name": "longitude"}),
            "lambert_conformal": (
                (),
                0,
                {
                    "grid_mapping_name": "lambert_conformal_conic",
                    "standard_parallel": [-15.0, -40.0],
                },
            ),
            "land_mask": (
                ("y", "x"),
                np.array([[1, 1, 0], [1, 0, 0]], dtype="int8"),
                {"standard_name": "land_binary_mask", "grid_mapping": "lambert_conformal"},
            ),
            "cell_name": (
                ("y", "x"),
                np.array([[f"test.{col}.{row}" for col in range(COLS)] for row in range(ROWS)]),
                {"long_name": "unique grid cell name"},
            ),
        },
        attrs={
            "DX": CELL_SIZE,
            "DY": CELL_SIZE,
            "XCELL": CELL_SIZE,
            "YCELL": CELL_SIZE,
            "domain_name": "test",
            "domain_version": "v1",
            "domain_slug": "test",
            "openmethane_prior_version": "0.0.0",
            "title": "Open Methane domain: test",
            "Conventions": "CF-1.12",
        },
    )


@pytest.fixture
def prior_emissions(domain) -> xr.Dataset:
    """
    The domain with daily emissions from two sectors over `PRIOR_DAYS` and
    their total, as openmethane-prior builds its prior from a domain. Each
    sector's day is `SECTOR_DAY_FACTORS` times its first day.
    """
    first_day = {
        "ch4_sector_coal": np.arange(1.0, ROWS * COLS + 1).reshape(ROWS, COLS) * 1e-10,
        "ch4_sector_livestock": np.full((ROWS, COLS), 3e-11),
    }
    factors = np.array(SECTOR_DAY_FACTORS)[:, np.newaxis, np.newaxis, np.newaxis]
    days = np.array(PRIOR_DAYS, dtype="M8[ns]")
    prior = domain.copy()
    prior.attrs["title"] = "Open Methane prior emissions estimate"
    prior = prior.assign_coords(
        time=("time", days, {"standard_name": "time", "bounds": "time_bounds"}),
        vertical=("vertical", [1]),
    )
    prior["time_bounds"] = (
        ("time", "time_period"),
        np.stack([days, days + np.timedelta64(1, "D")], -1),
    )
    for name, values in first_day.items():
        prior[name] = xr.DataArray(
            factors * values,
            dims=("time", "vertical", "y", "x"),
            attrs={
                "units": "kg/m2/s",
                "long_name": f"expected flux of methane caused by sector: {name[11:]}",
                "grid_mapping": "lambert_conformal",
            },
        )
    prior["ch4_total"] = prior["ch4_sector_coal"] + prior["ch4_sector_livestock"]
    prior["ch4_total"].attrs = {"units": "kg/m2/s", "grid_mapping": "lambert_conformal"}
    return prior


@pytest.fixture
def write_emis_record(tmp_path) -> Callable[[str, datetime.date, np.ndarray], pathlib.Path]:
    """
    Writes an emissions record, as `make_emis_template.py` does, into the
    `record` folder of a template folder in the test's temporary folder. Takes
    the file's name, its day and the CH4 emissions in mol/s per cell, shaped
    (hour, layer, row, column).
    """
    record_dir = tmp_path / "templates" / "record"

    def write(name: str, day: datetime.date, ch4: np.ndarray) -> pathlib.Path:
        record_dir.mkdir(parents=True, exist_ok=True)
        path = record_dir / name
        xr.Dataset(
            {"CH4": (("TSTEP", "LAY", "ROW", "COL"), ch4.astype("float32"))},
            attrs={
                "SDATE": int(day.strftime("%Y%j")),
                "XCELL": CELL_SIZE,
                "YCELL": CELL_SIZE,
            },
        ).to_netcdf(path)
        return path

    return write
