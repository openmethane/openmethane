import datetime
import pathlib

import netCDF4
import pytest
from tests.domain_files import AU_TEST, AUST10KM, write_domain_file

from openmethane.wrf.config import WrfConfig, WrfConfigError
from openmethane.wrf.install import WrfInstall


@pytest.fixture
def domain_file(tmp_path) -> pathlib.Path:
    return write_domain_file(tmp_path / "domain", AUST10KM)


@pytest.fixture
def production_env(domain_file) -> dict[str, str]:
    """What the production WRF job and the openmethane image set."""
    return {
        "START_DATE": "2022-12-07",
        "DOMAIN_FILE": str(domain_file),
        "STORE_PATH": "/store",
        "CHK_PATH": "/chk",
        "FNL_CACHE_PATH": "/cache/fnl",
        "WRF_INSTALL_DIR": "/install/wrf",
        "WPS_INSTALL_DIR": "/install/wps",
        "FORCE_WRF": "false",
        "NCPUS": "32",
    }


def test_reads_the_production_job_environment(production_env, domain_file):
    config = WrfConfig.from_env(production_env)

    assert config.start_date == datetime.date(2022, 12, 7)
    assert config.end_date == datetime.date(2022, 12, 7)
    assert [domain.geometry for domain in config.domains] == [AUST10KM]
    assert config.domain_files == {"aust10km": domain_file}
    assert config.output_path == pathlib.Path("/store/wrf/aust10km")
    assert config.scratch_path == pathlib.Path("/chk/wrf/aust10km")
    assert config.met_em_cache_path == pathlib.Path("/chk/wrf/aust10km/metem")
    assert config.fnl_cache_path == pathlib.Path("/cache/fnl")
    assert (config.num_hours_spin_up, config.num_hours_per_run) == (12, 24)
    assert config.mpi_ranks == 32
    assert config.force is False
    assert config.install == WrfInstall(wrf_dir="/install/wrf", wps_dir="/install/wps")


def test_options_default_as_run_wrf_did(production_env):
    env = {
        name: value for name, value in production_env.items() if name not in ("FORCE_WRF", "NCPUS")
    }

    config = WrfConfig.from_env(env)

    assert config.mpi_ranks is None
    assert config.force is False


def test_caches_default_to_the_scratch_folder(production_env):
    env = {
        name: value
        for name, value in production_env.items()
        if name not in ("FNL_CACHE_PATH", "MET_EM_CACHE_PATH")
    }

    config = WrfConfig.from_env(env)

    assert config.fnl_cache_path == pathlib.Path("/chk/wrf/aust10km/fnl")
    assert config.met_em_cache_path == pathlib.Path("/chk/wrf/aust10km/metem")


def test_the_met_em_cache_path_can_be_overridden(production_env):
    env = production_env | {"MET_EM_CACHE_PATH": "/cache/metem"}

    config = WrfConfig.from_env(env)

    assert config.met_em_cache_path == pathlib.Path("/cache/metem")


@pytest.mark.parametrize(
    "value, expected",
    (
        ("true", True),
        ("TRUE", True),
        ("false", False),
        ("", False),
    ),
)
def test_force_wrf(value, expected, production_env):
    config = WrfConfig.from_env(production_env | {"FORCE_WRF": value})

    assert config.force is expected


def test_end_date_is_ignored_and_one_day_is_run(production_env):
    config = WrfConfig.from_env(production_env | {"END_DATE": "2022-12-31"})

    assert config.end_date == datetime.date(2022, 12, 7)


def test_every_problem_is_reported_at_once(production_env, tmp_path):
    env = production_env | {
        "START_DATE": "07/12/2022",
        "DOMAIN_FILE": str(tmp_path / "domain.nowhere.nc"),
        "FORCE_WRF": "yes",
        "NCPUS": "lots",
    }

    with pytest.raises(WrfConfigError) as raised:
        WrfConfig.from_env(env)

    assert raised.value.problems == [
        "START_DATE must be a date as YYYY-MM-DD, got '07/12/2022'",
        f"DOMAIN_FILE {tmp_path / 'domain.nowhere.nc'} doesn't exist",
        "FORCE_WRF must be true or false, got 'yes'",
        "NCPUS must be a positive whole number, got 'lots'",
    ]


def test_a_domain_file_with_no_geometry_is_an_error(production_env, tmp_path):
    old = tmp_path / "domain.old.nc"
    with netCDF4.Dataset(old, "w") as ds:
        ds.setncattr("domain_name", "old")

    with pytest.raises(WrfConfigError, match="predates domain format version 1"):
        WrfConfig.from_env(production_env | {"DOMAIN_FILE": str(old)})


def test_a_domain_file_that_isnt_netcdf_is_an_error(production_env, tmp_path):
    broken = tmp_path / "domain.broken.nc"
    broken.write_text("not netCDF")

    with pytest.raises(WrfConfigError, match="can't be read"):
        WrfConfig.from_env(production_env | {"DOMAIN_FILE": str(broken)})


def test_the_geo_em_must_be_beside_the_domain_file(production_env, domain_file):
    (domain_file.parent / "geo_em.aust10km.nc").unlink()

    with pytest.raises(WrfConfigError, match=r"geo_em\.aust10km\.nc isn't beside DOMAIN_FILE"):
        WrfConfig.from_env(production_env)


def test_the_domain_name_comes_from_the_domain_file(production_env, tmp_path):
    au_test = write_domain_file(tmp_path / "elsewhere", AU_TEST)

    config = WrfConfig.from_env(production_env | {"DOMAIN_FILE": str(au_test)})

    assert config.output_path == pathlib.Path("/store/wrf/au-test")
    assert config.scratch_path == pathlib.Path("/chk/wrf/au-test")


def test_missing_required_variables_are_named():
    with pytest.raises(WrfConfigError) as raised:
        WrfConfig.from_env({})

    assert raised.value.problems == [
        "START_DATE is required",
        "DOMAIN_FILE is required",
        "STORE_PATH is required",
        "CHK_PATH is required",
        "WRF_INSTALL_DIR is required",
        "WPS_INSTALL_DIR is required",
    ]


def test_relative_paths_are_made_absolute(monkeypatch, tmp_path, production_env):
    monkeypatch.chdir(tmp_path)
    env = production_env | {"STORE_PATH": "store", "CHK_PATH": "chk", "FNL_CACHE_PATH": "fnl"}

    config = WrfConfig.from_env(env)

    assert config.output_path == tmp_path / "store" / "wrf" / "aust10km"
    assert config.scratch_path == tmp_path / "chk" / "wrf" / "aust10km"
    assert config.met_em_cache_path == tmp_path / "chk" / "wrf" / "aust10km" / "metem"
    assert config.fnl_cache_path == tmp_path / "fnl"


@pytest.mark.parametrize("store, chk", (("/data", "/data"), ("/data", "/data/wrf/aust10km/x")))
def test_scratch_and_output_must_be_separate(store, chk, production_env):
    with pytest.raises(WrfConfigError, match="CHK_PATH and STORE_PATH must be separate"):
        WrfConfig.from_env(production_env | {"STORE_PATH": store, "CHK_PATH": chk})


def test_ncpus_must_be_positive(production_env):
    with pytest.raises(WrfConfigError, match="NCPUS must be a positive whole number, got '0'"):
        WrfConfig.from_env(production_env | {"NCPUS": "0"})
