"""
Stage test of the forward run, `run_daily_step.py`, with stub programs in place
of the adjoint, on the `openmethane` bundle's prior and observations.

The emissions it writes are the adjoint contract test's input, and are compared
exactly with the bundle's recording of them. The simulated observations are
checked against the observations and the forward output the stub replays, and
compared exactly with the bundle's, which the daily run made.

At the prior the emission multipliers are 1 and the boundary offsets 0, so
the emissions and the ICON and BCON copies equal the files they're made from.
How the multipliers and boundary offsets are applied is tested in
tests/unit/fourdvar/transfunc/test_prepare_model.py.

The script reads its configuration when imported, so it runs as its own
process, as in production.
"""

# Runs our own script with fixed arguments
# ruff: noqa: S603
import shutil
import subprocess
import sys

import netCDF4
import numpy as np
import pytest
import xarray as xr

from openmethane.fourdvar.util.file_handle import load_list
from openmethane.util.compare import compare_netcdf, values_equal

PPM_TO_PPB = 1e3


def by_sounding(observations):
    """Observations keyed by time and position, so a missing one is named"""
    return {
        (obs["time"], obs["latitude_center"], obs["longitude_center"]): obs for obs in observations
    }


@pytest.fixture
def store(au_test_config, stub_programs, tmp_path, openmethane_data):
    """
    The daily run's store before the daily step: the prior in multiplier space
    and the day's observations, with the stub adjoint configured
    """
    store = tmp_path / "store"
    (store / "input").mkdir(parents=True)
    for name in ("prior.nc", "test_obs.pic.gz"):
        shutil.copy(openmethane_data / "daily-run" / "input" / name, store / "input")
    # make_template.py, which runs first, leaves this folder behind
    (store / "run-cmaq" / "emissions").mkdir(parents=True)
    day = openmethane_data / "cmaq" / "<YYYY-MM-DD>" / "d01"
    au_test_config(
        ICON_FILE=day / "ICON.d01.au-test_v1.CH4only.nc",
        BCON_FILE=day / "BCON.d01.au-test_v1.CH4only.nc",
    )
    (tmp_path / "work").mkdir()
    return store


def test_runs_the_model_on_the_priors_emissions(
    store, stub_programs, tmp_path, root_dir, openmethane_data
):
    # The prior's emission multipliers are all 1
    with netCDF4.Dataset(store / "input" / "prior.nc") as prior:
        assert np.all(prior["emis"]["CH4"][:] == 1.0)
    assert not (store / "run-cmaq" / "icon").exists()
    assert not (store / "run-cmaq" / "bcon").exists()
    assert not (store / "run-cmaq" / "emissions" / "emis.2022-12-07.nc").exists()

    subprocess.run(
        [sys.executable, root_dir / "scripts" / "fourdvar" / "run_daily_step.py"],
        cwd=tmp_path / "work",
        check=True,
    )

    # One forward run, on emissions made from the prior, from a copy of the
    # day's ICON and reading a copy of its BCON, which at the prior's offsets of
    # 0 equal the staged files
    (fwd,) = stub_programs()
    assert fwd["program"] == "ADJOINT_FWD"
    assert fwd["env"]["CTM_STDATE"] == "2022341"
    run_icon = store / "run-cmaq" / "icon" / "ICON.nc"
    run_bcon = store / "run-cmaq" / "bcon" / "BCON.20221207.nc"
    assert fwd["env"]["INIT_GASC_1"] == str(run_icon)
    assert fwd["env"]["BNDY_GASC_1"] == str(run_bcon)
    staged = openmethane_data / "cmaq" / "2022-12-07" / "d01"
    for run_file, staged_file in (
        (run_icon, staged / "ICON.d01.au-test_v1.CH4only.nc"),
        (run_bcon, staged / "BCON.d01.au-test_v1.CH4only.nc"),
    ):
        xr.testing.assert_equal(xr.load_dataset(run_file), xr.load_dataset(staged_file))
    emissions = store / "run-cmaq" / "emissions" / "emis.2022-12-07.nc"
    assert fwd["env"]["EMIS_1"] == str(emissions)

    # The emissions are the day's record scaled by the multipliers, which at the
    # prior leave it unchanged, attributes included
    record = openmethane_data / "templates" / "record" / "emis_record_2022-12-07.nc"
    assert compare_netcdf(emissions, record) == []

    # The emissions the adjoint contract test reads
    recorded = openmethane_data / "daily-run" / "run-cmaq" / "emissions" / emissions.name
    assert compare_netcdf(emissions, recorded) == []


def test_simulates_the_days_observations(
    store, tmp_path, root_dir, openmethane_data, compare_summary
):
    recording = openmethane_data / "daily-run"
    assert not (store / "simulobs.pic.gz").exists()

    subprocess.run(
        [sys.executable, root_dir / "scripts" / "fourdvar" / "run_daily_step.py"],
        cwd=tmp_path / "work",
        check=True,
    )

    # The simulated observations are the observations with a simulated value
    observed = load_list(store / "input" / "test_obs.pic.gz")
    simulated = load_list(store / "simulobs.pic.gz")
    # The domain is the observations', with the run's dates in place of theirs
    domain, observed_domain = dict(simulated[0]), dict(observed[0])
    for name in ("SDATE", "EDATE"):
        assert values_equal(domain.pop(name), np.int32(20221207))
        del observed_domain[name]
    assert [
        name
        for name in domain.keys() | observed_domain.keys()
        if not values_equal(domain.get(name), observed_domain.get(name))
    ] == [], "the domain differs from the observations'"
    made, expected = by_sounding(simulated[1:]), by_sounding(observed[1:])
    assert len(made) == len(simulated) - 1 == 165
    assert made.keys() == expected.keys(), "soundings differ from the observations'"
    assert {
        sounding: sorted(
            name
            for name in obs.keys() | expected[sounding].keys()
            if name != "value" and not values_equal(obs.get(name), expected[sounding].get(name))
        )
        for sounding, obs in made.items()
    } == {sounding: [] for sounding in made}, "fields differ from the observations', by sounding"

    # Each value is the observation's offset plus the weighted sum of the forward
    # run's concentrations (ppm) in the cells its light path crosses, in ppb,
    # summed in the obs operator's order so the result is exact
    with netCDF4.Dataset(recording / "run-cmaq" / "output" / "CONC.20221207.nc") as conc_file:
        conc = conc_file["CH4"][:]
    operator_values = {}
    for sounding, obs in expected.items():
        value = obs["offset_term"]
        for (_date, step, lay, row, col, _species), weight in obs["weight_grid"].items():
            value += PPM_TO_PPB * weight * conc[step, lay, row, col]
        operator_values[sounding] = value
    assert {sounding: obs["value"] for sounding, obs in made.items()} == operator_values

    compare_summary(
        {
            "simulated_observations_summary": xr.Dataset(
                {"value": ("obs", [obs["value"] for obs in simulated[1:]])}
            )
        }
    )

    # The daily run's simulated observations
    recorded = load_list(recording / "simulobs.pic.gz")
    assert values_equal(simulated[0], recorded[0]), "the domain differs from the daily run's"
    recorded_by_sounding = by_sounding(recorded[1:])
    assert {
        "missing": sorted(recorded_by_sounding.keys() - made.keys()),
        "extra": sorted(made.keys() - recorded_by_sounding.keys()),
        "differ": sorted(
            sounding
            for sounding in made.keys() & recorded_by_sounding.keys()
            if not values_equal(made[sounding], recorded_by_sounding[sounding])
        ),
    } == {"missing": [], "extra": [], "differ": []}, (
        "simulated observations differ from the daily run's, by sounding"
    )
