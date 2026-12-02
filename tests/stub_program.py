"""Stand-in for MCIP, ICON, BCON and the adjoint, for tests.

The `stub_programs` fixture in tests/conftest.py installs this file under each
program's name. When run, it appends its name, arguments, working directory
and environment to the file `STUB_CALLS` names, as a line of JSON, then
copies the recording of each file the program would write, from the
`openmethane` bundle at `STUB_RECORDINGS`, to the path it was given, finding the
recording by the file's name. It doesn't model the program: the output is the
same whatever the inputs, except that the backward run replays
`make_template.py`'s zero-forcing backward run (see its docstring) when its
forcing is all zero.

With `STUB_ADJOINT=linear`, the adjoint's forward and backward runs instead
apply a small linear model and its exact transpose to the files CMAQ reads
and writes (see `linear_forward` and `linear_backward`), so 4D-Var's cost
follows the emissions and offsets, and its gradient is the cost's.
"""

import datetime
import json
import os
import pathlib
import re
import shutil
import sys

import netCDF4
import numpy as np

RECORDINGS = pathlib.Path(os.environ["STUB_RECORDINGS"])
CALLS = pathlib.Path(os.environ["STUB_CALLS"])

ADJOINT_OUTPUT = pathlib.Path("daily-run", "run-cmaq", "output")
ZERO_FORCING_OUTPUT = pathlib.Path("daily-run", "run-cmaq", "zero-forcing")

OUTPUTS = {
    "mcip.exe": (
        "GRID_BDY_2D",
        "GRID_CRO_2D",
        "GRID_DOT_2D",
        "MET_BDY_3D",
        "MET_CRO_2D",
        "MET_CRO_3D",
        "MET_DOT_3D",
    ),
    "ICON_CH4only": ("INIT_CONC_1",),
    "BCON_CH4only": ("BNDY_CONC_1",),
    "ADJOINT_FWD": ("CTM_CONC_1", "A_CONC_1", "S_CGRID", "CTM_XFIRST_OUT", "LOGFILE"),
    "ADJOINT_BWD": ("ADJ_LGRID", "ADJ_LGRID_EM", "ADJ_LGRID_BC", "CTM_XFIRST_OUT", "LOGFILE"),
}
"""The environment variables naming the files each program writes"""


def recordings_for(name: str) -> pathlib.Path:
    if name == "mcip.exe":
        # The day is only in the namelist, which run.mcip links to fort.8
        start = re.search(
            r'mcip_start\s*=\s*"(\d{4}-\d{2}-\d{2})', pathlib.Path("fort.8").read_text()
        )
        return RECORDINGS / "mcip" / start.group(1) / "d01"
    if name.startswith(("ICON_", "BCON_")):
        return RECORDINGS / "cmaq"
    if name == "ADJOINT_BWD" and zero_forcing():
        return RECORDINGS / ZERO_FORCING_OUTPUT
    return RECORDINGS / ADJOINT_OUTPUT


def zero_forcing() -> bool:
    with netCDF4.Dataset(os.environ["ADJ_FORCE"]) as forcing:
        return not forcing["CH4"][:].any()


def replay(recording: pathlib.Path, destination: str) -> None:
    if not recording.is_file():
        sys.exit(f"{name} stub: no recording of {recording.name} in {recording.parent}")
    shutil.copyfile(recording, destination)


# The linear model: each hour, c[t+1] = DECAY * c[t] + EMISSION * (E[t] + E[t+1]) / 2
# + BOUNDARY * B[t], where E is the emissions (mol/s) and B the BCON record in
# effect at hour t, each grid cell reading one perimeter cell of it. With these
# values concentrations settle near the boundary's, a few hundredths of a ppm
# higher where there are emissions, and an initial condition still counts
# after a day.
DECAY = 0.98
EMISSION = 1e-4
BOUNDARY = 0.02
RECORDED_DAY = "20221207"


def path(variable: str) -> str:
    """A file the run names in the environment. IOAPI reads a " -v" suffix as an option"""
    return os.environ[variable].removesuffix(" -v")


