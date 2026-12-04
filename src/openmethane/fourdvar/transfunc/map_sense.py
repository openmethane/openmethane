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

import numpy as np

import openmethane.fourdvar.util.date_handle as dt
import openmethane.fourdvar.util.netcdf_handle as ncf
from openmethane import bcon_map
from openmethane.fourdvar.datadef import PhysicalAdjointData
from openmethane.fourdvar.params import (
    input_defn,
    template_defn,
)
from openmethane.fourdvar.util import bcon_offset, icon_offset
from openmethane.fourdvar.util.cmaq_io_files import get_filedict


def map_sense(sensitivity):
    """application: map adjoint sensitivities to physical grid of unknowns.
    input: SensitivityData
    output: PhysicalAdjointData.
    """
    # check that:
    # - date_handle dates exist
    # - PhysicalAdjointData params exist
    # - template_defn.emis & template_defn.sense_emis are compatible
    # - the staged ICON & the conc sensitivity are compatible
    datelist = dt.get_datelist()
    PhysicalAdjointData.assert_params()

    # create blank constructors for PhysicalAdjointData
    p = PhysicalAdjointData
    if input_defn.inc_icon is True:
        icon_dict = {spc: 0.0 for spc in p.spcs}
    emis_shape = (
        p.nstep_emis,
        p.nlays_emis,
        p.nrows,
        p.ncols,
    )
    emis_dict = {spc: np.zeros(emis_shape) for spc in p.spcs}
    bcon_shape = (
        p.nstep_bcon,
        p.bcon_region,
    )
    bcon_dict = {spc: np.zeros(bcon_shape) for spc in p.spcs}
    del p

    # record 0 of the first day is the initial time: the adjoint of adding the
    # offset to every cell of ICON in prepare_model is the sum over that record
    # of ADJ_LGRID and of the forcing on the first CONC record, which ADJ_LGRID
    # leaves out (see util.icon_offset)
    if input_defn.inc_icon is True:
        ymd = dt.replace_date("<YYYYMMDD>", datelist[0])
        i_sense_fname = sensitivity.file_data[f"conc.{ymd}"]["actual"]
        i_force_fname = get_filedict("AdjointForcingData")[f"force.{ymd}"]["actual"]
        i_sense_vars = ncf.get_variable(i_sense_fname, icon_dict.keys())
        i_force_vars = ncf.get_variable(i_force_fname, icon_dict.keys())
        icon_vars = ncf.get_variable(icon_offset.base_icon_file(), icon_dict.keys())
        for spc in PhysicalAdjointData.spcs:
            sense_data = i_sense_vars[spc][0, ...]
            force_data = i_force_vars[spc][0, ...]
            msg = "conc_sense, force and the staged ICON are incompatible"
            assert sense_data.shape == force_data.shape == icon_vars[spc].shape[1:], msg
            icon_dict[spc] = icon_offset.apply_adjoint(sense_data, force_data)

    # ADJ_LGRID_EM is the sensitivity to each emissions record and cell in the
    # units CMAQ reads them, CF/(mol/s), so needs no conversion: the real
    # adjoint's gradient matches finite differences of the cost
    # (tests/integration/fourdvar/test_gradient.py)
    emis_pattern = "emis.<YYYYMMDD>"
    for i, date in enumerate(datelist):
        label = dt.replace_date(emis_pattern, date)
        sense_fname = sensitivity.file_data[label]["actual"]
        sense_data_dict = ncf.get_variable(sense_fname, PhysicalAdjointData.spcs)
        emis_fname = dt.replace_date(template_defn.emis, date)
        emis_vars = ncf.get_variable(emis_fname, emis_dict.keys())

        pstep = i // PhysicalAdjointData.tday_emis
        for spc in PhysicalAdjointData.spcs:
            sense_arr_emis = sense_data_dict[spc]
            emis_dict[spc][pstep, :, :, :] += (sense_arr_emis * emis_vars[spc]).sum(
                axis=(0, 1)
            )  # reverses splattering over timesteps and layers in prepare-model

    # ADJ_LGRID_BC is the sensitivity to each BCON record and cell (CF/ppm), the
    # adjoint of adding the offset to BCON in prepare_model
    p = PhysicalAdjointData
    for ymd, _ in bcon_offset.base_bcon_files():
        sense_fname = sensitivity.file_data[f"bcon.{ymd}"]["actual"]
        bcon_offset.check_grid(sense_fname, p.bcon_region_map)
        rec_step = bcon_offset.record_steps(sense_fname, p.bcon_step_start, p.bcon_step_end)
        sense_vars = ncf.get_variable(sense_fname, p.spcs)
        for spc in p.spcs:
            bcon_dict[spc] += bcon_map.collapse(
                sense_vars[spc], p.bcon_region_map, rec_step, p.nstep_bcon, p.bcon_region
            )
    del p

    if input_defn.inc_icon is False:
        icon_dict = None
    return PhysicalAdjointData(icon_dict, emis_dict, bcon_dict)
