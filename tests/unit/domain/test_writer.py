import logging
import shutil

import attrs
import netCDF4
import numpy as np
import pyproj
import pytest
import xarray as xr

from openmethane.domain import (
    DOMAIN_FORMAT_VERSION,
    DomainError,
    LandWater,
    ParentDomain,
    create_domain,
    open_domain,
    write_domain,
)
from openmethane.domain.writer import encode_cell_index
from openmethane.util.checksum import file_sha256
from openmethane.wrf.geometry import DomainGeometry, load_geometry

AU_TEST_BTRIM = 1


@pytest.fixture
def au_test_dir(openmethane_data):
    return openmethane_data / "domains" / "au-test" / "v1"


@pytest.fixture
def geo_em_path(au_test_dir):
    return au_test_dir / "geo_em.d01.nc"


@pytest.fixture
def land_water(geo_em_path):
    """Fractions from au-test's USGS land use, which has a water category but no lakes"""
    with xr.open_dataset(geo_em_path) as geo_em:
        landusef = geo_em["LANDUSEF"].isel(Time=0).to_numpy()
        water = landusef[int(geo_em.attrs["ISWATER"]) - 1]
    return LandWater(
        land_area_fraction=1 - water,
        inland_water_area_fraction=np.zeros_like(water),
        source="USGS 24 categories, for tests",
    )


@pytest.fixture
def nest_geo_em_path(tmp_path, geo_em_path):
    """au-test's geo_em, relabelled as geogrid labels a nest at ratio 3"""
    path = tmp_path / "geo_em.d02.nc"
    shutil.copy(geo_em_path, path)
    with netCDF4.Dataset(path, "a") as ds:
        ds.setncatts({"parent_grid_ratio": 3, "i_parent_start": 10, "j_parent_start": 20})
    return path


@pytest.fixture
def nest_geometry():
    return attrs.evolve(
        load_geometry("au-test", "v1"),
        name="au-test-nest",
        parent="au-test",
        parent_grid_ratio=3,
        i_parent_start=10,
        j_parent_start=20,
    )


def test_reproduces_the_published_au_test_grid(au_test_dir, geo_em_path, land_water):
    geometry = load_geometry("au-test", "v1")

    domain = create_domain(
        geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
    )

    with xr.open_dataset(au_test_dir / "domain.au-test.nc") as published:
        # The published grid came from MCIP, which works in single precision
        np.testing.assert_allclose(domain["x"], published["x"], rtol=0, atol=0.1)
        np.testing.assert_allclose(domain["y"], published["y"], rtol=0, atol=0.1)
        np.testing.assert_allclose(domain["x_bounds"], published["x_bounds"], rtol=0, atol=0.1)
        np.testing.assert_allclose(domain["y_bounds"], published["y_bounds"], rtol=0, atol=0.1)
        np.testing.assert_allclose(domain["lat"], published["lat"], rtol=0, atol=1e-4)
        np.testing.assert_allclose(domain["lon"], published["lon"], rtol=0, atol=1e-4)
        np.testing.assert_array_equal(domain["land_mask"], published["land_mask"])
        np.testing.assert_array_equal(domain["cell_name"], published["cell_name"])
        assert pyproj.CRS.from_cf(domain["lambert_conformal"].attrs).equals(
            pyproj.CRS.from_cf(published["lambert_conformal"].attrs)
        )


def test_records_the_geometry_the_wrf_step_reads(geo_em_path, land_water):
    geometry = load_geometry("au-test", "v1")

    domain = create_domain(
        geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
    )

    assert DomainGeometry.from_attributes("au-test", "v1", domain.attrs) == geometry


