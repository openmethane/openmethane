import datetime
import pathlib
import shutil

import attrs
import f90nml
import netCDF4
import pytest
from tests.domain_files import AU_TEST, write_domain_file

from openmethane.util.process import ProgramFailed
from openmethane.wrf import pipeline
from openmethane.wrf.outputs import day_folder, expected_files, is_complete

DAY = datetime.date(2022, 12, 7)
EVERY_PROGRAM = ["link_grib.csh", "ungrib.exe", "metgrid.exe", "real.exe", "wrf.exe"]


def stub_calls(tmp_path: pathlib.Path) -> list[str]:
    """The stub programs run so far, in order, leaving out mpirun, which runs the models."""
    calls = tmp_path / "calls.log"
    return (
        [call for call in calls.read_text().split() if call != "mpirun"] if calls.exists() else []
    )


def complete_output(config) -> pathlib.Path:
    """Fill the output folder with a complete day of (empty) averaged files."""
    folder = day_folder(config.output_path, DAY)
    folder.mkdir(parents=True)
    for name in expected_files(config.domains, DAY):
        (folder / name).touch()
    return folder


def test_a_run_publishes_a_complete_day(stub_config, tmp_path):
    ran = pipeline.run(stub_config)

    assert ran
    assert stub_calls(tmp_path) == EVERY_PROGRAM
    folder = day_folder(stub_config.output_path, DAY)
    assert sorted(path.name for path in folder.glob("WRFOUT_*")) == sorted(
        expected_files(stub_config.domains, DAY)
    )
    assert not list(folder.glob("wrfout_*"))
    assert (folder / "namelist.wps").exists()
    assert (folder / "namelist.input").exists()
    assert (folder / "logs" / "wrf.log").exists()
    assert (folder / "real-rsl" / "rsl.out.0000").exists()
    assert (stub_config.output_path / "geo_em.d01.nc").exists()
    assert len(list((stub_config.output_path / "metem").glob("met_em.d01.*.nc"))) == 7
    assert not stub_config.scratch_path.exists()


def test_each_hour_is_averaged_and_the_last_is_one_frame(stub_config):
    pipeline.run(stub_config)

    folder = day_folder(stub_config.output_path, DAY)
    with netCDF4.Dataset(folder / "WRFOUT_d01_2022-12-07T0100Z.nc") as hour:
        # The stub writes 0..47 over 12 frames of 2x2 cells
        assert hour.variables["T2"][0, 0, 0] == pytest.approx(22.0)
        assert b"".join(hour.variables["Times"][0]).decode() == "2022-12-07_01:00:00"
    with netCDF4.Dataset(folder / "WRFOUT_d01_2022-12-08T0000Z.nc") as last:
        assert last.variables["T2"][0, 0, 0] == 0.0


def test_a_complete_day_exits_early(stub_config, tmp_path):
    complete_output(stub_config)

    ran = pipeline.run(stub_config)

    assert not ran
    assert stub_calls(tmp_path) == []


def test_force_runs_a_complete_day_again(stub_config, tmp_path):
    complete_output(stub_config)
    config = attrs.evolve(stub_config, force=True)

    ran = pipeline.run(config)

    assert ran
    assert stub_calls(tmp_path) == EVERY_PROGRAM


def test_a_day_missing_one_file_runs_again(stub_config, tmp_path):
    folder = complete_output(stub_config)
    (folder / "WRFOUT_d01_2022-12-07T1300Z.nc").unlink()

    ran = pipeline.run(stub_config)

    assert ran
    assert (folder / "WRFOUT_d01_2022-12-07T1300Z.nc").exists()


def test_a_day_with_raw_output_left_runs_again(stub_config, tmp_path):
    folder = complete_output(stub_config)
    (folder / "wrfout_d01_2022-12-07_13:00:00").touch()

    ran = pipeline.run(stub_config)

    assert ran
    assert stub_calls(tmp_path) == EVERY_PROGRAM
    # The stale raw file is gone, so the day is now complete
    assert is_complete(stub_config.output_path, stub_config.domains, DAY)


def test_a_failure_publishes_logs_and_met_em_but_no_output(stub_config, monkeypatch):
    monkeypatch.setenv("STUB_FAIL", "wrf.exe")

    with pytest.raises(ProgramFailed, match=r"wrf\.exe exited with code 1"):
        pipeline.run(stub_config)

    folder = day_folder(stub_config.output_path, DAY)
    assert (folder / "logs" / "wrf.log").read_text() == "wrf.exe failed on request\n"
    assert not list(folder.glob("WRFOUT_*"))
    assert not list(folder.glob("wrf*_d01*"))
    assert len(list((stub_config.output_path / "metem").glob("met_em.*.nc"))) == 7
    # Scratch is kept, so a retry can reuse it
    assert stub_config.scratch_path.is_dir()


