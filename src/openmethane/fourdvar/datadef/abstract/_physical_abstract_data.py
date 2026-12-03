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
import os

import netCDF4
import numpy as np

import openmethane.fourdvar.util.date_handle as dt
import openmethane.fourdvar.util.netcdf_handle as ncf
from openmethane import bcon_map
from openmethane.fourdvar import emis_basis
from openmethane.fourdvar.datadef.abstract._fourdvar_data import FourDVarData
from openmethane.fourdvar.params import (
    cmaq_config,
    date_defn,
    input_defn,
    template_defn,
)
from openmethane.fourdvar.util.archive_handle import get_archive_path
from openmethane.util.logger import get_logger

logger = get_logger(__name__)

# units of PhysicalData.bcon. Prior files from before the boundary term became a
# concentration offset have a ppm/s flux with no units attribute.
BCON_UNITS = "ppm"
# units of PhysicalData.icon, an offset on the initial concentration
ICON_UNITS = "ppm"

UNITS_HINT = {
    "bcon": "The boundary term is now an offset on the boundary concentration, not a "
    "flux at the domain edge; regenerate the prior with make_prior.py.",
    "icon": "The initial condition term is an offset on the initial concentration; "
    "regenerate the prior with make_prior.py.",
}


def check_units(filename, group, expected):
    """Reject a physical data file whose group is not in the expected units."""
    with netCDF4.Dataset(filename, "r") as nc:
        units = getattr(nc.groups[group], "units", None)
    if units != expected:
        raise ValueError(
            f"{filename}: the {group} group has units {units!r}, expected {expected!r}. "
            + UNITS_HINT[group]
        )


def check_bcon_units(filename, expected=BCON_UNITS):
    """Reject a physical data file whose bcon group is not in the expected units."""
    check_units(filename, "bcon", expected)


def check_icon_group(filename, expected=ICON_UNITS):
    """Reject a physical data file with no icon group, or one in other units."""
    with netCDF4.Dataset(filename, "r") as nc:
        has_icon = "icon" in nc.groups
    if not has_icon:
        raise ValueError(
            f"{filename} has no icon group, but INC_ICON is on. Regenerate the prior "
            "with make_prior.py, or set INC_ICON=false."
        )
    check_units(filename, "icon", expected)


def set_step_units(bcon_grp):
    """Label the bcon step boundaries, which are seconds from the start of the run."""
    units = f"seconds since {date_defn.start_date.isoformat()} 00:00:00"
    for name in ("STEP_START", "STEP_END"):
        bcon_grp.variables[name].setncattr("units", units)


