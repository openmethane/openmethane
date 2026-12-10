import pytest
import yaml

from openmethane.domain.landuse import DEFAULT_GEOG_DATA_RES
from openmethane.domain.spec import DomainSpec, SpecError

PROJECTION = {
    "map_proj": "lambert",
    "ref_lat": -27.644,
    "ref_lon": 133.302,
    "truelat1": -15.0,
    "truelat2": -40.0,
    "stand_lon": 133.302,
    "ref_x": 233.5,
    "ref_y": 221.5,
}


def outer(**overrides) -> dict:
    """aust10km's geometry, as a spec gives it"""
    return {
        "name": "aust10km",
        "version": "v1",
        "slug": "10",
        "projection": dict(PROJECTION),
        "dx": 10000,
        "dy": 10000,
        "e_we": 467,
        "e_sn": 443,
        "btrim": 5,
        "geog_data_res": "modis_30s_lake+default",
    } | overrides


def nest(**overrides) -> dict:
    """A nest of aust10km at ratio 5, clear of its edges"""
    return {
        "name": "nsw2km",
        "version": "v1",
        "parent": "aust10km",
        "parent_grid_ratio": 5,
        "i_parent_start": 350,
        "j_parent_start": 120,
        "e_we": 166,
        "e_sn": 166,
    } | overrides


def test_reads_an_outer_domain():
    content = {"domains": [outer()]}

    spec = DomainSpec.from_dict(content)

    [domain] = list(spec)
    assert domain.geometry.name == "aust10km"
    assert domain.geometry.ref_x == 233.5
    assert domain.geometry.dx == 10000
    assert domain.geometry.geog_data_res == "modis_30s_lake+default"
    assert domain.btrim == 5
    assert domain.slug == "10"
    assert domain.id == "d01"


def test_a_nest_takes_its_projection_and_spacing_from_its_parents():
    content = {
        "domains": [
            outer(),
            nest(),
            nest(
                name="sydney400m",
                parent="nsw2km",
                i_parent_start=40,
                j_parent_start=40,
                e_we=76,
                e_sn=76,
            ),
        ]
    }

    spec = DomainSpec.from_dict(content)

    geometries = {domain.geometry.name: domain.geometry for domain in spec}
    assert geometries["nsw2km"].dx == 2000
    assert geometries["sydney400m"].dx == 400
    assert geometries["sydney400m"].truelat1 == PROJECTION["truelat1"]
    assert geometries["sydney400m"].ref_lat == PROJECTION["ref_lat"]


@pytest.mark.parametrize(("ratio", "e_we", "btrim"), [(3, 166, 5), (5, 166, 4), (7, 162, 6)])
def test_a_nests_trim_is_the_smallest_that_lines_it_up_with_its_parent(ratio, e_we, btrim):
    content = {"domains": [outer(), nest(parent_grid_ratio=ratio, e_we=e_we, e_sn=e_we)]}

    spec = DomainSpec.from_dict(content)

    assert {domain.geometry.name: domain.btrim for domain in spec}["nsw2km"] == btrim


def test_domains_are_numbered_parent_first():
    content = {"domains": [nest(), outer()]}

    spec = DomainSpec.from_dict(content)

    assert [(domain.geometry.name, domain.id) for domain in spec] == [
        ("aust10km", "d01"),
        ("nsw2km", "d02"),
    ]


def test_the_slug_defaults_to_the_name():
    entry = outer()
    del entry["slug"]

    spec = DomainSpec.from_dict({"domains": [entry]})

    assert next(iter(spec)).slug == "aust10km"


def test_land_use_defaults_to_modis_with_lakes():
    entry = outer()
    del entry["geog_data_res"]

    spec = DomainSpec.from_dict({"domains": [entry]})

    assert next(iter(spec)).geometry.geog_data_res == DEFAULT_GEOG_DATA_RES


def test_reports_every_problem_at_once():
    content = {"domains": [outer(btrim="5", extra=1), nest(dx=2000, e_we=0)]}

    with pytest.raises(SpecError) as raised:
        DomainSpec.from_dict(content)

    assert raised.value.problems == [
        "Domain aust10km: unknown settings extra",
        "Domain aust10km: `btrim` must be a whole number, got '5'",
        "Domain nsw2km: a nest takes its projection and spacing from its parent, and its trim"
        " is computed, so it can't set dx",
        "Domain nsw2km: `e_we` must be positive, got 0",
    ]


