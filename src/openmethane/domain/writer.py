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
"""Write a domain file from geogrid's output.

The domain's grid is the CMAQ grid: the WRF mass grid in `geo_em` with
`btrim + nthik` cells removed from each edge, as MCIP removes them. The format
is specified in `docs/reference/domain-format.md`.
"""

import hashlib
import math
import pathlib
import re

import attrs
import numpy as np
import pyproj
import xarray as xr

from openmethane.domain.format import DOMAIN_FORMAT_VERSION
from openmethane.util.system import get_timestamped_command, get_version
from openmethane.wrf.geometry import DomainGeometry

NTHIK = 1
"""Boundary cells MCIP removes from each edge after `btrim`"""

EARTH_RADIUS = 6370000.0
"""WRF's spherical Earth, in metres"""

GRID_MAPPING = "lambert_conformal"
"""Name of the variable holding the CF grid mapping"""

CELL_NAME_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


class DomainError(ValueError):
    """A domain can't be written from the inputs given."""


@attrs.frozen
class ParentDomain:
    """The domain a nest sits in, as the nest's domain file records it."""

    name: str
    version: str
    btrim: int
    """The parent's trim, which places its CMAQ grid inside its WRF grid"""


@attrs.frozen
class LandWater:
    """
    Land and water fractions on the `geo_em` mass grid, before trimming.

    Both are fractions of each cell's area. Inland water is part of land, so
    land without inland water is `land_area_fraction - inland_water_area_fraction`.
    """

    land_area_fraction: np.ndarray
    """Not ocean: land, lakes and wetlands"""
    inland_water_area_fraction: np.ndarray
    """Lakes, reservoirs and other inland water"""
    source: str
    """The land use data the fractions came from"""


def file_sha256(path: pathlib.Path) -> str:
    """SHA-256 of a file's contents, as hex."""
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def encode_cell_index(value: int) -> str:
    """
    Encode a grid index for a cell name, as openmethane-prior does.

    Published domains already carry names made this way, and results use them
    to identify cells, so the encoding must stay as it is.
    """
    base = len(CELL_NAME_ALPHABET)
    remaining = value
    output = ""
    i = 1
    while i == 1 or remaining > 0:
        digit = remaining % (base**i)
        if digit != 0:
            remaining -= digit
        remaining = remaining // (base**i)
        i += 1
        output = f"{CELL_NAME_ALPHABET[digit]}{output}"
    return output


def cell_names(slug: str, n_x: int, n_y: int) -> np.ndarray:
    """A unique name for each cell, `<slug>.<x>.<y>`, shaped (y, x)."""
    return np.array(
        [
            [f"{slug}.{encode_cell_index(x)}.{encode_cell_index(y)}" for x in range(n_x)]
            for y in range(n_y)
        ],
        dtype=object,
    )


def domain_crs(geo_em: xr.Dataset) -> pyproj.CRS:
    """
    The projection of a domain's `x` and `y`, as MCIP defines it.

    The origin of `x` and `y` is on the standard longitude at the midpoint of
    the two true latitudes, where MCIP puts `XCENT` and `YCENT`. Published
    domains encode it as a projection centred on the outermost domain's centre
    (`MOAD_CEN_LAT`), shifted by a false northing, and that encoding is kept so
    their grid mappings don't change.
    """
    truelat1 = float(geo_em.attrs["TRUELAT1"])
    truelat2 = float(geo_em.attrs["TRUELAT2"])
    stand_lon = float(geo_em.attrs["STAND_LON"])
    params = {
        "proj": "lcc",
        "lat_1": truelat1,
        "lat_2": truelat2,
        "lat_0": float(geo_em.attrs["MOAD_CEN_LAT"]),
        "lon_0": stand_lon,
        "a": EARTH_RADIUS,
        "b": EARTH_RADIUS,
    }
    easting, northing = pyproj.Proj(**params)(stand_lon, (truelat1 + truelat2) / 2)
    return pyproj.CRS.from_dict(params | {"x_0": -easting, "y_0": -northing})


