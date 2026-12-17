"""Check what MCIP, ICON and BCON are given, with stubs, then run them for real.

The stage test checks the namelist and environment our code gives each
program, using stub programs. The contract test runs the real programs: its
structure checks say why the 4D-Var step would break, and the comparison with
the `openmethane` bundle's recordings says whether they need regenerating (see
"Open Methane test data" in docs/guides/testing.md).
"""

import os
import re
from pathlib import Path

import pytest
from click.testing import CliRunner
from scripts.cmaq_preprocess import setup_for_cmaq
from tests.domain_files import AU_TEST, write_domain_file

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


def test_gives_mcip_icon_and_bcon_their_inputs(
    tmp_path, wrf_data, openmethane_data, au_test_config, stub_programs
):
    cmaq_dir = tmp_path / "cmaq"
    mcip_run_dir = tmp_path / "mcip" / "2022-12-07" / "d01"
    config = load_config_from_env(
        met_dir=tmp_path / "mcip",
        ctm_dir=cmaq_dir,
        wrf_dir=wrf_data / "au-test",
        # Not au-test's published btrim of 1, so the namelist shows where it came from
        domain_file=write_domain_file(tmp_path / "domain", AU_TEST, btrim=2),
    )

    setup_for_cmaq.setup_for_cmaq(config)

    mcip, bcon, icon = stub_programs()
    assert [mcip["program"], bcon["program"], icon["program"]] == [
        "mcip.exe",
        "BCON_CH4only",
        "ICON_CH4only",
    ]

    # MCIP reads a namelist in its working directory, which names each hour of
    # the day's WRF output, and writes where the environment says
    assert mcip["cwd"] == str(mcip_run_dir)
    namelist = (mcip_run_dir / "namelist.mcip").read_text()
    wrf_hours = re.findall(r"WRFOUT_d01_(\S+)Z\.nc", namelist)
    assert len(wrf_hours) == 26
    assert (wrf_hours[0], wrf_hours[-1]) == ("2022-12-06T2300", "2022-12-08T0000")
    assert f'file_geo   = "{openmethane_data}/domains/au-test/v1/geo_em.d01.nc"' in namelist
    assert 'mcip_start = "2022-12-07-00:00:00.0000"' in namelist
    assert 'mcip_end   = "2022-12-08-00:00:00.0000"' in namelist
    assert re.search(r"btrim\s*=\s*2\n", namelist)
    for variable, name in (("MET_CRO_3D", "METCRO3D"), ("GRID_CRO_2D", "GRIDCRO2D")):
        assert mcip["env"][variable] == str(mcip_run_dir / f"{name}_au-test_v1")

    # ICON and BCON read MCIP's output and write profile templates into CTM_DIR
    for call, profile, output, kind in (
        (bcon, "BC_PROFILE", "BNDY_CONC_1", "bcon"),
        (icon, "IC_PROFILE", "INIT_CONC_1", "icon"),
    ):
        program_dir = config.cmaq_bin_dir / call["program"]
        assert call["cwd"] == str(program_dir)
        assert call["env"]["GRIDDESC"] == str(mcip_run_dir / "GRIDDESC")
        assert call["env"]["GRID_NAME"] == "au-test_v1"
        assert call["env"]["LAYER_FILE"] == str(mcip_run_dir / "METCRO3D_au-test_v1")
        assert call["env"][profile] == str(program_dir / f"{profile.lower()}_CH4only.dat")
        assert call["env"][output] == f"{cmaq_dir}/template_{kind}_profile_CH4only_d01.nc -v"

    # What the next steps read
    for path in MCIP_OUTPUTS.values():
        assert (tmp_path / "mcip" / path).is_file()
    assert (mcip_run_dir / "GRIDDESC").is_file()
    for path in CMAQ_OUTPUTS.values():
        assert (cmaq_dir / path).is_file()


def test_command_takes_the_trim_from_domain_file(tmp_path, wrf_data, au_test_config, stub_programs):
    mcip_run_dir = tmp_path / "mcip" / "2022-12-07" / "d01"
    domain_file = write_domain_file(tmp_path / "domain", AU_TEST, btrim=2)
    au_test_config(
        DOMAIN_FILE=domain_file,
        MET_DIR=tmp_path / "mcip",
        CTM_DIR=tmp_path / "cmaq",
        WRF_DIR=wrf_data / "au-test",
    )

    result = CliRunner().invoke(setup_for_cmaq.main, [])

    assert result.exit_code == 0, result.output
    namelist = (mcip_run_dir / "namelist.mcip").read_text()
    assert re.search(r"btrim\s*=\s*2\n", namelist)


def test_gives_mcip_boundary_trim_without_a_domain_file(
    tmp_path, wrf_data, au_test_config, stub_programs
):
    au_test_config(BOUNDARY_TRIM="3")
    mcip_run_dir = tmp_path / "mcip" / "2022-12-07" / "d01"
    config = load_config_from_env(
        met_dir=tmp_path / "mcip",
        ctm_dir=tmp_path / "cmaq",
        wrf_dir=wrf_data / "au-test",
        domain_file=None,
    )

    setup_for_cmaq.setup_for_cmaq(config)

    namelist = (mcip_run_dir / "namelist.mcip").read_text()
    assert re.search(r"btrim\s*=\s*3\n", namelist)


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
    openmethane_data,
):
    cmaq_dir = Path(tmpdir / "cmaq")
    mcip_dir = Path(tmpdir / "mcip")
    mcip_run_dir = mcip_dir / "2022-12-07" / "d01"

    # Override some settings
    config = load_config_from_env(
        met_dir=mcip_dir,
        ctm_dir=cmaq_dir,
        wrf_dir=wrf_data / "au-test",
        domain_file=write_domain_file(Path(tmpdir / "domain"), AU_TEST),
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
        .replace(str(openmethane_data), "<openmethane_data>")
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
        (name, mcip_dir / path, openmethane_data / "mcip" / path)
        for name, path in MCIP_OUTPUTS.items()
    ] + [
        (name, cmaq_dir / path, openmethane_data / "cmaq" / path)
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
    assert not any(differences.values()), (
        "differs from the openmethane bundle's recordings:\n"
        + "\n".join(
            f"{name}: {difference}" for name, found in differences.items() for difference in found
        )
    )
