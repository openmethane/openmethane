"""Download CAMS methane products from the Atmosphere Data Store (ADS)"""

import concurrent.futures
import datetime
import os
import pathlib
import tempfile
import time
import typing
import zipfile

import cdsapi
import requests
import xarray as xr
from attrs import frozen

from openmethane.domain.reader import open_domain
from openmethane.util.logger import get_logger

logger = get_logger(__name__)

INVERSION_DATASET = "cams-global-greenhouse-gas-inversion"
INVERSION_DEFAULT_VERSION = "v25r1"

RANGE_CHUNK_BYTES = 32 * 1024 * 1024
RANGE_CONNECTIONS = 4
RANGE_BLOCK_BYTES = 64 * 1024
"""Bytes read at a time, all of which a dropped connection loses if it drops mid-block"""
RANGE_RETRIES = 6
"""Attempts in a row that write nothing before a byte range is set aside as stalled"""
RANGE_BACKOFF_SECONDS = 5


class RangeStalled(RuntimeError):
    """A byte range stopped making progress before it was complete"""

    def __init__(self, resume_at: int, end: int):
        super().__init__(f"bytes {resume_at}-{end} made no progress in {RANGE_RETRIES} attempts")
        self.resume_at = resume_at
        self.end = end


def _download_range(url: str, file_descriptor: int, start: int, end: int):
    """Fetch bytes [start, end] of `url` into the file descriptor at the same offset

    A dropped connection resumes from the byte after the last one written, and only
    attempts that write nothing count towards `RANGE_RETRIES`.
    """
    offset = start
    stalled_attempts = 0
    while offset <= end:
        attempt_start = offset
        try:
            with requests.get(
                url, headers={"Range": f"bytes={offset}-{end}"}, timeout=120, stream=True
            ) as response:
                response.raise_for_status()
                if response.status_code != 206:
                    raise RuntimeError(  # noqa: TRY301
                        f"{url} ignored the Range header (HTTP {response.status_code})"
                    )
                content_range = response.headers.get("Content-Range", "")
                if not content_range.startswith(f"bytes {offset}-"):
                    raise RuntimeError(  # noqa: TRY301
                        f"asked for bytes {offset}-{end} but got {content_range!r}"
                    )
                for block in response.iter_content(chunk_size=RANGE_BLOCK_BYTES):
                    os.pwrite(file_descriptor, block, offset)
                    offset += len(block)
            if offset != end + 1:
                raise RuntimeError(  # noqa: TRY301
                    f"short read for bytes {attempt_start}-{end}: got {offset - attempt_start}"
                )
        except (requests.RequestException, RuntimeError) as err:
            if offset > attempt_start:
                stalled_attempts = 0
                logger.warning(f"resuming at byte {offset} of {start}-{end} after: {err}")
                continue
            stalled_attempts += 1
            if stalled_attempts == RANGE_RETRIES:
                raise RangeStalled(offset, end) from err
            logger.warning(f"retrying bytes {offset}-{end} after: {err}")
            time.sleep(RANGE_BACKOFF_SECONDS * 2 ** (stalled_attempts - 1))


def download_in_ranges(
    url: str,
    destination: pathlib.Path,
    size: int,
    connections: int = RANGE_CONNECTIONS,
    chunk_bytes: int = RANGE_CHUNK_BYTES,
):
    """Download `url` to `destination` using parallel byte-range requests

    The ADS serves each connection slowly, so a 2 GB file takes hours when fetched
    serially. A range that stalls is tried again from where it stopped once the
    others have finished, so the download only fails when a whole round of
    attempts writes nothing.
    """
    pending = [(start, min(start + chunk_bytes, size) - 1) for start in range(0, size, chunk_bytes)]
    file_descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    try:
        os.ftruncate(file_descriptor, size)
        while pending:
            with concurrent.futures.ThreadPoolExecutor(max_workers=connections) as pool:
                futures = [
                    pool.submit(_download_range, url, file_descriptor, start, end)
                    for start, end in pending
                ]
            stalls = []
            for future in futures:
                try:
                    future.result()
                except RangeStalled as stall:
                    stalls.append(stall)
            stalled = [(stall.resume_at, stall.end) for stall in stalls]
            if stalled == pending:
                raise RuntimeError(
                    f"downloading {url} made no progress: {len(stalled)} byte ranges stalled"
                ) from stalls[0]
            if stalled:
                logger.warning(f"{len(stalled)} byte ranges stalled, trying them again")
            pending = stalled
    finally:
        os.close(file_descriptor)


