import logging
import shutil
import sys
import textwrap

import f90nml
import numpy as np
import pytest
import xarray as xr
import yaml

from openmethane.domain import cli
from openmethane.domain.create import (
    SPEC_FILE,
    CreateError,
    from_geogrid,
    prepare,
    run_geogrid,
)
from openmethane.domain.landuse import LandUseError
from openmethane.domain.spec import SpecError
from openmethane.util.checksum import file_sha256
from openmethane.util.process import ProgramFailed

# au-test v1's CMAQ grid, as a spec gives it
AU_TEST = {
    "name": "au-test",
    "version": "v1",
    "slug": "test",
    "projection": {
        "map_proj": "lambert",
        "ref_lat": -27.644,
        "ref_lon": 133.302,
        "truelat1": -15.0,
        "truelat2": -40.0,
        "stand_lon": 133.302,
        "ref_x": -147.5,
        "ref_y": -32.5,
    },
    "dx": 10000,
    "dy": 10000,
    "ncols": 10,
    "nrows": 10,
    "btrim": 1,
    "geog_data_res": "usgs_lakes+default",
}

# Writes one geo_em per domain in namelist.wps, or none with STUB_GEOGRID_NONE
STUB_GEOGRID = f"""#!{sys.executable}
import os, pathlib, f90nml
if not os.environ.get("STUB_GEOGRID_NONE"):
    for number in range(1, f90nml.read("namelist.wps")["share"]["max_dom"] + 1):
        pathlib.Path(f"geo_em.d{{number:02d}}.nc").touch()
print("*** Successful completion of geogrid. ***")
"""


@pytest.fixture(autouse=True)
def restore_root_logger():
    """Put back the root logger, which the command configures."""
    root = logging.getLogger()
    level, handlers = root.level, list(root.handlers)
    yield
    root.handlers[:] = handlers
    root.setLevel(level)


@pytest.fixture
def spec_path(tmp_path):
    path = tmp_path / "au-test.yaml"
    path.write_text(yaml.safe_dump({"domains": [AU_TEST]}))
    return path


@pytest.fixture
def work_dir(tmp_path):
    return tmp_path / "work"


@pytest.fixture
def prepared(spec_path, work_dir):
    """A working folder `prepare` set up for au-test"""
    work_dir.mkdir()
    shutil.copyfile(spec_path, work_dir / SPEC_FILE)
    return work_dir


@pytest.fixture
def published_geo_em_path(openmethane_data):
    """au-test's published geo_em, made with USGS land use with lakes"""
    return openmethane_data / "domains" / "au-test" / "v1" / "geo_em.d01.nc"


@pytest.fixture
def usgs_lakes_geo_em(prepared, published_geo_em_path):
    """au-test's published geo_em in the working folder, with one cell's land made lake"""
    with xr.open_dataset(published_geo_em_path) as published:
        geo_em = published.load()
    landusef = geo_em["LANDUSEF"].to_numpy().copy()
    water = landusef[0, 15, 7, 7]
    landusef[0, :, 7, 7] = 0
    landusef[0, 15, 7, 7], landusef[0, 27, 7, 7] = water, 1 - water
    geo_em["LANDUSEF"] = (geo_em["LANDUSEF"].dims, landusef)
    path = prepared / "geo_em.d01.nc"
    geo_em.to_netcdf(path)
    return path


@pytest.fixture
def usgs_geo_em(prepared, published_geo_em_path):
    """au-test's published geo_em in the working folder, cut to USGS without lakes"""
    with xr.open_dataset(published_geo_em_path) as published:
        geo_em = published.load()
    geo_em = geo_em.isel(land_cat=slice(0, 24))
    geo_em.attrs |= {"NUM_LAND_CAT": np.int32(24), "ISLAKE": np.int32(-1)}
    path = prepared / "geo_em.d01.nc"
    geo_em.to_netcdf(path)
    return path


@pytest.fixture
def stub_wps(tmp_path, monkeypatch):
    """A WPS install whose geogrid.exe is a stub"""
    wps_dir = tmp_path / "wps"
    (wps_dir / "geogrid").mkdir(parents=True)
    (wps_dir / "geogrid" / "GEOGRID.TBL").write_text("name=LANDUSEF\n")
    exe = wps_dir / "geogrid.exe"
    exe.write_text(STUB_GEOGRID)
    exe.chmod(0o755)
    monkeypatch.delenv("STUB_GEOGRID_NONE", raising=False)
    return wps_dir


