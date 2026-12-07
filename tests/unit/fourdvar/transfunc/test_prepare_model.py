"""
prepare_model writes the emissions and BCON CMAQ reads: the day's emissions
record scaled by the multipliers, and the staged BCON plus the offsets.
"""

import pathlib
import shutil

import netCDF4
import numpy as np
import pytest

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.transfunc.prepare_model import prepare_model


def test_prepare_model_adds_the_boundary_offsets_to_the_staged_bcon(
    daily_run_prior, openmethane_data
):
    day = date_defn.start_date
    run_bcon = pathlib.Path(dt.replace_date(cmaq_config.bcon_run_file, day))
    staged_bcon = (
        openmethane_data / "cmaq" / "2022-12-07" / "d01" / "BCON.d01.au-test_v1.CH4only.nc"
    )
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


def test_prepare_model_scales_the_days_emissions_record_by_the_multipliers(
    daily_run_prior, openmethane_data
):
    day = date_defn.start_date
    run_emis = pathlib.Path(dt.replace_date(cmaq_config.emis_file, day))
    record = openmethane_data / "templates" / "record" / "emis_record_2022-12-07.nc"
    # a different multiplier in every cell of the single emissions day
    multipliers = np.linspace(0.5, 2.0, daily_run_prior.nrows * daily_run_prior.ncols)
    multipliers = multipliers.reshape(1, 1, daily_run_prior.nrows, daily_run_prior.ncols)
    daily_run_prior.emis["CH4"] = multipliers.astype(np.float32)
    with netCDF4.Dataset(record) as nc:
        recorded = nc["CH4"][:]
        recorded_tflag = nc["TFLAG"][:]
    assert np.any(recorded[:, 0])
    # make_template.py, which runs first, leaves the emissions folder behind
    run_emis.parent.mkdir(parents=True)
    assert not run_emis.exists()

    prepare_model(daily_run_prior)

    # every hour and layer of each cell scaled by the cell's multiplier, in the
    # record's single precision
    with netCDF4.Dataset(run_emis) as nc:
        assert nc["CH4"].dtype == np.float32
        np.testing.assert_array_equal(nc["CH4"][:], recorded * multipliers.astype(np.float32))
        np.testing.assert_array_equal(nc["TFLAG"][:], recorded_tflag)
    with netCDF4.Dataset(record) as nc:
        np.testing.assert_array_equal(nc["CH4"][:], recorded)


def test_a_domain_mean_prior_gives_cmaq_the_records_emissions(
    daily_run_prior, au_test_config, openmethane_data, tmp_path, monkeypatch
):
    """
    With EMIS_BASIS=domain_mean the prior multipliers times the basis are the
    records, so CMAQ's emissions at the prior are unchanged, and a cell whose
    record is zero gets a basis it can be scaled from
    """
    from scripts.cmaq_preprocess.make_prior import make_prior  # noqa: PLC0415

    from openmethane.fourdvar.datadef import PhysicalData  # noqa: PLC0415
    from openmethane.fourdvar.params import template_defn  # noqa: PLC0415

    au_test_config(EMIS_BASIS="domain_mean")
    day = date_defn.start_date
    # a copy of the day's record with its first row zeroed, as the bundle's has
    # no zero cell; the basis files are kept out of the bundle too
    record = tmp_path / "record" / "emis_record_2022-12-07.nc"
    record.parent.mkdir()
    shutil.copy(openmethane_data / "templates" / "record" / record.name, record)
    with netCDF4.Dataset(record, "a") as nc:
        nc["CH4"][:, :, 0, :] = 0.0
        recorded = nc["CH4"][:].astype(float)
    basis_template = str(tmp_path / "basis" / "emis_basis_<YYYY-MM-DD>.nc")
    monkeypatch.setattr(template_defn, "emis_basis", basis_template)
    prior_file = tmp_path / "input" / "prior.nc"
    make_prior(
        save_path=str(prior_file), emis_template=str(record.parent / "emis_record_<YYYY-MM-DD>.nc")
    )
    prior = PhysicalData.from_file(str(prior_file))
    run_emis = pathlib.Path(dt.replace_date(cmaq_config.emis_file, day))
    run_emis.parent.mkdir(parents=True)

    prepare_model(prior)

    with netCDF4.Dataset(run_emis) as nc:
        written = nc["CH4"][:].astype(float)
    np.testing.assert_allclose(written, recorded, rtol=1e-6, atol=0)
    with netCDF4.Dataset(dt.replace_date(basis_template, day)) as nc:
        basis = nc["CH4"][:].astype(float)
    # the zeroed row has prior multipliers of 0 on a basis of the domain mean,
    # with the floored uncertainty
    np.testing.assert_array_equal(prior.emis["CH4"][0, 0, 0], 0)
    np.testing.assert_allclose(basis[:, 0, 0], recorded[:, 0].mean())
    np.testing.assert_allclose(prior.emis_unc["CH4"][0, 0, 0], 0.6 * 0.1)

    # a prior made for one basis is refused under the other
    au_test_config(EMIS_BASIS="prior")
    with pytest.raises(ValueError, match="EMIS_BASIS=domain_mean"):
        PhysicalData.from_file(str(prior_file))
