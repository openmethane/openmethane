"""Run MCIP from python

TODO: Update verify and update docstring
The set-up provided assumes that the WRF model output will be in one
file per simulation (rather than one file per hour, or per six hours),
which reflects the sample WRF model output provided in preparation for
this project. If the user decides to split the WRF model output in
other ways, then this section of the code will need to be modified.

The procedure underlying the Python function that runs MCIP is
described in pseudo-code as follows:

for date in dates:
  for domain in domains:
      Extract the subset of data for this day using ncks
      Modify global attributes as necessary
      Write MCIP run script based on the template
      Run MCIP
      Check whether MCIP finished correctly
      if MCIP failed:
          Abort
      endif
      Compress to netCDF4 using ncks
  endfor
endfor
"""

import datetime
import glob
import os
import pathlib
from shutil import copyfile

import netCDF4

from openmethane.cmaq_preprocess.read_config_cmaq import Domain
from openmethane.cmaq_preprocess.utils import (
    compress_nc_file,
    nested_dir,
    run_command,
)


def to_wrf_filename(domain: str, time: datetime.datetime) -> str:
    return f"WRFOUT_{domain}_{time.strftime('%Y-%m-%dT%H%M')}Z.nc"


def day_hours(date: datetime.date) -> list[datetime.datetime]:
    """The 25 hours of WRF output MCIP reads for a day, 00Z on the day to 00Z on the next."""
    start = datetime.datetime(date.year, date.month, date.day)
    return [start + datetime.timedelta(hours=h) for h in range(25)]


def day_wrf_files(date: datetime.date, domain: Domain, wrf_dir: pathlib.Path) -> list[str]:
    """Paths of the day's hourly WRF output for the domain."""
    day_dir = os.path.join(wrf_dir, date.strftime("%Y%m%d%H"))
    return [os.path.join(day_dir, to_wrf_filename(domain.id, time)) for time in day_hours(date)]


class HybridLevelsError(ValueError):
    """WRF output is on hybrid levels, which MCIP 4.2 and the inversion can't use."""


def check_sigma_levels(wrf_files: list[str]) -> None:
    """
    Stop if any WRF output isn't on terrain-following sigma levels.

    MCIP 4.2 processes output on WRF's hybrid levels without complaint, but
    takes each layer's air mass from the column's alone, so splits it wrongly
    between layers. CMAQ-Adjoint, and the pressure calculations in the
    inversion and its preprocessing, also assume sigma levels. See docs/reference/wrf-outputs.md.
    """
    for path in wrf_files:
        with netCDF4.Dataset(path) as ds:
            hybrid_opt = getattr(ds, "HYBRID_OPT", None)
        if hybrid_opt != 0:
            raise HybridLevelsError(
                f"WRF output {path} has HYBRID_OPT = {hybrid_opt}, not 0. MCIP, "
                "CMAQ-Adjoint and the inversion and its preprocessing need WRF run "
                "on sigma levels "
                "(hybrid_opt = 0 in namelist.input). Run WRF for this day again "
                "with `wrf run --force` (or FORCE_WRF=true), since `wrf run` skips "
                "days whose output is complete."
            )