def read_ch4(variable: str) -> tuple[np.ndarray, int]:
    with netCDF4.Dataset(path(variable)) as dataset:
        return dataset["CH4"][:].astype(np.float64), int(dataset.SDATE)


def boundary_hours(variable: str = "BNDY_GASC_1") -> tuple[int, int]:
    """BCON's record count and the hours between its records (0 if time-independent)"""
    with netCDF4.Dataset(path(variable)) as dataset:
        if dataset.STIME != 0:
            sys.exit(f"{name} stub: BCON must start at 00Z")
        return len(dataset.dimensions["TSTEP"]), dataset.TSTEP // 10000


def boundary_record(hour: int, nrec: int, every: int) -> int:
    return min(hour // every, nrec - 1) if every else 0


def perimeter_cell(nrow: int, ncol: int, nperim: int) -> np.ndarray:
    """The perimeter cell each grid cell reads, an arbitrary fixed choice"""
    return (np.arange(nrow * ncol) % nperim).reshape(nrow, ncol)


def write_like(variable: str, recorded_name: str, ch4: np.ndarray, sdate: int) -> None:
    """
    Write CH4 to the file `variable` names, in the layout of a recorded output.
    CH4 is written in float64 rather than CMAQ's float32, so the model's
    outputs add no rounding to the gradient checks.
    """
    destination = path(variable)
    with (
        netCDF4.Dataset(RECORDINGS / ADJOINT_OUTPUT / recorded_name) as recorded,
        netCDF4.Dataset(destination, "w") as dataset,
    ):
        dataset.setncatts({key: recorded.getncattr(key) for key in recorded.ncattrs()})
        for dim_name, dim in recorded.dimensions.items():
            dataset.createDimension(dim_name, None if dim.isunlimited() else len(dim))
        for var_name, var in recorded.variables.items():
            dtype = np.float64 if var_name == "CH4" else var.datatype
            copied = dataset.createVariable(var_name, dtype, var.dimensions)
            copied.setncatts({key: var.getncattr(key) for key in var.ncattrs()})
            copied[:] = var[:]
    with netCDF4.Dataset(destination, "a") as dataset:
        dataset["CH4"][:] = ch4
        dataset.SDATE = np.int32(sdate)
        start = datetime.datetime.strptime(str(sdate), "%Y%j")
        every = datetime.timedelta(hours=int(dataset.TSTEP) // 10000)
        for record in range(len(dataset.dimensions["TSTEP"])):
            time = start + record * every
            dataset["TFLAG"][record, :, 0] = int(time.strftime("%Y%j"))
            dataset["TFLAG"][record, :, 1] = time.hour * 10000


def replay_others(variables: tuple[str, ...]) -> None:
    """Logs and checkpoints, from the recorded day's run whatever the day"""
    for variable in variables:
        destination = path(variable)
        recorded = re.sub(r"\d{8}", RECORDED_DAY, pathlib.Path(destination).name)
        replay(RECORDINGS / ADJOINT_OUTPUT / recorded, destination)


def linear_forward() -> None:
    initial, _ = read_ch4("INIT_GASC_1")
    emissions, sdate = read_ch4("EMIS_1")
    bcon, _ = read_ch4("BNDY_GASC_1")
    nrec, every = boundary_hours()
    nstep, nlay, nrow, ncol = emissions.shape
    cell = perimeter_cell(nrow, ncol, bcon.shape[2])

    conc = np.zeros((nstep, nlay, nrow, ncol))
    conc[0] = initial[0]
    for hour in range(nstep - 1):
        boundary = bcon[boundary_record(hour, nrec, every)][:, cell]
        conc[hour + 1] = (
            DECAY * conc[hour]
            + EMISSION * (emissions[hour] + emissions[hour + 1]) / 2
            + BOUNDARY * boundary
        )

    write_like("CTM_CONC_1", f"CONC.{RECORDED_DAY}.nc", conc, sdate)
    next_day = datetime.datetime.strptime(str(sdate), "%Y%j") + datetime.timedelta(days=1)
    write_like("S_CGRID", f"CGRID.{RECORDED_DAY}.nc", conc[-1:], int(next_day.strftime("%Y%j")))
    replay_others(("A_CONC_1", "CTM_XFIRST_OUT", "LOGFILE"))


def linear_backward() -> None:
    """
    The transpose of `linear_forward`. As CMAQ's ADJ_LGRID does, each record of
    the concentration sensitivity leaves out that record's own forcing, and the
    next day's sensitivity at its first record (INIT_LGRID_1) carries on into
    this day's last. So forcing on a later day's first record is not carried
    back, which `map_sense` adds only for the first day's. The `openmethane`
    bundle's observations put no weight on a first record.
    """
    forcing, sdate = read_ch4("ADJ_FORCE")
    nrec, every = boundary_hours()
    nstep, nlay, nrow, ncol = forcing.shape
    with netCDF4.Dataset(path("BNDY_GASC_1")) as dataset:
        nperim = len(dataset.dimensions["PERIM"])
    cell = perimeter_cell(nrow, ncol, nperim)

    later = np.zeros((nlay, nrow, ncol))
    if "INIT_LGRID_1" in os.environ:
        later = read_ch4("INIT_LGRID_1")[0][0]
    # adjoint[t] is the sensitivity to the concentration at record t
    adjoint = np.zeros((nstep, nlay, nrow, ncol))
    lgrid = np.zeros((nstep, nlay, nrow, ncol))
    lgrid[-1] = later
    adjoint[-1] = forcing[-1] + later
    for hour in range(nstep - 2, -1, -1):
        lgrid[hour] = DECAY * adjoint[hour + 1]
        adjoint[hour] = forcing[hour] + lgrid[hour]

    emission_sense = np.zeros((nstep, nlay, nrow, ncol))
    boundary_sense = np.zeros((nrec, nlay, nperim))
    for hour in range(nstep - 1):
        emission_sense[hour] += EMISSION / 2 * adjoint[hour + 1]
        emission_sense[hour + 1] += EMISSION / 2 * adjoint[hour + 1]
        weighted = BOUNDARY * adjoint[hour + 1]
        record = boundary_record(hour, nrec, every)
        for perim in range(nperim):
            boundary_sense[record][:, perim] += weighted[:, cell == perim].sum(axis=1)

    write_like("ADJ_LGRID", f"LGRID.bwd_CH4only.{RECORDED_DAY}.nc", lgrid, sdate)
    write_like("ADJ_LGRID_EM", f"EM.LGRID.bwd_CH4only.{RECORDED_DAY}.nc", emission_sense, sdate)
    write_like("ADJ_LGRID_BC", f"BC.LGRID.bwd_CH4only.{RECORDED_DAY}.nc", boundary_sense, sdate)
    replay_others(("CTM_XFIRST_OUT", "LOGFILE"))


name = pathlib.Path(sys.argv[0]).name
with open(CALLS, "a") as calls:
    call = {"program": name, "args": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}
    calls.write(json.dumps(call) + "\n")

if os.environ.get("STUB_ADJOINT") == "linear" and name.startswith("ADJOINT_"):
    if name == "ADJOINT_FWD":
        linear_forward()
    else:
        linear_backward()
    sys.exit(0)

recordings = recordings_for(name)
for variable in OUTPUTS[name]:
    # IOAPI reads a " -v" suffix on a file's path as an option
    destination = os.environ[variable].removesuffix(" -v")
    source = recordings
    if variable == "CTM_XFIRST_OUT" and recordings == RECORDINGS / ZERO_FORCING_OUTPUT:
        # make_template.py's cleanup of its forward run deletes this file too,
        # so the zero-forcing run has no recording of it
        source = RECORDINGS / ADJOINT_OUTPUT
    replay(source / pathlib.Path(destination).name, destination)

if name == "mcip.exe":
    # run.mcip links fort.4 to where GRIDDESC goes
    replay(recordings / "GRIDDESC", "fort.4")
    print("NORMAL TERMINATION")
elif name.startswith(("ICON_", "BCON_")):
    print(f"Program {name.split('_')[0]} completed successfully")