@pytest.mark.parametrize("key", ["name", "version", "slug"])
@pytest.mark.parametrize("value", ["a.b", "a/b", "-ab", "a b", ""])
def test_rejects_identifiers_that_arent_url_safe(key, value):
    content = {"domains": [outer(**{key: value})]}

    with pytest.raises(SpecError, match=f"`{key}` '{value}' must start with a letter or digit"):
        DomainSpec.from_dict(content)


def test_rejects_an_unquoted_numeric_slug():
    content = {"domains": [outer(slug=10)]}

    with pytest.raises(SpecError, match=r"`slug` must be a string, got 10\. Quote it"):
        DomainSpec.from_dict(content)


def test_rejects_repeated_slugs():
    content = {"domains": [outer(slug="nsw"), nest(slug="nsw")]}

    with pytest.raises(SpecError, match="Domain slugs must be unique, but repeat: nsw"):
        DomainSpec.from_dict(content)


def test_rejects_a_slug_repeating_another_domains_default_slug():
    entry = outer()
    del entry["slug"]
    content = {"domains": [entry, nest(slug="aust10km")]}

    with pytest.raises(SpecError, match="Domain slugs must be unique, but repeat: aust10km"):
        DomainSpec.from_dict(content)


def test_rejects_repeated_names():
    content = {"domains": [outer(), nest(name="aust10km")]}

    with pytest.raises(SpecError, match="Domain names must be unique, but repeat: aust10km"):
        DomainSpec.from_dict(content)


def test_rejects_a_nest_whose_parent_isnt_in_the_spec():
    content = {"domains": [outer(), nest(parent="vic2km")]}

    with pytest.raises(SpecError, match="Domain nsw2km: its parent vic2km isn't in the spec"):
        DomainSpec.from_dict(content)


def test_rejects_a_spec_without_an_outer_domain():
    content = {"domains": [nest(name="a", parent="b"), nest(name="b", parent="a")]}

    with pytest.raises(SpecError, match="outer domain"):
        DomainSpec.from_dict(content)


def test_rejects_two_outer_domains():
    content = {"domains": [outer(), outer(name="aust10km-copy", slug="copy")]}

    with pytest.raises(SpecError, match="exactly one outer domain"):
        DomainSpec.from_dict(content)


def test_rejects_projections_other_than_lambert():
    content = {"domains": [outer(projection=PROJECTION | {"map_proj": "mercator"})]}

    with pytest.raises(SpecError, match="only the `lambert` map projection is supported"):
        DomainSpec.from_dict(content)


def test_rejects_a_misplaced_nest():
    content = {"domains": [outer(), nest(i_parent_start=4)]}

    with pytest.raises(SpecError, match="must have at least one of aust10km's CMAQ cells"):
        DomainSpec.from_dict(content)


def test_rejects_an_even_ratio():
    content = {"domains": [outer(), nest(parent_grid_ratio=4, e_we=165, e_sn=165)]}

    with pytest.raises(SpecError, match="parent_grid_ratio must be odd and at least 3, got 4"):
        DomainSpec.from_dict(content)


def test_rejects_content_that_isnt_a_list_of_domains():
    content = {"domain": [outer()]}

    with pytest.raises(SpecError, match="A spec has one key, `domains`"):
        DomainSpec.from_dict(content)


def test_loads_a_spec_file(tmp_path):
    path = tmp_path / "spec.yaml"
    path.write_text(yaml.safe_dump({"domains": [outer(), nest()]}))

    spec = DomainSpec.from_file(path)

    assert [domain.geometry.name for domain in spec] == ["aust10km", "nsw2km"]


def test_reports_a_file_that_isnt_yaml(tmp_path):
    path = tmp_path / "spec.yaml"
    path.write_text("domains: [")

    with pytest.raises(SpecError, match="isn't valid YAML"):
        DomainSpec.from_file(path)
