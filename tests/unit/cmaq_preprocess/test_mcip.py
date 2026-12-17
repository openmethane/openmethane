"""Tests for the trim MCIP is given, and the checks run_mcip makes on WRF output."""

import datetime
import pathlib

import attrs
import netCDF4
import pytest
from tests.domain_files import AU_TEST, write_domain_file

from openmethane.cmaq_preprocess.mcip import (
    HybridLevelsError,
    MissingWrfOutputError,
    resolve_boundary_trim,
    run_mcip,
    to_wrf_filename,
)
from openmethane.cmaq_preprocess.read_config_cmaq import (
    CMAQConfig,
    Domain,
    load_config_from_env,
)

DOMAIN = Domain(1, "au-test", "v1", "LamCon_34S_150E", "au-test_v1")
DAY = datetime.date(2022, 12, 7)
NEXT_DAY = datetime.date(2022, 12, 8)


@pytest.fixture
def wrf_dir(tmp_path) -> pathlib.Path:
    """
    Two days of WRF output, 26 hourly files each on sigma levels, from 23Z the
    day before, with no data in them.
    """
    wrf_dir = tmp_path / "wrf"
    for day in (DAY, NEXT_DAY):
        day_dir = wrf_dir / day.strftime("%Y%m%d00")
        day_dir.mkdir(parents=True)
        start = datetime.datetime(day.year, day.month, day.day) - datetime.timedelta(hours=1)
        for hour in range(26):
            path = day_dir / to_wrf_filename(DOMAIN.id, start + datetime.timedelta(hours=hour))
            with netCDF4.Dataset(path, "w") as ds:
                ds.HYBRID_OPT = 0
    return wrf_dir


@pytest.fixture
def old_domain_file(tmp_path) -> pathlib.Path:
    """A domain file with no btrim, as openmethane-prior's create_prior_domain.py writes"""
    path = tmp_path / "domain.au-test.nc"
    with netCDF4.Dataset(path, "w") as ds:
        ds.setncatts({"domain_name": "au-test", "domain_version": "v1"})
    return path


@pytest.fixture
def cmaq_config(au_test_config) -> CMAQConfig:
    """The au-test configuration, to set `domain_file` and `boundary_trim` on"""
    au_test_config()
    return load_config_from_env()


def test_trim_comes_from_the_domain_file(cmaq_config, tmp_path, caplog):
    config = attrs.evolve(
        cmaq_config,
        domain_file=write_domain_file(tmp_path / "domain", AU_TEST, btrim=2),
        boundary_trim=None,
    )

    trim = resolve_boundary_trim(config)

    assert trim == 2
    assert not caplog.records


def test_boundary_trim_may_repeat_the_domain_files_trim(cmaq_config, tmp_path, caplog):
    config = attrs.evolve(
        cmaq_config,
        domain_file=write_domain_file(tmp_path / "domain", AU_TEST, btrim=2),
        boundary_trim=2,
    )

    trim = resolve_boundary_trim(config)

    assert trim == 2
    assert not caplog.records


def test_stops_if_boundary_trim_differs_from_the_domain_file(cmaq_config, tmp_path):
    config = attrs.evolve(
        cmaq_config,
        domain_file=write_domain_file(tmp_path / "domain", AU_TEST, btrim=2),
        boundary_trim=5,
    )

    with pytest.raises(ValueError, match=r"BOUNDARY_TRIM \(5\) differs from the btrim \(2\)"):
        resolve_boundary_trim(config)


def test_falls_back_to_boundary_trim_with_a_warning(cmaq_config, old_domain_file, caplog):
    config = attrs.evolve(cmaq_config, domain_file=old_domain_file, boundary_trim=3)

    trim = resolve_boundary_trim(config)

    assert trim == 3
    assert f"Domain file {old_domain_file} has no btrim attribute" in caplog.text


def test_falls_back_to_5_with_a_warning(cmaq_config, old_domain_file, caplog):
    config = attrs.evolve(cmaq_config, domain_file=old_domain_file, boundary_trim=None)

    trim = resolve_boundary_trim(config)

    assert trim == 5
    assert f"Domain file {old_domain_file} has no btrim attribute" in caplog.text


