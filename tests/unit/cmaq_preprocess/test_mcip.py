"""Tests for the checks run_mcip makes on WRF output before running MCIP."""

import datetime
import pathlib

import netCDF4
import pytest

from openmethane.cmaq_preprocess.mcip import (
    HybridLevelsError,
    MissingWrfOutputError,
    run_mcip,
    to_wrf_filename,
)
from openmethane.cmaq_preprocess.read_config_cmaq import Domain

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
