"""
Make the `openmethane` test data bundle from daily and monthly workflow runs.

Run it after the workflow runs and `record_gradient.py` in "Open Methane test
data" in docs/guides/testing.md. It checks that the daily run's WRF output is
the `wrf` bundle's, that its adjoint forcing isn't all zero and that the
sensitivities of the zero-forcing backward run are, collects the
runs' outputs, carries over from the current bundle the files the workflows
don't make, and cuts the TropOMI granules to Australia. It
packs the result as openmethane-test-data.<YYYYMMDD>.tar.gz beside the runs, points
`openmethane` in bundles.yaml at it, and unpacks it into the test cache, so the
tests use it before it's uploaded.

    uv run python tests/test-data/make_openmethane_data.py
"""

import argparse
import datetime
import filecmp
import gzip
import re
import shutil
import sys
import tarfile
from pathlib import Path

import netCDF4
import numpy as np
import requests
import yaml

from openmethane.util.checksum import file_sha256
from openmethane.util.download import ARCHIVE_MARKER, fetch_archive
from openmethane.wrf.compare import compare_runs

TEST_DATA_DIR = Path(__file__).parent
ROOT_DIR = TEST_DATA_DIR.parents[1]
BUNDLES_FILE = TEST_DATA_DIR / "bundles.yaml"
README = TEST_DATA_DIR / "openmethane-README.md"
URL = "https://openmethane.s3.amazonaws.com/tests/openmethane/openmethane-test-data.{stamp}.tar.gz"

DOMAIN = "au-test"
DAY = "2022-12-07"
# The monthly run covers both days; of this day's daily run, only the inputs
# the monthly run reads are kept
SECOND_DAY = "2022-12-08"

# Each TropOMI granule is cut to the scanlines crossing this box
LON_MIN, LON_MAX, LAT_MIN, LAT_MAX = 104, 162, -47, -6


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--runs",
        type=Path,
        default=ROOT_DIR / "data" / "e2e",
        help="DATA_ROOT the workflows ran in. Default: data/e2e",
    )
    parser.add_argument(
        "--test-cache",
        type=Path,
        default=ROOT_DIR / "data" / "test-cache",
        help="The tests' bundle cache. Default: data/test-cache",
    )
    parser.add_argument(
        "--stamp",
        default=datetime.date.today().strftime("%Y%m%d"),
        help="Date stamp in the bundle's name. Default: today",
    )
    args = parser.parse_args()

    # An uploaded bundle never changes, so a new one needs a new stamp
    url = URL.format(stamp=args.stamp)
    if requests.head(url, timeout=30).ok:
        sys.exit(f"{url} is already uploaded. Choose another date stamp with --stamp.")

    bundles = yaml.safe_load(BUNDLES_FILE.read_text())
    wrf = fetch_bundle(bundles, "wrf", args.test_cache)
    current = fetch_bundle(bundles, "openmethane", args.test_cache)

    daily = args.runs / "daily" / DOMAIN / "v1" / DAY
    differences = compare_runs(daily / "wrf" / DOMAIN, wrf / DOMAIN)
    if differences:
        sys.exit(f"The daily run's WRF output isn't the wrf bundle's: {differences}")
    # The forcing make_template.py leaves is all zero; record_gradient.py replaces it
    force = daily / "run-cmaq" / "force" / f"ADJ_FORCE.{DAY.replace('-', '')}.nc"
    with netCDF4.Dataset(force) as dataset:
        if not dataset["CH4"][:].any():
            sys.exit(f"{force} is all zero. Run record_gradient.py in the daily run first.")
    # record_gradient.py saves make_template.py's backward run, which had zero forcing
    zero_forcing = daily / "run-cmaq" / "zero-forcing"
    for name in ("LGRID", "EM.LGRID", "BC.LGRID"):
        sensitivity = zero_forcing / f"{name}.bwd_CH4only.{DAY.replace('-', '')}.nc"
        if not sensitivity.exists():
            sys.exit(f"{sensitivity} is missing. Run record_gradient.py in the daily run first.")
        with netCDF4.Dataset(sensitivity) as dataset:
            if dataset["CH4"][:].any():
                sys.exit(f"{sensitivity} isn't all zero, though its forcing was.")

    # The monthly run copies the daily runs at its start, so a daily run redone
    # since would leave the bundle with inputs the posterior wasn't made from
    monthly = args.runs / "monthly" / DOMAIN / "v1" / DAY
    for day in [DAY, SECOND_DAY]:
        differences = monthly_copy_differences(args.runs, monthly, day)
        if differences:
            sys.exit(f"The monthly run's copy of the {day} daily run differs: {differences}")

    name = f"openmethane-test-data.{args.stamp}"
    bundle = args.runs / name
    if bundle.exists():
        shutil.rmtree(bundle)
    collect(args.runs, current, bundle)
    for granule in sorted((args.runs / "tropomi" / DAY).glob("*.nc")):
        crop_tropomi(granule, bundle / "tropomi" / DAY / granule.name)
    shutil.copy(README, bundle / "README.md")

    archive = args.runs / f"{name}.tar.gz"
    pack(bundle, archive)
    sha256 = file_sha256(archive)
    install(archive, sha256, args.test_cache / "openmethane")
    update_bundles_file(url, sha256)

    print(f"Packed {archive}\nSHA-256 {sha256}")
    print(f"Unpacked it into {args.test_cache / 'openmethane'}")
    print(f"Pointed openmethane in {BUNDLES_FILE} at {url}. Update its made_by by hand.")


