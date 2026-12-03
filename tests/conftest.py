import importlib
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
import xarray as xr
import yaml
from pytest_regressions.data_regression import RegressionYamlDumper

from openmethane.util.download import DownloadFailed, fetch_archive


def _path_representer(dumper, path):
    return dumper.represent_scalar("tag:yaml.org,2002:str", str(path))


# Regression fixtures write paths as strings, whichever test modules are collected
RegressionYamlDumper.add_representer(type(Path()), _path_representer)

TESTS_DIR = Path(__file__).parent
ROOT_DIR = TESTS_DIR.parent
BUNDLES_FILE = TESTS_DIR / "test-data" / "bundles.yaml"

# Everything from here to `_start_unconfigured()`, plus `_reload_params` and
# `target_environment`, works around `fourdvar.params` and `util.logger`
# reading the environment when imported. Delete it once nothing does (#352).
NO_ENV_FILE_TARGET = "pytest"
"""
A `TARGET` with no `.env.${TARGET}` file, so no file fills in configuration a
test didn't set.
"""

CONFIG_VARIABLES = (
    "ADJOINT_BWD",
    "ADJOINT_FWD",
    "BCON_FILE",
    "BOUNDARY_TRIM",
    "CAMS_FILE",
    "CAMS_INVERSION_VERSION",
    "CAMS_PRODUCT",
    "CAMS_TO_CMAQ_BIAS",
    "CHK_PATH",
    "CMAQ_BIN",
    "CMAQ_KZMIN",
    "CTM_DIR",
    "DOMAIN_FILE",
    "DOMAIN_INDEX",
    "DOMAIN_MAP_PROJECTION",
    "DOMAIN_MCIP_SUFFIX",
    "DOMAIN_NAME",
    "DOMAIN_VERSION",
    "EMIS_FILE",
    "END_DATE",
    "EXECUTION_ID",
    "EXPERIMENT",
    "FORCE_FILE",
    "FORCE_UPDATE",
    "GEO_DIR",
    "ICON_FILE",
    "LOG_FILE",
    "LOG_LEVEL",
    "MET_DIR",
    "MIN_CELLS_PER_RANK",
    "MPI_EXTRA_ARGS",
    "NUM_PROC_COLS",
    "NUM_PROC_ROWS",
    "NUM_PROC_TOTAL",
    "OBS_FILE_GLOB",
    "OM_LOGGING_FILE",
    "PBS_JOBFS",
    "PRIOR_FILE",
    "ROOT_DIR",
    "START_DATE",
    "STORE_PATH",
    "TARGET",
    "TEMPLATE_DIR",
    "TEST_DATA_DIR",
    "USE_JOBFS",
    "WRF_DIR",
)
"""
Variables the `.env` files set, and those `fourdvar.params`, the CMAQ
preprocessing configuration and the logger read when imported or loaded,
removed from the environment tests start with.
"""

PROCESS_VARIABLES = ("PATH", "PYTHONPATH", "VIRTUAL_ENV", "LD_LIBRARY_PATH")
"""
Variables configuration fixtures keep when they clear the environment, which
programs need to start. Not an exhaustive list.
"""

UNCONFIGURED = "/nonexistent-test-configuration"
"""
Where the variables that `fourdvar.params` can't import without point, until
a configuration fixture sets them.
"""

PARAMS_MODULES = (
    "openmethane.fourdvar.env",
    "openmethane.fourdvar.params.root_path_defn",
    "openmethane.fourdvar.params.input_defn",
    "openmethane.fourdvar.params.date_defn",
    "openmethane.fourdvar.params.archive_defn",
    "openmethane.fourdvar.params.template_defn",
    "openmethane.fourdvar.params.data_access",
    "openmethane.fourdvar.params.cmaq_config",
)
"""Modules that read their configuration when imported, in dependency order."""


