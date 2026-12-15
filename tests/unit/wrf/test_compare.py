import netCDF4
import numpy

from openmethane.wrf.compare import CPU_TOLERANCES, compare_namelists, compare_runs, is_log


def write_netcdf(path, values, units="K", title="WRF", zlib=False) -> None:
    with netCDF4.Dataset(path, "w") as dataset:
        dataset.setncattr("TITLE", title)
        dataset.setncattr("history", f"made at {path}")
        dataset.createDimension("x", len(values))
        variable = dataset.createVariable("T2", "f4", ("x",), zlib=zlib)
        variable.units = units
        variable[:] = numpy.array(values, dtype="f4")


def test_namelists_compare_parsed_and_ignore_geog_data_path(tmp_path):
    (tmp_path / "a").write_text("&geogrid\n e_we = 15, geog_data_path = '/a'\n/\n")
    (tmp_path / "b").write_text("&geogrid\n  geog_data_path='/b'\n  e_we=15\n/\n")
    (tmp_path / "c").write_text("&geogrid\n e_we = 16\n/\n")

    assert compare_namelists(tmp_path / "a", tmp_path / "b") == []
    assert compare_namelists(tmp_path / "a", tmp_path / "c") == ["geogrid.e_we: 15 != 16"]


def test_logs_are_not_compared():
    assert is_log("2022120700/logs/wrf.log")
    assert is_log("2022120700/rsl.out.0000")
    assert is_log("2022120700/real.log.stdout")
    assert not is_log("2022120700/WRFOUT_d01_2022-12-07T0000Z.nc")


def test_dangling_links_compare_by_their_target(tmp_path):
    for run in ("actual", "expected"):
        (tmp_path / run).mkdir()
        (tmp_path / run / "geo_em.d01.nc").symlink_to("/chk/wrf/au-test/geo_em.d01.nc")
    (tmp_path / "expected" / "met_em.nc").symlink_to("/elsewhere/met_em.nc")
    (tmp_path / "actual" / "met_em.nc").symlink_to("/chk/met_em.nc")

    report = compare_runs(tmp_path / "actual", tmp_path / "expected")

    assert report == {"met_em.nc": ["links to /chk/met_em.nc != /elsewhere/met_em.nc"]}


def test_compares_two_output_folders(tmp_path):
    for run in ("actual", "expected"):
        (tmp_path / run / "2022120700").mkdir(parents=True)
        write_netcdf(tmp_path / run / "2022120700" / "WRFOUT_d01.nc", [1.0])
        (tmp_path / run / "2022120700" / f"{run}.log").write_text(run)
    write_netcdf(tmp_path / "expected" / "2022120700" / "WRFOUT_d02.nc", [1.0])
    (tmp_path / "expected" / "main.sh").write_text("#!/bin/bash")

    report = compare_runs(tmp_path / "actual", tmp_path / "expected", ignore=["main.sh"])

    assert report == {"(layout)": ["only in expected: 2022120700/WRFOUT_d02.nc"]}


def test_cpu_tolerances_allow_rounding_differences_in_named_variables(tmp_path):
    for run in ("actual", "expected"):
        (tmp_path / run).mkdir()
    write_netcdf(tmp_path / "actual" / "WRFOUT_d01.nc", [290.0, 300.001, 310.0])
    write_netcdf(tmp_path / "expected" / "WRFOUT_d01.nc", [290.0, 300.0, 310.0])

    exact = compare_runs(tmp_path / "actual", tmp_path / "expected")
    tolerant = compare_runs(tmp_path / "actual", tmp_path / "expected", tolerances=CPU_TOLERANCES)

    assert list(exact) == ["WRFOUT_d01.nc"]
    assert tolerant == {}