class PhysicalAbstractData(FourDVarData):
    """Parent for PhysicalData and PhysicalAdjointData."""

    # Parameters
    tday_emis = None  # No. seconds per timestep
    nstep_emis = None  # No. timesteps for emis data
    nlays_emis = None  # No. layers for emis_data
    nrows = None  # No. rows for all data
    ncols = None  # No. columns for all data
    spcs = None  # list of species for all data
    emis_unc = None  # dict of emis uncertainty values

    # bcon is an additive offset (ppm) on the BCON field, see openmethane.bcon_map
    bcon_region = None  # No. bcon regions
    nstep_bcon = None  # No. control timesteps for boundary condition data
    bcon_region_map = None  # region of each BCON cell, np.array([layer, perimeter])
    bcon_step_start = None  # start of each bcon timestep, seconds from start_date
    bcon_step_end = None  # end of each bcon timestep, seconds from start_date
    bcon_unc = None  # dict of boundary condition uncertainties (ppm)

    # icon is an additive offset (ppm) on the staged ICON, see util.icon_offset
    icon_unc = None  # dict of initial condition uncertainties (ppm), if inc_icon

    # these class variables should be overloaded in children
    archive_name = "physical_abstract_data.ncf"  # default archive filename
    emis_units = "NA"  # unit to attach to netCDF archive
    bcon_units = "NA"  # units of the bcon group in the netCDF archive
    icon_units = "NA"  # units of the icon group in the netCDF archive

    def __init__(self, icon_dict, emis_dict, bcon_dict):
        """application: create an instance of PhysicalData
        input: user-defined
        output: None.

        eg: new_phys =  datadef.PhysicalData( filelist )
        """
        # icon_dict: {var-name: offset}, or None if inc_icon is off
        # emis_dict: {var-name: np.array([time, layer, row, column])}
        # bcon_dict: {var-name: np.array([time, b-region])}

        # params must all be set and not None (usally using cls.from_file)
        self.assert_params()

        if input_defn.inc_icon is True:
            assert set(icon_dict.keys()) == set(self.spcs), "invalid icon spcs."
            self.icon = {}

        assert set(emis_dict.keys()) == set(self.spcs), "invalid emis spcs."
        assert set(bcon_dict.keys()) == set(self.spcs), "invalid bcon spcs."
        self.emis = {}
        self.bcon = {}

        for spcs_name in self.spcs:
            if input_defn.inc_icon is True:
                self.icon[spcs_name] = float(icon_dict[spcs_name])

            emis_data = np.array(emis_dict[spcs_name])
            assert len(emis_data.shape) == 4, "emis dimensions invalid."
            ent, enl, enr, enc = emis_data.shape
            assert ent == self.nstep_emis, "emis timesteps invalid."
            assert enl == self.nlays_emis, "emis layers invalid."
            assert enr == self.nrows, "emis rows invalid."
            assert enc == self.ncols, "emis columns invalid."

            self.emis[spcs_name] = emis_data

            bcon_data = np.array(bcon_dict[spcs_name])
            assert len(bcon_data.shape) == 2, "bcon dimensions invalid."
            bnt, bnr = bcon_data.shape
            assert bnt == self.nstep_bcon, "bcon timesteps invalid."
            assert bnr == self.bcon_region, "bcon regions invalid."

            self.bcon[spcs_name] = bcon_data

    def archive(self, path=None):
        """Save a copy of data to archive/experiment directory.
        input: string or None
        output: None.

        notes: this will overwrite any clash in namespace.
        if input is None file will write default archive_name.
        output is a netCDF file compatible with from_file method.
        """

        def unc(spc):
            return spc + "_UNC"

        save_path = get_archive_path()
        if path is None:
            path = self.archive_name
        save_path = os.path.join(save_path, path)
        if os.path.isfile(save_path):
            os.remove(save_path)
        # construct netCDF file
        attr_dict = {
            "SDATE": np.int32(dt.replace_date("<YYYYDDD>", date_defn.start_date)),
            "EDATE": np.int32(dt.replace_date("<YYYYDDD>", date_defn.end_date)),
            "VAR-LIST": "".join([f"{s:<16}" for s in self.spcs]),
            "openmethane_version": os.getenv("OPENMETHANE_VERSION", "development"),
        }
        dim_dict = {"ROW": self.nrows, "COL": self.ncols}

        root = ncf.create(path=save_path, attr=attr_dict, dim=dim_dict, is_root=True)

        if input_defn.inc_icon is True:
            icon_attr = {"units": self.icon_units}
            icon_var = {}
            for spc in self.spcs:
                icon_var[spc] = ("f4", (), self.icon[spc])
                icon_var[unc(spc)] = ("f4", (), self.icon_unc[spc])
            ncf.create(parent=root, name="icon", attr=icon_attr, var=icon_var, is_root=False)

        #   pdb.set_trace()
        emis_dim = {"TSTEP": None, "LAY": self.nlays_emis}
        emis_attr = {"TDAY": self.tday_emis, **emis_basis.basis_attrs()}
        emis_var = {}
        for spc in self.spcs:
            emis_var[spc] = (
                "f4",
                ("TSTEP", "LAY", "ROW", "COL"),
                self.emis[spc],
            )
            emis_var[unc(spc)] = (
                "f4",
                ("TSTEP", "LAY", "ROW", "COL"),
                self.emis_unc[spc],
            )
        ncf.create(
            parent=root, name="emis", dim=emis_dim, attr=emis_attr, var=emis_var, is_root=False
        )

        nlay, nperim = self.bcon_region_map.shape
        bcon_dim = {"TSTEP": None, "BCON": self.bcon_region, "LAY": nlay, "PERIM": nperim}
        bcon_attr = {"units": self.bcon_units}
        bcon_var = {
            "BCON_REGION": ("i4", ("LAY", "PERIM"), self.bcon_region_map),
            "STEP_START": ("i8", ("TSTEP",), self.bcon_step_start),
            "STEP_END": ("i8", ("TSTEP",), self.bcon_step_end),
        }
        for spc in self.spcs:
            bcon_var[spc] = (
                "f4",
                (
                    "TSTEP",
                    "BCON",
                ),
                self.bcon[spc],
            )
            bcon_var[unc(spc)] = (
                "f4",
                (
                    "TSTEP",
                    "BCON",
                ),
                self.bcon_unc[spc],
            )
        bcon_grp = ncf.create(
            parent=root, name="bcon", dim=bcon_dim, var=bcon_var, attr=bcon_attr, is_root=False
        )
        set_step_units(bcon_grp)

        root.close()

    @classmethod
    def from_file(cls, filename):  # noqa: PLR0912, PLR0915
        """Create a PhysicalData instance from a file.
        input: user-defined
        output: PhysicalData.

        eg: prior_phys = datadef.PhysicalData.from_file( "saved_prior.data" )
        """
        daysec = 24 * 60 * 60

        def unc(spc):
            return spc + "_UNC"

        # get all data/parameters from file
        sdate = str(ncf.get_attr(filename, "SDATE"))
        edate = str(ncf.get_attr(filename, "EDATE"))
        tday_emis = ncf.get_attr(filename, "TDAY", group="emis")
        # priors from before the basis could be chosen have no attribute
        with netCDF4.Dataset(filename) as ds:
            basis = emis_basis.file_basis(ds.groups["emis"])
        emis_basis.check_prior_basis(basis)
        spcs_list = ncf.get_attr(filename, "VAR-LIST").split()
        unc_list = [unc(spc) for spc in spcs_list]
        check_bcon_units(filename, cls.bcon_units)
        bcon_region_map = np.asarray(ncf.get_variable(filename, "BCON_REGION", group="bcon"))
        bcon_step_start = np.asarray(ncf.get_variable(filename, "STEP_START", group="bcon"))
        bcon_step_end = np.asarray(ncf.get_variable(filename, "STEP_END", group="bcon"))

        if input_defn.inc_icon is True:
            check_icon_group(filename, cls.icon_units)
            icon_vars = ncf.get_variable(filename, spcs_list + unc_list, group="icon")
            icon_dict = {spc: float(icon_vars[spc]) for spc in spcs_list}
            icon_unc = {spc: float(icon_vars[unc(spc)]) for spc in spcs_list}
        emis_dict = ncf.get_variable(filename, spcs_list, group="emis")
        emis_unc = ncf.get_variable(filename, unc_list, group="emis")
        bcon_dict = ncf.get_variable(filename, spcs_list, group="bcon")
        bcon_unc = ncf.get_variable(filename, unc_list, group="bcon")
        for spc in spcs_list:
            emis_unc[spc] = emis_unc.pop(unc(spc))
            bcon_unc[spc] = bcon_unc.pop(unc(spc))

        # ensure parameters from file are valid
        msg = "invalid start date"
        assert sdate == dt.replace_date("<YYYYDDD>", date_defn.start_date), msg
        msg = "invalid end date"
        assert edate == dt.replace_date("<YYYYDDD>", date_defn.end_date), msg

        emis_shape = [e.shape for e in emis_dict.values()]
        for eshape in emis_shape[1:]:
            assert eshape == emis_shape[0], "all emis spcs must have the same shape."
        bcon_shape = [b.shape for b in bcon_dict.values()]
        for bshape in bcon_shape[1:]:
            assert bshape == bcon_shape[0], "all bcon spcs must have the same shape."
        estep, elays, erows, ecols = emis_shape[0]
        bstep, bregion = bcon_shape[0]

        if input_defn.inc_icon is True:
            # the offset is added to every layer of the staged ICON, so its gradient
            # needs the sensitivity on all of them
            icon_file = dt.replace_date(cmaq_config.icon_file, date_defn.start_date)
            icon_lay = ncf.get_attr(icon_file, "NLAYS")
            sense_lay = ncf.get_attr(template_defn.sense_conc, "NLAYS")
            assert icon_lay == sense_lay, "Must get conc sensitivities for all layers"

        bcon_map.validate_map(
            bcon_region_map,
            bcon_step_start,
            bcon_step_end,
            bcon_unc[spcs_list[0]],
            run_seconds=len(dt.get_datelist()) * daysec,
            # the layers come from the staged BCON, which the offsets are added to
            nlays=int(
                ncf.get_attr(dt.replace_date(cmaq_config.bcon_file, date_defn.start_date), "NLAYS")
            ),
            ncols=ecols,
            nrows=erows,
        )
        assert bregion == bcon_region_map.max() + 1, "bcon regions don't match BCON_REGION"
        assert len(dt.get_datelist()) == tday_emis * estep, "invalid emission tstep/tday"
        for spc in spcs_list:
            msg = "Uncertainty values are invalid for this data."
            if input_defn.inc_icon is True:
                assert icon_unc[spc] > 0, msg
            assert emis_unc[spc].shape == emis_dict[spc].shape, msg
            assert (emis_unc[spc] > 0).all(), msg
            assert bcon_unc[spc].shape == bcon_dict[spc].shape, msg
            assert (bcon_unc[spc] > 0).all(), msg

        # assign new param values.
        par_name = [
            "tday_emis",
            "nstep_emis",
            "nlays_emis",
            "nrows",
            "ncols",
            "spcs",
            "emis_unc",
            "bcon_region",
            "nstep_bcon",
            "bcon_region_map",
            "bcon_step_start",
            "bcon_step_end",
            "bcon_unc",
        ]
        par_val = [
            tday_emis,
            estep,
            elays,
            erows,
            ecols,
            spcs_list,
            emis_unc,
            bregion,
            bstep,
            bcon_region_map,
            bcon_step_start,
            bcon_step_end,
            bcon_unc,
        ]
        par_mutable = ["emis_unc", "bcon_unc"]
        if input_defn.inc_icon is True:
            par_name += ["icon_unc"]
            par_val += [icon_unc]
            par_mutable += ["icon_unc"]

        for name, val in zip(par_name, par_val):
            old_val = getattr(cls, name)
            if old_val is not None:
                # param already defined, ensure no clash.
                if name in par_mutable:
                    # parameter is mutable, affect applied globally
                    msg = f"Any change to PhysicalAbstractData.{name} is applied globally!"
                    logger.warning(msg)
                else:
                    msg = f"cannot change PhysicalAbstractData.{name}"
                    assert np.array_equal(old_val, val), msg
            # set this abstract classes attribute, not calling child!
            setattr(PhysicalAbstractData, name, val)

        if input_defn.inc_icon is False:
            icon_dict = None
        return cls(icon_dict, emis_dict, bcon_dict)

    @classmethod
    def assert_params(cls):
        """Assert that all needed physical parameters are valid.
        input: None
        output: None.

        notes: method raises assertion error if None valued parameter is found.
        """
        par_name = [
            "tday_emis",
            "nstep_emis",
            "nlays_emis",
            "nrows",
            "ncols",
            "spcs",
            "emis_unc",
            "bcon_region",
            "nstep_bcon",
            "bcon_region_map",
            "bcon_step_start",
            "bcon_step_end",
            "bcon_unc",
        ]
        if input_defn.inc_icon is True:
            par_name += ["icon_unc"]
        for param in par_name:
            msg = f"missing definition for {cls.__name__}.{param}"
            assert getattr(cls, param) is not None, msg

    def cleanup(self):
        """application: called when physical data instance is no longer required
        input: None
        output: None.

        eg: old_phys.cleanup()

        notes: called after test instance is no longer needed, used to delete files etc.
        """
        pass
