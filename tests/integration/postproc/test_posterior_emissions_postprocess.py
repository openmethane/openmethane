#
# Copyright 2024 The SuperPower Institute Ltd
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
"""
Stage tests of post-processing, on the monthly run's posterior multipliers and
prior emissions and the daily runs' emissions records in the `openmethane` bundle. Nothing reads its
output in the bundle, so the summaries are what show its values changing.

What post-processing copies from the prior file is compared with the prior
file, and left out of the structure and summary files, so they change only when
post-processing changes what it writes.
"""

import pathlib

import numpy as np
import xarray as xr

import openmethane.fourdvar.datadef as d
from openmethane.postproc.posterior_emissions_postprocess import (
    normalise_posterior,
    posterior_emissions_postprocess,
)

KG_PER_MOL_CH4 = 16 * 1e-3

COPIED_FROM_PRIOR = [
    "x",
    "y",
    "x_bounds",
    "y_bounds",
    "lat",
    "lon",
    "lambert_conformal",
    "land_mask",
    "cell_name",
]
"""Variables post-processing copies unchanged from the prior emissions file"""

ATTRIBUTES_FROM_PRIOR = [
    "DX",
    "DY",
    "XCELL",
    "YCELL",
    "domain_name",
    "domain_version",
    "domain_slug",
    "openmethane_prior_version",
]
"""Global attributes post-processing copies from the prior emissions file"""

COMPUTED = ["ch4", "prior_ch4"]
"""The variables whose values post-processing computes from the emissions records"""

VARYING_ATTRIBUTES = ["history", "openmethane_version"]
"""Attributes that change with the time and the commit the test runs at"""


def _surface_daily_mean(emis_record: pathlib.Path) -> np.ndarray:
    with xr.open_dataset(emis_record) as ds:
        return ds["CH4"].to_numpy().mean(axis=0)[0, ...]


def _cell_area(emis_record: pathlib.Path) -> float:
    with xr.open_dataset(emis_record) as ds:
        return ds.XCELL * ds.YCELL


def test_posterior_emissions_postprocess(
    au_test_config, openmethane_data, compare_dataset, compare_summary, request
):
    # The monthly run's period. Its multipliers have one step for the whole
    # period, so they apply to a single day's record as they do to the mean
    au_test_config(END_DATE="2022-12-08")
    posterior_multipliers = d.PhysicalData.from_file(
        openmethane_data / "fourdvar" / "posterior-multipliers.nc"
    )
    prior_emissions = xr.open_dataset(
        openmethane_data / "monthly-run" / "prior" / "prior-emissions.nc"
    )
    template_dir = openmethane_data / "templates"
    emis_record = template_dir / "record" / "emis_record_2022-12-07.nc"
    prior_surface = _surface_daily_mean(emis_record)
    cell_area = _cell_area(emis_record)

    posterior_emissions = posterior_emissions_postprocess(
        posterior_multipliers=posterior_multipliers.emis["CH4"],
        prior_emissions_ds=prior_emissions,
        template_dir=template_dir,
        emis_template="emis_record_2022-12-07.nc",
    )

    # mol/s per cell in the emissions record, to kg/m2/s
    expected_prior = prior_surface * KG_PER_MOL_CH4 / cell_area
    expected_posterior = (
        normalise_posterior(posterior_multipliers.emis["CH4"])
        * prior_surface
        * KG_PER_MOL_CH4
        / cell_area
    )
    np.testing.assert_array_equal(posterior_emissions["prior_ch4"][0, 0], expected_prior)
    np.testing.assert_array_equal(posterior_emissions["ch4"][0, 0], expected_posterior)

    for name in COPIED_FROM_PRIOR:
        xr.testing.assert_identical(posterior_emissions[name], prior_emissions[name])
    assert {name: posterior_emissions.attrs.get(name) for name in ATTRIBUTES_FROM_PRIOR} == {
        name: prior_emissions.attrs[name] for name in ATTRIBUTES_FROM_PRIOR
    }, "global attributes differ from the prior file's"
    # the mean over the monthly run's two days
    sector_variables = [name for name in prior_emissions.data_vars if name.startswith("ch4_sector")]
    assert sector_variables
    for name in sector_variables:
        np.testing.assert_array_equal(
            posterior_emissions[f"prior_{name}"][0],
            prior_emissions[name].mean(axis=0),
        )
        assert posterior_emissions[f"prior_{name}"].attrs == prior_emissions[name].attrs, (
            f"prior_{name} attributes differ from the prior file's {name}"
        )

    np.testing.assert_array_equal(posterior_emissions["time"], np.array(["2022-12-07"], "M8[ns]"))
    assert posterior_emissions["time"].attrs["bounds"] == "time_bounds"
    np.testing.assert_array_equal(
        posterior_emissions["time_bounds"], np.array([["2022-12-07", "2022-12-08"]], "M8[ns]")
    )

    structure = posterior_emissions.drop_vars(
        COPIED_FROM_PRIOR + [f"prior_{name}" for name in sector_variables]
    )
    for name in ATTRIBUTES_FROM_PRIOR + VARYING_ATTRIBUTES:
        del structure.attrs[name]
    compare_dataset(structure, basename=request.node.name)
    compare_summary({f"{request.node.name}_summary": posterior_emissions[COMPUTED]})


def test_posterior_emissions_postprocess_multi_day(
    au_test_config, openmethane_data, compare_summary, request
):
    # The monthly run's period
    au_test_config(END_DATE="2022-12-08")
    posterior_multipliers = d.PhysicalData.from_file(
        openmethane_data / "fourdvar" / "posterior-multipliers.nc"
    )
    prior_emissions = xr.open_dataset(
        openmethane_data / "monthly-run" / "prior" / "prior-emissions.nc"
    )
    template_dir = openmethane_data / "templates"
    emis_records = sorted((template_dir / "record").glob("emis_*.nc"))
    assert [path.name for path in emis_records] == [
        "emis_record_2022-12-07.nc",
        "emis_record_2022-12-08.nc",
    ]
    prior_surface = np.array([_surface_daily_mean(path) for path in emis_records]).mean(axis=0)
    cell_area = _cell_area(emis_records[0])

    posterior_emissions = posterior_emissions_postprocess(
        posterior_multipliers=posterior_multipliers.emis["CH4"],
        prior_emissions_ds=prior_emissions,
        template_dir=template_dir,
        emis_template="emis_*.nc",
    )

    # the period's mean of the daily means
    expected_prior = prior_surface * KG_PER_MOL_CH4 / cell_area
    expected_posterior = (
        normalise_posterior(posterior_multipliers.emis["CH4"])
        * prior_surface
        * KG_PER_MOL_CH4
        / cell_area
    )
    np.testing.assert_array_equal(posterior_emissions["prior_ch4"][0, 0], expected_prior)
    np.testing.assert_array_equal(posterior_emissions["ch4"][0, 0], expected_posterior)
    np.testing.assert_array_equal(posterior_emissions["time"], np.array(["2022-12-07"], "M8[ns]"))
    np.testing.assert_array_equal(
        posterior_emissions["time_bounds"], np.array([["2022-12-07", "2022-12-09"]], "M8[ns]")
    )

    compare_summary({f"{request.node.name}_summary": posterior_emissions[COMPUTED]})