def _check_geo_em(geometry: DomainGeometry, geo_em: xr.Dataset) -> None:
    """Check that `geo_em` is geogrid's output for `geometry`."""
    if geometry.map_proj != "lambert" or int(geo_em.attrs["MAP_PROJ"]) != 1:
        raise DomainError(
            f"Domain {geometry.name}: only the Lambert conformal projection is supported"
        )

    expected = {
        "WEST-EAST_GRID_DIMENSION": geometry.e_we,
        "SOUTH-NORTH_GRID_DIMENSION": geometry.e_sn,
        "DX": geometry.dx,
        "DY": geometry.dy,
        "TRUELAT1": geometry.truelat1,
        "TRUELAT2": geometry.truelat2,
        "STAND_LON": geometry.stand_lon,
    }
    if geometry.is_nest:
        expected |= {
            "parent_grid_ratio": geometry.parent_grid_ratio,
            "i_parent_start": geometry.i_parent_start,
            "j_parent_start": geometry.j_parent_start,
        }
    # geo_em holds single-precision floats
    mismatched = [
        f"{key} is {geo_em.attrs[key]} in geo_em, {value} in the geometry"
        for key, value in expected.items()
        if not math.isclose(float(geo_em.attrs[key]), value, rel_tol=1e-6, abs_tol=1e-4)
    ]
    if mismatched:
        raise DomainError(
            f"geo_em doesn't match the geometry of domain {geometry.name}: {'; '.join(mismatched)}"
        )


def _check_reference_point(geometry: DomainGeometry, geo_em: xr.Dataset, crs: pyproj.CRS) -> None:
    """
    Check that an outer domain's reference point is where geogrid put it.

    A nest has no reference point of its own: WPS places it by
    `i_parent_start` and `j_parent_start`, which `_check_geo_em` checks.
    """
    if geometry.is_nest:
        return
    proj = pyproj.Proj(crs)
    centre_x, centre_y = proj(float(geo_em.attrs["CEN_LON"]), float(geo_em.attrs["CEN_LAT"]))
    # ref_x and ref_y are 1-based on the mass grid, whose centre is e_we / 2
    if geometry.ref_x is not None:
        centre_x += (geometry.ref_x - geometry.e_we / 2) * geometry.dx
    if geometry.ref_y is not None:
        centre_y += (geometry.ref_y - geometry.e_sn / 2) * geometry.dy
    ref_x, ref_y = proj(geometry.ref_lon, geometry.ref_lat)
    # geo_em's single-precision centre is good to about a metre
    tolerance = min(geometry.dx, geometry.dy) / 100
    if abs(ref_x - centre_x) > tolerance or abs(ref_y - centre_y) > tolerance:
        raise DomainError(
            f"geo_em doesn't match the geometry of domain {geometry.name}: its reference point"
            f" is {ref_x - centre_x:.0f} m east and {ref_y - centre_y:.0f} m north of where"
            " geogrid put it"
        )


def _check_land_water(land_water: LandWater, shape: tuple[int, int]) -> None:
    """Check that the fractions are on the `geo_em` mass grid, and are fractions."""
    for name in ("land_area_fraction", "inland_water_area_fraction"):
        values = np.asarray(getattr(land_water, name))
        if values.shape != shape:
            raise DomainError(f"{name} is {values.shape}, but geo_em's mass grid is {shape}")
        if not np.all((values >= 0) & (values <= 1)):
            raise DomainError(f"{name} has values outside 0 to 1, or missing values")
    # Inland water is part of land, up to float rounding
    excess = np.asarray(land_water.inland_water_area_fraction) - np.asarray(
        land_water.land_area_fraction
    )
    if np.any(excess > 1e-6):
        raise DomainError(
            "inland_water_area_fraction is more than land_area_fraction in some cells"
        )


def _parent_attributes(geometry: DomainGeometry, parent: ParentDomain | None, btrim: int) -> dict:
    """The nesting attributes, which an outer domain doesn't have."""
    if not geometry.is_nest:
        if parent is not None:
            raise DomainError(f"Domain {geometry.name} isn't a nest, but was given a parent")
        return {}
    if parent is None or parent.name != geometry.parent:
        raise DomainError(
            f"Domain {geometry.name} is nested in {geometry.parent}, and needs it as its parent"
        )

    ratio = geometry.parent_grid_ratio
    # Only then does the nest's CMAQ grid start on a parent cell edge (#296).
    if (btrim + NTHIK) % ratio:
        raise DomainError(
            f"Domain {geometry.name}'s CMAQ grid doesn't line up with its parent's cells:"
            f" btrim + {NTHIK} ({btrim + NTHIK}) must be a multiple of the ratio ({ratio})"
        )
    nest_cells_in = (btrim + NTHIK) // ratio
    parent_cells_in = parent.btrim + NTHIK
    return {
        "parent_domain_name": parent.name,
        "parent_domain_version": parent.version,
        "wrf_parent_grid_ratio": ratio,
        "wrf_i_parent_start": geometry.i_parent_start,
        "wrf_j_parent_start": geometry.j_parent_start,
        "parent_cmaq_col_offset": geometry.i_parent_start - 1 - parent_cells_in + nest_cells_in,
        "parent_cmaq_row_offset": geometry.j_parent_start - 1 - parent_cells_in + nest_cells_in,
    }