@pytest.fixture
def geog_data_path(tmp_path):
    path = tmp_path / "WPS_GEOG"
    path.mkdir()
    return path


def test_prepare_writes_the_geogrid_namelist_and_the_spec(spec_path, work_dir):
    prepare(spec_path, work_dir)

    namelist = f90nml.read(work_dir / "namelist.wps")
    assert list(namelist) == ["share", "geogrid"]
    assert namelist["share"]["max_dom"] == 1
    assert namelist["geogrid"]["e_we"] == 15
    assert namelist["geogrid"]["ref_x"] == -145.5
    assert namelist["geogrid"]["geog_data_res"] == "usgs_lakes+default"
    assert "geog_data_path" not in namelist["geogrid"]
    assert (work_dir / SPEC_FILE).read_text() == spec_path.read_text()


def test_prepare_writes_the_default_trim_into_the_spec(tmp_path, work_dir):
    spec_path = tmp_path / "au-test.yaml"
    entry = {key: value for key, value in AU_TEST.items() if key != "btrim"}
    spec_path.write_text(yaml.safe_dump({"domains": [entry]}))
    assert "btrim" not in yaml.safe_load(spec_path.read_text())["domains"][0]

    prepare(spec_path, work_dir)

    written = yaml.safe_load((work_dir / SPEC_FILE).read_text())
    assert written == {"domains": [entry | {"btrim": 5}]}


def test_prepare_warns_of_unsupported_land_use(tmp_path, work_dir, caplog):
    spec_path = tmp_path / "modis.yaml"
    spec_path.write_text(
        yaml.safe_dump({"domains": [AU_TEST | {"geog_data_res": "modis_30s_lake+default"}]})
    )

    prepare(spec_path, work_dir)

    assert [record.levelname for record in caplog.records if "modis" in record.message] == [
        "WARNING"
    ]


def test_prepare_refuses_a_working_folder_with_files(spec_path, work_dir):
    work_dir.mkdir()
    (work_dir / "geo_em.d01.nc").touch()

    with pytest.raises(CreateError, match="isn't empty"):
        prepare(spec_path, work_dir)


def test_prepare_writes_nothing_for_an_invalid_spec(tmp_path, work_dir):
    spec_path = tmp_path / "bad.yaml"
    spec_path.write_text(yaml.safe_dump({"domains": [AU_TEST | {"btrim": -1}]}))

    with pytest.raises(SpecError, match="must be 0 or more"):
        prepare(spec_path, work_dir)

    assert not work_dir.exists()


def test_geogrid_runs_with_the_geography_data_and_table(
    spec_path, work_dir, stub_wps, geog_data_path
):
    prepare(spec_path, work_dir)

    written = run_geogrid(work_dir, geog_data_path, stub_wps)

    assert written == [work_dir / "geo_em.d01.nc"]
    namelist = f90nml.read(work_dir / "namelist.wps")
    assert namelist["geogrid"]["geog_data_path"] == f"{geog_data_path}/"
    table = work_dir / "geogrid" / "GEOGRID.TBL"
    assert table.resolve() == stub_wps / "geogrid" / "GEOGRID.TBL"
    assert "Successful completion of geogrid" in (work_dir / "geogrid.log").read_text()


def test_geogrid_finds_wps_by_a_relative_path(
    spec_path, work_dir, stub_wps, geog_data_path, monkeypatch
):
    prepare(spec_path, work_dir)
    monkeypatch.chdir(stub_wps.parent)

    written = run_geogrid(work_dir, geog_data_path, stub_wps.relative_to(stub_wps.parent))

    assert written == [work_dir / "geo_em.d01.nc"]
    assert (work_dir / "geogrid" / "GEOGRID.TBL").is_file()


def test_geogrid_can_run_again(spec_path, work_dir, stub_wps, geog_data_path):
    prepare(spec_path, work_dir)
    run_geogrid(work_dir, geog_data_path, stub_wps)

    written = run_geogrid(work_dir, geog_data_path, stub_wps)

    assert written == [work_dir / "geo_em.d01.nc"]


