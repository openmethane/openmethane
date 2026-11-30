"""Compare the output of two WRF runs, file by file.

Used to show that the WRF step's output is unchanged: against setup-wrf for
the port, and against itself for changes meant to be neutral. Every difference
is reported by file, and by variable or attribute within a file.
`compare_netcdf` also compares the output of the other programs with their
recordings in the test data.

Values are compared exactly, with NaN equal to NaN: WRF is deterministic for
the same binary, inputs, namelist and MPI rank count.
"""

import fnmatch
import os
import pathlib
from collections.abc import Iterable

import f90nml
import netCDF4
import numpy

NAMELISTS = ("namelist.wps", "namelist.input")
NAMELIST_IGNORED = {"geog_data_path"}
"""Namelist settings that depend on where a run was, not what it did"""

LOG_PATTERNS = ("*.log", "*.log.*", "rsl.*", "logs/*", "real-rsl/*")
"""Files that differ between runs by name or content without the output differing"""

GLOBAL_ATTRIBUTES_IGNORED = {"history"}
"""Global attributes that record when a file was made"""

IOAPI_ATTRIBUTES_IGNORED = GLOBAL_ATTRIBUTES_IGNORED | {
    "CDATE",
    "CTIME",
    "WDATE",
    "WTIME",
    "HISTORY",
    # IOAPI 3.1 truncates this to the length of a stale buffer (crtfil3.F), so
    # its value depends on what the program wrote before
    "IOAPI_VERSION",
}
"""Global attributes of an IOAPI file, as MCIP and CMAQ write, that record when it was made"""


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


def _equal(a, b) -> bool:
    # netCDF4 reads a numeric attribute holding one value as a numpy scalar,
    # which has to be compared as an array for NaN to equal NaN
    numeric = (numpy.ndarray, numpy.generic, float)
    if isinstance(a, numeric) or isinstance(b, numeric):
        a, b = numpy.asarray(a), numpy.asarray(b)
        if a.shape != b.shape or a.dtype != b.dtype:
            return False
        if a.dtype.kind in "fc":
            return bool(numpy.array_equal(a, b, equal_nan=True))
        return bool(numpy.array_equal(a, b))
    return a == b


def compare_netcdf(
    actual: pathlib.Path,
    expected: pathlib.Path,
    ignored_attributes: Iterable[str] = GLOBAL_ATTRIBUTES_IGNORED,
) -> list[str]:
    """
    Differences between two netCDF files, the one being checked and the one
    it should match.

    Compares the file format, dimensions, global attributes (except
    `ignored_attributes`), and for every variable its dtype, dimensions,
    attributes, compression settings and values. Differing values are
    reported with the largest absolute and relative difference.
    """
    ignored_attributes = set(ignored_attributes)
    differences = []
    with netCDF4.Dataset(actual) as a, netCDF4.Dataset(expected) as b:
        if a.data_model != b.data_model:
            differences.append(f"format: {a.data_model} != {b.data_model}")

        dims_a = {name: (len(dim), dim.isunlimited()) for name, dim in a.dimensions.items()}
        dims_b = {name: (len(dim), dim.isunlimited()) for name, dim in b.dimensions.items()}
        if dims_a != dims_b:
            differences.append(f"dimensions: {dims_a} != {dims_b}")

        for name in sorted((set(a.ncattrs()) | set(b.ncattrs())) - ignored_attributes):
            value_a = a.getncattr(name) if name in a.ncattrs() else None
            value_b = b.getncattr(name) if name in b.ncattrs() else None
            if not _equal(value_a, value_b):
                differences.append(f"global attribute {name}: {value_a!r} != {value_b!r}")

        for name in sorted(set(a.variables) | set(b.variables)):
            if name not in a.variables or name not in b.variables:
                differences.append(
                    f"variable {name}: only in {'actual' if name in a.variables else 'expected'}"
                )
                continue
            differences.extend(_compare_variable(name, a.variables[name], b.variables[name]))
    return differences


def _compare_variable(name: str, a: netCDF4.Variable, b: netCDF4.Variable) -> list[str]:
    differences = []
    if a.dtype != b.dtype:
        differences.append(f"variable {name} dtype: {a.dtype} != {b.dtype}")
    if a.dimensions != b.dimensions:
        differences.append(f"variable {name} dimensions: {a.dimensions} != {b.dimensions}")
    if a.filters() != b.filters():
        differences.append(f"variable {name} compression: {a.filters()} != {b.filters()}")
    for attribute in sorted(set(a.ncattrs()) | set(b.ncattrs())):
        value_a = a.getncattr(attribute) if attribute in a.ncattrs() else None
        value_b = b.getncattr(attribute) if attribute in b.ncattrs() else None
        if not _equal(value_a, value_b):
            differences.append(f"variable {name} attribute {attribute}: {value_a!r} != {value_b!r}")
    if a.shape == b.shape and a.dtype == b.dtype:
        a.set_auto_mask(False)
        b.set_auto_mask(False)
        values_a, values_b = a[:], b[:]
        if not _equal(numpy.asarray(values_a), numpy.asarray(values_b)):
            differences.append(f"variable {name} values: {_describe_values(values_a, values_b)}")
    return differences


def _describe_values(a: numpy.ndarray, b: numpy.ndarray) -> str:
    """How many values differ, and the largest differences between finite values."""
    if a.dtype.kind in "fc":
        differ = ~((a == b) | (numpy.isnan(a) & numpy.isnan(b)))
    else:
        differ = a != b
    description = f"{numpy.count_nonzero(differ)} of {a.size} differ"
    if a.dtype.kind not in "iuf":
        return description

    a, b = a[differ].astype("f8"), b[differ].astype("f8")
    finite = numpy.isfinite(a) & numpy.isfinite(b)
    if not finite.any():
        return description
    absolute = numpy.abs(a[finite] - b[finite])
    description += f", largest by {absolute.max():.3g}"
    nonzero = b[finite] != 0
    if nonzero.any():
        relative = absolute[nonzero] / numpy.abs(b[finite][nonzero])
        description += f" (relative {relative.max():.3g})"
    return description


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
