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
"""The version of the domain file format, and opening a domain file.

The format is specified in `docs/reference/domain-format.md`.
"""

import logging
import os

import xarray as xr

logger = logging.getLogger(__name__)

DOMAIN_FORMAT_VERSION = 1
"""The version of the domain file format that `create_domain` writes"""


class DomainFormatError(ValueError):
    """A domain file is in a format this version of openmethane can't read."""


def check_domain_format(ds: xr.Dataset, source: str | os.PathLike) -> int:
    """
    Check a domain's `domain_format_version` against the version openmethane writes.

    Files in an older format, or with no version, which openmethane-prior's
    `create_prior_domain.py` writes, stay readable: they carry everything
    openmethane reads from them today. A newer version may have changed what
    an attribute or variable means, so it is refused.

    Parameters
    ----------
    ds
        The open domain.
    source
        Where the domain came from, for messages.

    Returns
    -------
    The file's format version, 0 for a file with none.

    Raises
    ------
    DomainFormatError
        If the file's format is newer than `DOMAIN_FORMAT_VERSION`.
    """
    version = int(ds.attrs.get("domain_format_version", 0))
    if version > DOMAIN_FORMAT_VERSION:
        raise DomainFormatError(
            f"Domain {source} is in format version {version}, but this version of"
            f" openmethane reads up to version {DOMAIN_FORMAT_VERSION}"
        )
    if version < DOMAIN_FORMAT_VERSION:
        found = f"format version {version}" if version else "no domain_format_version"
        logger.warning(
            f"Domain {source} has {found}, older than the current format"
            f" ({DOMAIN_FORMAT_VERSION}). It is still read, but lacks the land and water"
            " fractions and the WRF geometry"
        )
    return version


def open_domain(path: str | os.PathLike) -> xr.Dataset:
    """
    Open a domain file, after checking its format version.

    Use as `with open_domain(path) as ds:`, like `xarray.open_dataset`.

    Raises
    ------
    DomainFormatError
        If the file's format is newer than this version of openmethane reads.
    """
    ds = xr.open_dataset(path)
    try:
        check_domain_format(ds, path)
    except DomainFormatError:
        ds.close()
        raise
    return ds
