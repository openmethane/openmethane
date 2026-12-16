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
import logging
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
from openmethane.domain import domain_btrim


def to_wrf_filename(domain: str, time: datetime.datetime) -> str:
    return f"WRFOUT_{domain}_{time.strftime('%Y-%m-%dT%H%M')}Z.nc"


def day_hours(date: datetime.date) -> list[datetime.datetime]:
    """The 25 hours MCIP writes for a day, 00Z on the day to 00Z on the next."""
    start = datetime.datetime(date.year, date.month, date.day)
    return [start + datetime.timedelta(hours=h) for h in range(25)]


def wrf_hours(date: datetime.date) -> list[datetime.datetime]:
    """
    The 26 hours of WRF output MCIP reads for a day: 23Z on the day before, then
    `day_hours`. MCIP takes each hour's rain from the change in accumulated rain
    since the hour before, so it needs 23Z for 00Z's.
    """
    hours = day_hours(date)
    return [hours[0] - datetime.timedelta(hours=1), *hours]


def day_wrf_files(date: datetime.date, domain: Domain, wrf_dir: pathlib.Path) -> list[str]:
    """Paths of the day's hourly WRF output for the domain."""
    day_dir = os.path.join(wrf_dir, date.strftime("%Y%m%d%H"))
    return [os.path.join(day_dir, to_wrf_filename(domain.id, time)) for time in wrf_hours(date)]


class MissingWrfOutputError(FileNotFoundError):
    """A day's WRF output is missing a file MCIP reads."""


class HybridLevelsError(ValueError):
    """WRF output is on hybrid levels, which CMAQ-Adjoint and the inversion can't use."""


def check_sigma_levels(wrf_files: list[str]) -> None:
    """
    Stop if any WRF output isn't on terrain-following sigma levels.

    MCIP processes output on WRF's hybrid levels, marking it with VGTYP =
    -9999, but CMAQ-Adjoint and the pressure calculations in the inversion and
    its preprocessing assume sigma levels. See docs/reference/wrf-outputs.md.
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


logger = logging.getLogger(__name__)

DEFAULT_BOUNDARY_TRIM = 5
"""The trim used when neither the domain file nor `BOUNDARY_TRIM` gives one"""


def resolve_boundary_trim(domain_file: pathlib.Path | None, boundary_trim: int | None) -> int:
    """
    The trim MCIP applies: the domain file's `btrim`, or else `BOUNDARY_TRIM`.

    `BOUNDARY_TRIM` is deprecated. It, or `DEFAULT_BOUNDARY_TRIM` if it is
    unset too, is used only when there is no domain file or the domain file
    has no `btrim`, and a warning is logged.

    :param domain_file: the domain file named by `DOMAIN_FILE`, if set
    :param boundary_trim: the value of `BOUNDARY_TRIM`, if set
    :raises ValueError: if both give a trim and they differ, since MCIP's grid
        would then differ from the domain file's
    """
    btrim = None if domain_file is None else domain_btrim(domain_file)
    if btrim is not None:
        if boundary_trim is not None and boundary_trim != btrim:
            raise ValueError(
                f"BOUNDARY_TRIM ({boundary_trim}) differs from the btrim ({btrim}) of"
                f" DOMAIN_FILE {domain_file}. Unset BOUNDARY_TRIM: the trim is taken"
                " from the domain file"
            )
        return btrim

    if domain_file is None:
        reason = "DOMAIN_FILE isn't set"
    else:
        reason = f"DOMAIN_FILE {domain_file} has no btrim attribute"
    if boundary_trim is None:
        trim, source = DEFAULT_BOUNDARY_TRIM, "the default"
    else:
        trim, source = boundary_trim, "BOUNDARY_TRIM"
    logger.warning(
        f"{reason}, so MCIP trims {trim} cells from each edge, from {source}."
        " BOUNDARY_TRIM is deprecated: CMAQ preprocessing will soon require a"
        " DOMAIN_FILE with a btrim attribute. See docs/reference/cmaq-preprocess.md"
        " for how to add one"
    )
    return trim


def run_mcip(  # noqa: PLR0912, PLR0913, PLR0917
    dates: list[datetime.date],
    domain: Domain,
    met_dir: pathlib.Path,
    wrf_dir: pathlib.Path,
    geo_dir: pathlib.Path,
    mcip_bin_dir: pathlib.Path,
    mcip_run_path: pathlib.Path,
    boundary_trim: int,
    compress_output: bool = True,
    truelat2: float | None = None,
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
    :param boundary_trim: Number of meteorology "boundary" points to remove on
        each of four horizontal sides of the MCIP domain, the domain file's `btrim`.
        See `scripts/cmaq/run.mcip` for a description of the `BTRIM` variable.
    :param compress_output: if set to True, compress output using ncks
    :param truelat2: If not None, modify the value of truelat2 in the WRF output
    :return: None
    """
    # Check every day's WRF output before running MCIP on any of them
    for date in dates:
        wrf_files = day_wrf_files(date, domain, wrf_dir)
        for src in wrf_files:
            if not os.path.exists(src):
                raise MissingWrfOutputError(
                    f"WRF output {src} not found. MCIP reads 26 files a day, from 23Z "
                    "the day before. Output published before the WRF step kept that "
                    "hour has 25, so run WRF for this day again with `wrf run --force` "
                    "(or FORCE_WRF=true)."
                )
        check_sigma_levels(wrf_files)

    for idate, date in enumerate(dates):
        print("date =", date)

        mcip_dir = nested_dir(domain, date, met_dir)
        os.makedirs(mcip_dir, exist_ok=True)
        times = day_hours(date)
        wrf_files = day_wrf_files(date, domain, wrf_dir)

        # This has to be of type list[str] because of how it is used in the substitution
        out_paths = [str(mcip_dir / os.path.basename(WRFfile)) for WRFfile in wrf_files]

        for src, dst in zip(wrf_files, out_paths):
            copyfile(src, dst)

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
            "GEO_FILE": f"{geo_dir}/geo_em.{domain.id}.nc",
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

        for outPath in out_paths:
            os.unlink(outPath)
        if compress_output:
            files_to_compress = [
                path
                for pattern in ("MET*_*", "GRID*_*", "LUFRAC_CRO_*", "SOI_CRO_*", "MOSAIC_CRO_*")
                for path in glob.glob(os.path.join(mcip_dir, pattern))
            ]

            for fname in files_to_compress:
                compress_nc_file(fname)


def fix_true_lat(out_paths: list[str], truelat2: float):
    print("\t\tFix up TRUELAT2 attribute with ncatted")
    for outPath in out_paths:
        command = f"ncatted -O -a TRUELAT2,global,m,f,{truelat2} {outPath} {outPath}"
        command_list = command.split(" ")
        _stdout, stderr = run_command(command_list, verbose=True)
        if len(stderr) > 0:
            raise RuntimeError("Error from ncatted...")
