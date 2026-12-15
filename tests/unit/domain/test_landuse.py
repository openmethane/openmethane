import numpy as np
import pytest
import xarray as xr

from openmethane.domain.landuse import (
    USGS_LAKES,
    LandUseError,
    find_scheme,
    geog_data_res_warnings,
    land_water_fractions,
    land_water_from_geo_em,
    landuse_dataset,
)


@pytest.fixture
def landusef():
    """USGS with lakes fractions for three cells: sea, half lake and half land, and land"""
    fractions = np.zeros((28, 1, 3), dtype=np.float32)
    fractions[15, 0, 0] = 1  # water (16)
    fractions[27, 0, 1] = 0.5  # lake (28)
    fractions[6, 0, 1] = 0.5  # grassland (7)
    fractions[6, 0, 2] = 1
    return fractions


@pytest.fixture
def usgs_lakes_geo_em(landusef):
    """A geo_em as geogrid writes one with USGS with lakes"""
    return xr.Dataset(
        {"LANDUSEF": (("Time", "land_cat", "south_north", "west_east"), landusef[np.newaxis])},
        attrs={
            "MMINLU": "USGS",
            "NUM_LAND_CAT": np.int32(28),
            "ISWATER": np.int32(16),
            "ISLAKE": np.int32(28),
        },
    )


def test_derives_land_and_inland_water_from_the_scheme_categories(landusef):
    land, inland_water = land_water_fractions(landusef, USGS_LAKES)

    np.testing.assert_array_equal(land, [[0, 1, 1]])
    np.testing.assert_array_equal(inland_water, [[0, 0.5, 0]])


def test_derives_fractions_from_a_geo_em(usgs_lakes_geo_em):
    land_water = land_water_from_geo_em(usgs_lakes_geo_em, "usgs_lakes+default")

    np.testing.assert_array_equal(land_water.land_area_fraction, [[0, 1, 1]])
    np.testing.assert_array_equal(land_water.inland_water_area_fraction, [[0, 0.5, 0]])
    assert land_water.source == (
        "WPS geogrid LANDUSEF, USGS with lakes (28 categories), geog_data_res usgs_lakes+default"
    )


def test_rejects_usgs_without_lakes_naming_it(openmethane_data):
    geo_em_path = openmethane_data / "domains" / "au-test" / "v1" / "geo_em.d01.nc"

    with (
        xr.open_dataset(geo_em_path) as geo_em,
        pytest.raises(LandUseError, match="can't be derived from land use USGS with 24 categories"),
    ):
        land_water_from_geo_em(geo_em, "usgs_30s+default")


@pytest.mark.parametrize("num_land_cat", [20, 21])
def test_rejects_modis(num_land_cat):
    with pytest.raises(
        LandUseError, match=f"MODIFIED_IGBP_MODIS_NOAH with {num_land_cat} categories"
    ):
        find_scheme("MODIFIED_IGBP_MODIS_NOAH", num_land_cat)


def test_rejects_water_categories_other_than_the_schemes(usgs_lakes_geo_em):
    usgs_lakes_geo_em.attrs["ISLAKE"] = np.int32(-1)

    with pytest.raises(LandUseError, match=r"categories are \(16, -1\), but USGS with lakes"):
        land_water_from_geo_em(usgs_lakes_geo_em, "usgs_lakes+default")


@pytest.mark.parametrize(
    ("geog_data_res", "dataset"),
    [
        ("usgs_lakes+default", "usgs_lakes"),
        # Keywords for other fields are skipped, as geogrid skips them
        ("gmted2010_30s+usgs_10m+default", "usgs_10m"),
        ("gmted2010_30s", "default"),
        ("lowres", "lowres"),
        ("usgs_lakes+lowres", "usgs_lakes"),
    ],
)
def test_finds_the_land_use_geogrid_will_read(geog_data_res, dataset):
    assert landuse_dataset(geog_data_res) == dataset


@pytest.mark.parametrize("geog_data_res", ["usgs_lakes+default", "usgs_lakes", "usgs_lakes+lowres"])
def test_supported_land_use_has_no_warnings(geog_data_res):
    assert geog_data_res_warnings(geog_data_res) == []


def test_warns_of_land_use_that_isnt_usgs_with_lakes():
    warnings = geog_data_res_warnings("usgs_30s+default")

    assert warnings == [
        "geog_data_res 'usgs_30s+default' selects land use 'usgs_30s', which isn't USGS with"
        " lakes. `create-domain from-geogrid` can't derive land and water from it, and will fail"
    ]


@pytest.mark.parametrize(
    ("geog_data_res", "dataset"),
    [
        ("modis_30s_lake+default", "modis_30s_lake"),
        # `default` is MODIS with lakes
        ("default", "default"),
    ],
)
def test_warns_that_modis_land_use_cant_be_processed(geog_data_res, dataset):
    warnings = geog_data_res_warnings(geog_data_res)

    assert warnings == [
        f"geog_data_res {geog_data_res!r} selects land use {dataset!r}, which isn't USGS with"
        " lakes. `create-domain from-geogrid` can't derive land and water from it, and will fail."
        " It's MODIS, which MCIP can't process with WRF's urban canopy model"
    ]


def test_warns_of_land_use_coarser_than_30_seconds():
    warnings = geog_data_res_warnings("lowres")

    assert warnings == [
        "geog_data_res 'lowres' selects land use 'lowres', which isn't USGS with lakes."
        " `create-domain from-geogrid` can't derive land and water from it, and will fail."
        " It's MODIS, which MCIP can't process with WRF's urban canopy model",
        "geog_data_res 'lowres' selects land use 'lowres', at 300″, which is coarser than 30″."
        " Its land and water fractions will be smoothed, not true areas",
    ]
