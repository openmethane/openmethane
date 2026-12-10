import attrs
import pytest

from openmethane.domain.nesting import (
    cmaq_cells,
    cmaq_offset,
    domain_set_problems,
    is_aligned,
    nest_btrim,
    nest_problems,
    overlap_problems,
)
from openmethane.wrf.geometry import DomainGeometry

PROJECTION = {
    "version": "v1",
    "map_proj": "lambert",
    "ref_lat": -27.644,
    "ref_lon": 133.302,
    "truelat1": -15.0,
    "truelat2": -40.0,
    "stand_lon": 133.302,
    "geog_data_res": "modis_30s_lake+default",
}
# A 100 x 100 cell outer domain trimmed by 5, so its CMAQ grid is 88 x 88
OUTER = DomainGeometry(name="outer", e_we=101, e_sn=101, dx=9000, dy=9000, **PROJECTION)
OUTER_BTRIM = 5
# A ratio 3 nest over parent cells 30 to 59, so its trim is 5
NEST = DomainGeometry(
    name="nest",
    e_we=91,
    e_sn=91,
    dx=3000,
    dy=3000,
    parent="outer",
    parent_grid_ratio=3,
    i_parent_start=30,
    j_parent_start=30,
    **PROJECTION,
)
NEST_BTRIM = 5


@pytest.mark.parametrize(("ratio", "btrim"), [(3, 5), (5, 4), (7, 6)])
def test_a_nests_trim_is_the_smallest_of_at_least_4_that_lines_it_up(ratio, btrim):
    result = nest_btrim(ratio)

    assert result == btrim
    assert is_aligned(result, ratio)


def test_counts_the_cmaq_cells_mcip_leaves():
    # aust10km: 467 staggered points and BTRIM 5 give 454 CMAQ cells
    assert cmaq_cells(467, 5) == 454


def test_the_offset_counts_parent_cmaq_cells_before_the_nests():
    # The nest starts at parent cell 30, which is cell 30 - 1 - 6 = 23 of the
    # parent's CMAQ grid, then trims 6 nest cells, which are 2 parent cells.
    offset = cmaq_offset(30, OUTER_BTRIM, NEST_BTRIM, 3)

    assert offset == 25


def test_a_well_placed_nest_has_no_problems():
    problems = nest_problems(NEST, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == []


@pytest.mark.parametrize("ratio", [1, 2, 4])
def test_rejects_a_ratio_that_isnt_odd_and_at_least_3(ratio):
    nest = attrs.evolve(NEST, parent_grid_ratio=ratio)

    problems = nest_problems(nest, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == [f"Domain nest: parent_grid_ratio must be odd and at least 3, got {ratio}"]


def test_rejects_a_size_that_isnt_a_multiple_of_the_ratio():
    nest = attrs.evolve(NEST, e_sn=92)

    problems = nest_problems(nest, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == ["Domain nest: e_sn - 1 (91) must be a multiple of parent_grid_ratio (3)"]


def test_rejects_a_trim_not_aligned_with_the_parents_cells():
    problems = nest_problems(NEST, 4, OUTER, OUTER_BTRIM)

    assert problems == [
        "Domain nest: btrim + 1 (5) must be a multiple of parent_grid_ratio (3), so its CMAQ"
        " grid lines up with its parent's cells"
    ]


def test_rejects_a_trim_that_leaves_no_cells():
    nest = attrs.evolve(NEST, e_we=13, e_sn=13)

    problems = nest_problems(nest, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == [
        "Domain nest: trimming 6 cells from each edge of its 12 x 12 grid leaves no cells"
    ]


@pytest.mark.parametrize(
    ("i_parent_start", "before", "after"),
    [
        # The nest's CMAQ grid starts right at the parent's
        (5, 0, 62),
        # ... or ends right at its far edge
        (67, 62, 0),
    ],
)
def test_rejects_a_nest_without_a_parent_cmaq_cell_beyond_it(i_parent_start, before, after):
    nest = attrs.evolve(NEST, i_parent_start=i_parent_start)

    problems = nest_problems(nest, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == [
        "Domain nest: its CMAQ grid must have at least one of outer's CMAQ cells beyond it on"
        f" each side, but has {before} before it and {after} after it by column"
    ]


@pytest.mark.parametrize("i_parent_start", [6, 66])
def test_accepts_a_nest_one_parent_cmaq_cell_from_the_edge(i_parent_start):
    nest = attrs.evolve(NEST, i_parent_start=i_parent_start)

    problems = nest_problems(nest, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == []


def test_rejects_a_nest_extending_past_its_parent():
    nest = attrs.evolve(NEST, j_parent_start=80)

    problems = nest_problems(nest, NEST_BTRIM, OUTER, OUTER_BTRIM)

    assert problems == [
        "Domain nest: extends past its parent outer, whose last row is 100:"
        " j_parent_start 80 + 30 parent cells"
    ]


def test_rejects_overlapping_siblings():
    sibling = attrs.evolve(NEST, name="sibling", i_parent_start=59, j_parent_start=59)

    problems = overlap_problems([OUTER, NEST, sibling])

    assert problems == ["Domains nest and sibling overlap in their parent outer"]


def test_accepts_siblings_that_touch():
    sibling = attrs.evolve(NEST, name="sibling", i_parent_start=60)

    problems = overlap_problems([OUTER, NEST, sibling])

    assert problems == []


def test_checks_each_domain_in_a_set():
    sibling = attrs.evolve(NEST, name="sibling", i_parent_start=59, j_parent_start=59)
    btrims = {"outer": -1, "nest": 4, "sibling": NEST_BTRIM}

    problems = domain_set_problems([OUTER, NEST, sibling], btrims)

    assert problems == [
        "Domain outer: btrim must be 0 or more, got -1",
        "Domain nest: btrim + 1 (5) must be a multiple of parent_grid_ratio (3), so its CMAQ"
        " grid lines up with its parent's cells",
        "Domains nest and sibling overlap in their parent outer",
    ]