def _start_unconfigured() -> None:
    """
    Remove configuration from the environment the tests start with.

    Test modules import code that imports `fourdvar.params`, which reads
    `STORE_PATH` and other variables on import, so this runs when this file is
    loaded, before any test module is. A test that needs configuration uses a
    fixture such as `au_test_config`. One that forgets gets paths under
    `UNCONFIGURED` for the variables params can't import without, which fail
    when read, and the code's defaults for the rest (dates in July 2022, for
    example), never a value from a `.env` file or the developer's shell.
    """
    for key in CONFIG_VARIABLES:
        os.environ.pop(key, None)
    os.environ["TARGET"] = NO_ENV_FILE_TARGET
    for key in (
        "STORE_PATH",
        "MET_DIR",
        "PRIOR_FILE",
        "ICON_FILE",
        "BCON_FILE",
        "ADJOINT_FWD",
        "ADJOINT_BWD",
    ):
        os.environ[key] = f"{UNCONFIGURED}/{key}"


assert not (ROOT_DIR / f".env.{NO_ENV_FILE_TARGET}").exists()
_start_unconfigured()

FIXTURE_MARKERS = {
    "fnl_cache_path": ("network",),
}
"""
Markers a test gets for using a fixture, directly or through another fixture.
Pytest can't mark fixtures, so a test using an expensive fixture would
otherwise have to repeat its markers.
"""


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(items):
    # tryfirst, so the markers are in place before `-m` deselects
    for item in items:
        for fixture in getattr(item, "fixturenames", ()):
            for marker in FIXTURE_MARKERS.get(fixture, ()):
                item.add_marker(marker)


def pytest_addoption(parser):
    parser.addoption(
        "--test-cache",
        type=Path,
        default=ROOT_DIR / "data" / "test-cache",
        help="Folder to unpack test data bundles into, kept between runs. Default: data/test-cache",
    )


@pytest.fixture
def root_dir() -> Path:
    return ROOT_DIR


def _fetch_bundle(name: str, cache: Path) -> Path:
    bundle = yaml.safe_load(BUNDLES_FILE.read_text())[name]
    try:
        return fetch_archive(bundle["url"], bundle["sha256"], cache / name)
    except DownloadFailed as error:
        pytest.fail(f"Couldn't fetch the {name} test data in {BUNDLES_FILE}: {error}")


@pytest.fixture(scope="session")
def wrf_data(pytestconfig) -> Path:
    """
    The reference output of the WRF step for au-test on 2022-12-07, downloaded
    on first use. Holds `au-test/`, laid out as `${STORE_PATH}/wrf/au-test`.
    """
    return _fetch_bundle("wrf", pytestconfig.getoption("test_cache"))


@pytest.fixture(scope="session")
def openmethane_data(pytestconfig) -> Path:
    """
    Inputs and outputs of each step of the daily and monthly workflows for
    au-test on 2022-12-07, downloaded on first use. Holds a folder per kind of
    data (`mcip/`, `obs/`, `templates/` and so on) and the domain files in
    `domains/au-test/v1/`.
    """
    return _fetch_bundle("openmethane", pytestconfig.getoption("test_cache"))


def _clean_attrs(
    attrs: dict,
    excluded_fields: tuple[str, ...] = (
        "HISTORY",
        "CDATE",
        "CTIME",
        "WDATE",
        "WTIME",
        # IOAPI 3.1 truncates this to the length of a stale buffer
        # (crtfil3.F), so its value depends on what the binary wrote before
        "IOAPI_VERSION",
    ),
) -> dict:
    clean = {}
    for key, value in attrs.items():
        if key in excluded_fields:
            continue
        if hasattr(value, "item"):
            try:
                clean[key] = value.item()
            except ValueError:
                clean[key] = value.tolist()
        else:
            clean[key] = value

    return clean


def _extract_group(ds: xr.Dataset):
    return {
        "attrs": _clean_attrs(ds.attrs),
        "coords": {name: list(coord.dims) for name, coord in ds.coords.items()},
        "dims": dict(ds.sizes),
        "variables": {k: {"attrs": dict(v.attrs), "dims": v.dims} for k, v in ds.variables.items()},
    }