def run_mcip(  # noqa: PLR0912, PLR0913, PLR0917
    dates: list[datetime.date],
    domain: Domain,
    met_dir: pathlib.Path,
    wrf_dir: pathlib.Path,
    geo_dir: pathlib.Path,
    mcip_bin_dir: pathlib.Path,
    mcip_run_path: pathlib.Path,
    compress_output: bool = True,
    fix_simulation_start_date: bool = True,
    truelat2: float | None = None,
    boundary_trim: int = 5,
):
    """
    Run external MCIP tool to convert meteorology data from WRF into a format
    that can be read by CMAQ.

    :param dates: array of dates to process
    :param domain: domain of interest
    :param met_dir: directory for the MCIP output
    :param wrf_dir: directory containing wrfout_* files
    :param geo_dir: directory containing geo_em.* files
    :param mcip_bin_dir: directory containing the MCIP binary
    :param mcip_run_path: path to run.mcip script
    :param compress_output: if set to True, compress output using ncks
    :param fix_simulation_start_date: if set to True, adjust the
        SIMULATION_START_DATE attribute in wrfout files
    :param truelat2: If not None, modify the value of truelat2 in the WRF output
    :param boundary_trim: Number of meteorology "boundary" points to remove on
        each of four horizontal sides of the MCIP domain.
        See `scripts/cmaq/run.mcip` for a description of the `BTRIM` variable.
    :return: None
    """
    # Check every day's WRF output before running MCIP on any of them
    for date in dates:
        wrf_files = day_wrf_files(date, domain, wrf_dir)
        for src in wrf_files:
            if not os.path.exists(src):
                raise AssertionError(f"WRF output {src} not found")
        check_sigma_levels(wrf_files)

    for idate, date in enumerate(dates):
        print("date =", date)

        ##
        mcip_dir = nested_dir(domain, date, met_dir)
        os.makedirs(mcip_dir, exist_ok=True)
        ##
        times = day_hours(date)
        wrf_files = day_wrf_files(date, domain, wrf_dir)

        # This has to be of type list[str] because of how it is used in the substitution
        out_paths = [str(mcip_dir / os.path.basename(WRFfile)) for WRFfile in wrf_files]

        for src, dst in zip(wrf_files, out_paths):
            copyfile(src, dst)

        if fix_simulation_start_date:
            fix_wrf_start_dates(out_paths, date)

        if truelat2 is not None:
            fix_true_lat(out_paths, truelat2)

        ## delete any existing files
        for metfile in glob.glob(f"{mcip_dir}/MET*"):
            print("rm", metfile)
            os.remove(metfile)

        for gridfile in glob.glob(f"{mcip_dir}/GRID*"):
            print("rm", gridfile)
            os.remove(gridfile)

        print("\t\tRun run.mcip script")
        # construct environment variables for the run script
        environment = {
            "DOMAIN_GRID": domain.mcip_suffix,
            "PROJECTION_NAME": domain.map_projection,
            "DATA_PATH": mcip_dir,
            "BIN_PATH": mcip_bin_dir,
            "MET_FILES": f"( {' '.join(out_paths)} )",
            "TERRAIN_FILE": f"{geo_dir}/geo_em.{domain.id}.nc",
            "MCIP_START_TIME": f"{date.strftime('%Y-%m-%d-%H')}:00:00.0000",
            "MCIP_END_TIME": f"{times[-1].strftime('%Y-%m-%d-%H')}:00:00.0000",
            "MCIP_BTRIM": str(boundary_trim),
        }
        try:
            stdout, _stderr = run_command(
                mcip_run_path,
                env_overrides=environment,
                log_prefix=str(mcip_dir / "mcip"),
                verbose=True,
            )
            if stdout.split("\n")[-2] != "NORMAL TERMINATION":
                raise RuntimeError("Error from run.mcip ...")  # noqa: TRY301
        except Exception:
            print("MCIP failed with environment:")
            print(environment)
            raise
        ##

        for outPath in out_paths:
            os.unlink(outPath)
        if compress_output:
            files_to_compress = glob.glob(os.path.join(mcip_dir, "MET*_*")) + glob.glob(
                os.path.join(mcip_dir, "GRID*_*")
            )

            for fname in files_to_compress:
                compress_nc_file(fname)


def fix_true_lat(out_paths: list[str], truelat2: float):
    print("\t\tFix up TRUELAT2 attribute with ncatted")
    for outPath in out_paths:
        command = f"ncatted -O -a TRUELAT2,global,m,f,{truelat2} {outPath} {outPath}"
        command_list = command.split(" ")
        ##
        _stdout, stderr = run_command(command_list, verbose=True)
        if len(stderr) > 0:
            raise RuntimeError("Error from ncatted...")


def fix_wrf_start_dates(out_paths: list[str], date: datetime.date):
    print("\t\tFix up SIMULATION_START_DATE attribute with ncatted")
    wrf_start_time = date.strftime("%Y-%m-%d_%H:%M:%S")
    for outPath in out_paths:
        command = (
            f"ncatted -O -a SIMULATION_START_DATE,global,m,c,{wrf_start_time} {outPath} {outPath}"
        )
        command_list = command.split(" ")

        _stdout, stderr = run_command(command_list, verbose=True)
        if len(stderr) > 0:
            raise RuntimeError("Error from ncatted...")
