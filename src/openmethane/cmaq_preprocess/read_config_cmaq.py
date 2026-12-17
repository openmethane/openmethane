import datetime
import logging
import pathlib
import typing

import attrs.validators
from attrs import define, field, frozen

from openmethane.fourdvar.env import create_env

logger = logging.getLogger(__name__)

DEFAULT_BOUNDARY_TRIM = 5
"""MCIP's trim when the domain file gives none and `boundary_trim` isn't set"""


def validate_end_date(instance, attribute, value):
    if value < instance.start_date:
        raise ValueError("End date must be after start date.")


def process_date_string(value) -> datetime.date:
    if isinstance(value, datetime.datetime):
        return value.date()
    elif isinstance(value, datetime.date):
        return value
    elif isinstance(value, str):
        return datetime.date.fromisoformat(value)
    else:
        raise TypeError(f"Cannot process {value} as a date. {type(value)}")


CAMS_PRODUCTS = ("eac4", "inversion", "forecasts")
DEFAULT_CAMS_PRODUCT = "inversion"
DEFAULT_CAMS_INVERSION_VERSION = "v25r1"


@frozen
class Domain:
    index: int
    name: str = field(validator=attrs.validators.max_len(16))
    version: str
    map_projection: str = field(validator=attrs.validators.max_len(16))
    mcip_suffix: str = field(validator=attrs.validators.max_len(16))

    @property
    def id(self):
        return f"d{self.index:02}"


def default_cams_file(  # noqa: PLR0913, PLR0917
    store_path: pathlib.Path,
    product: str,
    inversion_version: str,
    domain: Domain,
    start_date: datetime.date,
    end_date: datetime.date,
) -> pathlib.Path:
    """Where the CAMS file for the product, domain and dates lives when CAMS_FILE is not set

    The inversion's release is part of the name, because each release re-processes
    past dates and a file from another release must never be reused. The domain is
    part of the name because the file is cut to the domain, so a file cut for another
    domain must never be reused either.
    """
    release = f"_{inversion_version}" if product == "inversion" else ""
    domain_tag = f"{domain.name}_{domain.version}"
    return (
        store_path
        / "cams"
        / f"cams_{product}{release}_methane_{domain_tag}_{start_date}-{end_date}.nc"
    )


@define
class CMAQConfig:
    """
    Configuration used to generate the CMAQ setup and run scripts.
    """

    cmaq_bin_dir: pathlib.Path
    """Directory containing MCIP, BCON and ICON binaries"""
    cmaq_scripts_dir: pathlib.Path
    """Directory containing run.mcip, run.bcon and run.icon scripts"""
    met_dir: pathlib.Path
    """
    Base directory for the MCIP output.

    Convention for MCIP output is that we have data organised by day and domain,
     eg metDir/2016-11-29/d03"""
    ctm_dir: pathlib.Path
    """
    Base directory for the CCTM inputs and outputs.

    same convention for the CMAQ output as for the MCIP output, except with ctmDir"""
    wrf_dir: pathlib.Path
    """directory containing wrfout_* files, convention for WRF output,
     is wrfDir/2016112900/wrfout_d03_*"""
    geo_dir: pathlib.Path
    """directory containing geo_em.* files"""
    input_cams_file: pathlib.Path
    """Filepath to CAMS file.

    This file can be downloaded using `scripts/cmaq_preprocess/download_cams_input.py`.
    """
    start_date: datetime.date = field(
        converter=process_date_string,
        validator=attrs.validators.instance_of(datetime.date),
    )
    """
    Start of the first day

    Use ISO8061 formatted dates, e.g. 2022-07-22. All runs start at 00:00:00 UTC.
    """
    end_date: datetime.date = field(
        converter=process_date_string,
        validator=[
            attrs.validators.instance_of(datetime.date),
            validate_end_date,
        ],
    )
    """
    Last date to run

    Use ISO8061 formatted dates, e.g. 2022-07-22. All runs start at 00:00:00 UTC.
    """

    domain: Domain
    """
    Information about the domain
    """

    mech: str = field()
    """name of chemical mechanism to appear in filenames"""

    @mech.validator
    def check_mech(self, attribute, value):
        # TODO: The list of valid values for mech is outdated, "CH4only" was not
        #  in the list in the comment. Get a valid list or delete check.
        chemical_mechanisms = [
            "cb05e51_ae6_aq",
            "cb05mp51_ae6_aq",
            "cb05tucl_ae6_aq",
            "cb05tump_ae6_aq",
            "racm2_ae6_aq",
            "saprc07tb_ae6_aq",
            "saprc07tc_ae6_aq",
            "saprc07tic_ae6i_aq",
            "saprc07tic_ae6i_aqkmti",
            "CH4only",
        ]
        if value not in chemical_mechanisms:
            raise ValueError(
                f"Configuration value for {attribute.name} must be one of {chemical_mechanisms}"
            )

    prepare_ic_and_bc: bool
    """prepare the initial and boundary conditions from global CAMS output"""
    force_update: bool
    """
    Force the recreation of output

    If true, then any existing MCIP, IC and BC output is ignored.
    """
    cams_to_cmaq_bias: float
    """
    Bias between CAMS and CMAQ

    TODO: Create a script to calculate this

    Pre-set is (1.838 - 1.771)
    """
    cams_product: str = field(
        default=DEFAULT_CAMS_PRODUCT,
        validator=attrs.validators.in_(CAMS_PRODUCTS),
    )
    """
    Which CAMS product `input_cams_file` holds

    `eac4` is the CAMS reanalysis, `inversion` is the CAMS greenhouse gas inversion and
    `forecasts` is the CAMS greenhouse gas forecasts.
    """
    cams_inversion_version: str = DEFAULT_CAMS_INVERSION_VERSION
    """
    Release of the CAMS inversion to download when `cams_product` is `inversion`

    Each release re-processes the whole record, so values for a date differ between releases.
    """
    cams_inversion_dir: pathlib.Path | None = None
    """
    Folder that keeps the global monthly CAMS inversion files for later runs to reuse

    If unset, each run downloads the months it needs to a temporary folder.
    """
    domain_file: pathlib.Path | None = None
    """
    The domain file, whose `btrim` is MCIP's trim

    Optional while `boundary_trim` can stand in for its `btrim`.
    """
    boundary_trim: int | None = None
    """
    Deprecated: MCIP's trim, used only if there is no domain file or it has no `btrim`

    `DEFAULT_BOUNDARY_TRIM` stands in if this is unset too. See `resolve_boundary_trim`,
    which reads the domain file only when MCIP needs the trim.
    """