def months_in_range(start: datetime.date, end: datetime.date) -> list[tuple[int, int]]:
    """Calendar months touched by the inclusive date range"""
    months = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return months


def inversion_month_file(directory: pathlib.Path, version: str, year: int, month: int):
    """Where one month of the global CAMS inversion is kept in `directory`

    Each product has its own folder in `directory`. The inversion's release is part
    of its folder's name, because each release re-processes past dates and a file
    from another release must never be reused.
    """
    return directory / f"inversion_{version}" / f"{year:04d}-{month:02d}.nc"


def download_inversion(
    start: datetime.date,
    end: datetime.date,
    version: str,
    directory: pathlib.Path,
    client=None,
) -> list[pathlib.Path]:
    """Download the global CAMS inversion files for each month in the date range

    Returns one file per month, at `inversion_month_file` in `directory`. A month
    whose file is already there is used without contacting the ADS, so several runs
    can share a directory. Each file only appears once it's complete, and each must
    be from the release asked for.
    """
    monthly_files = []
    for year, month in months_in_range(start, end):
        destination = inversion_month_file(directory, version, year, month)
        if destination.exists():
            logger.info(f"reusing the CAMS inversion for {year}-{month:02d} in {destination}")
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            retrieve_inversion_month(year, month, version, destination, client)
        with xr.open_dataset(destination) as month_file:
            if month_file.attrs.get("release") != version:
                raise RuntimeError(f"{destination} is not the CAMS inversion {version}")
        monthly_files.append(destination)
    return monthly_files


def request_inversion_month(year: int, month: int, version: str, client=None):
    """Ask the ADS for one month of CAMS inversion CH4 concentration

    Returns the ADS's result once the file is ready, with its `location` and
    `content_length`, without downloading it.
    """
    client = client or cdsapi.Client()
    request = {
        "variable": "methane",
        "quantity": "concentration",
        "input_observations": "surface_satellite",
        "time_aggregation": "instantaneous",
        "version": version,
        "year": f"{year:04d}",
        "month": f"{month:02d}",
    }
    try:
        return client.retrieve(INVERSION_DATASET, request)
    except Exception as err:
        raise RuntimeError(
            f"The CAMS inversion {version} has no methane concentration for "
            f"{year:04d}-{month:02d}, or the request failed: {err}. "
            "The inversion adds a year of data roughly once a year; set "
            "CAMS_PRODUCT=forecasts for dates it does not cover yet."
        ) from err


def retrieve_inversion_month(
    year: int, month: int, version: str, destination: pathlib.Path, client=None
) -> pathlib.Path:
    """Download one month of CAMS inversion CH4 concentration, extracted to a netCDF file

    The ADS delivers a global monthly file as a zip, and cannot subset by area. The
    zip is downloaded and extracted in a hidden folder beside `destination`, then
    linked into place, so a run sharing the folder never reads part of a file. If
    another run saved the month first, its file is kept.
    """
    result = request_inversion_month(year, month, version, client)

    with tempfile.TemporaryDirectory(
        dir=destination.parent, prefix=f".{destination.stem}-"
    ) as scratch:
        archive = pathlib.Path(scratch) / "inversion.zip"
        logger.info(f"downloading {result.content_length / 1e9:.2f} GB for {year}-{month:02d}")
        download_in_ranges(result.location, archive, result.content_length)
        with zipfile.ZipFile(archive) as archive_zip:
            members = [name for name in archive_zip.namelist() if name.endswith(".nc")]
            if len(members) != 1:
                raise RuntimeError(f"expected one netCDF in the CAMS archive, found {members}")
            extracted = archive_zip.extract(members[0], scratch)
        # a link never replaces a file another run put there while this one was
        # downloading, which a run may already have open
        try:
            os.link(extracted, destination)
        except FileExistsError:
            logger.info(f"another run already saved {destination}, using that")
    return destination


