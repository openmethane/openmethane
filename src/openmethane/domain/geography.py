#
# Copyright 2026 The Superpower Institute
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
"""WPS's static geography data, which geogrid reads.

UCAR publishes it as archives, each unpacking to a folder per dataset. The
archives a spec needs are fetched into a cache, a folder per archive, and the
datasets linked into one folder, since geogrid reads a single
`geog_data_path`.
"""

import logging
import pathlib
from collections.abc import Iterable

import attrs
import requests

from openmethane.util.download import fetch_archive

logger = logging.getLogger(__name__)

WPS_FILES_URL = "https://www2.mmm.ucar.edu/wrf/src/wps_files"


@attrs.frozen
class GeographyArchive:
    """One of UCAR's geography data archives."""

    name: str
    """The archive's folder in the cache"""
    file: str
    """The file name under `WPS_FILES_URL`"""
    sha256: str
    size: int
    """Bytes, as served"""
    root: str
    """The folder in the archive holding a folder per dataset, or "" for the top"""

    @property
    def url(self) -> str:
        return f"{WPS_FILES_URL}/{self.file}"


HIGH_RES = GeographyArchive(
    name="high-res",
    file="geog_high_res_mandatory.tar.gz",
    sha256="89b026b9db0a03c0c995e53b4a1d99663af1f6bda21b3b34c3c2c07386da5493",
    size=2772782816,
    root="WPS_GEOG",
)
"""WPS's mandatory data at high resolution, including `modis_30s_lake`. About 30 GB unpacked"""

LOW_RES = GeographyArchive(
    name="low-res",
    file="geog_low_res_mandatory.tar.gz",
    sha256="cbdbcc43554d946a38cbce658b7d563afd7a2889f2c0735b8aa3f2206c7256e7",
    size=149872777,
    root="WPS_GEOG_LOW_RES",
)
"""WPS's mandatory data at low resolution, which `geog_data_res = lowres` reads"""

MODIS_15S_LAKE = GeographyArchive(
    name="modis-15s-lake",
    file="modis_landuse_20class_15s_with_lakes.tar.gz",
    sha256="03e5173f9d8343e5d363fe59667ada5e531c8b2c0fa9f178c0ccb406b1959d37",
    size=83851162,
    root="",
)
"""MODIS land use with lakes at 15″, which `modis_15s_lake` reads"""

ARCHIVES = (HIGH_RES, LOW_RES, MODIS_15S_LAKE)


def needed_archives(geog_data_res: Iterable[str]) -> list[GeographyArchive]:
    """
    The archives holding the data each domain's `geog_data_res` selects.

    A domain using `lowres` reads the low-resolution package, and any other
    reads the high-resolution one. Datasets outside these archives, such as
    USGS land use, aren't fetched.
    """
    needed = set()
    for value in geog_data_res:
        keywords = value.split("+")
        needed.add(LOW_RES if "lowres" in keywords else HIGH_RES)
        if "modis_15s_lake" in keywords:
            needed.add(MODIS_15S_LAKE)
    return [archive for archive in ARCHIVES if archive in needed]


def fetch_geography(
    archives: Iterable[GeographyArchive],
    cache_path: pathlib.Path,
    *,
    session: requests.Session | None = None,
) -> list[pathlib.Path]:
    """
    Fetch archives into the cache, unless already there.

    Returns
    -------
    Each archive's folder of datasets.

    Raises
    ------
    DownloadFailed
        If an archive can't be downloaded, or doesn't have the expected hash.
    """
    roots = []
    for archive in archives:
        destination = cache_path / archive.name
        logger.info(
            f"using {archive.file} from {destination}, downloading it"
            f" ({archive.size / 1e9:.1f} GB) if it isn't there"
        )
        unpacked = fetch_archive(archive.url, archive.sha256, destination, session=session)
        roots.append(unpacked / archive.root)
    return roots


def link_geography(roots: Iterable[pathlib.Path], destination: pathlib.Path) -> pathlib.Path:
    """
    Link every dataset in `roots` into one folder, for geogrid's `geog_data_path`.

    A dataset in more than one root is linked from the first. Links from an
    earlier run, perhaps to another cache, are replaced.
    """
    destination.mkdir(parents=True, exist_ok=True)
    linked = set()
    for root in roots:
        for dataset in sorted(root.iterdir()):
            if not dataset.is_dir() or dataset.name in linked:
                continue
            link = destination / dataset.name
            if link.is_symlink():
                link.unlink()
            link.symlink_to(dataset.resolve())
            linked.add(dataset.name)
    return destination