def create_cmaq_config_object(config: dict[str, str | int | float]) -> CMAQConfig:
    """
    Creates a CMAQConfig object from the provided configuration.

    Parameters
    ----------
    config
        The configuration data to initialize the CMAQConfig object.

    Returns
    -------
    CMAQConfig
        An instance of CMAQConfig initialized with the provided configuration.
    """
    domain = Domain(
        index=config.pop("domain_index", 1),
        name=config.pop("domain_name"),
        version=config.pop("domain_version"),
        map_projection=config.pop("domain_map_projection", "LamCon_34S_150E"),
        mcip_suffix=config.pop("domain_mcip_suffix", "au-test_v1"),
    )

    return CMAQConfig(domain=domain, **config)


def load_config_from_env(**overrides: typing.Any) -> CMAQConfig:
    """
    Load the configuration from the environment variables

    This also loads environment variables from a local `.env` file.

    Returns
    -------
        Application configuration
    """
    # Loads the .env file as determined by TARGET
    env = create_env()

    root_dir = env.path("ROOT_DIR", pathlib.Path(__file__).parents[3])

    domain = Domain(
        index=env.int("DOMAIN_INDEX", 1),
        name=env.str("DOMAIN_NAME"),
        version=env.str("DOMAIN_VERSION"),
        map_projection=env.str("DOMAIN_MAP_PROJECTION", "LamCon_34S_150E"),
        mcip_suffix=env.str("DOMAIN_MCIP_SUFFIX", "LamCon_34S_150E"),
    )

    cams_product = env.str("CAMS_PRODUCT", DEFAULT_CAMS_PRODUCT)
    cams_inversion_version = env.str("CAMS_INVERSION_VERSION", DEFAULT_CAMS_INVERSION_VERSION)
    # empty counts as unset, since an empty path would put the files in the working directory
    cams_inversion_dir = env.str("CAMS_INVERSION_DIR", "")
    cams_inversion_dir = pathlib.Path(cams_inversion_dir) if cams_inversion_dir else None
    start_date = env.date("START_DATE")
    end_date = env.date("END_DATE")
    cams_file = env.path("CAMS_FILE", None) or default_cams_file(
        env.path("STORE_PATH"), cams_product, cams_inversion_version, domain, start_date, end_date
    )

    options = dict(
        prepare_ic_and_bc=True,
        force_update=env.bool("FORCE_UPDATE", True),
        cmaq_bin_dir=env.path("CMAQ_BIN"),
        cmaq_scripts_dir=root_dir / "scripts" / "cmaq",
        met_dir=env.path("MET_DIR"),
        ctm_dir=env.path("CTM_DIR"),
        wrf_dir=env.path("WRF_DIR"),
        geo_dir=env.path("GEO_DIR"),
        input_cams_file=cams_file,
        start_date=start_date,
        end_date=end_date,
        mech="CH4only",
        cams_to_cmaq_bias=env.float("CAMS_TO_CMAQ_BIAS", 0.0),
        cams_product=cams_product,
        cams_inversion_version=cams_inversion_version,
        cams_inversion_dir=cams_inversion_dir,
        domain_file=env.path("DOMAIN_FILE", None),
        boundary_trim=env.int("BOUNDARY_TRIM", None),
    )

    config = CMAQConfig(domain=domain, **{**options, **overrides})

    # Whether the domain file has a btrim is left to resolve_boundary_trim,
    # since only MCIP needs the trim, and reading it here would open the file
    # for every step
    if config.boundary_trim is not None:
        logger.warning(
            "BOUNDARY_TRIM is deprecated and will be removed: MCIP's trim will come only"
            " from the btrim attribute of DOMAIN_FILE. See docs/reference/cmaq-preprocess.md"
        )
    if config.domain_file is None:
        trim = DEFAULT_BOUNDARY_TRIM if config.boundary_trim is None else config.boundary_trim
        logger.warning(
            f"DOMAIN_FILE isn't set, so MCIP trims {trim} cells from each edge. CMAQ"
            " preprocessing will soon require DOMAIN_FILE"
        )

    return config
