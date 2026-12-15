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
"""Domain specs: the YAML file a set of domains is created from.

The format is specified in `docs/reference/domain-spec.md`. A spec gives each
domain's CMAQ grid, the grid every step after WRF works on, and a nest's place
in whole parent cells. The WRF grid, which is larger by the trim, is derived
from it. A spec is checked in full when it's read, and every problem is
reported at once, since the alternative is finding them one geogrid run at a
time.
"""

import pathlib
import re

import attrs
import yaml

from openmethane.domain.landuse import DEFAULT_GEOG_DATA_RES
from openmethane.domain.nesting import (
    NTHIK,
    domain_set_problems,
    nest_btrim,
    ratio_problems,
)
from openmethane.wrf.geometry import DomainGeometry, DomainSet, GeometryError

IDENTIFIER = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")
"""
Names, versions and slugs. They're used in URLs, file names such as
`domain.<name>.nc`, and cell names, `<slug>.<x>.<y>`, so are URL-safe without
escaping and have no dots.
"""

MAX_GRID_NAME_LENGTH = 16
"""
The longest `<name>_<version>`. The workflow uses it as the MCIP grid name,
and MCIP, ICON and BCON hold grid names of at most 16 characters.
"""

PROJECTION_FIELDS = {
    "map_proj": str,
    "ref_lat": float,
    "ref_lon": float,
    "truelat1": float,
    "truelat2": float,
    "stand_lon": float,
}
OPTIONAL_PROJECTION_FIELDS = {"ref_x": float, "ref_y": float}
COMMON_FIELDS = {"name": str, "version": str}
OPTIONAL_COMMON_FIELDS = {"slug": str, "geog_data_res": str}
OUTER_FIELDS = {"projection": dict, "dx": float, "dy": float, "ncols": int, "nrows": int}
OPTIONAL_OUTER_FIELDS = {"btrim": int}
NEST_FIELDS = {
    "parent": str,
    "parent_grid_ratio": int,
    "parent_col_offset": int,
    "parent_row_offset": int,
    "parent_ncols": int,
    "parent_nrows": int,
}
POSITIVE_FIELDS = (
    "ncols",
    "nrows",
    "dx",
    "dy",
    "parent_grid_ratio",
    "parent_ncols",
    "parent_nrows",
)

DEFAULT_BTRIM = 5
"""An outer domain's trim when its spec gives none: MCIP's recommendation, which
removes WRF's 5-cell boundary zone"""
TYPE_NAMES = {str: "a string", int: "a whole number", float: "a number", dict: "a mapping"}


class SpecError(ValueError):
    """A domain spec can't be used. The message lists every problem found."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        super().__init__("\n".join(f"  {problem}" for problem in problems))


@attrs.frozen
class SpecDomain:
    """One domain to create, as its spec defines it."""

    geometry: DomainGeometry
    id: str
    """WRF's name for the domain among those in the spec, such as d01"""
    btrim: int
    """The trim: given for an outer domain, or 5, and computed for a nest"""
    slug: str
    """The short name in cell names"""


@attrs.frozen
class DomainSpec:
    """The domains a spec creates, in WRF order: parents before their nests."""

    domains: DomainSet
    btrims: dict[str, int]
    slugs: dict[str, str]

    def __iter__(self):
        for domain in self.domains:
            yield SpecDomain(
                geometry=domain.geometry,
                id=domain.id,
                btrim=self.btrims[domain.name],
                slug=self.slugs[domain.name],
            )

    @classmethod
    def from_file(cls, path: pathlib.Path) -> "DomainSpec":
        """Read and check a spec file."""
        try:
            content = yaml.safe_load(path.read_text())
        except yaml.YAMLError as error:
            raise SpecError([f"{path} isn't valid YAML: {error}"]) from error
        return cls.from_dict(content)

    @classmethod
    def from_dict(cls, content) -> "DomainSpec":
        """
        Check a spec's content, and build the domains it defines.

        Raises
        ------
        SpecError
            Listing every problem found.
        """
        if not isinstance(content, dict) or set(content) != {"domains"}:
            raise SpecError(["A spec has one key, `domains`, holding a list of domains"])
        entries = content["domains"]
        if not isinstance(entries, list) or not entries:
            raise SpecError(["`domains` must be a list of one or more domains"])

        problems = []
        for index, entry in enumerate(entries):
            problems += _entry_problems(index, entry)
        if problems:
            raise SpecError(problems)

        problems += _set_problems(entries)
        if problems:
            raise SpecError(problems)

        btrims = {
            entry["name"]: (
                nest_btrim(entry["parent_grid_ratio"])
                if "parent" in entry
                else entry.get("btrim", DEFAULT_BTRIM)
            )
            for entry in entries
        }
        problems += _grid_problems(entries)
        if problems:
            raise SpecError(problems)
        geometries = _geometries(entries, btrims, problems)
        if problems:
            raise SpecError(problems)

        try:
            domains = DomainSet.from_geometries(geometries)
        except GeometryError as error:
            raise SpecError([str(error)]) from error

        # The grid checks above make the derived geometry line up and fit, so
        # this finds overlapping siblings, whose WRF grids reach past their
        # CMAQ grids by the trim.
        problems = domain_set_problems(geometries, btrims)
        if problems:
            raise SpecError(problems)
        slugs = {entry["name"]: entry.get("slug", entry["name"]) for entry in entries}
        return cls(domains=domains, btrims=btrims, slugs=slugs)