def test_geogrid_fails_if_it_writes_no_geo_em(
    spec_path, work_dir, stub_wps, geog_data_path, monkeypatch
):
    prepare(spec_path, work_dir)
    monkeypatch.setenv("STUB_GEOGRID_NONE", "1")

    with pytest.raises(CreateError, match="geogrid wrote 0 geo_em files for 1 domains"):
        run_geogrid(work_dir, geog_data_path, stub_wps)


def test_geogrid_needs_a_prepared_folder(work_dir, stub_wps, geog_data_path):
    work_dir.mkdir()

    with pytest.raises(CreateError, match="run `create-domain prepare` first"):
        run_geogrid(work_dir, geog_data_path, stub_wps)


def test_geogrid_failing_raises(spec_path, work_dir, tmp_path, geog_data_path):
    prepare(spec_path, work_dir)
    wps_dir = tmp_path / "broken-wps"
    (wps_dir / "geogrid").mkdir(parents=True)
    (wps_dir / "geogrid" / "GEOGRID.TBL").touch()
    (wps_dir / "geogrid.exe").write_text("#!/bin/sh\nexit 3\n")
    (wps_dir / "geogrid.exe").chmod(0o755)

    with pytest.raises(ProgramFailed, match="exited with code 3"):
        run_geogrid(work_dir, geog_data_path, wps_dir)


def test_from_geogrid_writes_each_domain_as_published(prepared, usgs_lakes_geo_em, tmp_path):
    output_dir = tmp_path / "domains"

    written = from_geogrid(prepared, output_dir)

    domain_dir = output_dir / "au-test" / "v1"
    assert written == [domain_dir / "domain.au-test.nc"]
    assert sorted(path.name for path in domain_dir.iterdir()) == [
        SPEC_FILE,
        "domain.au-test.nc",
        "geo_em.au-test.nc",
    ]
    with xr.open_dataset(written[0]) as domain:
        assert domain.attrs["geo_em_sha256"] == file_sha256(domain_dir / "geo_em.au-test.nc")
        assert domain.attrs["domain_slug"] == "test"
        assert domain.attrs["btrim"] == 1
        assert domain["cell_name"].shape == (10, 10)


def test_from_geogrid_derives_land_and_water_from_land_use(prepared, usgs_lakes_geo_em, tmp_path):
    output_dir = tmp_path / "domains"

    [path] = from_geogrid(prepared, output_dir)

    with xr.open_dataset(usgs_lakes_geo_em) as geo_em, xr.open_dataset(path) as domain:
        # Trimmed by btrim + 1 on each side
        landusef = geo_em["LANDUSEF"].isel(Time=0, south_north=slice(2, -2), west_east=slice(2, -2))
        np.testing.assert_allclose(domain["land_area_fraction"], 1 - landusef.isel(land_cat=15))
        np.testing.assert_allclose(domain["inland_water_area_fraction"], landusef.isel(land_cat=27))
        assert domain["inland_water_area_fraction"].max() > 0
        assert "usgs_lakes+default" in domain["land_area_fraction"].attrs["source"]


def test_from_geogrid_writes_nothing_for_unsupported_land_use(prepared, usgs_geo_em, tmp_path):
    output_dir = tmp_path / "domains"

    with pytest.raises(LandUseError, match="USGS with 24 categories"):
        from_geogrid(prepared, output_dir)

    assert not output_dir.exists()


def test_from_geogrid_never_replaces_a_domain(prepared, usgs_lakes_geo_em, tmp_path):
    output_dir = tmp_path / "domains"
    (output_dir / "au-test" / "v1").mkdir(parents=True)
    (output_dir / "au-test" / "v1" / "domain.au-test.nc").write_text("published")

    with pytest.raises(CreateError, match="already holds files"):
        from_geogrid(prepared, output_dir)

    assert (output_dir / "au-test" / "v1" / "domain.au-test.nc").read_text() == "published"


def test_from_geogrid_needs_geogrids_output(prepared, tmp_path):
    with pytest.raises(CreateError, match=r"No geo_em\.d01\.nc"):
        from_geogrid(prepared, tmp_path / "domains")


