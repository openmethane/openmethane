import pytest

from openmethane.domain.geography import (
    HIGH_RES,
    LOW_RES,
    USGS_LAKES,
    fetch_geography,
    link_geography,
    needed_archives,
)


@pytest.mark.parametrize(
    ("geog_data_res", "archives"),
    [
        (["usgs_lakes+default"], [HIGH_RES, USGS_LAKES]),
        (["default"], [HIGH_RES]),
        (["lowres"], [LOW_RES]),
        (["usgs_lakes+lowres", "usgs_lakes+lowres"], [LOW_RES, USGS_LAKES]),
        (["lowres", "usgs_lakes+default"], [HIGH_RES, LOW_RES, USGS_LAKES]),
    ],
)
def test_fetches_the_archives_the_spec_selects(geog_data_res, archives):
    assert needed_archives(geog_data_res) == archives


def test_fetches_each_archive_into_its_own_folder(stub_fetch, tmp_path):
    cache = tmp_path / "geog"

    roots = fetch_geography([HIGH_RES, USGS_LAKES], cache)

    assert roots == [cache / "high-res" / "WPS_GEOG", cache / "usgs-lakes"]
    assert stub_fetch == [
        (HIGH_RES.url, HIGH_RES.sha256, cache / "high-res"),
        (USGS_LAKES.url, USGS_LAKES.sha256, cache / "usgs-lakes"),
    ]


def test_links_every_dataset_into_one_folder(stub_fetch, tmp_path):
    roots = fetch_geography([HIGH_RES, LOW_RES], tmp_path / "geog")

    linked = link_geography(roots, tmp_path / "work" / "geog")

    assert sorted(path.name for path in linked.iterdir()) == [
        "albedo_modis",
        "modis_landuse_20class_30s_with_lakes",
        "modis_landuse_20class_5m_with_lakes",
        "topo_gmted2010_30s",
    ]
    # A dataset in both archives comes from the first
    assert (linked / "albedo_modis").resolve() == roots[0] / "albedo_modis"


def test_linking_again_keeps_the_links(stub_fetch, tmp_path):
    roots = fetch_geography([LOW_RES], tmp_path / "geog")
    link_geography(roots, tmp_path / "work" / "geog")

    linked = link_geography(roots, tmp_path / "work" / "geog")

    assert (linked / "albedo_modis").resolve() == roots[0] / "albedo_modis"


def test_linking_replaces_links_to_another_cache(stub_fetch, tmp_path):
    old_roots = fetch_geography([LOW_RES], tmp_path / "old-cache")
    link_geography(old_roots, tmp_path / "work" / "geog")
    roots = fetch_geography([LOW_RES], tmp_path / "geog")
    assert (tmp_path / "work" / "geog" / "albedo_modis").resolve() == old_roots[0] / "albedo_modis"

    linked = link_geography(roots, tmp_path / "work" / "geog")

    assert (linked / "albedo_modis").resolve() == roots[0] / "albedo_modis"
