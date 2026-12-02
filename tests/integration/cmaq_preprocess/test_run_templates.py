"""
Stage test of `make_emis_template.py`, on the `openmethane` bundle's prior and
MCIP output. Its output is compared exactly with the bundle's emissions record,
which the post-processing tests read.

The global attributes it copies from the METCRO3D file are compared with that
file, and left out of the structure file, so it changes only when the stage
changes what it writes.
"""

import netCDF4
import numpy as np
import xarray as xr
from scripts.cmaq_preprocess.make_emis_template import make_emissions_templates

from openmethane.util.compare import compare_netcdf

COPIED_ATTRIBUTES = [
    "IOAPI_VERSION",
    "EXEC_ID",
    "FTYPE",
    "CDATE",
    "CTIME",
    "WDATE",
    "WTIME",
    "SDATE",
    "STIME",
    "TSTEP",
    "NTHIK",
    "NCOLS",
    "NROWS",
    "NLAYS",
    "GDTYP",
    "P_ALP",
    "P_BET",
    "P_GAM",
    "XCENT",
    "YCENT",
    "XORIG",
    "YORIG",
    "XCELL",
    "YCELL",
    "VGTYP",
    "VGTOP",
    "VGLVLS",
    "GDNAM",
    "UPNAM",
    "FILEDESC",
]
"""Global attributes the stage copies unchanged from the METCRO3D file"""

G_PER_MOL_CH4 = 16.0


def _comparable(value):
    # an array attribute such as VGLVLS can't be compared inside a dict
    return value.tolist() if isinstance(value, np.ndarray) else value


def test_make_emissions_templates(
    openmethane_data, tmp_path, compare_dataset, compare_summary, request
):
    prior_file = openmethane_data / "prior" / "prior-emissions.nc"
    metcro3d_file = openmethane_data / "mcip" / "2022-12-07" / "d01" / "METCRO3D_au-test_v1"
    recorded = openmethane_data / "templates" / "record" / "emis_record_2022-12-07.nc"
    output_dir = tmp_path / "templates"

    make_emissions_templates(
        prior_file=str(prior_file),
        metcro_template=str(metcro3d_file),
        emis_template=str(output_dir / "emis_record_<YYYY-MM-DD>.nc"),
    )

    output = output_dir / "emis_record_2022-12-07.nc"
    assert sorted(path.name for path in output_dir.iterdir()) == [output.name]
    ds = xr.load_dataset(output)

    assert ds.sizes == {"TSTEP": 25, "VAR": 1, "DATE-TIME": 2, "LAY": 32, "ROW": 10, "COL": 10}
    assert list(ds.variables.keys()) == ["TFLAG", "CH4"]

    # [YYYYDDD, HHMM] for each hour from 00:00 to 00:00 the next day
    assert ds["TFLAG"].dims == ("TSTEP", "VAR", "DATE-TIME")
    expected_tflag = [[2022341, hour * 10000] for hour in range(24)] + [[2022342, 0]]
    np.testing.assert_array_equal(ds["TFLAG"][:, 0, :], expected_tflag)

    # every hour holds the day's prior at the surface, in mol/s per cell
    assert ds["CH4"].dims == ("TSTEP", "LAY", "ROW", "COL")
    with netCDF4.Dataset(prior_file) as prior:
        prior_ch4 = prior["ch4_total"][0, 0]
    unit_conversion = ds.XCELL * ds.YCELL * 1000.0 / G_PER_MOL_CH4
    expected_surface = (unit_conversion * prior_ch4).astype("f4")
    assert np.any(expected_surface)
    np.testing.assert_array_equal(
        ds["CH4"][:, 0], np.broadcast_to(expected_surface, (25, *expected_surface.shape))
    )
    assert not ds["CH4"][:, 1:].any()

    with netCDF4.Dataset(metcro3d_file) as metcro:
        metcro_attrs = {name: _comparable(metcro.getncattr(name)) for name in COPIED_ATTRIBUTES}
    assert {name: _comparable(ds.attrs.get(name)) for name in COPIED_ATTRIBUTES} == metcro_attrs, (
        "global attributes differ from the METCRO3D file's"
    )

    structure = ds.copy()
    for name in COPIED_ATTRIBUTES:
        del structure.attrs[name]
    compare_dataset(structure)
    compare_summary({f"{request.node.name}_summary": ds[["CH4"]]})

    # the post-processing tests read the bundle's record
    assert compare_netcdf(output, recorded) == []
