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
"""Land and water fractions from geogrid's land use.

`LANDUSEF(land_cat, y, x)` in `geo_em` is the fraction of each cell in each
land use category. A domain needs only two of them: how much of the cell isn't
ocean, and how much is inland water. Which categories those are depends on
the land use scheme, so each supported scheme is listed in `SCHEMES`.
"""

import attrs
import numpy as np
import xarray as xr

from openmethane.domain.writer import LandWater


class LandUseError(ValueError):
    """Land and water can't be derived from a `geo_em` file's land use."""


@attrs.frozen
class LandUseScheme:
    """A land use scheme, as geogrid records it in `geo_em`."""

    name: str
    """A readable name for messages"""
    mminlu: str
    """geogrid's `MMINLU` attribute"""
    num_land_cat: int
    """geogrid's `NUM_LAND_CAT` attribute"""
    water: int
    """The ocean category, 1-based as in `ISWATER`"""
    lake: int
    """The inland water category, 1-based as in `ISLAKE`"""


USGS_LAKES = LandUseScheme(
    name="USGS with lakes",
    mminlu="USGS",
    num_land_cat=28,
    water=16,
    lake=28,
)

# MODIS isn't supported because MCIP can't process it: its urban canopy blend
# for `XXXC_URB` stops on any land use but USGS (openmethane/openmethane#394).
# MMINLU alone doesn't tell a scheme with lakes from one without: USGS has 24
# or 28 categories.
SCHEMES = (USGS_LAKES,)
"""The schemes land and water can be derived from"""

LANDUSE_DATASETS = {
    # keyword: (scheme, resolution in arc seconds), as GEOGRID.TBL in WPS 4.5
    # resolves LANDUSEF. `default` is modis_30s_lake, and `lowres` MODIS at 5
    # arc minutes with lakes.
    "usgs_lakes": (USGS_LAKES, 30),
    "default": (None, 30),
    "lowres": (None, 300),
    "modis_15s_lake": (None, 15),
    "modis_30s_lake": (None, 30),
    "modis_lakes": (None, 30),
    "modis_15s": (None, 15),
    "modis_30s": (None, 30),
    "usgs_30s": (None, 30),
    "usgs_2m": (None, 120),
    "usgs_5m": (None, 300),
    "usgs_10m": (None, 600),
    "ssib_5m": (None, 300),
    "ssib_10m": (None, 600),
    "nlcd2006_9s": (None, 9),
    "nlcd2006_30s": (None, 30),
    "nlcd2011_9s": (None, 9),
    "nlcd2006": (None, 30),
}
"""The land use dataset each `geog_data_res` keyword selects"""

MODIS_DATASETS = {
    "default",
    "lowres",
    "modis_15s_lake",
    "modis_30s_lake",
    "modis_lakes",
    "modis_15s",
    "modis_30s",
}
"""The keywords in `LANDUSE_DATASETS` that select MODIS land use"""

DEFAULT_GEOG_DATA_RES = "usgs_lakes+default"
"""The geography datasets a new domain uses unless its spec says otherwise"""

COARSEST_SUPPORTED_RESOLUTION = 30
"""
The coarsest land use, in arc seconds, that gives true area fractions. Coarser
data is interpolated by blending source cells, so its fractions are smoothed.
"""


def landuse_dataset(geog_data_res: str) -> str:
    """
    The `geog_data_res` keyword geogrid reads land use with.

    geogrid takes the first keyword that `LANDUSEF` has an entry for in
    `GEOGRID.TBL`, and `default` when none has.
    """
    for keyword in geog_data_res.split("+"):
        if keyword in LANDUSE_DATASETS:
            return keyword
    return "default"


