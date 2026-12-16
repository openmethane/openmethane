import netCDF4
import numpy

from openmethane.util.compare import compare_netcdf, spread_fraction, values_equal


def write_netcdf(path, values, units="K", title="WRF", zlib=False) -> None:
    with netCDF4.Dataset(path, "w") as dataset:
        dataset.setncattr("TITLE", title)
        dataset.setncattr("history", f"made at {path}")
        dataset.createDimension("x", len(values))
        variable = dataset.createVariable("T2", "f4", ("x",), zlib=zlib)
        variable.units = units
        variable[:] = numpy.array(values, dtype="f4")


def test_identical_files_have_no_differences(tmp_path):
    write_netcdf(tmp_path / "a.nc", [1.0, numpy.nan])
    write_netcdf(tmp_path / "b.nc", [1.0, numpy.nan])

    # NaN is equal to NaN, and the history attribute is ignored
    assert compare_netcdf(tmp_path / "a.nc", tmp_path / "b.nc") == []


def test_reports_values_attributes_and_compression(tmp_path):
    write_netcdf(tmp_path / "a.nc", [1.0, 2.0, 3.0])
    write_netcdf(tmp_path / "b.nc", [1.0, 2.5, 3.5], units="C", title="Other", zlib=True)

    differences = compare_netcdf(tmp_path / "a.nc", tmp_path / "b.nc")

    assert "global attribute TITLE: 'WRF' != 'Other'" in differences
    assert "variable T2 attribute units: 'K' != 'C'" in differences
    assert "variable T2 values: 2 of 3 differ, largest by 0.5 (relative 0.2)" in differences
    assert any(difference.startswith("variable T2 compression") for difference in differences)


def test_nan_attributes_are_equal(tmp_path):
    for name in ("a.nc", "b.nc"):
        with netCDF4.Dataset(tmp_path / name, "w") as dataset:
            dataset.setncattr("missing", numpy.float32("nan"))
            dataset.createDimension("x", 1)
            dataset.createVariable("T2", "f4", ("x",), fill_value=numpy.nan)[:] = 1.0

    differences = compare_netcdf(tmp_path / "a.nc", tmp_path / "b.nc")

    assert differences == []


def test_ignores_the_global_attributes_it_is_given(tmp_path):
    write_netcdf(tmp_path / "a.nc", [1.0], title="WRF")
    write_netcdf(tmp_path / "b.nc", [1.0], title="Other")

    differences = compare_netcdf(tmp_path / "a.nc", tmp_path / "b.nc", ["history", "TITLE"])

    assert differences == []


def test_tolerances_allow_values_to_differ_by_a_fraction_of_their_spread(tmp_path):
    write_netcdf(tmp_path / "actual.nc", [0.0, 1.0, 2.0, 3.1])
    write_netcdf(tmp_path / "expected.nc", [0.0, 1.0, 2.0, 3.0])

    within = compare_netcdf(
        tmp_path / "actual.nc", tmp_path / "expected.nc", tolerances={"T2": 0.05}
    )
    over = compare_netcdf(tmp_path / "actual.nc", tmp_path / "expected.nc", tolerances={"T2": 0.04})
    exact = compare_netcdf(tmp_path / "actual.nc", tmp_path / "expected.nc")

    # The RMS difference is 0.05, and the spread (standard deviation) 1.118
    assert within == []
    assert over == [
        "variable T2 values: RMS difference 0.0447 of the spread, over 0.04; "
        "1 of 4 differ, largest by 0.1 (relative 0.0333)"
    ]
    assert exact == ["variable T2 values: 1 of 4 differ, largest by 0.1 (relative 0.0333)"]


def test_a_tolerance_of_none_skips_values_but_not_attributes(tmp_path):
    write_netcdf(tmp_path / "actual.nc", [5.0, 6.0], units="C")
    write_netcdf(tmp_path / "expected.nc", [1.0, 2.0])

    differences = compare_netcdf(
        tmp_path / "actual.nc", tmp_path / "expected.nc", tolerances={"T2": None}
    )

    assert differences == ["variable T2 attribute units: 'C' != 'K'"]


def test_spread_fraction_scales_by_the_standard_deviation():
    # Standard deviation 1, RMS difference 0.5
    actual, expected = numpy.array([1.5, 3.5]), numpy.array([1.0, 3.0])

    fraction = spread_fraction(actual, expected)

    assert fraction == 0.5


