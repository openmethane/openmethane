"""Configuration of the WRF step.

`WrfConfig` holds every setting in its final form. `from_env` builds it from
the environment the production WRF job sets today. Any other source of
configuration gets its own constructor that builds the same object, so the
rest of the WRF code never knows which was used.
"""

import datetime
import pathlib
from collections.abc import Mapping

import attrs
import attrs.validators

from openmethane.domain.reader import DomainFormatError, domain_geo_em
from openmethane.wrf.fnl import FNL_DATASET_ROOT
from openmethane.wrf.geometry import DomainGeometry, DomainSet, GeometryError
from openmethane.wrf.install import WrfInstall
from openmethane.wrf.windows import LEAD_IN_HOURS


class WrfConfigError(ValueError):
    """The WRF step's configuration has problems. Lists every one found."""

    def __init__(self, problems: list[str]):
        self.problems = problems
        """Each problem, in words"""
        listed = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(f"Invalid WRF configuration:\n{listed}")


def _read_domain(domain_file: pathlib.Path, problems: list[str]) -> DomainSet | None:
    """The domain in a domain file, or None after adding to `problems` what's wrong with it."""
    if not domain_file.is_file():
        problems.append(f"DOMAIN_FILE {domain_file} doesn't exist")
        return None
    try:
        domains = DomainSet.from_geometries([DomainGeometry.from_domain_file(domain_file)])
        geo_em, _ = domain_geo_em(domain_file)
    except (GeometryError, DomainFormatError) as error:
        problems.append(str(error))
        return None
    except (OSError, ValueError) as error:
        problems.append(f"DOMAIN_FILE {domain_file} can't be read: {error}")
        return None
    if not geo_em.is_file():
        problems.append(f"{geo_em.name} isn't beside DOMAIN_FILE {domain_file}")
    return domains


def _optional_positive(instance, attribute, value):
    if value is not None and value < 1:
        raise ValueError(f"{attribute.name} must be positive, got {value}")