@pytest.fixture
def compare_dataset(data_regression):
    """
    Check if the structure of xarray dataset/datatree instance has changed
    """

    def compare(ds: xr.Dataset | str, basename: str | None = None):
        if isinstance(ds, Path | str):
            ds = xr.load_dataset(ds)

        if not hasattr(ds, "groups"):
            content = _extract_group(ds)
        else:
            content = {
                "groups": {k: _extract_group(ds[k]) for k in ds.groups},
                "attrs": _clean_attrs(ds.attrs),
            }
        try:
            data_regression.check(content, basename=basename)
        except AssertionError as exc:
            # pytest-regressions puts the bare string "FILES DIFFER" on the first
            # line and only names its temporary copies of the fixture. Since a
            # single test may compare several datasets, name the failing fixture
            # (and its tracked location) up front so the summary line is useful.
            expected = data_regression.original_datadir / f"{basename}.yml"
            raise AssertionError(f"{basename} differs from {expected}\n{exc}") from None

    return compare


SUMMARY_DIGITS = 6
"""
Significant figures `compare_summary` records and compares, enough to see what
moved; the exact check of values is `openmethane.util.compare.compare_netcdf`
"""


def _summarise(ds: xr.Dataset) -> dict[str, dict[str, float | int]]:
    summary = {}
    for name, variable in ds.variables.items():
        if variable.dtype.kind not in "iuf":
            continue
        values = variable.to_numpy().astype("f8").ravel()
        finite = values[np.isfinite(values)]
        statistics = {
            "mean": finite.mean() if finite.size else np.nan,
            "min": finite.min() if finite.size else np.nan,
            "max": finite.max() if finite.size else np.nan,
            "std": finite.std() if finite.size else np.nan,
        }
        summary[name] = {
            statistic: float(f"{value:.{SUMMARY_DIGITS}g}")
            for statistic, value in statistics.items()
        }
        summary[name]["nonfinite"] = int(values.size - finite.size)
    return summary


@pytest.fixture
def compare_summary(data_regression):
    """
    Check summaries of datasets' values against YAML files beside the test,
    written as `compare_dataset` writes structure: for each numeric variable,
    the mean, minimum, maximum and standard deviation of its finite values, to
    `SUMMARY_DIGITS` significant figures, and the count of the rest. Fill
    values count as non-finite. The diff shows a reviewer which variables
    moved and roughly by how much; `--force-regen` rewrites it.

    Takes every dataset a test summarises, by the basename of its file, and
    checks them all before failing, so one run reports, or rewrites, them all.
    """

    def compare(datasets: dict[str, xr.Dataset | Path | str]) -> None:
        failures = []
        for basename, ds in datasets.items():
            if isinstance(ds, Path | str):
                with xr.open_dataset(ds, decode_times=False) as opened:
                    summary = _summarise(opened)
            else:
                summary = _summarise(ds)
            try:
                data_regression.check(summary, basename=basename)
            # pytest-regressions fails, rather than asserts, when it writes a file
            except (AssertionError, pytest.fail.Exception) as exc:
                expected = data_regression.original_datadir / f"{basename}.yml"
                failures.append(f"{basename} differs from {expected}\n{exc}")
        if failures:
            pytest.fail("\n\n".join(failures))

    return compare


def _reload_params():
    for name in PARAMS_MODULES:
        importlib.reload(importlib.import_module(name))