def test_records_the_format_trim_and_geo_em(geo_em_path, land_water):
    geometry = load_geometry("au-test", "v1")

    domain = create_domain(
        geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
    )

    assert domain.attrs["domain_format_version"] == DOMAIN_FORMAT_VERSION
    assert domain.attrs["btrim"] == AU_TEST_BTRIM
    assert domain.attrs["nthik"] == 1
    assert domain.attrs["wps_version"] == "4.5"
    assert domain.attrs["geo_em_file"] == "geo_em.au-test.nc"
    assert domain.attrs["geo_em_sha256"] == file_sha256(geo_em_path)
    assert "domain_index" not in domain.attrs


def test_an_outer_domain_has_no_nesting_attributes(geo_em_path, land_water):
    geometry = load_geometry("au-test", "v1")

    domain = create_domain(
        geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
    )

    nesting = {"parent_domain_name", "parent_cmaq_col_offset", "wrf_parent_grid_ratio"}
    assert nesting.isdisjoint(domain.attrs)


def test_trims_the_land_and_water_fractions(geo_em_path):
    geometry = load_geometry("au-test", "v1")
    # 14 x 14 mass grid, each cell numbered so the slice can be checked
    numbered = np.arange(14 * 14, dtype=float).reshape(14, 14) / 1000
    land_water = LandWater(
        land_area_fraction=numbered,
        inland_water_area_fraction=numbered / 2,
        source="numbered cells",
    )

    domain = create_domain(
        geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
    )

    np.testing.assert_allclose(domain["land_area_fraction"], numbered[2:12, 2:12], rtol=1e-6)
    np.testing.assert_allclose(
        domain["inland_water_area_fraction"], numbered[2:12, 2:12] / 2, rtol=1e-6
    )
    assert domain["land_area_fraction"].attrs["source"] == "numbered cells"


def test_rejects_fractions_not_on_the_geo_em_grid(geo_em_path):
    geometry = load_geometry("au-test", "v1")
    land_water = LandWater(
        land_area_fraction=np.ones((10, 10)),
        inland_water_area_fraction=np.zeros((10, 10)),
        source="already trimmed",
    )

    with pytest.raises(DomainError, match="land_area_fraction is"):
        create_domain(
            geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
        )


def test_rejects_a_geo_em_made_for_another_geometry(geo_em_path, land_water):
    geometry = attrs.evolve(load_geometry("au-test", "v1"), e_we=17)

    with pytest.raises(DomainError, match="WEST-EAST_GRID_DIMENSION"):
        create_domain(
            geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
        )


def test_rejects_a_reference_point_geogrid_didnt_use(geo_em_path, land_water):
    geometry = attrs.evolve(load_geometry("au-test", "v1"), ref_x=-144.5)

    with pytest.raises(DomainError, match=r"reference point is -100\d\d m east"):
        create_domain(
            geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
        )


@pytest.mark.parametrize(
    ("land", "inland_water", "message"),
    [
        (1.5, 0.0, "land_area_fraction has values outside 0 to 1"),
        (np.nan, 0.0, "land_area_fraction has values outside 0 to 1"),
        (0.5, -0.1, "inland_water_area_fraction has values outside 0 to 1"),
        (0.2, 0.3, "more than land_area_fraction"),
    ],
)
def test_rejects_fractions_that_arent_fractions(geo_em_path, land, inland_water, message):
    geometry = load_geometry("au-test", "v1")
    land_water = LandWater(
        land_area_fraction=np.full((14, 14), land),
        inland_water_area_fraction=np.full((14, 14), inland_water),
        source="bad values",
    )

    with pytest.raises(DomainError, match=message):
        create_domain(
            geometry, geo_em_path, btrim=AU_TEST_BTRIM, slug="test", land_water=land_water
        )


def test_rejects_a_trim_that_leaves_no_cells(geo_em_path, land_water):
    geometry = load_geometry("au-test", "v1")

    with pytest.raises(DomainError, match="leaves no cells"):
        create_domain(geometry, geo_em_path, btrim=6, slug="test", land_water=land_water)