def test_falls_back_to_boundary_trim_without_a_domain_file(cmaq_config):
    config = attrs.evolve(cmaq_config, domain_file=None, boundary_trim=3)

    trim = resolve_boundary_trim(config)

    assert trim == 3


def test_falls_back_to_5_without_a_domain_file(cmaq_config):
    config = attrs.evolve(cmaq_config, domain_file=None, boundary_trim=None)

    trim = resolve_boundary_trim(config)

    assert trim == 5


@pytest.fixture
def mcip_run_path(tmp_path) -> pathlib.Path:
    """A stand-in for run.mcip that leaves a file named `ran` beside itself."""
    path = tmp_path / "run.mcip"
    path.write_text(f'#!/bin/sh\ntouch "{tmp_path}/ran"\necho "NORMAL TERMINATION"\n')
    path.chmod(0o755)
    return path


def test_runs_mcip_on_sigma_level_wrf_output(tmp_path, wrf_dir, mcip_run_path):
    assert not (tmp_path / "ran").exists()

    run_mcip(
        dates=[DAY],
        domain=DOMAIN,
        met_dir=tmp_path / "mcip",
        wrf_dir=wrf_dir,
        geo_dir=tmp_path / "geo",
        mcip_bin_dir=tmp_path / "bin",
        mcip_run_path=mcip_run_path,
        boundary_trim=1,
        compress_output=False,
    )

    assert (tmp_path / "ran").exists()


def test_stops_before_mcip_on_hybrid_level_wrf_output(tmp_path, wrf_dir, mcip_run_path):
    # One hour of the day on hybrid levels, as WRF 4 writes by default
    hybrid_file = wrf_dir / "2022120700" / "WRFOUT_d01_2022-12-07T1300Z.nc"
    with netCDF4.Dataset(hybrid_file, "a") as ds:
        ds.HYBRID_OPT = 2

    with pytest.raises(HybridLevelsError, match=r"WRFOUT_d01_2022-12-07T1300Z\.nc.*HYBRID_OPT = 2"):
        run_mcip(
            dates=[DAY],
            domain=DOMAIN,
            met_dir=tmp_path / "mcip",
            wrf_dir=wrf_dir,
            geo_dir=tmp_path / "geo",
            mcip_bin_dir=tmp_path / "bin",
            mcip_run_path=mcip_run_path,
            boundary_trim=1,
            compress_output=False,
        )

    assert not (tmp_path / "ran").exists()


def test_stops_before_mcip_on_any_day_when_a_later_day_is_on_hybrid_levels(
    tmp_path, wrf_dir, mcip_run_path
):
    hybrid_file = wrf_dir / "2022120800" / "WRFOUT_d01_2022-12-08T0600Z.nc"
    with netCDF4.Dataset(hybrid_file, "a") as ds:
        ds.HYBRID_OPT = 2

    with pytest.raises(HybridLevelsError, match=r"WRFOUT_d01_2022-12-08T0600Z\.nc"):
        run_mcip(
            dates=[DAY, NEXT_DAY],
            domain=DOMAIN,
            met_dir=tmp_path / "mcip",
            wrf_dir=wrf_dir,
            geo_dir=tmp_path / "geo",
            mcip_bin_dir=tmp_path / "bin",
            mcip_run_path=mcip_run_path,
            boundary_trim=1,
            compress_output=False,
        )

    assert not (tmp_path / "ran").exists()


def test_stops_before_mcip_on_wrf_output_without_the_lead_in_hour(tmp_path, wrf_dir, mcip_run_path):
    # Output published before the WRF step kept 23Z the day before
    lead_in_file = wrf_dir / "2022120700" / "WRFOUT_d01_2022-12-06T2300Z.nc"
    lead_in_file.unlink()
    assert not (tmp_path / "ran").exists()

    with pytest.raises(
        MissingWrfOutputError, match=r"2022-12-06T2300Z\.nc not found.*wrf run --force"
    ):
        run_mcip(
            dates=[DAY],
            domain=DOMAIN,
            met_dir=tmp_path / "mcip",
            wrf_dir=wrf_dir,
            geo_dir=tmp_path / "geo",
            mcip_bin_dir=tmp_path / "bin",
            mcip_run_path=mcip_run_path,
            boundary_trim=1,
            compress_output=False,
        )

    assert not (tmp_path / "ran").exists()