@attrs.frozen
class WrfConfig:
    """Everything the WRF step needs to know about a run."""

    start_date: datetime.date
    """First day to produce output for"""
    end_date: datetime.date
    """Last day to produce output for, inclusive"""
    domains: DomainSet
    """The domains that run together, numbered for WRF"""
    domain_files: Mapping[str, pathlib.Path]
    """Each domain's domain file, by name. Its geo_em file is beside it"""
    output_path: pathlib.Path
    """Where finished output is published, one folder per day"""
    scratch_path: pathlib.Path
    """Fast working space for the run, removed once output is published"""
    met_em_cache_path: pathlib.Path
    """Where met_em files are kept between windows and reused if present"""
    fnl_cache_path: pathlib.Path
    """Where downloaded FNL analyses are kept, shared between runs"""
    install: WrfInstall
    """Where the WRF and WPS programs are"""
    num_hours_spin_up: int = attrs.field(default=12, validator=attrs.validators.ge(LEAD_IN_HOURS))
    """Hours each window runs before its first kept hour, the last of them kept as its lead-in"""
    num_hours_per_run: int = attrs.field(default=24, validator=attrs.validators.gt(0))
    """Hours of output kept from each window"""
    mpi_ranks: int | None = attrs.field(default=None, validator=_optional_positive)
    """Ranks to run wrf.exe on. None works them out from the grid and the cores"""
    force: bool = False
    """Run even if the output is already complete"""
    fnl_dataset_root: str = FNL_DATASET_ROOT
    """Where FNL analyses are downloaded from"""

    def __attrs_post_init__(self):
        if self.end_date < self.start_date:
            raise ValueError(f"end_date {self.end_date} is before start_date {self.start_date}")

    @classmethod
    def from_env(cls, environ: Mapping[str, str]) -> "WrfConfig":
        """
        Build the configuration from the variables the production WRF job sets.

        | Variable | Meaning | Default |
        | --- | --- | --- |
        | `START_DATE` | The day to run, YYYY-MM-DD. One day is run | required |
        | `DOMAIN_FILE` | The domain to run, with its `geo_em` file beside it | required |
        | `STORE_PATH` | Output goes in `${STORE_PATH}/wrf/<domain name>` | required |
        | `CHK_PATH` | Scratch is `${CHK_PATH}/wrf/<domain name>` | required |
        | `WRF_INSTALL_DIR` | WRF's install folder | required |
        | `WPS_INSTALL_DIR` | WPS's install folder | required |
        | `FORCE_WRF` | `true` to rerun a day whose output is complete | `false` |
        | `NCPUS` | MPI ranks for wrf.exe | worked out |
        | `MET_EM_CACHE_PATH` | Where met_em files are kept | `<scratch>/metem` |
        | `FNL_CACHE_PATH` | Where FNL analyses are kept | `<scratch>/fnl` |
        | `FNL_DATASET_ROOT` | Where FNL analyses are downloaded from | GDEX |

        No path outside the run's scratch folder has a default, since no one
        value suits every system. The openmethane image sets `WRF_INSTALL_DIR`
        and `WPS_INSTALL_DIR` for its own layout. Left in scratch, FNL analyses
        are downloaded again by every run; set `FNL_CACHE_PATH` to share them.

        The domain's name is the domain file's `domain_name`. `END_DATE` is
        ignored, as setup-wrf ignores it: the job runs one day.

        Parameters
        ----------
        environ
            The environment, such as `os.environ`. Passed in rather than read,
            so nothing is read on import and tests can pass a dict.

        Raises
        ------
        WrfConfigError
            Listing every problem found, so they can all be fixed at once.
        """
        problems = []

        def required(name: str) -> str | None:
            value = environ.get(name, "").strip()
            if not value:
                problems.append(f"{name} is required")
                return None
            return value

        start_date = None
        start_text = required("START_DATE")
        if start_text is not None:
            try:
                start_date = datetime.date.fromisoformat(start_text)
            except ValueError:
                problems.append(f"START_DATE must be a date as YYYY-MM-DD, got {start_text!r}")

        domain_file = None
        domains = None
        domain_file_text = required("DOMAIN_FILE")
        if domain_file_text is not None:
            domain_file = pathlib.Path(domain_file_text).absolute()
            domains = _read_domain(domain_file, problems)

        store_path = required("STORE_PATH")
        chk_path = required("CHK_PATH")
        wrf_install_dir = required("WRF_INSTALL_DIR")
        wps_install_dir = required("WPS_INSTALL_DIR")

        force_text = environ.get("FORCE_WRF", "").strip().lower()
        if force_text not in ("", "true", "false"):
            problems.append(f"FORCE_WRF must be true or false, got {environ['FORCE_WRF']!r}")

        mpi_ranks = None
        ncpus_text = environ.get("NCPUS", "").strip()
        if ncpus_text:
            try:
                mpi_ranks = int(ncpus_text)
            except ValueError:
                mpi_ranks = 0
            if mpi_ranks < 1:
                problems.append(f"NCPUS must be a positive whole number, got {ncpus_text!r}")

        if problems:
            raise WrfConfigError(problems)

        # Absolute, since programs run in each window's folder and links made
        # there must not depend on where the command was started.
        domain_name = domains.outer.name
        output_path = pathlib.Path(store_path).absolute() / "wrf" / domain_name
        scratch_path = pathlib.Path(chk_path).absolute() / "wrf" / domain_name
        if output_path.is_relative_to(scratch_path) or scratch_path.is_relative_to(output_path):
            # Scratch is removed after a successful run, with anything inside it
            raise WrfConfigError(
                [
                    "CHK_PATH and STORE_PATH must be separate folders,"
                    f" got {scratch_path} and {output_path}"
                ]
            )
        return cls(
            start_date=start_date,
            end_date=start_date,
            domains=domains,
            domain_files={domain_name: domain_file},
            output_path=output_path,
            scratch_path=scratch_path,
            met_em_cache_path=pathlib.Path(
                environ.get("MET_EM_CACHE_PATH") or scratch_path / "metem"
            ).absolute(),
            fnl_cache_path=pathlib.Path(
                environ.get("FNL_CACHE_PATH") or scratch_path / "fnl"
            ).absolute(),
            install=WrfInstall(
                wrf_dir=pathlib.Path(wrf_install_dir).absolute(),
                wps_dir=pathlib.Path(wps_install_dir).absolute(),
            ),
            mpi_ranks=mpi_ranks,
            force=force_text == "true",
            fnl_dataset_root=environ.get("FNL_DATASET_ROOT") or FNL_DATASET_ROOT,
        )