def test_the_command_exits_2_for_an_invalid_spec(tmp_path, work_dir, capsys):
    spec_path = tmp_path / "bad.yaml"
    spec_path.write_text(textwrap.dedent("domains: [{name: x}]"))

    code = cli.main(["prepare", str(spec_path), str(work_dir)])

    assert code == 2
    assert "Domain x: `version` is required" in capsys.readouterr().err


def test_the_command_exits_1_when_a_step_fails(prepared, tmp_path):
    code = cli.main(["from-geogrid", str(prepared), str(tmp_path / "domains")])

    assert code == 1


def test_the_command_prepares_a_working_folder(spec_path, work_dir):
    code = cli.main(["prepare", str(spec_path), str(work_dir)])

    assert code == 0
    assert (work_dir / "namelist.wps").is_file()


def test_the_command_finds_wps_from_the_environment(
    spec_path, work_dir, stub_wps, geog_data_path, monkeypatch
):
    prepare(spec_path, work_dir)
    monkeypatch.setenv("WPS_INSTALL_DIR", str(stub_wps))

    code = cli.main(["geogrid", str(work_dir), "--geog-data-path", str(geog_data_path)])

    assert code == 0
    assert (work_dir / "geo_em.d01.nc").is_file()


def test_the_command_fetches_and_links_the_geography_the_spec_needs(
    spec_path, work_dir, stub_wps, stub_fetch, tmp_path, monkeypatch
):
    prepare(spec_path, work_dir)
    monkeypatch.setenv("WPS_INSTALL_DIR", str(stub_wps))
    cache = tmp_path / "geog"

    code = cli.main(["geogrid", str(work_dir), "--geog-cache", str(cache)])

    assert code == 0
    # au-test's spec uses usgs_lakes, an archive of its own, with the
    # high-resolution package for every other field
    assert [path for _, _, path in stub_fetch] == [cache / "high-res", cache / "usgs-lakes"]
    namelist = f90nml.read(work_dir / "namelist.wps")
    assert namelist["geogrid"]["geog_data_path"] == f"{work_dir.resolve() / 'geog'}/"
    assert (work_dir / "geog" / "landuse_30s_with_lakes").is_dir()
    assert (work_dir / "geo_em.d01.nc").is_file()


def test_the_command_never_downloads_into_a_geography_folder_given(
    spec_path, work_dir, stub_wps, stub_fetch, geog_data_path, monkeypatch
):
    prepare(spec_path, work_dir)
    (geog_data_path / "landuse_30s").mkdir()
    monkeypatch.setenv("WPS_INSTALL_DIR", str(stub_wps))
    assert sorted(path.name for path in geog_data_path.iterdir()) == ["landuse_30s"]

    code = cli.main(["geogrid", str(work_dir), "--geog-data-path", str(geog_data_path)])

    assert code == 0
    assert stub_fetch == []
    assert sorted(path.name for path in geog_data_path.iterdir()) == ["landuse_30s"]
    namelist = f90nml.read(work_dir / "namelist.wps")
    assert namelist["geogrid"]["geog_data_path"] == f"{geog_data_path}/"


def test_the_command_checks_the_working_folder_before_downloading(
    work_dir, stub_wps, stub_fetch, tmp_path, monkeypatch, capsys
):
    work_dir.mkdir()
    monkeypatch.setenv("WPS_INSTALL_DIR", str(stub_wps))

    code = cli.main(["geogrid", str(work_dir), "--geog-cache", str(tmp_path / "geog")])

    assert code == 1
    assert stub_fetch == []
    assert "run `create-domain prepare` first" in capsys.readouterr().err


def test_the_command_checks_wps_before_downloading(
    spec_path, work_dir, stub_fetch, tmp_path, monkeypatch, capsys
):
    prepare(spec_path, work_dir)
    monkeypatch.setenv("WPS_INSTALL_DIR", str(tmp_path / "no-wps"))

    code = cli.main(["geogrid", str(work_dir), "--geog-cache", str(tmp_path / "geog")])

    assert code == 1
    assert stub_fetch == []
    assert "WPS isn't installed in" in capsys.readouterr().err
