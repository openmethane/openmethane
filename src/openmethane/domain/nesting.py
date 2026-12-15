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
"""Where a domain's CMAQ grid sits, and the rules a nest must follow.

MCIP removes `btrim` cells, then one boundary cell (`NTHIK`), from each edge of
the WRF mass grid, so the CMAQ grid starts `btrim + NTHIK` cells in. A nest's
CMAQ grid must line up with whole parent cells, so the nest and its parent can
be compared by summing blocks of cells, and must sit inside its parent's CMAQ
grid, since its boundary conditions are read from the parent's output.

The checks return a list of problems rather than raising, so that every
problem with a set of domains can be reported at once.
"""

from collections.abc import Iterable, Mapping

from openmethane.wrf.geometry import DomainGeometry

NTHIK = 1
"""Boundary cells MCIP removes from each edge after `btrim`"""

MIN_NEST_BTRIM = 4
"""Keeps a nest's CMAQ grid clear of WRF's 5-cell boundary zone (`spec_bdy_width`)"""


def cmaq_cells(e_we: int, btrim: int) -> int:
    """
    The CMAQ cells along one side of a grid of `e_we` staggered points.

    Zero or less when the trim leaves no cells.
    """
    return e_we - 1 - 2 * (btrim + NTHIK)


def is_aligned(btrim: int, ratio: int) -> bool:
    """Whether a nest's CMAQ grid starts on a parent cell edge."""
    return (btrim + NTHIK) % ratio == 0


def nest_btrim(ratio: int) -> int:
    """The smallest trim of at least `MIN_NEST_BTRIM` that lines a nest up with its parent."""
    btrim = MIN_NEST_BTRIM
    while not is_aligned(btrim, ratio):
        btrim += 1
    return btrim


def cmaq_offset(parent_start: int, parent_btrim: int, btrim: int, ratio: int) -> int:
    """
    Where a nest's CMAQ grid starts in its parent's CMAQ grid, in parent cells.

    Parameters
    ----------
    parent_start
        `i_parent_start` or `j_parent_start`: the parent's 1-based column or
        row of the nest's lower-left corner.
    parent_btrim
        The parent's trim.
    btrim
        The nest's trim, which must line up with the parent's cells.
    ratio
        The nest's `parent_grid_ratio`.
    """
    return parent_start - 1 - (parent_btrim + NTHIK) + (btrim + NTHIK) // ratio


def ratio_problems(name: str, ratio: int) -> list[str]:
    """Problems with a nest's `parent_grid_ratio`, which must be odd and at least 3."""
    # WRF allows even ratios, but they lose the centre cell, and odd ratios
    # give the best results.
    if ratio < 3 or ratio % 2 == 0:
        return [f"Domain {name}: parent_grid_ratio must be odd and at least 3, got {ratio}"]
    return []


def trim_problems(geometry: DomainGeometry, btrim: int) -> list[str]:
    """Problems with a domain's trim, which must be 0 or more and leave cells."""
    if btrim < 0:
        return [f"Domain {geometry.name}: btrim must be 0 or more, got {btrim}"]
    if min(cmaq_cells(geometry.e_we, btrim), cmaq_cells(geometry.e_sn, btrim)) <= 0:
        return [
            f"Domain {geometry.name}: trimming {btrim + NTHIK} cells from each edge of its"
            f" {geometry.e_we - 1} x {geometry.e_sn - 1} grid leaves no cells"
        ]
    return []