def fetch_bundle(bundles: dict, name: str, cache: Path) -> Path:
    return fetch_archive(bundles[name]["url"], bundles[name]["sha256"], cache / name)


def collect(runs: Path, current: Path, bundle: Path):
    """Copy the runs' outputs, and the files the workflows don't make, into `bundle`."""
    daily = runs / "daily" / DOMAIN / "v1" / DAY
    second_daily = runs / "daily" / DOMAIN / "v1" / SECOND_DAY
    monthly = runs / "monthly" / DOMAIN / "v1" / DAY

    copy(
        only(daily / "cams", "cams_inversion_v25r1_*.nc"),
        bundle / "cams" / f"cams_inversion_v25r1_{DAY}.nc",
    )
    # Cuts of other CAMS products, for the CAMS unit tests
    for path in [*current.glob("cams/cams_eac4_*.nc"), *current.glob("cams/cams_forecasts_*.nc")]:
        copy(path, bundle / "cams" / path.name)

    for path in daily.glob("cmaq/template_*.nc"):
        copy(path, bundle / "cmaq" / path.name)
    for run, day in [(daily, DAY), (second_daily, SECOND_DAY)]:
        copy(run / "cmaq" / day, bundle / "cmaq" / day)
        copy(run / "mcip" / day, bundle / "mcip" / day)
        copy(run / "input" / "test_obs.pic.gz", bundle / "obs" / f"test_obs_{day}.pic.gz")

    for name in ["input", "run-cmaq", "simulobs.pic.gz"]:
        copy(daily / name, bundle / "daily-run" / name)

    # The monthly inversion's inputs: the prior and boundary map for the
    # period, and ICON and BCON after bias correction, which corrects the
    # monthly run's copies of the daily runs' files
    copy(monthly / "input", bundle / "monthly-run" / "input")
    # The prior for the period, which post-processing reads
    copy(
        monthly / "prior" / "outputs" / "prior-emissions.nc",
        bundle / "monthly-run" / "prior" / "prior-emissions.nc",
    )
    for day in [DAY, SECOND_DAY]:
        year, month, dom = day.split("-")
        copy(
            monthly / DOMAIN / "daily" / year / month / dom / "cmaq" / day,
            bundle / "monthly-run" / "cmaq" / day,
        )
    posterior = monthly / "archive" / "openmethane-latest" / "posterior-multipliers.nc"
    copy(posterior, bundle / "fourdvar" / posterior.name)

    domain = bundle / "domains" / DOMAIN / "v1"
    copy(daily / f"domain.{DOMAIN}.nc", domain / f"domain.{DOMAIN}.nc")
    copy(daily / "wrf" / DOMAIN / "geo_em.d01.nc", domain / "geo_em.d01.nc")

    # The monthly run's templates are the daily runs', so one copy serves both
    copy(daily / "templates", bundle / "templates")
    record = f"emis_record_{SECOND_DAY}.nc"
    copy(second_daily / "templates" / "record" / record, bundle / "templates" / "record" / record)

    # Observations in an older format, for the legacy-format test
    legacy = Path("obs", "legacy", f"test_obs_{SECOND_DAY}.pic.gz")
    if not (current / legacy).exists():
        # Bundles before daily-test-data.20261203 kept it in obs/
        legacy = Path("obs", legacy.name)
    copy(current / legacy, bundle / "obs" / "legacy" / legacy.name)

    copy(
        daily / "prior" / "outputs" / "prior-emissions.nc", bundle / "prior" / "prior-emissions.nc"
    )


