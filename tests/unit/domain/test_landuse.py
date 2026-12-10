import numpy as np
import pytest
import xarray as xr

from openmethane.domain.landuse import (
    MODIS_LAKES,
    LandUseError,
    find_scheme,
    geog_data_res_warnings,
    land_water_fractions,
    land_water_from_geo_em,
    landuse_dataset,
)


@pytest.fixture
def landusef():
    """MODIS with lakes fractions for three cells: sea, half lake and half land, and land"""
    fractions = np.zeros((21, 1, 3), dtype=np.float32)
    fractions[16, 0, 0] = 1  # water (17)
    fractions[20, 0, 1] = 0.5  # lake (21)
    fractions[9, 0, 1] = 0.5  # grassland
    fractions[9, 0, 2] = 1
    return fractions


@pytest.fixture
def modis_geo_em(landusef):
    """A geo_em as geogrid writes one with MODIS with lakes"""
    return xr.Dataset(
        {"LANDUSEF": (("Time", "land_cat", "south_north", "west_east"), landusef[np.newaxis])},
        attrs={
            "MMINLU": "MODIFIED_IGBP_MODIS_NOAH",
            "NUM_LAND_CAT": np.int32(21),
            "ISWATER": np.int32(17),
            "ISLAKE": np.int32(21),
        },
    )


def test_derives_land_and_inland_water_from_the_scheme_categories(landusef):
    land, inland_water = land_water_fractions(landusef, MODIS_LAKES)

    np.testing.assert_array_equal(land, [[0, 1, 1]])
    np.testing.assert_array_equal(inland_water, [[0, 0.5, 0]])


def test_derives_fractions_from_a_geo_em(modis_geo_em):
    land_water = land_water_from_geo_em(modis_geo_em, "modis_30s_lake+default")

    np.testing.assert_array_equal(land_water.land_area_fraction, [[0, 1, 1]])
    np.testing.assert_array_equal(land_water.inland_water_area_fraction, [[0, 0.5, 0]])
    assert land_water.source == (
        "WPS geogrid LANDUSEF, MODIFIED_IGBP_MODIS_NOAH with lakes (21 categories),"
        " geog_data_res modis_30s_lake+default"
    )


def test_rejects_usgs_land_use_naming_it(openmethane_data):
    geo_em_path = openmethane_data / "domains" / "au-test" / "v1" / "geo_em.d01.nc"

    with (
        xr.open_dataset(geo_em_path) as geo_em,
        pytest.raises(LandUseError, match="can't be derived from land use USGS with 24 categories"),
    ):
        land_water_from_geo_em(geo_em, "usgs_30s+default")


def test_rejects_modis_without_lakes():
    with pytest.raises(LandUseError, match="MODIFIED_IGBP_MODIS_NOAH with 20 categories"):
        find_scheme("MODIFIED_IGBP_MODIS_NOAH", 20)


def test_rejects_water_categories_other_than_the_schemes(modis_geo_em):
    modis_geo_em.attrs["ISLAKE"] = np.int32(-1)

    with pytest.raises(LandUseError, match=r"categories are \(17, -1\), but MODIS with lakes"):
        land_water_from_geo_em(modis_geo_em, "modis_30s_lake+default")


@pytest.mark.parametrize(
    ("geog_data_res", "dataset"),
    [
        ("modis_30s_lake+default", "modis_30s_lake"),
        # Keywords for other fields are skipped, as geogrid skips them
        ("gmted2010_30s+usgs_10m+default", "usgs_10m"),
        ("gmted2010_30s", "default"),
        ("lowres", "lowres"),
    ],
)
def test_finds_the_land_use_geogrid_will_read(geog_data_res, dataset):
    assert landuse_dataset(geog_data_res) == dataset


@pytest.mark.parametrize("geog_data_res", ["modis_30s_lake+default", "default", "modis_15s_lake"])
def test_supported_land_use_has_no_warnings(geog_data_res):
    assert geog_data_res_warnings(geog_data_res) == []


def test_warns_of_land_use_that_isnt_modis_with_lakes():
    warnings = geog_data_res_warnings("usgs_30s+default")

    assert warnings == [
        "geog_data_res 'usgs_30s+default' selects land use 'usgs_30s', which isn't MODIS with"
        " lakes. `create-domain from-geogrid` can't derive land and water from it, and will fail"
    ]


def test_warns_of_land_use_coarser_than_30_seconds():
    warnings = geog_data_res_warnings("lowres")

    assert warnings == [
        "geog_data_res 'lowres' selects land use 'lowres', at 300″, which is coarser than 30″."
        " Its land and water fractions will be smoothed, not true areas"
    ]