DOMAIN_PADDING_DEGREES = 3.0
INVERSION_VARIABLES = ["CH4", "ps", "hyam", "hybm"]


def padded_domain_bounds(
    domain_file: pathlib.Path, padding: float = DOMAIN_PADDING_DEGREES
) -> tuple[float, float, float, float]:
    """South, north, west and east edges of the domain, widened by `padding` degrees"""
    with open_domain(domain_file) as domain:
        return (
            float(domain.lat.min()) - padding,
            float(domain.lat.max()) + padding,
            float(domain.lon.min()) - padding,
            float(domain.lon.max()) + padding,
        )


def cut_inversion_to_domain(
    monthly_files: list[pathlib.Path],
    domain_file: pathlib.Path,
    start: datetime.date,
    end: datetime.date,
    destination: pathlib.Path,
):
    """Keep only the methane, pressure and domain needed from the global monthly files

    The time axis keeps the 00:00 step after `end`, because the reader takes the
    latest CAMS step at or before each model time. That step is only present when
    `end` is not the last day of a month, since each monthly file stops at 18:00 on
    its last day.
    """
    lat_min, lat_max, lon_min, lon_max = padded_domain_bounds(domain_file)
    time_start = datetime.datetime.combine(start, datetime.time())
    time_end = datetime.datetime.combine(end + datetime.timedelta(days=1), datetime.time())

    pieces = []
    release = None
    for path in monthly_files:
        with xr.open_dataset(path) as monthly:
            release = monthly.attrs["release"]
            piece = monthly[INVERSION_VARIABLES].sel(
                latitude=slice(lat_min, lat_max),
                longitude=slice(lon_min, lon_max),
                time=slice(time_start, time_end),
            )
            pieces.append(piece.load())
    cut = xr.concat(pieces, dim="time", data_vars="minimal")
    # the source packs CH4 into int16 with a scale and offset specific to each month,
    # which must not be reapplied to the other months
    for variable in cut.variables.values():
        variable.encoding = {}
    cut.attrs.update(
        {
            "title": "CAMS inversion CH4 cut to the Open Methane domain",
            "cams_product": "inversion",
            "cams_release": release,
        }
    )
    cut.to_netcdf(destination)


def forecasts_by_valid_time(forecasts: xr.Dataset) -> xr.Dataset:
    """Replace the forecast start and lead time of the ADS file by a single valid time"""
    ch4 = forecasts["ch4"].stack(step=("forecast_reference_time", "forecast_period"))
    ch4 = ch4.transpose("step", "pressure_level", "latitude", "longitude")
    return xr.Dataset(
        {"ch4": (("valid_time", "pressure_level", "latitude", "longitude"), ch4.values)},
        coords={
            "valid_time": ch4["valid_time"].values,
            "pressure_level": forecasts["pressure_level"].values,
            "latitude": forecasts["latitude"].values,
            "longitude": forecasts["longitude"].values,
        },
        attrs=forecasts.attrs,
    ).assign(ch4=lambda dataset: dataset["ch4"].assign_attrs(forecasts["ch4"].attrs))


@frozen
class PressureLevelProduct:
    """How to request a CAMS product on fixed pressure levels from the ADS"""

    dataset: str
    variable: str
    pressure_levels: tuple[str, ...]
    time_field: str
    """The request field that selects the times of each day"""
    times: tuple[str, ...]
    to_valid_time: typing.Callable[[xr.Dataset], xr.Dataset] | None = None
    """Puts the delivered file on one valid time axis, if it does not arrive that way"""