def _type_problems(label: str, entry: dict, fields: dict[str, type], *, required: bool) -> list:
    problems = []
    for key, kind in fields.items():
        if key not in entry:
            if required:
                problems.append(f"{label}: `{key}` is required")
            continue
        value = entry[key]
        # YAML reads 1 as an int, which is a float too; a bool is never a number
        if kind is float:
            ok = isinstance(value, int | float) and not isinstance(value, bool)
        elif kind is int:
            ok = isinstance(value, int) and not isinstance(value, bool)
        else:
            ok = isinstance(value, kind)
        if not ok:
            hint = ". Quote it" if kind is str else ""
            problems.append(f"{label}: `{key}` must be {TYPE_NAMES[kind]}, got {value!r}{hint}")
    return problems


def _entry_problems(index: int, entry) -> list[str]:
    """Problems with one domain's fields, on their own."""
    if not isinstance(entry, dict):
        return [f"Domain {index + 1}: must be a mapping of settings, got {entry!r}"]
    label = f"Domain {entry.get('name', index + 1)}"
    is_nest = "parent" in entry
    own_fields = NEST_FIELDS if is_nest else OUTER_FIELDS
    other_fields = {**OUTER_FIELDS, **OPTIONAL_OUTER_FIELDS} if is_nest else NEST_FIELDS

    problems = []
    misplaced = sorted(set(entry) & set(other_fields))
    if is_nest and misplaced:
        problems.append(
            f"{label}: a nest takes its projection and spacing from its parent, its trim is"
            f" computed, and its size is given in parent cells, so it can't set"
            f" {', '.join(misplaced)}"
        )
    elif misplaced:
        problems.append(f"{label}: only a nest can set {', '.join(misplaced)}")
    known = {
        *COMMON_FIELDS,
        *OPTIONAL_COMMON_FIELDS,
        *OUTER_FIELDS,
        *OPTIONAL_OUTER_FIELDS,
        *NEST_FIELDS,
    }
    unknown = sorted(set(entry) - known)
    if unknown:
        problems.append(f"{label}: unknown settings {', '.join(unknown)}")

    problems += _type_problems(label, entry, COMMON_FIELDS, required=True)
    problems += _type_problems(label, entry, OPTIONAL_COMMON_FIELDS, required=False)
    problems += _type_problems(label, entry, own_fields, required=True)
    if not is_nest:
        problems += _type_problems(label, entry, OPTIONAL_OUTER_FIELDS, required=False)
    for key in POSITIVE_FIELDS:
        value = entry.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool) and value <= 0:
            problems.append(f"{label}: `{key}` must be positive, got {value}")
    problems += _identifier_problems(label, entry)

    projection = entry.get("projection")
    if not is_nest and isinstance(projection, dict):
        label = f"{label} projection"
        problems += _type_problems(label, projection, PROJECTION_FIELDS, required=True)
        problems += _type_problems(label, projection, OPTIONAL_PROJECTION_FIELDS, required=False)
        unknown = sorted(set(projection) - {*PROJECTION_FIELDS, *OPTIONAL_PROJECTION_FIELDS})
        if unknown:
            problems.append(f"{label}: unknown settings {', '.join(unknown)}")
        if projection.get("map_proj", "lambert") != "lambert":
            problems.append(f"{label}: only the `lambert` map projection is supported")
    return problems


def _identifier_problems(label: str, entry: dict) -> list[str]:
    """Problems with a domain's name, version and slug."""
    problems = []
    for key in ("name", "version", "slug"):
        value = entry.get(key)
        if isinstance(value, str) and not IDENTIFIER.fullmatch(value):
            problems.append(
                f"{label}: `{key}` {value!r} must start with a letter or digit, and hold only"
                " letters, digits, `-` and `_`"
            )
    name, version = entry.get("name"), entry.get("version")
    if isinstance(name, str) and isinstance(version, str):
        grid_name = f"{name}_{version}"
        if len(grid_name) > MAX_GRID_NAME_LENGTH:
            problems.append(
                f"{label}: `name` and `version` make the MCIP grid name {grid_name!r}, which"
                f" has {len(grid_name)} characters, but MCIP takes at most"
                f" {MAX_GRID_NAME_LENGTH}"
            )
    return problems


def _set_problems(entries: list[dict]) -> list[str]:
    """Problems with the set of domains: repeated names, and missing parents."""
    problems = []
    for key, default in (("name", None), ("slug", "name")):
        values = [entry.get(key, entry.get(default)) for entry in entries]
        repeated = sorted({value for value in values if values.count(value) > 1})
        if repeated:
            problems.append(f"Domain {key}s must be unique, but repeat: {', '.join(repeated)}")
    if all("parent" in entry for entry in entries):
        problems.append("A spec needs one outer domain, with no parent")
    names = {entry["name"] for entry in entries}
    for entry in entries:
        if "parent" in entry and entry["parent"] not in names:
            problems.append(
                f"Domain {entry['name']}: its parent {entry['parent']} isn't in the spec"
            )
    return problems