def _geometry_attributes(geometry: DomainGeometry) -> dict:
    """The WRF projection and grid, named as in the namelist with a `wrf_` prefix."""
    attributes = {
        "wrf_map_proj": geometry.map_proj,
        "wrf_ref_lat": geometry.ref_lat,
        "wrf_ref_lon": geometry.ref_lon,
        "wrf_truelat1": geometry.truelat1,
        "wrf_truelat2": geometry.truelat2,
        "wrf_stand_lon": geometry.stand_lon,
    }
    # WPS centres the domain on the reference point when these are absent.
    if geometry.ref_x is not None:
        attributes["wrf_ref_x"] = geometry.ref_x
    if geometry.ref_y is not None:
        attributes["wrf_ref_y"] = geometry.ref_y
    attributes |= {
        "wrf_e_we": geometry.e_we,
        "wrf_e_sn": geometry.e_sn,
        "wrf_dx": float(geometry.dx),
        "wrf_dy": float(geometry.dy),
    }
    return attributes


def _wps_version(geo_em: xr.Dataset) -> str:
    """WPS version from geo_em's title, such as 'OUTPUT FROM GEOGRID V4.5'."""
    title = geo_em.attrs.get("TITLE", "")
    match = re.search(r"GEOGRID V(\S+)", title)
    if not match:
        raise DomainError(f"Can't read the WPS version from geo_em's title: {title!r}")
    return match.group(1)