def geog_data_res_warnings(geog_data_res: str) -> list[str]:
    """
    Why the land use `geog_data_res` selects isn't supported, if it isn't.

    Unsupported land use isn't refused, since geogrid can still run, but land
    and water can only be derived from USGS with lakes.
    """
    keyword = landuse_dataset(geog_data_res)
    scheme, resolution = LANDUSE_DATASETS[keyword]
    warnings = []
    if scheme is None:
        warnings.append(
            f"geog_data_res {geog_data_res!r} selects land use {keyword!r}, which isn't"
            f" {USGS_LAKES.name}. `create-domain from-geogrid` can't derive land and water"
            " from it, and will fail"
            + (
                ". It's MODIS, which MCIP can't process with WRF's urban canopy model"
                if keyword in MODIS_DATASETS
                else ""
            )
        )
    if resolution > COARSEST_SUPPORTED_RESOLUTION:
        warnings.append(
            f"geog_data_res {geog_data_res!r} selects land use {keyword!r}, at"
            f" {resolution}″, which is coarser than {COARSEST_SUPPORTED_RESOLUTION}″. Its land"
            " and water fractions will be smoothed, not true areas"
        )
    return warnings


def find_scheme(mminlu: str, num_land_cat: int) -> LandUseScheme:
    """
    The supported scheme geogrid recorded as `MMINLU` and `NUM_LAND_CAT`.

    Raises
    ------
    LandUseError
        If the scheme isn't supported, naming it.
    """
    for scheme in SCHEMES:
        if scheme.mminlu == mminlu and scheme.num_land_cat == num_land_cat:
            return scheme
    supported = ", ".join(
        f"{scheme.name} ({scheme.mminlu}, {scheme.num_land_cat} categories)" for scheme in SCHEMES
    )
    raise LandUseError(
        f"Land and water can't be derived from land use {mminlu} with {num_land_cat}"
        f" categories. Supported: {supported}"
    )


def land_water_fractions(
    landusef: np.ndarray, scheme: LandUseScheme
) -> tuple[np.ndarray, np.ndarray]:
    """
    The land and inland water fractions from `LANDUSEF`.

    Parameters
    ----------
    landusef
        Fractions of each cell in each category, shaped (category, y, x).
    scheme
        The scheme `landusef` is in.

    Returns
    -------
    `land_area_fraction`, everything but ocean, and `inland_water_area_fraction`.
    """
    if landusef.shape[0] != scheme.num_land_cat:
        raise LandUseError(
            f"LANDUSEF has {landusef.shape[0]} categories, but {scheme.name}"
            f" has {scheme.num_land_cat}"
        )
    landusef = landusef.astype(np.float64)
    return 1 - landusef[scheme.water - 1], landusef[scheme.lake - 1]


def land_water_from_geo_em(geo_em: xr.Dataset, geog_data_res: str) -> LandWater:
    """
    The land and water fractions on a `geo_em` file's mass grid.

    Parameters
    ----------
    geo_em
        geogrid's output, with or without its `Time` dimension.
    geog_data_res
        The geography datasets geogrid used, recorded as the fractions' source.

    Raises
    ------
    LandUseError
        If the land use scheme isn't supported, or `geo_em`'s water and lake
        categories aren't the scheme's.
    """
    scheme = find_scheme(str(geo_em.attrs["MMINLU"]), int(geo_em.attrs["NUM_LAND_CAT"]))
    # geogrid's own record of the categories, which a changed table would move
    recorded = (int(geo_em.attrs["ISWATER"]), int(geo_em.attrs["ISLAKE"]))
    if recorded != (scheme.water, scheme.lake):
        raise LandUseError(
            f"geo_em's water and lake categories are {recorded}, but {scheme.name}'s are"
            f" ({scheme.water}, {scheme.lake})"
        )
    landusef = geo_em["LANDUSEF"]
    if "Time" in landusef.dims:
        landusef = landusef.isel(Time=0)
    land, inland_water = land_water_fractions(landusef.to_numpy(), scheme)
    return LandWater(
        land_area_fraction=land,
        inland_water_area_fraction=inland_water,
        source=(
            f"WPS geogrid LANDUSEF, {scheme.mminlu} with lakes ({scheme.num_land_cat}"
            f" categories), geog_data_res {geog_data_res}"
        ),
    )