def nest_problems(
    nest: DomainGeometry, btrim: int, parent: DomainGeometry, parent_btrim: int
) -> list[str]:
    """
    Problems with a nest's ratio, size, trim and place in its parent.

    Parameters
    ----------
    nest
        The nest's geometry.
    btrim
        The nest's trim.
    parent
        The geometry of the domain it's nested in.
    parent_btrim
        The parent's trim.
    """
    name = nest.name
    ratio = nest.parent_grid_ratio
    problems = ratio_problems(name, ratio)
    if problems:
        return problems

    for setting, size in (("e_we", nest.e_we), ("e_sn", nest.e_sn)):
        # So the nest's far edge lands on a parent grid point
        if (size - 1) % ratio:
            problems.append(
                f"Domain {name}: {setting} - 1 ({size - 1}) must be a multiple of"
                f" parent_grid_ratio ({ratio})"
            )
    if not is_aligned(btrim, ratio):
        problems.append(
            f"Domain {name}: btrim + {NTHIK} ({btrim + NTHIK}) must be a multiple of"
            f" parent_grid_ratio ({ratio}), so its CMAQ grid lines up with its parent's cells"
        )
    problems += trim_problems(nest, btrim)
    if problems:
        return problems

    parent_cells = {
        "column": cmaq_cells(parent.e_we, parent_btrim),
        "row": cmaq_cells(parent.e_sn, parent_btrim),
    }
    for axis, start, size, parent_size in (
        ("column", nest.i_parent_start, nest.e_we, parent.e_we),
        ("row", nest.j_parent_start, nest.e_sn, parent.e_sn),
    ):
        setting = "i_parent_start" if axis == "column" else "j_parent_start"
        span = (size - 1) // ratio
        if start + span > parent_size:
            problems.append(
                f"Domain {name}: extends past its parent {parent.name}, whose last {axis} is"
                f" {parent_size - 1}: {setting} {start} + {span} parent cells"
            )
            continue
        # The nest's boundary cells, which MCIP removes, are where its
        # boundary conditions are read from its parent's output, so they must
        # be inside the parent's CMAQ grid: at least one parent cell on each side.
        before = cmaq_offset(start, parent_btrim, btrim, ratio)
        after = parent_cells[axis] - before - cmaq_cells(size, btrim) // ratio
        if before < 1 or after < 1:
            problems.append(
                f"Domain {name}: its CMAQ grid must have at least one of {parent.name}'s CMAQ"
                f" cells beyond it on each side, but has {before} before it and {after} after"
                f" it by {axis}"
            )
    return problems


def overlap_problems(nests: Iterable[DomainGeometry]) -> list[str]:
    """Problems with nests of the same parent that overlap."""

    def extent(nest: DomainGeometry) -> tuple[range, range]:
        ratio = nest.parent_grid_ratio
        return (
            range(nest.i_parent_start, nest.i_parent_start + (nest.e_we - 1) // ratio),
            range(nest.j_parent_start, nest.j_parent_start + (nest.e_sn - 1) // ratio),
        )

    def overlap(a: range, b: range) -> bool:
        return a.start < b.stop and b.start < a.stop

    nests = [nest for nest in nests if nest.is_nest]
    problems = []
    for index, first in enumerate(nests):
        for second in nests[index + 1 :]:
            if first.parent != second.parent:
                continue
            first_x, first_y = extent(first)
            second_x, second_y = extent(second)
            if overlap(first_x, second_x) and overlap(first_y, second_y):
                problems.append(
                    f"Domains {first.name} and {second.name} overlap in their parent {first.parent}"
                )
    return problems


def domain_set_problems(
    geometries: Iterable[DomainGeometry], btrims: Mapping[str, int]
) -> list[str]:
    """
    Problems with a set of domains: each trim, each nest's place, and overlaps.

    Parameters
    ----------
    geometries
        The domains, each nest's parent among them. `DomainSet` checks that.
    btrims
        Each domain's trim, by name.
    """
    geometries = list(geometries)
    by_name = {geometry.name: geometry for geometry in geometries}
    problems = []
    for geometry in geometries:
        btrim = btrims[geometry.name]
        if geometry.is_nest:
            parent = by_name[geometry.parent]
            problems += nest_problems(geometry, btrim, parent, btrims[parent.name])
        else:
            problems += trim_problems(geometry, btrim)
    return problems + overlap_problems(geometries)
