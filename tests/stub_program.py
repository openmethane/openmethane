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
"""

import json
import os
import pathlib
import re
import shutil
import sys

import netCDF4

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


name = pathlib.Path(sys.argv[0]).name
with open(CALLS, "a") as calls:
    call = {"program": name, "args": sys.argv[1:], "cwd": os.getcwd(), "env": dict(os.environ)}
    calls.write(json.dumps(call) + "\n")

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
