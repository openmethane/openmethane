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
"""Read domain files.

The format is specified in `docs/reference/domain-format.md`.
"""

import logging
import os
import pathlib

import pyproj
import xarray as xr

logger = logging.getLogger(__name__)

DOMAIN_FORMAT_VERSION = 1
"""The newest domain file format openmethane reads, and the one `create_domain` writes"""


class DomainFormatError(ValueError):
    """A domain file is in a format this version of openmethane can't read."""


def check_domain_format(ds: xr.Dataset, source: str | os.PathLike) -> int:
    """
    Check a domain's `domain_format_version` against the version openmethane writes.

    Files in an older format, or with no version, which openmethane-prior's
    `create_prior_domain.py` writes, stay readable for the grid and
    projection. They lack the WRF geometry and `btrim`, so the WRF step and
    CMAQ preprocessing refuse them. A newer version may have changed what an
    attribute or variable means, so it is refused.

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
            " fractions, the WRF geometry and btrim"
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


def domain_geo_em(path: str | os.PathLike) -> tuple[pathlib.Path, str]:
    """
    Where a domain's `geo_em` file is, beside the domain file, and its expected SHA-256.

    Raises
    ------
    DomainFormatError
        If the domain file names no `geo_em`, as in files older than format
        version 1, or its format is newer than openmethane reads.
    """
    path = pathlib.Path(path)
    with open_domain(path) as ds:
        name = ds.attrs.get("geo_em_file")
        sha256 = ds.attrs.get("geo_em_sha256")
    if not name or not sha256:
        raise DomainFormatError(
            f"Domain {path} names no geo_em file: it predates domain format version 1"
        )
    return path.parent / str(name), str(sha256)


def domain_btrim(path: str | os.PathLike) -> int:
    """
    The trim MCIP applies to a domain: cells removed from each edge of the WRF
    grid before the boundary cell. It is MCIP's `BTRIM`.

    Raises
    ------
    DomainFormatError
        If the domain file has no `btrim`, as in files older than format
        version 1, or its format is newer than openmethane reads.
    """
    with open_domain(path) as ds:
        btrim = ds.attrs.get("btrim")
    if btrim is None:
        raise DomainFormatError(
            f"Domain {path} has no btrim attribute: it predates domain format version 1"
        )
    return int(btrim)


def _crs_from_dataset(ds: xr.Dataset) -> pyproj.CRS:
    """Build the projection from an open domain dataset"""
    # CF gives each data variable a `grid_mapping` attribute naming the variable
    # that carries the projection, so the name is read rather than assumed.
    names = {
        variable.attrs["grid_mapping"]
        for variable in ds.data_vars.values()
        if "grid_mapping" in variable.attrs
    }

    if not names:
        raise ValueError("No variable in the domain declares a `grid_mapping` attribute")
    if len(names) > 1:
        raise ValueError(f"The domain declares more than one grid mapping: {sorted(names)}")

    return pyproj.CRS.from_cf(ds[names.pop()].attrs)


def domain_crs(domain_file) -> pyproj.CRS:
    """
    Read the projection a domain's `x` and `y` coordinates are defined in

    Open Methane domains are on a Lambert conformal conic grid described by a CF
    grid mapping variable, so the projection is built from that rather than being
    reconstructed from the domain's attributes.
    """
    with open_domain(domain_file) as ds:
        return _crs_from_dataset(ds)


def domain_bounding_box(domain_file, crs: pyproj.CRS) -> list[float]:
    """
    Read a bounding box covering a domain from its definition file

    The box is taken from `x_bounds` and `y_bounds`, which hold the outer edges of
    each cell, so it covers the domain's full extent rather than only its cell
    centres.

    Returns `[left, bottom, right, top]` in `crs`.

    The projected edges of a domain are not straight in a geographic CRS, so the
    conversion samples along them rather than transforming the four corners,
    which would draw the box inside the domain it is meant to contain.
    """
    with open_domain(domain_file) as ds:
        domain = _crs_from_dataset(ds)
        x_bounds = ds["x_bounds"].to_numpy()
        y_bounds = ds["y_bounds"].to_numpy()

    transformer = pyproj.Transformer.from_crs(domain, crs, always_xy=True)
    left, bottom, right, top = transformer.transform_bounds(
        x_bounds.min(), y_bounds.min(), x_bounds.max(), y_bounds.max()
    )

    return [float(left), float(bottom), float(right), float(top)]