def create_domain(  # noqa: PLR0913
    geometry: DomainGeometry,
    geo_em_path: pathlib.Path,
    *,
    btrim: int,
    slug: str,
    land_water: LandWater,
    parent: ParentDomain | None = None,
) -> xr.Dataset:
    """
    Build a domain from its WRF geometry and geogrid's output for it.

    Parameters
    ----------
    geometry
        The domain's WRF geometry, as in its creation spec.
    geo_em_path
        geogrid's output for the domain. Its checksum is recorded, so the file
        published beside the domain must be this one.
    btrim
        MCIP's `BTRIM` for the domain: cells removed from each edge of the WRF
        grid before the boundary cell.
    slug
        A short, URL-safe name for the domain, used in cell names.
    land_water
        Land and water fractions on the `geo_em` mass grid.
    parent
        The domain a nest sits in. Required for a nest, and only for a nest.

    Raises
    ------
    DomainError
        If `geo_em` isn't geogrid's output for `geometry`, the trim leaves no
        cells, a nest's CMAQ grid doesn't line up with its parent's cells, or
        the fractions aren't fractions on the `geo_em` mass grid.
    """
    if btrim < 0:
        raise DomainError(f"btrim must be 0 or more, got {btrim}")

    with xr.open_dataset(geo_em_path) as ds:
        geo_em = ds.isel(Time=0).load()

    _check_geo_em(geometry, geo_em)

    n_y, n_x = geo_em.sizes["south_north"], geo_em.sizes["west_east"]
    edge = btrim + NTHIK
    if n_x <= 2 * edge or n_y <= 2 * edge:
        raise DomainError(
            f"Trimming {edge} cells from each edge of {geometry.name}'s"
            f" {n_x} x {n_y} grid leaves no cells"
        )
    _check_land_water(land_water, (n_y, n_x))

    trim = {"south_north": slice(edge, n_y - edge), "west_east": slice(edge, n_x - edge)}
    geo_em = geo_em.isel(trim)

    def trimmed(values) -> np.ndarray:
        return np.asarray(values)[edge : n_y - edge, edge : n_x - edge]

    crs = domain_crs(geo_em)
    _check_reference_point(geometry, geo_em, crs)
    centre_x, centre_y = pyproj.Proj(crs)(
        float(geo_em.attrs["CEN_LON"]), float(geo_em.attrs["CEN_LAT"])
    )
    # CEN_LAT and CEN_LON are the centre of the untrimmed mass grid.
    x = centre_x + (np.arange(edge, n_x - edge) - (n_x - 1) / 2) * geometry.dx
    y = centre_y + (np.arange(edge, n_y - edge) - (n_y - 1) / 2) * geometry.dy

    land_mask = geo_em["LANDMASK"].to_numpy().astype(np.int8)
    source = land_water.source
    dims = ("y", "x")

    ds = xr.Dataset(
        coords={
            "x": (
                "x",
                x,
                {
                    "long_name": "x coordinate of projection",
                    "units": "m",
                    "standard_name": "projection_x_coordinate",
                    "bounds": "x_bounds",
                },
            ),
            "y": (
                "y",
                y,
                {
                    "long_name": "y coordinate of projection",
                    "units": "m",
                    "standard_name": "projection_y_coordinate",
                    "bounds": "y_bounds",
                },
            ),
        },
        data_vars={
            "lat": (
                dims,
                geo_em["XLAT_M"].to_numpy(),
                {
                    "long_name": "latitude coordinate",
                    "units": "degrees_north",
                    "standard_name": "latitude",
                },
            ),
            "lon": (
                dims,
                geo_em["XLONG_M"].to_numpy(),
                {
                    "long_name": "longitude coordinate",
                    "units": "degrees_east",
                    "standard_name": "longitude",
                },
            ),
            "x_bounds": (
                ("x", "cell_bounds"),
                np.column_stack([x - geometry.dx / 2, x + geometry.dx / 2]),
            ),
            "y_bounds": (
                ("y", "cell_bounds"),
                np.column_stack([y - geometry.dy / 2, y + geometry.dy / 2]),
            ),
            GRID_MAPPING: ((), 0, crs.to_cf()),
            "cell_name": (
                dims,
                cell_names(slug, x.size, y.size),
                {"long_name": "unique grid cell name"},
            ),
            "land_area_fraction": (
                dims,
                trimmed(land_water.land_area_fraction).astype(np.float32),
                {
                    "standard_name": "land_area_fraction",
                    "units": "1",
                    "comment": "Not ocean: land, lakes and wetlands, as CMIP's sftlf.",
                    "source": source,
                    "grid_mapping": GRID_MAPPING,
                },
            ),
            "inland_water_area_fraction": (
                dims,
                trimmed(land_water.inland_water_area_fraction).astype(np.float32),
                {
                    "standard_name": "area_fraction",
                    "units": "1",
                    "coordinates": "inland_water_area_type",
                    "comment": "Lakes, reservoirs and other inland water."
                    " Part of land_area_fraction.",
                    "source": source,
                    "grid_mapping": GRID_MAPPING,
                },
            ),
            "inland_water_area_type": ((), "lake_and_inland_sea", {"standard_name": "area_type"}),
            "land_mask": (
                dims,
                land_mask,
                {
                    "standard_name": "land_binary_mask",
                    "units": "1",
                    "flag_values": np.array([0, 1], dtype=np.int8),
                    "flag_meanings": "water land",
                    "comment": "WRF's LANDMASK: 1 where land without inland water is more than"
                    " half the cell, so lakes are 0.",
                    "source": "WPS geogrid LANDMASK",
                    "grid_mapping": GRID_MAPPING,
                },
            ),
            "LANDMASK": (
                dims,
                land_mask.astype(np.float32),
                {
                    "long_name": "land-water mask (1=land, 0=water)",
                    "deprecated": "This variable is deprecated"
                    " and will be removed in future versions",
                    "superseded_by": "land_mask",
                },
            ),
        },
        attrs={
            "domain_format_version": DOMAIN_FORMAT_VERSION,
            "domain_name": geometry.name,
            "domain_version": geometry.version,
            "domain_slug": slug,
            **_geometry_attributes(geometry),
            **_parent_attributes(geometry, parent, btrim),
            "btrim": btrim,
            "nthik": NTHIK,
            "wrf_geog_data_res": geometry.geog_data_res,
            "wps_version": _wps_version(geo_em),
            "geo_em_file": f"geo_em.{geometry.name}.nc",
            "geo_em_sha256": file_sha256(geo_em_path),
            # Read by openmethane-prior
            "DX": float(geometry.dx),
            "DY": float(geometry.dy),
            "XCELL": float(geometry.dx),
            "YCELL": float(geometry.dy),
            "title": f"Open Methane domain: {geometry.name}",
            "history": get_timestamped_command(),
            "openmethane_version": get_version(),
            "Conventions": "CF-1.12",
        },
    )
    ds["cell_name"].encoding["zlib"] = True
    return ds


def write_domain(ds: xr.Dataset, directory: pathlib.Path) -> pathlib.Path:
    """Write a domain as `domain.<name>.nc` in `directory`, and return its path."""
    path = directory / f"domain.{ds.attrs['domain_name']}.nc"
    directory.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(path)
    return path
