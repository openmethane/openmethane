"""Stand-in for MCIP, ICON, BCON and the adjoint, for tests.

The `stub_programs` fixture in tests/conftest.py installs a launcher for it
under each program's name, which runs `main`. When run, it appends its name,
arguments, working directory and environment to the file `STUB_CALLS` names,
as a line of JSON, then copies the recording of each file the program would
write, from the `openmethane` bundle at `STUB_RECORDINGS`, to the path it was
given, finding the recording by the file's name. It doesn't model the
program: the output is the same whatever the inputs, except that the backward
run replays `make_template.py`'s zero-forcing backward run (see its
docstring) when its forcing is all zero.

With `STUB_ADJOINT=linear`, the adjoint's forward and backward runs instead
apply the linear model in tests/linear_adjoint.py and its exact transpose to
the files CMAQ reads and writes, writing them in the recorded outputs' layout.
"""

import datetime
import json
import os
import pathlib
import re
import shutil
import sys

import linear_adjoint
import netCDF4
import numpy as np

RECORDINGS = pathlib.Path(os.environ["STUB_RECORDINGS"])
CALLS = pathlib.Path(os.environ["STUB_CALLS"])

name = pathlib.Path(sys.argv[0]).name
"""The program this stub stands in for, the name it was installed under"""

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
        "LUFRAC_CRO",
        "SOI_CRO",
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


RECORDED_DAY = "20221207"
"""The day of the recorded adjoint run, which outputs for any day are laid out like"""


def recorded_like(destination: str) -> pathlib.Path:
    """The recorded adjoint output a file for any day is laid out like"""
    recorded = re.sub(r"\d{8}", RECORDED_DAY, pathlib.Path(destination).name)
    return RECORDINGS / ADJOINT_OUTPUT / recorded


def write_output(variable: str, ch4: np.ndarray, sdate: int) -> None:
    """
    Write CH4, dated YYYYDDD, to the file `variable` names, in the layout of the
    recorded output for that file. CH4 is written in float64 rather than
    CMAQ's float32, so the outputs add no rounding to the gradient checks.
    """
    destination = os.environ[variable].removesuffix(" -v")
    with (
        netCDF4.Dataset(recorded_like(destination)) as recorded,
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


def run_linear(program: str) -> None:
    """The adjoint's forward or backward run, by the linear model"""
    if program == "ADJOINT_FWD":
        linear_adjoint.run_forward(write_output)
    else:
        linear_adjoint.run_backward(write_output)
    # Logs and checkpoints, which nothing reads values from
    for variable in ("A_CONC_1", "CTM_XFIRST_OUT", "LOGFILE"):
        if variable in OUTPUTS[program]:
            destination = os.environ[variable].removesuffix(" -v")
            replay(recorded_like(destination), destination)


def main() -> None:
    with open(CALLS, "a") as calls:
        call = {"program": name, "args": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}
        calls.write(json.dumps(call) + "\n")

    if os.environ.get("STUB_ADJOINT") == "linear" and name.startswith("ADJOINT_"):
        run_linear(name)
        return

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
