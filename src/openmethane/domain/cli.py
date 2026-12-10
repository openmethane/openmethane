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
"""The `create-domain` command.

The exit code is 0 on success, 1 if a step fails, and 2 if the spec is invalid.
"""

import logging
import os
import pathlib
import sys

import cyclopts

from openmethane.domain import create
from openmethane.domain.spec import SpecError
from openmethane.util.logging import configure_logging

logger = logging.getLogger(__name__)

app = cyclopts.App(
    name="create-domain",
    help="Create Open Methane domains from a spec, with WPS's geogrid.",
)

# Not data/geog, where older tools unpacked their own copy, which a cache would
# fail on or download beside
DEFAULT_GEOG_CACHE = pathlib.Path("data/geog-cache")

EXIT_FAILED = 1
EXIT_BAD_SPEC = 2


@app.command
def prepare(spec: pathlib.Path, work_dir: pathlib.Path) -> None:
    """
    Check a spec, and write namelist.wps and a copy of the spec in a working folder.

    Parameters
    ----------
    spec
        The spec file.
    work_dir
        The working folder, which must be empty or not exist.
    """
    create.prepare(spec, work_dir)


@app.command
def geogrid(
    work_dir: pathlib.Path,
    *,
    geog_data_path: pathlib.Path | None = None,
    geog_cache: pathlib.Path = DEFAULT_GEOG_CACHE,
    wps_dir: pathlib.Path | None = None,
) -> None:
    """
    Run geogrid in the working folder.

    Parameters
    ----------
    work_dir
        The working folder `prepare` set up.
    geog_data_path
        WPS's static geography data, used as it is. Without it, the data the
        spec needs is downloaded into --geog-cache.
    geog_cache
        Where downloaded geography data is kept between runs.
    wps_dir
        WPS's install folder. Defaults to WPS_INSTALL_DIR.
    """
    if wps_dir is None:
        if not os.environ.get("WPS_INSTALL_DIR"):
            raise create.CreateError("Give --wps-dir, or set WPS_INSTALL_DIR")
        wps_dir = pathlib.Path(os.environ["WPS_INSTALL_DIR"])
    create.check_geogrid_inputs(work_dir, wps_dir)
    if geog_data_path is None:
        geog_data_path = create.link_needed_geography(work_dir, geog_cache)
    create.run_geogrid(work_dir, geog_data_path, wps_dir)


@app.command(name="from-geogrid")
def from_geogrid(work_dir: pathlib.Path, output_dir: pathlib.Path) -> None:
    """
    Write each domain's file and geo_em to OUTPUT_DIR/<name>/<version>/.

    Parameters
    ----------
    work_dir
        The working folder geogrid ran in.
    output_dir
        Where to write the domains. Existing domains are never replaced.
    """
    create.from_geogrid(work_dir, output_dir)


def main(argv: list[str] | None = None) -> int:
    """Entry point for the `create-domain` console script. Returns the exit code."""
    configure_logging()
    try:
        app(argv if argv is not None else sys.argv[1:], exit_on_error=True)
    except SpecError as error:
        # The problems are the whole message; a traceback would only hide them
        logger.error(f"The spec can't be used:\n{error}")  # noqa: TRY400
        return EXIT_BAD_SPEC
    except Exception:
        logger.exception("creating the domain failed")
        return EXIT_FAILED
    return 0


if __name__ == "__main__":
    sys.exit(main())
