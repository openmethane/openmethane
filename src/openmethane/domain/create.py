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
"""Create domains from a spec, in three steps that share a working folder.

1. `prepare` checks the spec and writes `namelist.wps` and a copy of the spec.
2. `run_geogrid` runs geogrid, which writes a `geo_em.dNN.nc` per domain.
3. `from_geogrid` writes each domain's file and its `geo_em`, named by domain.

The `dNN` names are WRF's numbering of the domains in the spec, and exist only
in the working folder.
"""

import logging
import pathlib
import shutil

import f90nml
import xarray as xr
import yaml

from openmethane.domain.geography import fetch_geography, link_geography, needed_archives
from openmethane.domain.landuse import geog_data_res_warnings, land_water_from_geo_em
from openmethane.domain.spec import DomainSpec
from openmethane.domain.writer import ParentDomain, create_domain, write_domain
from openmethane.util.process import run_program
from openmethane.wrf.namelists import build_geogrid_namelist
from openmethane.wrf.wps import link_into

logger = logging.getLogger(__name__)

SPEC_FILE = "domain-spec.yaml"
"""The spec's name in the working folder, and beside each domain it creates"""

NAMELIST_FILE = "namelist.wps"

GEOGRAPHY_DIR = "geog"
"""The working folder's links to the geography data, when it's fetched"""


class CreateError(RuntimeError):
    """A step of domain creation can't run, or its output isn't as expected."""


def prepare(spec_path: pathlib.Path, work_dir: pathlib.Path) -> DomainSpec:
    """
    Check a spec, and set up a working folder for geogrid.

    Logs a warning for each domain whose land use isn't supported.

    Parameters
    ----------
    spec_path
        The spec file.
    work_dir
        The working folder, which must not exist or be empty, so geogrid's
        output from another spec can't be mistaken for this one's.

    Raises
    ------
    SpecError
        Listing every problem with the spec.
    CreateError
        If the working folder isn't empty.
    """
    spec = DomainSpec.from_file(spec_path)
    for domain in spec:
        for warning in geog_data_res_warnings(domain.geometry.geog_data_res):
            logger.warning(f"Domain {domain.geometry.name}: {warning}")

    if work_dir.exists() and any(work_dir.iterdir()):
        raise CreateError(f"The working folder {work_dir} isn't empty")
    work_dir.mkdir(parents=True, exist_ok=True)
    build_geogrid_namelist(spec.domains).write(work_dir / NAMELIST_FILE)
    _write_resolved_spec(spec_path, spec, work_dir / SPEC_FILE)
    for domain in spec.domains:
        logger.info(f"{domain.id} is {domain.name} {domain.version}")
    return spec


def _write_resolved_spec(spec_path: pathlib.Path, spec: DomainSpec, path: pathlib.Path) -> None:
    """
    Copy a spec, writing in any default values (i.e. outer domain trim) so
    that the spec contains the full definition.

    The copy is published with each domain, so it must recreate the domain
    even if the default changes. A spec that sets every trim is copied as it
    is, comments and all.
    """
    content = yaml.safe_load(spec_path.read_text())
    unset = [
        entry for entry in content["domains"] if "parent" not in entry and "btrim" not in entry
    ]
    if not unset:
        shutil.copyfile(spec_path, path)
        return
    for entry in unset:
        entry["btrim"] = spec.btrims[entry["name"]]
    path.write_text(yaml.safe_dump(content, sort_keys=False))


def check_geogrid_inputs(work_dir: pathlib.Path, wps_dir: pathlib.Path) -> None:
    """
    Check that geogrid can run in a working folder, before anything is downloaded.

    Raises
    ------
    CreateError
        If `prepare` hasn't set up the working folder, or WPS isn't installed in `wps_dir`.
    """
    for name in (NAMELIST_FILE, SPEC_FILE):
        if not (work_dir / name).is_file():
            raise CreateError(f"No {name} in {work_dir}: run `create-domain prepare` first")
    missing = [
        path
        for path in (wps_dir / "geogrid.exe", wps_dir / "geogrid" / "GEOGRID.TBL")
        if not path.is_file()
    ]
    if missing:
        raise CreateError(
            f"WPS isn't installed in {wps_dir}: missing {', '.join(map(str, missing))}"
        )


def link_needed_geography(work_dir: pathlib.Path, cache_path: pathlib.Path) -> pathlib.Path:
    """
    Fetch the geography data the spec in a working folder needs, and link it in.

    Parameters
    ----------
    work_dir
        The working folder `prepare` set up.
    cache_path
        Where geography archives are kept between runs, a folder per archive.

    Returns
    -------
    The folder to give geogrid as its `geog_data_path`, `<work_dir>/geog`.
    """
    spec = DomainSpec.from_file(work_dir / SPEC_FILE)
    archives = needed_archives(domain.geometry.geog_data_res for domain in spec)
    roots = fetch_geography(archives, cache_path)
    return link_geography(roots, work_dir / GEOGRAPHY_DIR)