@pytest.fixture
def au_test_config(monkeypatch, tmp_path, wrf_data, openmethane_data) -> Callable[..., None]:
    """
    Configuration for au-test v1 on 2022-12-07, reading inputs from the
    `openmethane` bundle and WRF output from the `wrf` bundle, with
    `STORE_PATH` in the test's temporary folder.

    Clears the rest of the environment, except what processes need to start,
    and reloads `fourdvar.params`. Returns a function that sets more variables
    and reloads again, for example `au_test_config(END_DATE="2022-12-08")`;
    `None` unsets a variable.
    """
    domain_dir = openmethane_data / "domains" / "au-test" / "v1"
    variables = {
        "TARGET": NO_ENV_FILE_TARGET,
        "START_DATE": "2022-12-07",
        "END_DATE": "2022-12-07",
        "DOMAIN_NAME": "au-test",
        "DOMAIN_VERSION": "v1",
        "DOMAIN_MCIP_SUFFIX": "au-test_v1",
        "BOUNDARY_TRIM": "1",
        "STORE_PATH": tmp_path / "store",
        "TEMPLATE_DIR": openmethane_data / "templates",
        "MET_DIR": openmethane_data / "mcip",
        "CTM_DIR": openmethane_data / "cmaq",
        "WRF_DIR": wrf_data / "au-test",
        "GEO_DIR": domain_dir,
        "DOMAIN_FILE": domain_dir / "domain.au-test.nc",
        "CAMS_PRODUCT": "inversion",
        "CAMS_INVERSION_VERSION": "v25r1",
        "CAMS_FILE": openmethane_data / "cams" / "cams_inversion_v25r1_2022-12-07.nc",
        "PRIOR_FILE": openmethane_data / "prior" / "prior-emissions.nc",
        "ICON_FILE": openmethane_data / "cmaq" / "template_icon_profile_CH4only_d01.nc",
        "BCON_FILE": openmethane_data / "cmaq" / "template_bcon_profile_CH4only_d01.nc",
        "CMAQ_BIN": "/opt/cmaq/bin",
        "ADJOINT_FWD": "/opt/cmaq/bin/ADJOINT_FWD",
        "ADJOINT_BWD": "/opt/cmaq/bin/ADJOINT_BWD",
    }

    def configure(**overrides: str | Path | None) -> None:
        for key, value in overrides.items():
            if value is None:
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key, str(value))
        _reload_params()

    for key in list(os.environ):
        if key not in (*PROCESS_VARIABLES, "HOME"):
            monkeypatch.delenv(key)
    configure(**variables)

    yield configure

    # Restore the environment before reloading, so later tests see the
    # unconfigured params rather than this test's
    monkeypatch.undo()
    _reload_params()


STUB_PATHS = (
    "mcip.exe",
    "ICON_CH4only/ICON_CH4only",
    "BCON_CH4only/BCON_CH4only",
    "adjoint/ADJOINT_FWD",
    "adjoint/ADJOINT_BWD",
)
"""
Where each stub goes, relative to `CMAQ_BIN`, laid out as run.mcip, run.icon
and run.bcon look for the real programs
"""


class StubCalls:
    """The calls the stub programs logged, oldest first."""

    def __init__(self, log: Path):
        self.log = log

    def __call__(self) -> list[dict]:
        """Each call's `program` name, `args`, working directory (`cwd`) and environment (`env`)"""
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def programs(self) -> list[str]:
        return [call["program"] for call in self()]


@pytest.fixture
def stub_programs(au_test_config, tmp_path, openmethane_data) -> StubCalls:
    """
    Stand-ins for MCIP, ICON, BCON and the adjoint, configured in place of the
    real programs through `CMAQ_BIN`, `ADJOINT_FWD` and `ADJOINT_BWD`. Each
    logs how it was started and copies the `openmethane` bundle's recordings of
    its output to where it was told to write (see tests/stub_program.py). The
    backward run replays make_template.py's zero-forcing backward run if its
    forcing is all zero.

    Runs serially: with more than one rank, `mpirun` would start each stub
    once per rank. Returns the calls, which a test reads after acting.
    """
    root = tmp_path / "stub-programs"
    # Runs tests/stub_program.py from where it is, so it can import the
    # modules beside it, under the program's name
    source = (
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.path.insert(0, {str(TESTS_DIR)!r})\n"
        "import stub_program\n"
        "stub_program.main()\n"
    )
    for relative in STUB_PATHS:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)
        path.chmod(0o755)
    calls = tmp_path / "stub-calls.jsonl"
    au_test_config(
        CMAQ_BIN=root,
        ADJOINT_FWD=root / "adjoint" / "ADJOINT_FWD",
        ADJOINT_BWD=root / "adjoint" / "ADJOINT_BWD",
        NUM_PROC_COLS="1",
        NUM_PROC_ROWS="1",
        STUB_RECORDINGS=openmethane_data,
        STUB_CALLS=calls,
    )
    return StubCalls(calls)


