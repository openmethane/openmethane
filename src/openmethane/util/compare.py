"""Compare two netCDF files, or two values read from a pickle.

For netCDF files, reports every difference in format, dimensions,
attributes, compression and values, by variable or attribute. Values are
compared exactly, with NaN equal to NaN, since the programs whose output is
compared are deterministic for the same inputs and process count. A caller can
name variables whose values are compared with a tolerance, or not at all.
"""

import pathlib
from collections.abc import Iterable, Mapping

import netCDF4
import numpy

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


def values_equal(a, b) -> bool:
    """
    Whether two values, as read from a pickle such as an observation file, are
    equal in type and value, with NaN equal to NaN.

    Compares dicts, lists and tuples item by item, and arrays by dtype, shape,
    mask and data, including the data under the mask, so a masked value equals
    only a masked value hiding the same data.
    """
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(values_equal(a[key], b[key]) for key in a)
    if isinstance(a, list | tuple):
        return len(a) == len(b) and all(values_equal(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, numpy.ndarray):
        return (
            a.dtype == b.dtype
            and a.shape == b.shape
            and numpy.array_equal(numpy.ma.getmaskarray(a), numpy.ma.getmaskarray(b))
            and numpy.array_equal(
                numpy.ma.getdata(a), numpy.ma.getdata(b), equal_nan=a.dtype.kind == "f"
            )
        )
    if isinstance(a, float | numpy.floating):
        return bool(a == b) or bool(numpy.isnan(a) and numpy.isnan(b))
    return bool(a == b)


def compare_netcdf(
    actual: pathlib.Path,
    expected: pathlib.Path,
    ignored_attributes: Iterable[str] = GLOBAL_ATTRIBUTES_IGNORED,
    tolerances: Mapping[str, float | None] | None = None,
) -> list[str]:
    """
    Differences between two netCDF files, the one being checked and the one
    it should match.

    Compares the file format, dimensions, global attributes (except
    `ignored_attributes`), and for every variable its dtype, dimensions,
    attributes, compression settings and values. Groups are compared the same
    way, `ignored_attributes` included, and their differences are named with
    the group's path. Differing values are reported with the largest absolute
    and relative difference.

    `tolerances` names variables, in any group, whose values may differ: by
    up to the given fraction of the expected values' spread, as the RMS
    difference (see `spread_fraction`), or by any amount for None. Their
    dtype, dimensions, attributes and compression are still compared exactly.
    """
    differences = []
    with netCDF4.Dataset(actual) as a, netCDF4.Dataset(expected) as b:
        if a.data_model != b.data_model:
            differences.append(f"format: {a.data_model} != {b.data_model}")
        differences.extend(_compare_group(a, b, set(ignored_attributes), dict(tolerances or {})))
    return differences


def spread_fraction(actual: numpy.ndarray, expected: numpy.ndarray) -> float:
    """
    The RMS difference between two arrays of the same shape, as a fraction of
    the expected values' spread: their standard deviation, or for a constant
    field their largest magnitude, or 1 if they are all zero.

    NaN if either holds a non-finite value where the other doesn't hold the
    same one.
    """
    actual, expected = numpy.asarray(actual, "f8"), numpy.asarray(expected, "f8")
    same = (actual == expected) | (numpy.isnan(actual) & numpy.isnan(expected))
    difference = numpy.where(same, 0.0, actual - expected)
    if not numpy.isfinite(difference).all():
        return float("nan")
    finite = expected[numpy.isfinite(expected)]
    scale = (finite.std() or numpy.abs(finite).max()) if finite.size else 0.0
    return float(numpy.sqrt(numpy.mean(difference**2)) / (scale or 1.0))


def _compare_group(
    a: netCDF4.Dataset | netCDF4.Group,
    b: netCDF4.Dataset | netCDF4.Group,
    ignored_attributes: set[str],
    tolerances: dict[str, float | None],
) -> list[str]:
    """Differences between two groups and their subgroups, named with the group's path."""
    # The root group's differences are reported as they always were, unprefixed
    prefix = "" if a.path == "/" else f"group {a.path} "
    attribute = "global attribute" if a.path == "/" else "attribute"
    differences = []
    dims_a = {name: (len(dim), dim.isunlimited()) for name, dim in a.dimensions.items()}
    dims_b = {name: (len(dim), dim.isunlimited()) for name, dim in b.dimensions.items()}
    if dims_a != dims_b:
        differences.append(f"{prefix}dimensions: {dims_a} != {dims_b}")

    for name in sorted((set(a.ncattrs()) | set(b.ncattrs())) - ignored_attributes):
        value_a = a.getncattr(name) if name in a.ncattrs() else None
        value_b = b.getncattr(name) if name in b.ncattrs() else None
        if not _equal(value_a, value_b):
            differences.append(f"{prefix}{attribute} {name}: {value_a!r} != {value_b!r}")

    for name in sorted(set(a.variables) | set(b.variables)):
        if name not in a.variables or name not in b.variables:
            only_in = "actual" if name in a.variables else "expected"
            differences.append(f"{prefix}variable {name}: only in {only_in}")
            continue
        differences.extend(
            f"{prefix}{difference}"
            for difference in _compare_variable(
                name, a.variables[name], b.variables[name], tolerances
            )
        )

    for name in sorted(set(a.groups) | set(b.groups)):
        if name not in a.groups or name not in b.groups:
            path = f"{a.path.rstrip('/')}/{name}"
            differences.append(
                f"group {path}: only in {'actual' if name in a.groups else 'expected'}"
            )
            continue
        differences.extend(
            _compare_group(a.groups[name], b.groups[name], ignored_attributes, tolerances)
        )
    return differences


def _compare_variable(
    name: str,
    a: netCDF4.Variable,
    b: netCDF4.Variable,
    tolerances: dict[str, float | None],
) -> list[str]:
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
    if (
        a.shape == b.shape
        and a.dtype == b.dtype
        and not (name in tolerances and tolerances[name] is None)
    ):
        a.set_auto_mask(False)
        b.set_auto_mask(False)
        values_a, values_b = numpy.asarray(a[:]), numpy.asarray(b[:])
        if _equal(values_a, values_b):
            return differences
        description = _describe_values(values_a, values_b)
        tolerance = tolerances.get(name)
        if tolerance is None:
            differences.append(f"variable {name} values: {description}")
        else:
            fraction = spread_fraction(values_a, values_b)
            # Written to fail on NaN, from a non-finite value only one file holds
            if not fraction <= tolerance:
                differences.append(
                    f"variable {name} values: RMS difference {fraction:.3g} of the spread, "
                    f"over {tolerance:g}; {description}"
                )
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