def monthly_copy_differences(runs: Path, monthly: Path, day: str) -> list[str]:
    """Bundled files of a daily run that differ from the monthly run's copy of them."""
    daily = runs / "daily" / DOMAIN / "v1" / day
    year, month, dom = day.split("-")
    copied = monthly / DOMAIN / "daily" / year / month / dom
    paths = [
        *(path.relative_to(daily) for path in (daily / "mcip").rglob("*") if path.is_file()),
        Path("input", "test_obs.pic.gz"),
        Path("templates", "record", f"emis_record_{day}.nc"),
    ]
    return [
        str(path)
        for path in paths
        if not (copied / path).is_file()
        or not filecmp.cmp(daily / path, copied / path, shallow=False)
    ]


def only(folder: Path, pattern: str) -> Path:
    matches = list(folder.glob(pattern))
    if len(matches) != 1:
        sys.exit(f"Expected one {pattern} in {folder}, found {len(matches)}")
    return matches[0]


def copy(source: Path, destination: Path):
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, destination)
    else:
        shutil.copy2(source, destination)


def crop_tropomi(source: Path, destination: Path):
    """Copy a TropOMI granule, keeping only the scanlines that cross the box."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    with netCDF4.Dataset(source) as src:
        lat, lon = src["PRODUCT/latitude"][0], src["PRODUCT/longitude"][0]
        inside = (lat >= LAT_MIN) & (lat <= LAT_MAX) & (lon >= LON_MIN) & (lon <= LON_MAX)
        rows = np.flatnonzero(inside.any(axis=1))
        keep = slice(rows.min(), rows.max() + 1)

        def copy_group(src_group, dst_group):
            dst_group.setncatts({name: src_group.getncattr(name) for name in src_group.ncattrs()})
            for name, dim in src_group.dimensions.items():
                size = keep.stop - keep.start if name == "scanline" else len(dim)
                dst_group.createDimension(name, None if dim.isunlimited() else size)
            for name, var in src_group.variables.items():
                attributes = {a: var.getncattr(a) for a in var.ncattrs()}
                out = dst_group.createVariable(
                    name,
                    var.datatype,
                    var.dimensions,
                    zlib=True,
                    fill_value=attributes.pop("_FillValue", None),
                )
                out.setncatts(attributes)
                var.set_auto_maskandscale(False)
                out.set_auto_maskandscale(False)
                index = tuple(keep if d == "scanline" else slice(None) for d in var.dimensions)
                out[...] = var[index] if var.dimensions else var.getValue()
            for name, group in src_group.groups.items():
                copy_group(group, dst_group.createGroup(name))

        with netCDF4.Dataset(destination, "w") as dst:
            copy_group(src, dst)


def pack(folder: Path, archive: Path):
    """Pack `folder` as a gzipped tarball, with no owners and no gzip timestamp."""
    with (
        archive.open("wb") as raw,
        gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as tar,
    ):
        for path in sorted(folder.rglob("*")):
            info = tar.gettarinfo(path, arcname=path.relative_to(folder).as_posix())
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            if path.is_file():
                with path.open("rb") as file:
                    tar.addfile(info, file)
            else:
                tar.addfile(info)


def update_bundles_file(url: str, sha256: str):
    head, entry, rest = BUNDLES_FILE.read_text().partition("\nopenmethane:\n")
    rest = re.sub(r"^  url: .*$", f"  url: {url}", rest, count=1, flags=re.MULTILINE)
    rest = re.sub(r"^  sha256: .*$", f"  sha256: {sha256}", rest, count=1, flags=re.MULTILINE)
    BUNDLES_FILE.write_text(head + entry + rest)


def install(archive: Path, sha256: str, dest: Path):
    """Unpack `archive` into the test cache, marked as `fetch_archive` marks it."""
    unpacking = dest.with_name(f"{dest.name}.unpacking")
    shutil.rmtree(unpacking, ignore_errors=True)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(unpacking, filter="data")
    (unpacking / ARCHIVE_MARKER).write_text(f"{sha256}\n")
    shutil.rmtree(dest, ignore_errors=True)
    unpacking.replace(dest)


if __name__ == "__main__":
    main()