def test_records_a_nests_offset_into_its_parents_cmaq_grid(
    nest_geometry, nest_geo_em_path, land_water
):
    parent = ParentDomain(name="au-test", version="v1", btrim=1)

    domain = create_domain(
        nest_geometry,
        nest_geo_em_path,
        btrim=5,
        slug="nest",
        land_water=land_water,
        parent=parent,
    )

    assert domain.attrs["parent_domain_name"] == "au-test"
    assert domain.attrs["parent_domain_version"] == "v1"
    assert domain.attrs["wrf_parent_grid_ratio"] == 3
    # (10 - 1) parent cells to the nest's edge, less the parent's 2 trimmed,
    # plus the nest's 6 trimmed cells, which are 2 parent cells
    assert domain.attrs["parent_cmaq_col_offset"] == 9
    assert domain.attrs["parent_cmaq_row_offset"] == 19


def test_rejects_a_nest_not_aligned_with_its_parents_cells(
    nest_geometry, nest_geo_em_path, land_water
):
    parent = ParentDomain(name="au-test", version="v1", btrim=1)

    with pytest.raises(DomainError, match="must be a multiple of the ratio"):
        create_domain(
            nest_geometry,
            nest_geo_em_path,
            btrim=4,
            slug="nest",
            land_water=land_water,
            parent=parent,
        )


def test_rejects_a_nest_without_its_parent(nest_geometry, nest_geo_em_path, land_water):
    parent = ParentDomain(name="aust10km", version="v1", btrim=5)

    with pytest.raises(DomainError, match="needs it as its parent"):
        create_domain(
            nest_geometry,
            nest_geo_em_path,
            btrim=5,
            slug="nest",
            land_water=land_water,
            parent=parent,
        )


def test_rejects_a_parent_for_an_outer_domain(geo_em_path, land_water):
    geometry = load_geometry("au-test", "v1")
    parent = ParentDomain(name="aust10km", version="v1", btrim=5)

    with pytest.raises(DomainError, match="isn't a nest"):
        create_domain(
            geometry,
            geo_em_path,
            btrim=AU_TEST_BTRIM,
            slug="test",
            land_water=land_water,
            parent=parent,
        )


def test_a_written_domain_reads_back_in_the_current_format(
    tmp_path, geo_em_path, land_water, caplog
):
    domain = create_domain(
        load_geometry("au-test", "v1"),
        geo_em_path,
        btrim=AU_TEST_BTRIM,
        slug="test",
        land_water=land_water,
    )

    path = write_domain(domain, tmp_path / "out")

    assert path == tmp_path / "out" / "domain.au-test.nc"
    with caplog.at_level(logging.WARNING), open_domain(path) as written:
        assert written.attrs["domain_format_version"] == DOMAIN_FORMAT_VERSION
        np.testing.assert_array_equal(written["cell_name"], domain["cell_name"])
        np.testing.assert_array_equal(written["land_mask"], domain["land_mask"])
    assert "domain_format_version" not in caplog.text


def test_a_written_domain_has_only_its_dimension_coordinates(tmp_path, geo_em_path, land_water):
    domain = create_domain(
        load_geometry("au-test", "v1"),
        geo_em_path,
        btrim=AU_TEST_BTRIM,
        slug="test",
        land_water=land_water,
    )

    path = write_domain(domain, tmp_path / "out")

    # any other coordinate would be carried by every variable read from it
    with open_domain(path) as written:
        assert set(written.coords) == {"x", "y"}


@pytest.mark.parametrize(
    ("index", "encoded"),
    [
        (0, "0"),
        (9, "9"),
        (10, "A"),
        (31, "Z"),
        (32, "10"),
        (453, "E5"),
        (1023, "ZZ"),
        (1024, "100"),
        (32**3 + 5, "1005"),
    ],
)
def test_encodes_a_cell_index_in_base_32(index, encoded):
    assert encode_cell_index(index) == encoded


def test_refuses_a_negative_cell_index():
    with pytest.raises(ValueError, match="can't be negative"):
        encode_cell_index(-1)
