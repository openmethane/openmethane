import datetime
import logging
import shutil

import netCDF4
import numpy as np
import pytest

import openmethane.fourdvar.util.file_handle as fh
from openmethane.fourdvar.datadef.observation_data import (
    OBS_OPERATOR_VERSION,
    ObservationData,
    load_observations_from_file,
)
from openmethane.fourdvar.util.file_handle import load_list
from openmethane.obs_preprocess.obsESA_defn import (
    DEFAULT_MODEL_UNCERTAINTY,
    PRECISION_INFLATION,
)


@pytest.mark.parametrize(
    "fname",
    ["test_obs_2022-12-08.pic.gz", "test_obs_2022-*-08.*", "test_obs_2022-*"],
)
def test_load_observations_from_file(openmethane_data, fname):
    obs = load_observations_from_file(
        openmethane_data / "obs" / fname,
        start_date=datetime.date(2022, 12, 8),
        end_date=datetime.date(2022, 12, 8),
    )
    assert obs.domain["SDATE"] == 20221208
    assert obs.domain["EDATE"] == 20221208
    assert obs.domain["TSTEP"] == 10000

    assert len(obs.observations) == 73
    obs_0 = obs.observations[0]

    assert isinstance(obs_0, dict)
    assert obs_0["qa_value"] == 1.0
    expected_keys = [
        "aerosol_aod_SWIR",
        "ch4_column_precision",
        "latitude_center",
        "latitude_corners",
        "lite_coord",
        "longitude_center",
        "longitude_corners",
        "model_coverage",
        "model_vis",
        "obs_kernel",
        "offset_term",
        "prior_profile",
        "qa_value",
        "sat_pressure_weight",
        "surface_albedo_SWIR",
        "time",
        "type",
        "uncertainty",
        "value",
        "weight_grid",
    ]
    assert sorted(obs_0.keys()) == expected_keys


def test_load_observations_from_multiple_files(openmethane_data):
    obs = load_observations_from_file(
        openmethane_data / "obs" / "test_obs_2022-12-*.pic.gz",
        start_date=datetime.date(2022, 12, 7),
        end_date=datetime.date(2022, 12, 8),
    )
    # Note that the end date is 2022-12-07, not 2022-12-08
    assert obs.domain["SDATE"] == 20221207
    assert obs.domain["EDATE"] == 20221208
    assert obs.domain["TSTEP"] == 10000

    assert len(obs.observations) == 238