FOURDVAR_PHYSICAL_PARAMS = (
    "tday_emis",
    "nstep_emis",
    "nlays_emis",
    "nrows",
    "ncols",
    "spcs",
    "emis_unc",
    "bcon_region",
    "nstep_bcon",
    "bcon_region_map",
    "bcon_step_start",
    "bcon_step_end",
    "bcon_unc",
    "icon_unc",
)
"""Shapes and uncertainties loading a prior sets on every PhysicalData class"""


@pytest.fixture
def fresh_fourdvar(au_test_config, monkeypatch) -> None:
    """
    4D-Var with none of the state it builds on first use: the run's file
    paths, the shapes loading a prior sets on every PhysicalData class, the
    prior and observations it keeps, and the emissions unit conversion. All
    are cleared before the test and restored after it.
    """
    # Imported here, as these modules read configuration when imported
    from openmethane.fourdvar import user_driver  # noqa: PLC0415
    from openmethane.fourdvar.datadef.abstract._physical_abstract_data import (  # noqa: PLC0415
        PhysicalAbstractData,
    )
    from openmethane.fourdvar.util import archive_handle, cmaq_io_files  # noqa: PLC0415

    # The package's map_sense is the function, which hides the module
    map_sense = importlib.import_module("openmethane.fourdvar.transfunc.map_sense")

    monkeypatch.setattr(cmaq_io_files, "all_files", {})
    monkeypatch.setattr(cmaq_io_files, "firsttime", True)
    for name in FOURDVAR_PHYSICAL_PARAMS:
        monkeypatch.setattr(PhysicalAbstractData, name, None)
    monkeypatch.setattr(user_driver, "background", None)
    monkeypatch.setattr(user_driver, "observed", None)
    monkeypatch.setattr(map_sense, "unit_convert_emis", None)
    monkeypatch.setattr(archive_handle, "finished_setup", False)


@pytest.fixture
def linear_adjoint(au_test_config, stub_programs) -> StubCalls:
    """
    The stub adjoint, applying a small linear model and its exact transpose to
    the files CMAQ reads and writes instead of replaying recordings, so 4D-Var's
    cost follows its inputs and its gradient is the cost's (see
    tests/stub_program.py). MCIP, ICON and BCON still replay.
    """
    au_test_config(STUB_ADJOINT="linear")
    return stub_programs


@pytest.fixture
def target_environment(monkeypatch):
    """
    Load the `.env.${TARGET}` file for a target. Only for tests of `.env`
    loading itself; other tests use a configuration fixture such as
    `au_test_config`.
    """
    initial_env = dict(os.environ)

    # The Docker targets need variables a run supplies, not the .env file
    run_variables = {
        "STORE_PATH": "/app/data",
        "START_DATE": "2022-12-07",
        "END_DATE": "2022-12-07",
        "DOMAIN_NAME": "au-test",
        "DOMAIN_VERSION": "v1",
    }
    default_variables = {"docker": run_variables, "docker-monthly": run_variables}

    def run(
        target: str,
        *,
        home: str = "{HOME}",
        clear: bool = True,
        overrides: dict[str, str] | None = None,
    ) -> None:
        if clear:
            os.environ.clear()

        monkeypatch.setenv("HOME", home)
        monkeypatch.setenv("TARGET", target)

        for key in PROCESS_VARIABLES:
            if key in initial_env:
                os.environ[key] = initial_env[key]

        # Use some common params to ensure the tests run as expected
        defaults = default_variables.get(target, {})
        os.environ.update(defaults)
        os.environ.update(overrides or {})

        _reload_params()

    yield run

    # Reset environment to match the initial environment
    os.environ.clear()
    os.environ.update(initial_env)

    _reload_params()
