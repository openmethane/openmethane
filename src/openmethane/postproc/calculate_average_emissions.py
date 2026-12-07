#
# Copyright 2024 The Superpower Institute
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
import glob
import pathlib
from datetime import datetime, timedelta

import numpy as np
import xarray as xr

from openmethane.util.logger import get_logger

logger = get_logger(__name__)

SPECIES_MOLEMASS = {"CH4": 16}  # molar mass in gram
G2KG = 1e-3  # conv factor kg to g


def calculate_average_emissions(
    posterior_multipliers: np.ndarray,
    template_dir: pathlib.Path,
    emis_template: str = "emis_*.nc",
    species: str = "CH4",
    *,
    basis_glob: str | None = None,
) -> tuple[np.ndarray, np.ndarray, datetime, datetime]:
    """Period-mean posterior and prior emissions, in kg/m2/s.

    The posterior is the multipliers times the period mean of the basis they
    scale: by default the emission records themselves (EMIS_BASIS=prior); with
    EMIS_BASIS=domain_mean, the files matching ``basis_glob``, relative to
    ``template_dir``. The prior is always the mean of the records.
    """
    prior_emis_files = list_emis_template_files(template_dir, emis_template)
    if len(prior_emis_files) == 0:
        raise ValueError(f"no emission template files found at {template_dir}")

    prior_emis_cell_area = None
    prior_emis_start = None
    prior_emis_end = None
    prior_emis_list = []
    logger.debug("loading prior emission templates")
    for filename in prior_emis_files:
        logger.debug(f"loading {filename}")
        with xr.open_dataset(filename) as prior_emis_day_ds:
            day = datetime.strptime(
                str(prior_emis_day_ds.SDATE), "%Y%j"
            )  # format is <YEAR><DAY OF YEAR>
            if prior_emis_cell_area is None:
                prior_emis_cell_area = prior_emis_day_ds.XCELL * prior_emis_day_ds.YCELL
            if prior_emis_start is None or day < prior_emis_start:
                prior_emis_start = day
            if prior_emis_end is None or day > prior_emis_end:
                prior_emis_end = day

            # average over hours to get a single day average
            prior_emis_list.append(prior_emis_day_ds[species].to_numpy().mean(axis=0))

    logger.debug("calculating 2 dimensional mean of template emissions")
    prior_emis_array = np.array(prior_emis_list)
    # average over days to get an average over the full period
    prior_emis_mean_3d = prior_emis_array.mean(axis=0)
    prior_emis_mean_surf = prior_emis_mean_3d[0, ...]

    basis_mean_surf = prior_emis_mean_surf
    if basis_glob is not None:
        basis_files = sorted(glob.glob(str(pathlib.Path(template_dir, basis_glob))))
        if len(basis_files) != len(prior_emis_files):
            raise ValueError(
                f"found {len(basis_files)} emission basis files matching {basis_glob}, "
                f"but {len(prior_emis_files)} emission records"
            )
        basis_list = []
        for filename in basis_files:
            with xr.open_dataset(filename) as basis_day_ds:
                basis_list.append(basis_day_ds[species].to_numpy().mean(axis=0))
        basis_mean_surf = np.array(basis_list).mean(axis=0)[0, ...]

    logger.debug("multiplying averaged basis emissions by posterior multipliers")
    posterior_emis_mean_surf = posterior_multipliers * basis_mean_surf

    logger.debug("converting emissions to kg/m**2/s")
    conv_fac = SPECIES_MOLEMASS[species] * G2KG
    posterior_emis_mean_output = posterior_emis_mean_surf * conv_fac / prior_emis_cell_area
    prior_emis_mean_output = prior_emis_mean_surf * conv_fac / prior_emis_cell_area

    # each file covers a full day, so add 1d to the end date for the full period
    return (
        posterior_emis_mean_output,
        prior_emis_mean_output,
        prior_emis_start,
        prior_emis_end + timedelta(days=1),
    )


def list_emis_template_files(
    template_dir: pathlib.Path,
    emis_template: str,
) -> list:
    prior_emis_glob = pathlib.Path(template_dir, "record", emis_template)
    prior_emis_files = glob.glob(str(prior_emis_glob))
    prior_emis_files.sort()
    return prior_emis_files
