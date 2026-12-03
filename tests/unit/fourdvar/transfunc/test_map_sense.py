"""map_sense on the `openmethane` bundle's recorded gradient evaluation.

Checks that the gradient of each unknown is read from the right adjoint output:
the boundary offsets from ADJ_LGRID_BC, and the initial condition offset from
ADJ_LGRID and the forcing at the initial time.
"""

import pathlib
import shutil
import sys

import netCDF4
import numpy as np

import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar.datadef import SensitivityData
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.transfunc.map_sense import map_sense


def test_map_sense_reads_the_offsets_gradient_from_the_adjoint_output(
    daily_run_prior, openmethane_data, monkeypatch
):
    # each day's unit conversion is cached from the previous configuration
    # (the transfunc package exports the function under the module's name)
    monkeypatch.setattr(
        sys.modules["openmethane.fourdvar.transfunc.map_sense"], "unit_convert_emis", None
    )
    day = date_defn.start_date
    recorded = openmethane_data / "daily-run" / "run-cmaq"
    for setting in ("conc_sense_file", "emis_sense_file", "bcon_sense_file"):
        path = pathlib.Path(dt.replace_date(getattr(cmaq_config, setting), day))
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(recorded / "output" / path.name, path)
    with netCDF4.Dataset(recorded / "output" / "BC.LGRID.bwd_CH4only.20221207.nc") as nc:
        bcon_sense = nc["CH4"][:].astype(float)
    with netCDF4.Dataset(recorded / "output" / "LGRID.bwd_CH4only.20221207.nc") as nc:
        conc_sense = nc["CH4"][0].astype(float)
    with netCDF4.Dataset(recorded / "force" / "ADJ_FORCE.20221207.nc") as nc:
        force = nc["CH4"][0].astype(float)
    region_map = daily_run_prior.bcon_region_map
    # the one-day run has a single boundary control step, so every record is in it
    assert daily_run_prior.nstep_bcon == 1
    expected_bcon = np.array(
        [bcon_sense[:, region_map == region].sum() for region in range(daily_run_prior.bcon_region)]
    )
    sensitivity = SensitivityData()

    gradient = map_sense(sensitivity)

    np.testing.assert_allclose(gradient.bcon["CH4"], expected_bcon[np.newaxis, :], rtol=1e-6)
    # the regions on inflow faces have a gradient
    assert np.count_nonzero(gradient.bcon["CH4"]) > 0
    np.testing.assert_allclose(gradient.icon["CH4"], conc_sense.sum() + force.sum(), rtol=1e-6)


def test_the_domain_mean_gradient_scales_the_records_gradient(
    daily_run_prior, au_test_config, openmethane_data, tmp_path, monkeypatch
):
    """
    E = x * record = x' * basis, with x = x' * record / basis, so the emissions
    gradient on the domain-mean basis times the prior multiplier x' is the
    gradient on the records
    """
    from scripts.cmaq_preprocess.make_prior import make_prior  # noqa: PLC0415

    from openmethane.fourdvar.params import template_defn  # noqa: PLC0415

    module = sys.modules["openmethane.fourdvar.transfunc.map_sense"]
    day = date_defn.start_date
    recorded = openmethane_data / "daily-run" / "run-cmaq"
    for setting in ("conc_sense_file", "emis_sense_file", "bcon_sense_file"):
        path = pathlib.Path(dt.replace_date(getattr(cmaq_config, setting), day))
        path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(recorded / "output" / path.name, path)
    monkeypatch.setattr(module, "unit_convert_emis", None)
    on_records = map_sense(SensitivityData()).emis["CH4"]

    au_test_config(EMIS_BASIS="domain_mean")
    basis_template = str(tmp_path / "basis" / "emis_basis_<YYYY-MM-DD>.nc")
    monkeypatch.setattr(template_defn, "emis_basis", basis_template)
    prior_file = tmp_path / "input" / "prior.nc"
    make_prior(save_path=str(prior_file), emis_template=template_defn.emis)
    with netCDF4.Dataset(prior_file) as nc:
        x_prior = nc["emis"]["CH4"][:].astype(float)
    monkeypatch.setattr(module, "unit_convert_emis", None)

    on_basis = map_sense(SensitivityData()).emis["CH4"]

    assert np.count_nonzero(on_records) > 0
    np.testing.assert_allclose(on_basis * x_prior, on_records, rtol=1e-5)