# fmt: off
EAC4 = PressureLevelProduct(
    dataset="cams-global-reanalysis-eac4",
    variable="methane_chemistry",
    pressure_levels=(
        "1", "2", "3", "5", "7", "10", "20",
        "30", "50", "70", "100", "150", "200",
        "250", "300", "400", "500", "600", "700",
        "800", "850", "900", "925", "950", "1000",
    ),
    time_field="time",
    times=tuple(f"{hour:02d}:00" for hour in range(0, 24, 3)),
)
FORECASTS = PressureLevelProduct(
    dataset="cams-global-greenhouse-gas-forecasts",
    variable="methane",
    # the CMAQ model top is 50 hPa, so higher levels never reach ICON or BCON
    pressure_levels=(
        "50", "70", "100", "150", "200", "250", "300", "400", "500",
        "600", "700", "800", "850", "900", "925", "950", "1000",
    ),
    time_field="leadtime_hour",
    # the shortest leads of the daily 00Z forecast that give the inversion's 6-hourly steps
    times=("0", "6", "12", "18"),
    to_valid_time=forecasts_by_valid_time,
)
# fmt: on
PRESSURE_LEVEL_PRODUCTS = {"eac4": EAC4, "forecasts": FORECASTS}


def download_pressure_levels(  # noqa: PLR0913, PLR0917
    product: str,
    start: datetime.date,
    end: datetime.date,
    destination: pathlib.Path,
    domain_file: pathlib.Path,
    client=None,
):
    """Download a CAMS product on pressure levels over the domain, for each day from start to end

    The ADS cuts each request to the domain and its padding. One request is made per
    calendar month, because a month of the forecasts' 0.1° grid over Australia is
    still a few GB, and each is fetched with parallel range requests.
    """
    client = client or cdsapi.Client()
    spec = PRESSURE_LEVEL_PRODUCTS[product]
    south, north, west, east = padded_domain_bounds(domain_file)
    with tempfile.TemporaryDirectory(dir=destination.parent) as scratch:
        pieces = []
        for year, month in months_in_range(start, end):
            first_of_month = datetime.date(year, month, 1)
            next_month = (first_of_month + datetime.timedelta(days=32)).replace(day=1)
            chunk_start = max(start, first_of_month)
            chunk_end = min(end, next_month - datetime.timedelta(days=1))
            request = {
                "variable": spec.variable,
                "pressure_level": list(spec.pressure_levels),
                "date": f"{chunk_start.isoformat()}/{chunk_end.isoformat()}",
                spec.time_field: list(spec.times),
                "area": [north, west, south, east],
                "data_format": "netcdf_zip",
            }
            result = client.retrieve(spec.dataset, request)
            archive = pathlib.Path(scratch) / f"{year}-{month:02d}.zip"
            logger.info(f"downloading {result.content_length / 1e6:.0f} MB for {year}-{month:02d}")
            download_in_ranges(result.location, archive, result.content_length)
            with xr.open_dataset(_extract_netcdf(archive, pathlib.Path(scratch))) as delivered:
                piece = spec.to_valid_time(delivered) if spec.to_valid_time else delivered
                pieces.append(piece.load())
        downloaded = xr.concat(pieces, dim="valid_time", data_vars="minimal")
    for variable in downloaded.variables.values():
        variable.encoding = {}
    downloaded.attrs["cams_product"] = product
    downloaded.to_netcdf(destination)


def _extract_netcdf(retrieved: pathlib.Path, directory: pathlib.Path) -> pathlib.Path:
    """The netCDF the ADS delivered, which may be inside a zip"""
    if not zipfile.is_zipfile(retrieved):
        return retrieved
    with zipfile.ZipFile(retrieved) as archive_zip:
        members = [name for name in archive_zip.namelist() if name.endswith(".nc")]
        if len(members) != 1:
            raise RuntimeError(f"expected one netCDF in the CAMS archive, found {members}")
        return pathlib.Path(archive_zip.extract(members[0], directory))
