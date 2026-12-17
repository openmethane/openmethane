"""WRF geometry of the published domains, and minimal domain files for tests to arrange.

The geometries are those of au-test v1 and aust10km v1 as published with USGS
land use with lakes, which the `wrf` and `openmethane` test bundles were made
from.
"""

import pathlib

import attrs
import netCDF4

from openmethane.util.checksum import file_sha256
from openmethane.wrf.geometry import DomainGeometry

_PROJECTION = {
    "version": "v1",
    "map_proj": "lambert",
    "ref_lat": -27.644,
    "ref_lon": 133.302,
    "truelat1": -15.0,
    "truelat2": -40.0,
    "stand_lon": 133.302,
    "dx": 10000.0,
    "dy": 10000.0,
}

AU_TEST = DomainGeometry(
    name="au-test",
    e_we=15,
    e_sn=15,
    ref_x=-145.5,
    ref_y=-30.5,
    geog_data_res="usgs_lakes+default",
    **_PROJECTION,
)
AUST10KM = DomainGeometry(
    name="aust10km",
    e_we=467,
    e_sn=443,
    ref_x=233.5,
    ref_y=221.5,
    geog_data_res="usgs_lakes+default",
    **_PROJECTION,
)

USGS_LAND_CATEGORIES = 28

BTRIMS = {AU_TEST.name: 1, AUST10KM.name: 5}
"""Each published domain's `btrim`. Other domains get 5, `create-domain`'s default"""


def write_domain_file(
    folder: pathlib.Path,
    geometry: DomainGeometry,
    num_land_cat: int = USGS_LAND_CATEGORIES,
    btrim: int | None = None,
) -> pathlib.Path:
    """
    Write a domain file holding only the attributes the WRF step and CMAQ
    preprocessing read:
    the WRF geometry and `btrim`, which is the published domain's unless given.

    Beside it goes a `geo_em` file whose only content is `NUM_LAND_CAT`, which
    the domain file names with its hash, as `create-domain` does.

    Returns
    -------
    The domain file's path.
    """
    folder.mkdir(parents=True, exist_ok=True)
    geo_em = folder / f"geo_em.{geometry.name}.nc"
    with netCDF4.Dataset(geo_em, "w") as ds:
        ds.setncattr("NUM_LAND_CAT", num_land_cat)

    wrf_fields = attrs.asdict(geometry)
    for name in ("name", "version", "parent"):
        del wrf_fields[name]
    if not geometry.is_nest:
        for name in ("parent_grid_ratio", "i_parent_start", "j_parent_start"):
            del wrf_fields[name]
    attributes = {
        "domain_format_version": 1,
        "domain_name": geometry.name,
        "domain_version": geometry.version,
        **{f"wrf_{key}": value for key, value in wrf_fields.items() if value is not None},
        "geo_em_file": geo_em.name,
        "geo_em_sha256": file_sha256(geo_em),
        "btrim": BTRIMS.get(geometry.name, 5) if btrim is None else btrim,
    }
    if geometry.is_nest:
        attributes["parent_domain_name"] = geometry.parent

    path = folder / f"domain.{geometry.name}.nc"
    with netCDF4.Dataset(path, "w") as ds:
        ds.setncatts(attributes)
    return path