def _cmaq_size(entry: dict) -> tuple[int, int]:
    """A domain's CMAQ grid: its columns and rows, in its own cells."""
    if "parent" in entry:
        ratio = entry["parent_grid_ratio"]
        return entry["parent_ncols"] * ratio, entry["parent_nrows"] * ratio
    return entry["ncols"], entry["nrows"]


def _grid_problems(entries: list[dict]) -> list[str]:
    """
    Problems with the outer domain's trim, and each nest's ratio and place in
    its parent's CMAQ grid.

    A nest's boundary conditions are read from the parent's cells next to its
    CMAQ grid, so at least one parent cell must be left on every side.
    """
    by_name = {entry["name"]: entry for entry in entries}
    problems = []
    for entry in entries:
        if "parent" not in entry:
            if entry.get("btrim", 0) < 0:
                problems.append(
                    f"Domain {entry['name']}: `btrim` must be 0 or more, got {entry['btrim']}"
                )
            continue
        name = entry["name"]
        ratio_issues = ratio_problems(name, entry["parent_grid_ratio"])
        problems += ratio_issues
        if ratio_issues:
            continue
        parent = by_name[entry["parent"]]
        parent_cols, parent_rows = _cmaq_size(parent)
        for axis, offset_key, size_key, parent_size in (
            ("column", "parent_col_offset", "parent_ncols", parent_cols),
            ("row", "parent_row_offset", "parent_nrows", parent_rows),
        ):
            offset = entry[offset_key]
            after = parent_size - offset - entry[size_key]
            if offset < 1 or after < 1:
                problems.append(
                    f"Domain {name}: must have at least one of {parent['name']}'s cells"
                    f" beyond it on each side, since its boundary conditions are read from"
                    f" them, but has {offset} before it and {after} after it by {axis}."
                    f" {parent['name']} has {parent_size} {axis}s"
                )
    return problems


def _geometries(
    entries: list[dict], btrims: dict[str, int], problems: list[str]
) -> list[DomainGeometry]:
    """
    Each domain's WRF geometry, derived from its CMAQ grid.

    The WRF grid is the CMAQ grid with `btrim + NTHIK` cells added on each
    side. A nest's projection is its outer domain's, its spacing its parent's
    over the ratio, and its lower-left WRF corner is its trim, in parent
    cells, before its CMAQ grid.
    """
    by_name = {entry["name"]: entry for entry in entries}
    # Every domain carries the outer domain's projection as WPS gives it. The
    # spec counts ref_x and ref_y on the CMAQ grid, and WPS on the WRF grid.
    projections = {}
    for entry in entries:
        if "parent" not in entry:
            projection = dict(entry["projection"])
            for key in ("ref_x", "ref_y"):
                if key in projection:
                    projection[key] += btrims[entry["name"]] + NTHIK
            projections[entry["name"]] = projection

    geometries = []
    for entry in entries:
        # Walk up to the outer domain, multiplying the ratios
        chain = [entry]
        while "parent" in chain[-1]:
            parent = by_name.get(chain[-1]["parent"])
            if parent is None or parent in chain:
                break
            chain.append(parent)
        outer = chain[-1]
        if "parent" in outer:
            # A loop, which DomainSet reports. _set_problems found an outer domain.
            outer = next(e for e in entries if "parent" not in e)
        ratio = 1
        for nest in chain[:-1]:
            ratio *= nest["parent_grid_ratio"]

        name = entry["name"]
        margin = btrims[name] + NTHIK
        ncols, nrows = _cmaq_size(entry)
        projection = projections[outer["name"]]
        nest_fields = {}
        if "parent" in entry:
            # The trim lines up with whole parent cells, so this divides exactly
            parent_margin = btrims[entry["parent"]] + NTHIK
            own_margin = margin // entry["parent_grid_ratio"]
            nest_fields = {
                "parent": entry["parent"],
                "parent_grid_ratio": entry["parent_grid_ratio"],
                "i_parent_start": entry["parent_col_offset"] + 1 + parent_margin - own_margin,
                "j_parent_start": entry["parent_row_offset"] + 1 + parent_margin - own_margin,
            }

        try:
            geometries.append(
                DomainGeometry(
                    name=name,
                    version=entry["version"],
                    **projection,
                    e_we=ncols + 2 * margin + 1,
                    e_sn=nrows + 2 * margin + 1,
                    dx=outer["dx"] / ratio,
                    dy=outer["dy"] / ratio,
                    geog_data_res=entry.get("geog_data_res", DEFAULT_GEOG_DATA_RES),
                    **nest_fields,
                )
            )
        except ValueError as error:
            problems.append(f"Domain {name}: {error}")
    return geometries
