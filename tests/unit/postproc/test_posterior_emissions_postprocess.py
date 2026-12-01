import datetime

import netCDF4
import numpy as np
import pytest
import xarray as xr

from openmethane.postproc.posterior_emissions_postprocess import (
    normalise_posterior,
    posterior_emissions_postprocess,
)

from .conftest import COLS, ROWS


def test_normalise_posterior_leaves_two_dimensions_alone():
    multipliers = np.arange(6.0).reshape(2, 3)

    normalised = normalise_posterior(multipliers)

    np.testing.assert_array_equal(normalised, multipliers)


@pytest.mark.parametrize("leading_shape", [(4,), (2, 2)])
def test_normalise_posterior_averages_all_but_the_last_two_dimensions(leading_shape):
    # four grids of 0-5, 6-11, 12-17 and 18-23, whose mean is 9-14
    multipliers = np.arange(24.0).reshape(*leading_shape, 2, 3)

    normalised = normalise_posterior(multipliers)

    np.testing.assert_array_equal(normalised, np.arange(9.0, 15.0).reshape(2, 3))


def test_sector_emissions_are_the_mean_over_the_prior_period(
    tmp_path, prior_emissions, write_emis_record
):
    write_emis_record("emis_1.nc", datetime.date(2022, 12, 7), np.ones((2, 1, ROWS, COLS)))
    sectors = ["ch4_sector_coal", "ch4_sector_livestock"]
    # the prior's days are 1, 2 and 6 times the first, so the mean is three
    # times the first day and no single day equals it
    for name in sectors:
        for day in range(prior_emissions.sizes["time"]):
            assert not np.array_equal(prior_emissions[name][day], 3 * prior_emissions[name][0])

    posterior_emissions = posterior_emissions_postprocess(
        posterior_multipliers=np.ones((ROWS, COLS)),
        prior_emissions_ds=prior_emissions,
        template_dir=tmp_path / "templates",
    )

    # summing the days and dividing rounds differently from multiplying by three
    for name in sectors:
        np.testing.assert_allclose(
            posterior_emissions[f"prior_{name}"][0],
            3 * prior_emissions[name][0],
            rtol=1e-15,
            err_msg=name,
        )


def test_only_sector_variables_are_carried_over(tmp_path, prior_emissions, write_emis_record):
    write_emis_record("emis_1.nc", datetime.date(2022, 12, 7), np.ones((2, 1, ROWS, COLS)))

    posterior_emissions = posterior_emissions_postprocess(
        posterior_multipliers=np.ones((ROWS, COLS)),
        prior_emissions_ds=prior_emissions,
        template_dir=tmp_path / "templates",
    )

    assert sorted(name for name in posterior_emissions.data_vars if name.startswith("prior_")) == [
        "prior_ch4",
        "prior_ch4_sector_coal",
        "prior_ch4_sector_livestock",
    ]
    assert "ch4_total" not in posterior_emissions.variables
    for name in ["ch4_sector_coal", "ch4_sector_livestock"]:
        assert posterior_emissions[f"prior_{name}"].attrs == prior_emissions[name].attrs, name


def test_written_file_has_no_fill_values_and_one_time_encoding(
    tmp_path, prior_emissions, write_emis_record
):
    write_emis_record("emis_1.nc", datetime.date(2022, 12, 7), np.ones((2, 1, ROWS, COLS)))
    write_emis_record("emis_2.nc", datetime.date(2022, 12, 8), np.ones((2, 1, ROWS, COLS)))
    path = tmp_path / "posterior-emissions.nc"

    posterior_emissions = posterior_emissions_postprocess(
        posterior_multipliers=np.ones((ROWS, COLS)),
        prior_emissions_ds=prior_emissions,
        template_dir=tmp_path / "templates",
    )
    posterior_emissions.to_netcdf(path)

    with netCDF4.Dataset(path) as written:
        for name in ["time_bounds", "x", "y", "x_bounds", "y_bounds", "lat", "lon"]:
            assert "_FillValue" not in written[name].ncattrs(), name
        assert written["time"].units == "days since 2022-12-07"
        # bounds take their variable's units, so these are days since the start
        assert written["time_bounds"][:].tolist() == [[0, 2]]
    with xr.open_dataset(path) as reread:
        np.testing.assert_array_equal(reread["time"], np.array(["2022-12-07"], "M8[ns]"))