def test_spread_fraction_scales_a_constant_field_by_its_magnitude_or_by_1():
    constant, zeros = numpy.array([2.0, 2.0]), numpy.array([0.0, 0.0])

    of_constant = spread_fraction(numpy.array([4.0, 4.0]), constant)
    of_zeros = spread_fraction(numpy.array([0.5, 0.5]), zeros)

    assert of_constant == 1.0
    assert of_zeros == 0.5


def test_spread_fraction_counts_nan_as_matching_only_nan():
    expected = numpy.array([numpy.nan, 1.0, 3.0])

    matching = spread_fraction(numpy.array([numpy.nan, 1.0, 3.0]), expected)
    unmatched = spread_fraction(numpy.array([1.0, 1.0, 3.0]), expected)

    assert matching == 0.0
    assert numpy.isnan(unmatched)


def test_a_tolerance_fails_a_nan_only_one_file_holds(tmp_path):
    write_netcdf(tmp_path / "actual.nc", [numpy.nan, 1.0, 2.0])
    write_netcdf(tmp_path / "expected.nc", [0.0, 1.0, 2.0])

    differences = compare_netcdf(
        tmp_path / "actual.nc", tmp_path / "expected.nc", tolerances={"T2": 0.3}
    )

    assert differences == [
        "variable T2 values: RMS difference nan of the spread, over 0.3; 1 of 3 differ"
    ]


def write_grouped_netcdf(path, values, units="K") -> None:
    with netCDF4.Dataset(path, "w") as dataset:
        dataset.setncattr("history", f"made at {path}")
        group = dataset.createGroup("emis").createGroup("day")
        group.setncattr("history", f"made at {path}")
        group.setncattr("units", units)
        group.createDimension("x", len(values))
        group.createVariable("CH4", "f4", ("x",))[:] = numpy.array(values, dtype="f4")


def test_compares_groups(tmp_path):
    write_grouped_netcdf(tmp_path / "a.nc", [1.0, 2.0])
    write_grouped_netcdf(tmp_path / "b.nc", [1.0, 2.5], units="ppm")

    differences = compare_netcdf(tmp_path / "a.nc", tmp_path / "b.nc")

    # Ignored attributes are ignored in groups too
    assert differences == [
        "group /emis/day attribute units: 'K' != 'ppm'",
        "group /emis/day variable CH4 values: 1 of 2 differ, largest by 0.5 (relative 0.2)",
    ]


def test_reports_a_group_only_one_file_has(tmp_path):
    write_grouped_netcdf(tmp_path / "a.nc", [1.0])
    with netCDF4.Dataset(tmp_path / "b.nc", "w") as dataset:
        dataset.createGroup("emis")

    differences = compare_netcdf(tmp_path / "a.nc", tmp_path / "b.nc")

    assert differences == ["group /emis/day: only in actual"]


def test_values_equal_compares_nested_values_with_nan_equal_to_nan():
    observation = {
        "value": numpy.nan,
        "kernel": numpy.ma.masked_array([1.0, numpy.nan], mask=[False, True], dtype="f4"),
        "weight_grid": {(20221207, 4, 0, 0, 4, "CH4"): 0.5},
        "lite_coord": (20221207, 4),
    }
    copy = {
        "value": numpy.nan,
        "kernel": numpy.ma.masked_array([1.0, numpy.nan], mask=[False, True], dtype="f4"),
        "weight_grid": {(20221207, 4, 0, 0, 4, "CH4"): 0.5},
        "lite_coord": (20221207, 4),
    }

    assert values_equal(observation, copy)


def test_values_equal_finds_a_difference_in_value_type_mask_or_keys():
    kernel = numpy.ma.masked_array([1.0, 2.0], mask=[False, False], dtype="f4")

    assert not values_equal({"value": 1.0}, {"value": 1.0 + 1e-15})
    assert not values_equal({"value": 1.0}, {"value": numpy.float64(1.0)})
    assert not values_equal(
        kernel, numpy.ma.masked_array([1.0, 2.0], mask=[False, True], dtype="f4")
    )
    assert not values_equal(kernel, kernel.astype("f8"))
    assert not values_equal({"value": 1.0}, {"value": 1.0, "uncertainty": 2.0})
    assert not values_equal((1, 2), [1, 2])