def run_geogrid(
    work_dir: pathlib.Path, geog_data_path: pathlib.Path, wps_dir: pathlib.Path
) -> list[pathlib.Path]:
    """
    Run geogrid in a working folder `prepare` set up.

    Parameters
    ----------
    work_dir
        The working folder.
    geog_data_path
        WPS's static geography data, the folder holding a folder per dataset.
    wps_dir
        WPS's install folder, holding `geogrid.exe` and `geogrid/GEOGRID.TBL`.

    Returns
    -------
    The `geo_em` files geogrid wrote.
    """
    # geogrid runs in the working folder, so relative paths would be read from there
    wps_dir = wps_dir.resolve()
    check_geogrid_inputs(work_dir, wps_dir)
    namelist_path = work_dir / NAMELIST_FILE
    if not geog_data_path.is_dir():
        raise CreateError(f"The geography data folder {geog_data_path} doesn't exist")

    namelist = f90nml.read(namelist_path)
    # geogrid needs the trailing slash
    namelist["geogrid"]["geog_data_path"] = f"{geog_data_path.resolve()}/"
    namelist.write(namelist_path, force=True)

    # geogrid looks for its table in ./geogrid/
    (work_dir / "geogrid").mkdir(exist_ok=True)
    link_into(work_dir / "geogrid", wps_dir / "geogrid" / "GEOGRID.TBL")

    run_program(
        [wps_dir / "geogrid.exe"],
        cwd=work_dir,
        log_path=work_dir / "geogrid.log",
        success_text="Successful completion of geogrid",
    )
    written = sorted(work_dir.glob("geo_em.d*.nc"))
    if len(written) != namelist["share"]["max_dom"]:
        raise CreateError(
            f"geogrid wrote {len(written)} geo_em files for {namelist['share']['max_dom']}"
            f" domains in {work_dir}"
        )
    return written


def from_geogrid(work_dir: pathlib.Path, output_dir: pathlib.Path) -> list[pathlib.Path]:
    """
    Write each domain's file from geogrid's output.

    Each domain goes in `<output_dir>/<name>/<version>/`, as it's published:
    `domain.<name>.nc`, `geo_em.<name>.nc` and a copy of the spec. Every
    domain is built before any is written, so a problem with one leaves no
    output.

    Parameters
    ----------
    work_dir
        The working folder geogrid ran in.
    output_dir
        Where to write the domains. Existing domains are never replaced.

    Returns
    -------
    The domain files written.

    Raises
    ------
    LandUseError
        If land and water can't be derived from a domain's land use.
    DomainError
        If a `geo_em` file isn't geogrid's output for its domain.
    CreateError
        If a `geo_em` file is missing, or a domain's folder already holds files.
    """
    spec = DomainSpec.from_file(work_dir / SPEC_FILE)
    by_name = {domain.geometry.name: domain for domain in spec}

    built = []
    for domain in spec:
        geometry = domain.geometry
        geo_em_path = work_dir / f"geo_em.{domain.id}.nc"
        if not geo_em_path.is_file():
            raise CreateError(f"No {geo_em_path.name} in {work_dir}: run geogrid first")
        destination = output_dir / geometry.name / geometry.version
        if destination.exists() and any(destination.iterdir()):
            raise CreateError(
                f"{destination} already holds files. A published domain never changes,"
                " so a changed domain needs a new version"
            )

        with xr.open_dataset(geo_em_path) as geo_em:
            land_water = land_water_from_geo_em(geo_em, geometry.geog_data_res)
        parent = None
        if geometry.is_nest:
            parent_domain = by_name[geometry.parent]
            parent = ParentDomain(
                name=geometry.parent,
                version=parent_domain.geometry.version,
                btrim=parent_domain.btrim,
            )
        dataset = create_domain(
            geometry,
            geo_em_path,
            btrim=domain.btrim,
            slug=domain.slug,
            land_water=land_water,
            parent=parent,
        )
        built.append((dataset, geo_em_path, destination))

    written = []
    for dataset, geo_em_path, destination in built:
        name = dataset.attrs["domain_name"]
        destination.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(geo_em_path, destination / dataset.attrs["geo_em_file"])
        shutil.copyfile(work_dir / SPEC_FILE, destination / SPEC_FILE)
        written.append(write_domain(dataset, destination))
        logger.info(f"wrote {name} to {destination}")
    return written
