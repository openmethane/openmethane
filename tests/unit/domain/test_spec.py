import pytest
import yaml

from openmethane.domain.landuse import DEFAULT_GEOG_DATA_RES
from openmethane.domain.nesting import cmaq_offset
from openmethane.domain.spec import DomainSpec, SpecError

PROJECTION = {
    "map_proj": "lambert",
    "ref_lat": -27.644,
    "ref_lon": 133.302,
    "truelat1": -15.0,
    "truelat2": -40.0,
    "stand_lon": 133.302,
    "ref_x": 227.5,
    "ref_y": 215.5,
}


def outer(**overrides) -> dict:
    """aust10km's CMAQ grid, as a spec gives it"""
    return {
        "name": "aust10km",
        "version": "v1",
        "slug": "10",
        "projection": dict(PROJECTION),
        "dx": 10000,
        "dy": 10000,
        "ncols": 454,
        "nrows": 430,
        "btrim": 5,
        "geog_data_res": "usgs_lakes+default",
    } | overrides


def nest(**overrides) -> dict:
    """A nest of aust10km at ratio 5, clear of its edges, 31 parent cells square"""
    return {
        "name": "nsw2km",
        "version": "v1",
        "parent": "aust10km",
        "parent_grid_ratio": 5,
        "parent_col_offset": 344,
        "parent_row_offset": 114,
        "parent_ncols": 31,
        "parent_nrows": 31,
    } | overrides


def test_reads_an_outer_domain():
    content = {"domains": [outer()]}

    spec = DomainSpec.from_dict(content)

    [domain] = list(spec)
    assert domain.geometry.name == "aust10km"
    assert domain.geometry.dx == 10000
    assert domain.geometry.geog_data_res == "usgs_lakes+default"
    assert domain.btrim == 5
    assert domain.slug == "10"
    assert domain.id == "d01"


def test_an_outer_domains_wrf_grid_is_its_cmaq_grid_and_the_trim():
    content = {"domains": [outer()]}

    spec = DomainSpec.from_dict(content)

    # aust10km's published WRF grid
    [domain] = list(spec)
    assert (domain.geometry.e_we, domain.geometry.e_sn) == (467, 443)
    assert (domain.geometry.ref_x, domain.geometry.ref_y) == (233.5, 221.5)


def test_a_reference_point_outside_the_grid_is_kept():
    # au-test is a window on aust10km's grid, sharing its reference point
    content = {
        "domains": [
            outer(
                ncols=10,
                nrows=10,
                btrim=1,
                projection=PROJECTION | {"ref_x": -147.5, "ref_y": -32.5},
            )
        ]
    }

    spec = DomainSpec.from_dict(content)

    # au-test's published WRF grid
    [domain] = list(spec)
    assert (domain.geometry.e_we, domain.geometry.e_sn) == (15, 15)
    assert (domain.geometry.ref_x, domain.geometry.ref_y) == (-145.5, -30.5)


def test_without_a_reference_position_the_grid_is_centred():
    projection = {key: value for key, value in PROJECTION.items() if key not in ("ref_x", "ref_y")}
    content = {"domains": [outer(projection=projection)]}

    spec = DomainSpec.from_dict(content)

    [domain] = list(spec)
    assert (domain.geometry.ref_x, domain.geometry.ref_y) == (None, None)


def test_the_trim_defaults_to_5():
    entry = outer()
    del entry["btrim"]

    spec = DomainSpec.from_dict({"domains": [entry]})

    [domain] = list(spec)
    assert domain.btrim == 5
    assert domain.geometry.e_we == 454 + 2 * 6 + 1


def test_a_nests_wrf_grid_is_placed_by_its_cmaq_grid():
    content = {"domains": [outer(), nest()]}

    spec = DomainSpec.from_dict(content)

    [_, domain] = list(spec)
    # 31 parent cells at ratio 5, plus btrim 4 and the boundary cell on each side
    assert (domain.geometry.e_we, domain.geometry.e_sn) == (166, 166)
    assert (domain.geometry.i_parent_start, domain.geometry.j_parent_start) == (350, 120)
    # The writer's offset, from the WRF grid, is the one the spec gave
    assert cmaq_offset(domain.geometry.i_parent_start, 5, domain.btrim, 5) == 344
    assert cmaq_offset(domain.geometry.j_parent_start, 5, domain.btrim, 5) == 114


@pytest.mark.parametrize("ratio", [3, 5, 7, 9])
def test_a_nests_offset_survives_the_round_trip_through_wrf(ratio):
    content = {"domains": [outer(), nest(parent_grid_ratio=ratio, parent_col_offset=1)]}

    spec = DomainSpec.from_dict(content)

    [_, domain] = list(spec)
    geometry = domain.geometry
    assert cmaq_offset(geometry.i_parent_start, 5, domain.btrim, ratio) == 1
    assert (geometry.e_we - 1) % ratio == 0


def test_a_nest_carries_its_outer_domains_wrf_reference_position():
    content = {"domains": [outer(), nest()]}

    spec = DomainSpec.from_dict(content)

    [_, domain] = list(spec)
    assert (domain.geometry.ref_x, domain.geometry.ref_y) == (233.5, 221.5)


def test_a_misplaced_nest_is_reported_once_in_the_specs_terms():
    content = {"domains": [outer(btrim=0), nest(parent_grid_ratio=3, parent_col_offset=0)]}

    with pytest.raises(SpecError) as raised:
        DomainSpec.from_dict(content)

    assert len(raised.value.problems) == 1
    assert "parent_start" not in raised.value.problems[0]


