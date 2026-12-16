"""Compare the output of two WRF runs, file by file.

Used to show that the WRF step's output is unchanged, such as against the
`wrf` test data. Every difference is reported by file, and by variable or
attribute within a file, using `openmethane.util.compare.compare_netcdf`.
WRF is deterministic for the same binary, inputs, namelist and MPI rank count,
on one CPU. On another, its output differs at rounding level, and the
differences grow in some fields over a run, so `CPU_TOLERANCES` lets the
values of those fields differ by about as much.
"""

import fnmatch
import os
import pathlib
from collections.abc import Iterable, Mapping

import f90nml

from openmethane.util.compare import compare_netcdf

NAMELISTS = ("namelist.wps", "namelist.input")
NAMELIST_IGNORED = {"geog_data_path"}
"""Namelist settings that depend on where a run was, not what it did"""

# The same WRF binary gives different last bits on AMD and Intel CPUs, through
# glibc's vectorised maths (libmvec), whose SSE4.1 variants use approximate
# reciprocals whose results differ by vendor. Each tolerance below is the RMS
# difference over a file as a fraction of the field's spread (see
# `openmethane.util.compare.spread_fraction`). They were set from au-test on
# 2022-12-07 run on AMD, and with SSE4.1 hidden from glibc, against the
# bundle made on Intel, and from the bundle made on hybrid levels as a change
# that must fail. Variables not named here must match exactly; on this day
# that includes every static field, and the ice, snow and graupel that don't
# form.

SMOOTH_STATE = ("PH", "PSFC", "SMOIS", "T", "THM")
"""Prognostic fields whose CPU differences reach 0.00003 of the spread. Their
spread is mostly vertical structure (40 K for T), so a looser tolerance would
let a real change through: 0.001 allows 0.04 K RMS in T. Hybrid levels reach
0.014 in T and 0.07 in PH."""

MODEL_STATE = ("MU", "P", "QVAPOR", "TSLB", "U", "V")
"""Prognostic fields whose CPU differences reach 0.001 of the spread (P), and
hybrid levels 0.012 (MU) to 0.31 (P)"""

PHYSICS_OUTPUT = (
    "ACLWDNB", "ACLWDNBC", "ACLWUPB", "ACLWUPBC", "ACLWUPT", "ACLWUPTC",
    "ACSWDNB", "ACSWDNBC", "ACSWDNT", "ACSWDNTC", "ACSWUPB", "ACSWUPBC",
    "ACSWUPT", "ACSWUPTC", "CLDFRA", "EL_PBL", "GLW", "HFX", "LH", "LWDNB",
    "LWDNBC", "LWUPB", "LWUPBC", "LWUPT", "LWUPTC", "OLR", "PBLH", "Q2",
    "QCLOUD", "QNDROP", "QNRAIN", "QRAIN", "RAINC", "RAINNC", "RS", "SWDNB",
    "SWDNBC", "SWDNT", "SWDNTC", "SWDOWN", "SWUPB", "SWUPBC", "SWUPT",
    "SWUPTC", "T2", "TKE_PBL", "TSK", "U10", "U10E", "UST", "V10", "V10E",
    "W", "ZNT",
)  # fmt: skip
"""Diagnosed fields, which switch on thresholds or follow cloud, so CPU
differences grow to 0.06 of the spread (PBLH). W is here because its CPU
differences reach 0.008."""

UNSTABLE = ("CANWAT", "RA", "RMOL")
"""Fields whose CPU differences reach 0.55 to 0.64 of their spread, as much as
a real change. Their values aren't compared. In MCIP's output they barely
show: MOLI, from RMOL, differs by 0.002 of its spread, and the simulated
observations by 0.007 ppb RMS."""

CPU_TOLERANCES: dict[str, float | None] = (
    dict.fromkeys(SMOOTH_STATE, 0.001)
    | dict.fromkeys(MODEL_STATE, 0.01)
    | dict.fromkeys(PHYSICS_OUTPUT, 0.3)
    | dict.fromkeys(UNSTABLE)
)
"""How much each variable's values may differ between CPUs, for `compare_runs`"""

LOG_PATTERNS = ("*.log", "*.log.*", "rsl.*", "logs/*", "real-rsl/*")
"""Files that differ between runs by name or content without the output differing"""


def relative_files(root: pathlib.Path) -> set[str]:
    """Every file under a folder, as paths relative to it. Links count as files."""
    return {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() or path.is_symlink()
    }


def is_log(relative_path: str) -> bool:
    """Whether a file is a log, whose name and content aren't compared."""
    return any(fnmatch.fnmatch(relative_path, pattern) for pattern in LOG_PATTERNS) or any(
        fnmatch.fnmatch(pathlib.PurePosixPath(relative_path).name, pattern)
        for pattern in LOG_PATTERNS
    )


def compare_namelists(actual: pathlib.Path, expected: pathlib.Path) -> list[str]:
    """Settings that differ between two namelists, parsed, ignoring `NAMELIST_IGNORED`."""
    actual_settings = f90nml.read(actual).todict()
    expected_settings = f90nml.read(expected).todict()
    differences = []
    for group in sorted(set(actual_settings) | set(expected_settings)):
        a, b = actual_settings.get(group, {}), expected_settings.get(group, {})
        for key in sorted(set(a) | set(b)):
            if key.startswith("_") or key in NAMELIST_IGNORED:
                continue
            if a.get(key) != b.get(key):
                differences.append(f"{group}.{key}: {a.get(key)!r} != {b.get(key)!r}")
    return differences


def compare_runs(
    actual: pathlib.Path,
    expected: pathlib.Path,
    ignore: Iterable[str] = (),
    tolerances: Mapping[str, float | None] | None = None,
) -> dict[str, list[str]]:
    """
    Compare two WRF output folders.

    Parameters
    ----------
    actual, expected
        The output folder being checked and the one it should match, such as
        `${STORE_PATH}/wrf/au-test`.
    ignore
        Glob patterns of relative paths to leave out, beyond logs.
    tolerances
        Variables whose values may differ in netCDF files, as for
        `openmethane.util.compare.compare_netcdf`, such as `CPU_TOLERANCES`.
        By default every value must match exactly.

    Returns
    -------
    For each relative path with a difference, the differences. "(layout)"
    holds files present in only one folder. Empty when the runs match.
    """
    ignore = tuple(ignore)

    def kept(paths: set[str]) -> set[str]:
        return {
            path
            for path in paths
            if not is_log(path) and not any(fnmatch.fnmatch(path, pattern) for pattern in ignore)
        }

    files_actual, files_expected = kept(relative_files(actual)), kept(relative_files(expected))
    report = {}
    layout = [f"only in actual: {path}" for path in sorted(files_actual - files_expected)]
    layout += [f"only in expected: {path}" for path in sorted(files_expected - files_actual)]
    if layout:
        report["(layout)"] = layout

    for path in sorted(files_actual & files_expected):
        a, b = actual / path, expected / path
        if a.is_symlink() or b.is_symlink():
            # Compare a link by where it points, which works even if it dangles
            target_a = os.readlink(a) if a.is_symlink() else "(a file)"
            target_b = os.readlink(b) if b.is_symlink() else "(a file)"
            differences = [] if target_a == target_b else [f"links to {target_a} != {target_b}"]
        elif pathlib.PurePosixPath(path).name in NAMELISTS:
            differences = compare_namelists(a, b)
        elif path.endswith(".nc"):
            differences = compare_netcdf(a, b, tolerances=tolerances)
        else:
            differences = [] if a.read_bytes() == b.read_bytes() else ["contents differ"]
        if differences:
            report[path] = differences
    return report
