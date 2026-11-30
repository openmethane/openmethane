"""Run MCIP, ICON and BCON on the inputs we prepare, and check what they write.

A contract test: the structure checks say why the 4D-Var step would break, and
the comparison with the `daily_run` recordings says whether they need
regenerating (see "Daily run test data" in docs/guides/testing.md).
"""

import os
from pathlib import Path

import pytest
from scripts.cmaq_preprocess import setup_for_cmaq

from openmethane.cmaq_preprocess.read_config_cmaq import load_config_from_env
from openmethane.util.compare import IOAPI_ATTRIBUTES_IGNORED, compare_netcdf

MCIP_OUTPUTS = {
    name.lower(): Path("2022-12-07", "d01", f"{name}_au-test_v1")
    for name in (
        "GRIDBDY2D",
        "GRIDCRO2D",
        "GRIDDOT2D",
        "METBDY3D",
        "METCRO2D",
        "METCRO3D",
        "METDOT3D",
    )
}
"""MCIP's netCDF output, by a short name, relative to `MET_DIR`"""

CMAQ_OUTPUTS = {
    "icon_template": Path("template_icon_profile_CH4only_d01.nc"),
    "bcon_template": Path("template_bcon_profile_CH4only_d01.nc"),
    "icon": Path("2022-12-07", "d01", "ICON.d01.au-test_v1.CH4only.nc"),
    "bcon": Path("2022-12-07", "d01", "BCON.d01.au-test_v1.CH4only.nc"),
}
"""
ICON's and BCON's output from profiles, and the files made from them and CAMS,
by a short name, relative to `CTM_DIR`
"""


def _get_filelisting(directory: Path):
    return sorted([os.path.relpath(i, directory) for i in directory.rglob("*") if i.is_file()])


@pytest.mark.cmaq
def test_setup_for_cmaq(
    tmpdir,
    root_dir,
    wrf_data,
    file_regression,
    request,
    data_regression,
    compare_dataset,
    compare_summary,
    au_test_config,
    daily_run_data,
):
    cmaq_dir = Path(tmpdir / "cmaq")
    mcip_dir = Path(tmpdir / "mcip")
    mcip_run_dir = mcip_dir / "2022-12-07" / "d01"

    # Override some settings
    config = load_config_from_env(
        met_dir=mcip_dir,
        ctm_dir=cmaq_dir,
        wrf_dir=wrf_data / "au-test",
    )

    # Run the CMAQ preprocessing scripts
    setup_for_cmaq.setup_for_cmaq(config)

    assert (cmaq_dir / "template_bcon_profile_CH4only_d01.nc").exists()
    assert (cmaq_dir / "template_icon_profile_CH4only_d01.nc").exists()

    assert (mcip_run_dir / "METCRO2D_au-test_v1").exists()
    assert (mcip_run_dir / "METCRO3D_au-test_v1").exists()

    # Compare the generated list of files
    data_regression.check(_get_filelisting(cmaq_dir), basename=f"{request.node.name}_cmaq_files")
    data_regression.check(_get_filelisting(mcip_dir), basename=f"{request.node.name}_mcip_files")

    # Check the grid definition
    file_regression.check(
        (mcip_run_dir / "GRIDDESC").read_text(),
        basename=f"{request.node.name}_griddesc",
    )

    # Run script regression.
    # The namelist embeds absolute paths that vary by run (pytest's tmpdir is
    # named after the current user) so they are replaced with placeholders.
    namelist = (
        (mcip_run_dir / "namelist.mcip")
        .read_text()
        .replace(str(tmpdir), "<tmpdir>")
        .replace(str(daily_run_data), "<daily_run_data>")
        .replace(str(root_dir), "<root_dir>")
    )
    file_regression.check(
        namelist,
        basename=f"{request.node.name}_namelist",
    )

    # Compare the structure of a select set of files
    compare_dataset(
        cmaq_dir / "template_bcon_profile_CH4only_d01.nc",
        basename=f"{request.node.name}_bcon",
    )
    compare_dataset(
        cmaq_dir / "template_icon_profile_CH4only_d01.nc",
        basename=f"{request.node.name}_icon",
    )
    compare_dataset(
        mcip_run_dir / "METCRO3D_au-test_v1",
        basename=f"{request.node.name}_metcro3d",
    )

    # Values, summarised for review, then exactly against the recordings
    # each output as a short name, the file this test wrote, and its recording
    output_files = [
        (name, mcip_dir / path, daily_run_data / "mcip" / path)
        for name, path in MCIP_OUTPUTS.items()
    ] + [
        (name, cmaq_dir / path, daily_run_data / "cmaq" / path)
        for name, path in CMAQ_OUTPUTS.items()
    ]
    compare_summary(
        {
            f"{request.node.name}_summary_{name}": test_output
            for name, test_output, _ in output_files
        }
    )
    differences = {
        name: compare_netcdf(test_output, recorded_output, IOAPI_ATTRIBUTES_IGNORED)
        for name, test_output, recorded_output in output_files
    }
    assert not any(differences.values()), "differs from the daily_run recordings:\n" + "\n".join(
        f"{name}: {difference}" for name, found in differences.items() for difference in found
    )
