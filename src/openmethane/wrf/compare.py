"""Compare the output of two WRF runs, file by file.

Used to show that the WRF step's output is unchanged, such as against the
`wrf` test data. Every difference is reported by file, and by variable or
attribute within a file, using `openmethane.util.compare.compare_netcdf`.
WRF is deterministic for the same binary, inputs, namelist and MPI rank count,
so nothing is compared with a tolerance.
"""

import fnmatch
import os
import pathlib
from collections.abc import Iterable

import f90nml

from openmethane.util.compare import compare_netcdf

NAMELISTS = ("namelist.wps", "namelist.input")
NAMELIST_IGNORED = {"geog_data_path"}
"""Namelist settings that depend on where a run was, not what it did"""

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
    actual: pathlib.Path, expected: pathlib.Path, ignore: Iterable[str] = ()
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
            differences = compare_netcdf(a, b)
        else:
            differences = [] if a.read_bytes() == b.read_bytes() else ["contents differ"]
        if differences:
            report[path] = differences
    return report
