#
# Copyright 2016 University of Melbourne.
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
Make the templates that 4D-Var creates CMAQ's input files from and checks its
output against.

4D-Var never writes an IOAPI header itself. Each file it writes for CMAQ is
created from a template, and each file it reads back from CMAQ must match one
in grid, layers, variables and time step. Taking the templates from one day of
the real model, forward then backward, gives exactly the files this build of
CMAQ writes with the current configuration.

The backward run needs a forcing file, but before observations are processed
there are no residuals to make one from. Any forcing gives files of the same
structure, so it gets a forcing of zero, made from the forward run's CONC: the
zero-forcing backward run. Its sensitivities are therefore all zero. Only the
templates' structure is used, never their values.

Writes to TEMPLATE_DIR:

conc_template.nc
    The forward run's CONC. CMAQ's concentration output is checked against it,
    and observations are processed onto its grid.
force_template.nc
    CONC with its values zeroed. Each day's adjoint forcing is created from it.
sense_conc_template.nc, sense_emis_template.nc, sense_bcon_template.nc
    The backward run's sensitivities to concentration, emissions and boundary
    conditions. CMAQ's backward output is checked against them; map_sense
    reads the emission layers from sense_emis_template.nc, and the prior the
    number of concentration layers from sense_conc_template.nc.

The adjoint's layer and species settings, when set to "template", are also
read from conc_template.nc, force_template.nc and sense_emis_template.nc.
"""

import datetime
import os

import numpy as np

import openmethane.fourdvar.util.date_handle as dt
import openmethane.fourdvar.util.file_handle as fh
import openmethane.fourdvar.util.netcdf_handle as ncf
from openmethane.fourdvar.params import (
    cmaq_config,
    date_defn,
    template_defn,
)
from openmethane.fourdvar.util import cmaq_handle
from openmethane.util.logger import get_logger


def copy_file(src_template: str, dest_template: str, date: datetime.date | None):
    """
    Copy a (potentially) templated file to another location

    This additionally compresses the resulting file
    """
    src = dt.replace_date(src_template, date) if date else src_template
    dest = dt.replace_date(dest_template, date) if date else dest_template

    fh.ensure_path(os.path.dirname(dest))
    ncf.copy_compress(src, dest)


logger = get_logger(__name__)
logger.debug("Preparing for cmaq fwd and bwd run")

# The forward run reads the first day's emissions record, unscaled
emis_file = dt.replace_date(cmaq_config.emis_file, date_defn.start_date)
copy_file(template_defn.emis, cmaq_config.emis_file, date_defn.start_date)
# CMAQ reads the run's BCON and ICON, normally the staged file plus an offset
copy_file(cmaq_config.bcon_file, cmaq_config.bcon_run_file, date_defn.start_date)
copy_file(cmaq_config.icon_file, cmaq_config.icon_run_file, date_defn.start_date)

icon_file = dt.replace_date(cmaq_config.icon_file, date_defn.start_date)
conc_file = dt.replace_date(cmaq_config.conc_file, date_defn.start_date)
force_file = dt.replace_date(cmaq_config.force_file, date_defn.start_date)

fh.ensure_path(os.path.dirname(force_file))
fh.ensure_path(cmaq_config.chk_path)

# cmaq_handle reads these settings from the templates, which don't exist yet,
# so take them from the emissions record and ICON
if str(cmaq_config.emis_lays).lower() == "template":
    emis_lay = int(ncf.get_attr(emis_file, "NLAYS"))
    cmaq_config.emis_lays = str(emis_lay)

if str(cmaq_config.conc_out_lays).lower() == "template":
    conc_lay = int(ncf.get_attr(icon_file, "NLAYS"))
    cmaq_config.conc_out_lays = f"1 {conc_lay}"

if str(cmaq_config.avg_conc_out_lays).lower() == "template":
    conc_lay = int(ncf.get_attr(icon_file, "NLAYS"))
    cmaq_config.avg_conc_out_lays = f"1 {conc_lay}"

if str(cmaq_config.conc_spcs).lower() == "template":
    conc_spcs = ncf.get_attr(icon_file, "VAR-LIST").split()
    cmaq_config.conc_spcs = " ".join(conc_spcs)

if str(cmaq_config.avg_conc_spcs).lower() == "template":
    conc_spcs = ncf.get_attr(icon_file, "VAR-LIST").split()
    cmaq_config.avg_conc_spcs = " ".join(conc_spcs)

if str(cmaq_config.force_lays).lower() == "template":
    force_lay = int(ncf.get_attr(icon_file, "NLAYS"))
    cmaq_config.force_lays = str(force_lay)

if str(cmaq_config.sense_emis_lays).lower() == "template":
    sense_lay = int(ncf.get_attr(icon_file, "NLAYS"))
    cmaq_config.sense_emis_lays = str(sense_lay)

# CMAQ fails to write a log that already exists, so clear earlier runs' files
cmaq_handle.wipeout_fwd()
cmaq_handle.wipeout_bwd()

cmaq_handle.run_fwd_single(date_defn.start_date, is_first=True)

# The zero forcing: CONC's structure, with every value zero
conc_spcs = ncf.get_attr(conc_file, "VAR-LIST").split()
conc_data = ncf.get_variable(conc_file, conc_spcs)
force_data = {k: np.zeros(v.shape) for k, v in conc_data.items()}
ncf.create_from_template(conc_file, force_file, force_data)

cmaq_handle.run_bwd_single(date_defn.start_date, is_first=True)

# The templates' names have no date
copy_file(conc_file, template_defn.conc, None)
copy_file(force_file, template_defn.force, None)
copy_file(cmaq_config.emis_sense_file, template_defn.sense_emis, date_defn.start_date)
copy_file(cmaq_config.conc_sense_file, template_defn.sense_conc, date_defn.start_date)
copy_file(cmaq_config.bcon_sense_file, template_defn.sense_bcon, date_defn.start_date)

# Also deletes the backward run's XFIRST file, which the forward run's pattern
# matches; nothing reads it
cmaq_handle.wipeout_fwd()
