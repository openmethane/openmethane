import netCDF4
import numpy

from openmethane.util.compare import compare_netcdf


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