def test_a_retry_reuses_met_em_and_real_output(stub_config, tmp_path, monkeypatch):
    monkeypatch.setenv("STUB_FAIL", "wrf.exe")
    with pytest.raises(ProgramFailed):
        pipeline.run(stub_config)
    monkeypatch.delenv("STUB_FAIL")
    before = len(stub_calls(tmp_path))

    pipeline.run(stub_config)

    assert stub_calls(tmp_path)[before:] == ["wrf.exe"]


def test_a_retry_on_a_new_host_reuses_published_met_em(stub_config, tmp_path, monkeypatch):
    monkeypatch.setenv("STUB_FAIL", "real.exe")
    with pytest.raises(ProgramFailed):
        pipeline.run(stub_config)
    monkeypatch.delenv("STUB_FAIL")
    # A new host starts with an empty scratch
    shutil.rmtree(stub_config.scratch_path)
    before = len(stub_calls(tmp_path))

    pipeline.run(stub_config)

    assert stub_calls(tmp_path)[before:] == ["real.exe", "wrf.exe"]


def test_fnl_analyses_already_cached_are_not_fetched(stub_config, monkeypatch):
    fetched = []
    monkeypatch.setattr(
        "openmethane.util.download.download",
        lambda url, dest, *, session: fetched.append(url),
    )

    pipeline.run(stub_config)

    assert fetched == []


def test_a_missing_success_line_fails_even_with_exit_code_0(stub_config, monkeypatch):
    real = stub_config.install.real_exe
    real.write_text(real.read_text().replace("SUCCESS COMPLETE REAL_EM INIT", "FATAL"))

    with pytest.raises(ProgramFailed, match="did not print 'SUCCESS COMPLETE REAL_EM INIT'"):
        pipeline.run(stub_config)

    # What real.exe wrote is removed, so a retry doesn't take it as finished
    window = stub_config.scratch_path / "2022120700"
    assert not [path.name for path in window.glob("wr*_d01")]


def test_only_this_runs_met_em_files_are_published(stub_config):
    # A cache shared with another day
    stub_config.met_em_cache_path.mkdir(parents=True)
    (stub_config.met_em_cache_path / "met_em.d01.2023-01-01_00:00:00.nc").touch()

    pipeline.run(stub_config)

    published = sorted(path.name for path in (stub_config.output_path / "metem").iterdir())
    assert len(published) == 7
    assert "met_em.d01.2023-01-01_00:00:00.nc" not in published


def test_restart_files_are_removed(stub_config, monkeypatch):
    # Stop before publishing, to look in the working folder
    monkeypatch.setattr(pipeline, "publish", lambda *args, **kwargs: None)

    pipeline.run(stub_config)

    assert not list(stub_config.scratch_path.glob("*/wrfrst*"))


def test_the_geo_em_beside_the_domain_file_is_published(stub_config):
    domain_file = stub_config.domain_files["au-test"]

    pipeline.run(stub_config)

    published = stub_config.output_path / "geo_em.d01.nc"
    assert published.read_bytes() == (domain_file.parent / "geo_em.au-test.nc").read_bytes()


def test_a_geo_em_that_isnt_the_domain_files_stops_the_run(stub_config, tmp_path):
    geo_em = stub_config.domain_files["au-test"].parent / "geo_em.au-test.nc"
    with netCDF4.Dataset(geo_em, "a") as ds:
        ds.setncattr("NUM_LAND_CAT", 20)

    with pytest.raises(pipeline.GeoEmMismatch, match=r"domain\.au-test\.nc was made from one with"):
        pipeline.run(stub_config)

    assert stub_calls(tmp_path) == []


def test_land_categories_come_from_geo_em(stub_config, tmp_path):
    config = attrs.evolve(
        stub_config,
        domain_files={
            "au-test": write_domain_file(tmp_path / "usgs-lakes", AU_TEST, num_land_cat=28)
        },
    )
    folder = day_folder(config.output_path, DAY)

    pipeline.run(config)

    namelist = f90nml.read(folder / "namelist.input")
    assert namelist["physics"]["num_land_cat"] == 28