def test_observation_data(openmethane_data, au_test_config):
    obs = ObservationData.from_file(openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz")
    obs.assert_params()

    assert obs.length == 165
    assert len(obs.offset_term) == obs.length
    assert len(obs.weight_grid) == obs.length


def test_observation_data_column_operator(openmethane_data, au_test_config):
    """The stored weights and offset must describe the full column operator."""

    obs = ObservationData.from_file(openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz")

    for i in range(obs.length):
        meta = obs.misc_meta[i]
        avker = np.asarray(meta["obs_kernel"])
        pressure_weight = np.asarray(meta["sat_pressure_weight"])
        coverage = np.asarray(meta["model_coverage"])

        # the layer weights are each retrieval layer's share of the dry-air
        # column, which TROPOMI layers of equal pressure thickness do not share
        # equally
        assert pressure_weight.sum() == pytest.approx(1.0)
        assert not np.allclose(pressure_weight, 1.0 / pressure_weight.size)

        # the model weights carry the kernel over the part of the column the
        # model spans and nothing more: the part above the model top is filled
        # from the retrieval prior, so it lands in the offset instead
        assert sum(obs.weight_grid[i].values()) == pytest.approx(
            float((pressure_weight * avker) @ coverage), rel=1e-6
        )

        # the offset is the retrieval prior's contribution, which is nowhere
        # near zero once the kernel is applied
        assert obs.offset_term[i] != 0.0
        assert -50.0 < obs.offset_term[i] < 50.0

        # part of the retrieval column sits above the CMAQ model top
        assert coverage[0] < 1.0
        assert np.all(coverage[1:] == pytest.approx(1.0))


def test_observation_data_retains_retrieval_precision(openmethane_data, au_test_config):
    """The retrieval precision must survive into the loaded observations."""

    obs = ObservationData.from_file(openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz")

    precision = [meta["ch4_column_precision"] for meta in obs.misc_meta]
    assert len(precision) == obs.length
    assert all(0.0 < value < 100.0 for value in precision)

    # the uncertainty the inversion weights by is built from it: the model
    # uncertainty combined in quadrature with the inflated retrieval precision
    for value, unc in zip(precision, obs.uncertainty):
        expected = (DEFAULT_MODEL_UNCERTAINTY**2 + (PRECISION_INFLATION * value) ** 2) ** 0.5
        assert unc == pytest.approx(expected)
        assert unc > value


def test_observation_data_legacy_file_warns(openmethane_data, au_test_config, caplog):
    """A file written before the kernel was applied must be flagged loudly."""
    # The legacy file predates the column averaging kernel operator. It can't
    # be regenerated, so it is carried over from bundle to bundle

    with caplog.at_level(logging.WARNING):
        obs = ObservationData.from_file(
            openmethane_data / "obs" / "legacy" / "test_obs_2022-12-08.pic.gz"
        )

    assert f"this is version {OBS_OPERATOR_VERSION}" in caplog.text
    assert "column averaging kernel" in caplog.text
    # legacy files carry no offset term, so they fall back to a purely linear
    # operator. Nothing survives the configured date range here, but the
    # default is what any observation that did survive would get.
    assert all(offset == 0.0 for offset in obs.offset_term)

    legacy = load_observations_from_file(
        openmethane_data / "obs" / "legacy" / "test_obs_2022-12-08.pic.gz",
        start_date=datetime.date(2022, 12, 8),
        end_date=datetime.date(2022, 12, 8),
    )
    assert all("offset_term" not in observation for observation in legacy.observations)


def test_observation_data_handles_a_day_with_no_observations(
    tmp_path, openmethane_data, au_test_config
):
    """A monthly run glob must tolerate a day with a metadata-only obs file.

    scripts/obs_preprocess/tropomi_methane_preprocess.py writes a file with
    just the domain (no observations) for a day with no TROPOMI data, e.g. an
    instrument outage. The monthly OBS_FILE_GLOB
    (.env.docker-monthly: STORE_PATH/DOMAIN_NAME/daily/*/*/*/input/test_obs.pic.gz)
    picks up every day's file together, so loading must not choke when one of
    them is empty.
    """

    real_file = openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz"
    domain, *_real_observations = load_list(real_file)

    # Both files need to live under one glob, as they would under a monthly
    # run's OBS_FILE_GLOB (.env.docker-monthly).
    shutil.copy(real_file, tmp_path / "test_obs_2022-12-07.pic.gz")

    # Mimic the metadata-only file tropomi_methane_preprocess.py now writes
    # for a day with no observations, reusing the real domain so its schema
    # matches what a genuine day would produce.
    fh.save_list([dict(domain)], tmp_path / "test_obs_empty_day.pic.gz")

    obs = ObservationData.from_file(tmp_path / "test_obs_*.pic.gz")
    obs.assert_params()

    # The empty day contributed nothing; the real day's observations are untouched.
    assert obs.length == 165


def test_observation_data_rejects_observations_from_another_grid(
    tmp_path, openmethane_data, au_test_config
):
    domain, *observations = load_list(openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz")
    with netCDF4.Dataset(openmethane_data / "templates" / "conc_template.nc") as conc:
        assert domain["XORIG"] == conc.getncattr("XORIG")
    # the same grid, one cell further east
    domain["XORIG"] += domain["XCELL"]
    shifted = tmp_path / "test_obs_shifted.pic.gz"
    fh.save_list([domain, *observations], shifted)

    with pytest.raises(ValueError, match=r"grid isn't the model's.*'XORIG'"):
        ObservationData.from_file(shifted)


def test_load_observations_from_file_rejects_files_on_different_grids(tmp_path, openmethane_data):
    domain, *observations = load_list(openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz")
    fh.save_list([dict(domain), *observations], tmp_path / "test_obs_2022-12-07.pic.gz")
    # a later day processed on the same grid, one cell further east
    shifted = dict(domain, XORIG=domain["XORIG"] + domain["XCELL"])
    assert shifted["XORIG"] != domain["XORIG"]
    fh.save_list([shifted], tmp_path / "test_obs_2022-12-08.pic.gz")

    with pytest.raises(
        ValueError, match=r"test_obs_2022-12-08\.pic\.gz has .*another grid.*'XORIG'"
    ):
        load_observations_from_file(
            tmp_path / "test_obs_*.pic.gz",
            start_date=datetime.date(2022, 12, 7),
            end_date=datetime.date(2022, 12, 8),
        )


def test_observation_data_missing(openmethane_data, au_test_config):
    inp_file = openmethane_data / "obs" / "test_obs_2022-12-07.pic.gz.missing"
    with pytest.raises(
        FileNotFoundError, match=f"No valid observations files found matching {inp_file}"
    ):
        ObservationData.from_file(inp_file)
