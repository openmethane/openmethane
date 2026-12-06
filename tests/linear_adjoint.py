"""
A small linear model and its exact transpose, which the stub adjoint applies
in place of CMAQ with `STUB_ADJOINT=linear` (see tests/stub_program.py), so
4D-Var's cost follows the emissions and offsets and its gradient is the
cost's.

Each hour, c[t+1] = DECAY_FACTOR * c[t]
+ EMISSION_FACTOR * (E[t] + E[t+1]) / 2 + BOUNDARY_FACTOR * B[t], where c is
the concentration (ppm), E the emissions (mol/s) and B the BCON record in
effect at hour t, each grid cell reading one perimeter cell of it. With these
values concentrations settle near the boundary's, a few hundredths of a ppm
higher where there are emissions, and an initial condition still counts after
a day.

Each layer only sees emissions in that layer, so with emissions only at the
surface, as in the test domain's template, an observation sensitive only to
layers above the surface has no sensitivity to the emissions.

`forward` and `backward` work on arrays; `run_forward` and `run_backward` read
the files CMAQ is given in the environment and pass what CMAQ would write to a
writer.
"""

import datetime
import os
from collections.abc import Callable

import netCDF4
import numpy as np

DECAY_FACTOR = 0.98
EMISSION_FACTOR = 1e-4
BOUNDARY_FACTOR = 0.02

Writer = Callable[[str, np.ndarray, int], None]
"""Writes CH4 to the file an environment variable names, dated YYYYDDD"""


def perimeter_cell(nrow: int, ncol: int, nperim: int) -> np.ndarray:
    """
    The perimeter cell each grid cell reads. The choice is arbitrary and
    ignores where the cells are, so it works for any perimeter length,
    whatever the number of boundary bands.
    """
    return (np.arange(nrow * ncol) % nperim).reshape(nrow, ncol)


def boundary_record(hour: int, nrec: int, every: int) -> int:
    """The BCON record in effect at an hour, for records `every` hours apart (0: one record)"""
    return min(hour // every, nrec - 1) if every else 0


def forward(initial: np.ndarray, emissions: np.ndarray, bcon: np.ndarray, every: int) -> np.ndarray:
    """
    Concentrations (STEP, LAY, ROW, COL) from the initial grid (LAY, ROW, COL),
    the day's emissions (STEP, LAY, ROW, COL) and BCON (REC, LAY, PERIM). The
    first record is the initial grid.
    """
    nstep, nlay, nrow, ncol = emissions.shape
    cell = perimeter_cell(nrow, ncol, bcon.shape[2])
    conc = np.zeros((nstep, nlay, nrow, ncol))
    conc[0] = initial
    for hour in range(nstep - 1):
        boundary = bcon[boundary_record(hour, len(bcon), every)][:, cell]
        conc[hour + 1] = (
            DECAY_FACTOR * conc[hour]
            + EMISSION_FACTOR * (emissions[hour] + emissions[hour + 1]) / 2
            + BOUNDARY_FACTOR * boundary
        )
    return conc


def backward(
    forcing: np.ndarray, later: np.ndarray, nrec: int, every: int, nperim: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """
    The transpose of `forward`: from the forcing on each concentration record
    and the next day's sensitivity to its first record (`later`, zero on the
    last day), the sensitivities to the concentrations, the emissions and BCON.

    As CMAQ's ADJ_LGRID does, each record of the concentration sensitivity
    leaves out that record's own forcing, so the sensitivity to the initial
    grid is its first record plus the first record's forcing. And as with
    CMAQ's files, only the next day's ADJ_LGRID carries back into this day, so
    forcing on a later day's first record is not carried back. `map_sense`
    adds the first record's forcing for the first day only. The `openmethane`
    bundle's observations put no weight on a first record.
    """
    nstep, nlay, nrow, ncol = forcing.shape
    cell = perimeter_cell(nrow, ncol, nperim)
    # adjoint[t] is the sensitivity to the concentration at record t
    adjoint = np.zeros((nstep, nlay, nrow, ncol))
    lgrid = np.zeros((nstep, nlay, nrow, ncol))
    lgrid[-1] = later
    adjoint[-1] = forcing[-1] + later
    for hour in range(nstep - 2, -1, -1):
        lgrid[hour] = DECAY_FACTOR * adjoint[hour + 1]
        adjoint[hour] = forcing[hour] + lgrid[hour]

    emission_sense = np.zeros((nstep, nlay, nrow, ncol))
    boundary_sense = np.zeros((nrec, nlay, nperim))
    for hour in range(nstep - 1):
        emission_sense[hour] += EMISSION_FACTOR / 2 * adjoint[hour + 1]
        emission_sense[hour + 1] += EMISSION_FACTOR / 2 * adjoint[hour + 1]
        weighted = BOUNDARY_FACTOR * adjoint[hour + 1]
        record = boundary_record(hour, nrec, every)
        for perim in range(nperim):
            boundary_sense[record][:, perim] += weighted[:, cell == perim].sum(axis=1)
    return lgrid, emission_sense, boundary_sense


def _path(variable: str) -> str:
    # IOAPI reads a " -v" suffix on a file's path as an option
    return os.environ[variable].removesuffix(" -v")


def _read_ch4(variable: str) -> tuple[np.ndarray, int]:
    with netCDF4.Dataset(_path(variable)) as dataset:
        return dataset["CH4"][:].astype(np.float64), int(dataset.SDATE)


def _boundary_layout() -> tuple[int, int, int]:
    """BCON's record count, hours between records (0 if time-independent) and perimeter"""
    with netCDF4.Dataset(_path("BNDY_GASC_1")) as dataset:
        if dataset.STIME != 0:
            raise ValueError("The linear model needs BCON to start at 00Z")
        return (
            len(dataset.dimensions["TSTEP"]),
            int(dataset.TSTEP) // 10000,
            len(dataset.dimensions["PERIM"]),
        )


def run_forward(write: Writer) -> None:
    """The forward run: CTM_CONC_1, and S_CGRID for the next day to start from"""
    initial, _ = _read_ch4("INIT_GASC_1")
    emissions, sdate = _read_ch4("EMIS_1")
    bcon, _ = _read_ch4("BNDY_GASC_1")
    _, every, _ = _boundary_layout()

    conc = forward(initial[0], emissions, bcon, every)

    write("CTM_CONC_1", conc, sdate)
    next_day = datetime.datetime.strptime(str(sdate), "%Y%j") + datetime.timedelta(days=1)
    write("S_CGRID", conc[-1:], int(next_day.strftime("%Y%j")))


def run_backward(write: Writer) -> None:
    """The backward run: ADJ_LGRID, ADJ_LGRID_EM and ADJ_LGRID_BC"""
    forcing, sdate = _read_ch4("ADJ_FORCE")
    nrec, every, nperim = _boundary_layout()
    later = np.zeros(forcing.shape[1:])
    if "INIT_LGRID_1" in os.environ:
        later = _read_ch4("INIT_LGRID_1")[0][0]

    lgrid, emission_sense, boundary_sense = backward(forcing, later, nrec, every, nperim)

    write("ADJ_LGRID", lgrid, sdate)
    write("ADJ_LGRID_EM", emission_sense, sdate)
    write("ADJ_LGRID_BC", boundary_sense, sdate)
