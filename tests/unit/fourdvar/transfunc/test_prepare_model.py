"""prepare_model writes the BCON CMAQ reads: the staged BCON plus the offsets."""

import pathlib

import netCDF4
import numpy as np

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.transfunc.prepare_model import prepare_model


def test_prepare_model_adds_the_boundary_offsets_to_the_staged_bcon(
    daily_run_prior, daily_run_data
):
    day = date_defn.start_date
    run_bcon = pathlib.Path(dt.replace_date(cmaq_config.bcon_run_file, day))
    staged_bcon = daily_run_data / "cmaq" / "2022-12-07" / "d01" / "BCON.d01.au-test_v1.CH4only.nc"
    region_map = daily_run_prior.bcon_region_map
    # a different offset in every region of the single control step
    offsets = 0.001 * np.arange(1, daily_run_prior.bcon_region + 1, dtype=float)
    daily_run_prior.bcon["CH4"] = offsets[np.newaxis, :]
    with netCDF4.Dataset(staged_bcon) as nc:
        staged = nc["CH4"][:].astype(float)
    # each cell gets its region's offset, and the corners, in no region, none
    expected_offset = np.where(region_map >= 0, offsets[region_map], 0.0)
    # make_template.py, which runs first, leaves the emissions folder behind
    pathlib.Path(dt.replace_date(cmaq_config.emis_file, day)).parent.mkdir(parents=True)
    assert not run_bcon.exists()

    prepare_model(daily_run_prior)

    with netCDF4.Dataset(run_bcon) as nc:
        written = nc["CH4"][:].astype(float)
    assert written.shape == staged.shape
    np.testing.assert_allclose(written, staged + expected_offset[np.newaxis], rtol=0, atol=1e-6)
    with netCDF4.Dataset(staged_bcon) as nc:
        np.testing.assert_array_equal(nc["CH4"][:], staged.astype(np.float32))