def test_a_nest_takes_its_projection_and_spacing_from_its_parents():
    content = {
        "domains": [
            outer(),
            nest(),
            nest(
                name="sydney400m",
                parent="nsw2km",
                parent_col_offset=35,
                parent_row_offset=35,
                parent_ncols=13,
                parent_nrows=13,
            ),
        ]
    }

    spec = DomainSpec.from_dict(content)

    geometries = {domain.geometry.name: domain.geometry for domain in spec}
    assert geometries["nsw2km"].dx == 2000
    assert geometries["sydney400m"].dx == 400
    assert geometries["sydney400m"].truelat1 == PROJECTION["truelat1"]
    assert geometries["sydney400m"].ref_lat == PROJECTION["ref_lat"]


@pytest.mark.parametrize(("ratio", "btrim"), [(3, 5), (5, 4), (7, 6)])
def test_a_nests_trim_is_the_smallest_that_lines_it_up_with_its_parent(ratio, btrim):
    content = {"domains": [outer(), nest(parent_grid_ratio=ratio)]}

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


def test_land_use_defaults_to_usgs_with_lakes():
    entry = outer()
    del entry["geog_data_res"]

    spec = DomainSpec.from_dict({"domains": [entry]})

    assert next(iter(spec)).geometry.geog_data_res == DEFAULT_GEOG_DATA_RES


def test_reports_every_problem_at_once():
    content = {"domains": [outer(btrim="5", extra=1), nest(dx=2000, parent_ncols=0)]}

    with pytest.raises(SpecError) as raised:
        DomainSpec.from_dict(content)

    assert raised.value.problems == [
        "Domain aust10km: unknown settings extra",
        "Domain aust10km: `btrim` must be a whole number, got '5'",
        "Domain nsw2km: a nest takes its projection and spacing from its parent, its trim is"
        " computed, and its size is given in parent cells, so it can't set dx",
        "Domain nsw2km: `parent_ncols` must be positive, got 0",
    ]


@pytest.mark.parametrize("key", ["name", "version", "slug"])
@pytest.mark.parametrize("value", ["a.b", "a/b", "-ab", "a b", ""])
def test_rejects_identifiers_that_arent_url_safe(key, value):
    content = {"domains": [outer(**{key: value})]}

    with pytest.raises(SpecError, match=f"`{key}` '{value}' must start with a letter or digit"):
        DomainSpec.from_dict(content)


def test_rejects_a_name_and_version_too_long_for_an_mcip_grid_name():
    content = {"domains": [outer(name="aust10km-lakes", version="v2")]}

    with pytest.raises(
        SpecError,
        match=r"Domain aust10km-lakes: `name` and `version` make the MCIP grid name"
        r" 'aust10km-lakes_v2', which has 17 characters, but MCIP takes at most 16",
    ):
        DomainSpec.from_dict(content)


def test_rejects_a_nest_whose_name_and_version_are_too_long_for_an_mcip_grid_name():
    content = {"domains": [outer(), nest(name="nsw2km-lakes", version="v2-1")]}

    with pytest.raises(SpecError, match="Domain nsw2km-lakes: `name` and `version` make"):
        DomainSpec.from_dict(content)


def test_accepts_a_name_and_version_that_fill_an_mcip_grid_name():
    content = {"domains": [outer(name="aust10km-lake", version="v2")]}

    spec = DomainSpec.from_dict(content)

    [domain] = list(spec)
    assert len(f"{domain.geometry.name}_{domain.geometry.version}") == 16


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


@pytest.mark.parametrize(
    ("offset", "before", "after"), [(0, 0, 423), (423, 423, 0), (430, 430, -7)]
)
def test_rejects_a_nest_without_a_parent_cell_beyond_it(offset, before, after):
    content = {"domains": [outer(), nest(parent_col_offset=offset)]}

    with pytest.raises(SpecError) as raised:
        DomainSpec.from_dict(content)

    assert raised.value.problems == [
        "Domain nsw2km: must have at least one of aust10km's cells beyond it on each side,"
        f" since its boundary conditions are read from them, but has {before} before it and"
        f" {after} after it by column. aust10km has 454 columns"
    ]


def test_accepts_a_nest_with_one_parent_cell_beyond_it():
    content = {"domains": [outer(), nest(parent_col_offset=1, parent_row_offset=398)]}

    spec = DomainSpec.from_dict(content)

    assert [domain.geometry.name for domain in spec] == ["aust10km", "nsw2km"]


def test_rejects_a_nest_setting_its_size_in_its_own_cells():
    content = {"domains": [outer(), nest(ncols=155)]}

    with pytest.raises(SpecError, match="its size is given in parent cells, so it can't set ncols"):
        DomainSpec.from_dict(content)


def test_rejects_a_negative_trim():
    content = {"domains": [outer(btrim=-1)]}

    with pytest.raises(SpecError, match="`btrim` must be 0 or more, got -1"):
        DomainSpec.from_dict(content)


def test_rejects_overlapping_siblings():
    # The CMAQ grids are 1 parent cell apart, but each WRF grid reaches 1 parent
    # cell past its CMAQ grid
    content = {
        "domains": [
            outer(),
            nest(parent_col_offset=10, parent_ncols=31),
            nest(name="vic2km", parent_col_offset=42, parent_ncols=31),
        ]
    }

    with pytest.raises(SpecError, match="Domains nsw2km and vic2km overlap in their parent"):
        DomainSpec.from_dict(content)


def test_accepts_siblings_whose_wrf_grids_dont_overlap():
    content = {
        "domains": [
            outer(),
            nest(parent_col_offset=10, parent_ncols=31),
            nest(name="vic2km", parent_col_offset=43, parent_ncols=31),
        ]
    }

    spec = DomainSpec.from_dict(content)

    assert [domain.geometry.name for domain in spec] == ["aust10km", "nsw2km", "vic2km"]


def test_rejects_an_even_ratio():
    content = {"domains": [outer(), nest(parent_grid_ratio=4)]}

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
