"""
calc_forcing writes the adjoint's forcing from the weighted residual of the
observations, on the `openmethane` bundle's observations and the daily run's
simulated observations.

The forcing is the adjoint contract test's other input, besides the emissions,
and is compared exactly with the bundle's recording of it, which
tests/test-data/record_gradient.py made from the same residual.
"""

import pathlib

import netCDF4
import numpy as np
import xarray as xr

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.datadef import ObservationData
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.transfunc.calc_forcing import calc_forcing
from openmethane.fourdvar.util import cmaq_io_files
from openmethane.fourdvar.util.file_handle import load_list
from openmethane.util.compare import compare_netcdf

PPM_TO_PPB = 1e3


def by_sounding(observations):
    """Observations keyed by time and position, so a missing one is named"""
    return {
        (obs["time"], obs["latitude_center"], obs["longitude_center"]): obs for obs in observations
    }


def test_calc_forcing_spreads_the_weighted_residual_over_each_light_path(
    au_test_config, openmethane_data, monkeypatch, compare_summary
):
    au_test_config()
    # the file paths of the run are built once and kept
    monkeypatch.setattr(cmaq_io_files, "all_files", {})
    monkeypatch.setattr(cmaq_io_files, "firsttime", True)
    recording = openmethane_data / "daily-run"
    observed = ObservationData.from_file(recording / "input" / "test_obs.pic.gz")
    observations = load_list(recording / "input" / "test_obs.pic.gz")[1:]
    simulations = by_sounding(load_list(recording / "simulobs.pic.gz")[1:])
    simulated_values = [simulations[s]["value"] for s in by_sounding(observations)]
    assert len(simulated_values) == len(observed.value) == 165, (
        "soundings aren't unique by time and position, or some fell outside the run's dates"
    )
    residual = ObservationData.get_residual(observed, ObservationData(simulated_values))
    weighted_residual = ObservationData.error_weight(residual)
    force_file = pathlib.Path(dt.replace_date(cmaq_config.force_file, date_defn.start_date))
    # make_template.py, which runs first, leaves the forcing folder behind
    force_file.parent.mkdir(parents=True)
    assert not force_file.exists()

    calc_forcing(weighted_residual)

    # Each sounding adds its simulated minus observed value, over its
    # uncertainty squared, to the cells its light path crosses, in proportion
    # to their weights, in ppb per ppm
    with netCDF4.Dataset(openmethane_data / "templates" / "force_template.nc") as nc:
        expected = np.zeros(nc["CH4"].shape)
    for obs, simulated in zip(observations, simulated_values):
        weighted = (simulated - obs["value"]) / obs["uncertainty"] ** 2
        for (_date, step, lay, row, col, _species), weight in obs["weight_grid"].items():
            expected[step, lay, row, col] += PPM_TO_PPB * weighted * weight
    with netCDF4.Dataset(force_file) as nc:
        written = nc["CH4"][:]
    assert np.count_nonzero(expected) > 0, "the expected forcing is all zero, so proves nothing"
    np.testing.assert_array_equal(written, expected.astype(np.float32))
    compare_summary(
        {"forcing_summary": xr.Dataset({"CH4": (("step", "lay", "row", "col"), written)})}
    )

    # The forcing the adjoint contract test reads
    recorded = recording / "run-cmaq" / "force" / force_file.name
    assert compare_netcdf(force_file, recorded) == []
