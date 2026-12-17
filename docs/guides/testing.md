# Testing

This guide covers running the test suite, the test data it uses, and how to
update that data. For setting up a checkout, see
[Development](development.md).

## How we test

Most of Open Methane prepares inputs for programs we don't maintain, and
reads their outputs: WRF and WPS, MCIP, ICON and BCON, and CMAQ-Adjoint, which
is tested in its own repository. Whether a program turns its inputs into the
right outputs is for its maintainers to test. Our tests check our side: the
configuration, namelists, arguments and environment we give each program, the
files it reads and writes, and the Python that reads one program's output and
writes the next one's input.

A stub program stands in for a real one. It records the arguments and
environment it was started with, for the test to check, and writes the files
the program would, so the next step has files to read. The `stub_programs`
fixture puts stubs for MCIP, ICON, BCON and the adjoint (`tests/stub_program.py`)
in place of the real programs; they copy the program's recorded output from the
`openmethane` bundle, whatever their inputs, except that the adjoint's backward
run replays `make_template.py`'s zero-forcing backward run when its forcing is
all zero. With the `linear_adjoint` fixture, the adjoint's stubs instead apply
a small linear model and its exact transpose (`tests/linear_adjoint.py`) to the
files CMAQ reads and writes, so 4D-Var's cost follows the emissions and offsets and its gradient
is the cost's; the 4D-Var tests use it. `tests/unit/wrf` has its own stubs
for WRF and WPS, which write small made-up files. But a stub checks
only what we expect, and we wrote those expectations, so it can't catch a
wrong belief about the program: a variable it ignores or reads under another
name, an attribute it writes differently than we assumed, or an output whose
meaning we misread. Nor can it catch a broken build of the models in the
image. So some tests also run the real programs.

The suite has four kinds of test:

| Kind | What runs | What it checks | Where |
| --- | --- | --- | --- |
| Unit tests | Our Python, with stub programs where a program would run | Our code's output, and the arguments and environment it gives each program | `tests/unit/` |
| Stage tests | One stage of a workflow on the `wrf` and `openmethane` test data bundles, with stub programs where it runs any | The arguments and environment the stage gives each program, and the stage's output, against regression fixtures where it has them. For our own stages, the output's values are checked against the stage's inputs, and the output is compared with the bundle's recording of it that the next stage's tests read: exactly, apart from attributes that record when a file was made, unless the test notes a tolerance. Bias correction and post-processing have no recording, since no test reads their output, and the downloads' output isn't compared with theirs. 4D-Var, on the linear model, is checked by comparing its gradient with central differences of its cost, and by the inversion converging | `tests/integration/` folders named for the stage |
| Contract tests | A real program, run on inputs as our code prepares them: WRF (marked `wrf`), MCIP, ICON and BCON (`cmaq`), and the adjoint forward and backward (`adjoint`) | The program accepts and uses the inputs we prepare, and writes its output where and in the format we expect. The output's values are compared with recordings in the bundles, so we see when they change. For the adjoint, 4D-Var's gradient is also compared with central differences of its cost, to check its sensitivities are what `map_sense` takes them to be | `tests/integration/wrf/`, `tests/integration/domain/` (geogrid), the contract test in `test_setup_for_cmaq.py` in `tests/integration/cmaq_preprocess/`, `tests/integration/adjoint/`, the contract test in `test_gradient.py` in `tests/integration/fourdvar/` |
| Download tests | Our code that fetches TropOMI, CAMS and FNL, against the services themselves (marked `network`) | The services still answer our requests as the code expects. The CAMS inversion and FNL files are large, so their tests fetch only the first bytes or the headers | `tests/integration/downloads/` |

In CI, the download tests have a job of their own. Its failure shows on a pull
request but doesn't block merging, since it more often means a service is down than that our code is
wrong.

The CAMS download test needs ADS credentials, in `~/.cdsapirc` (which
`make docker-test` mounts) or `CDSAPI_URL` and `CDSAPI_KEY`; without them,
leave out `tests/integration/downloads/test_cams_download.py`.

The test data is recorded from real runs for au-test on 2022-12-07: the `wrf`
bundle from `wrf run`, and the `openmethane` bundle from the daily workflow,
whose WRF step must reproduce the `wrf` bundle exactly, and the monthly
workflow over that day and the next. Of the 2022-12-08 daily run, only what
the monthly run reads is kept. So each
stage's tests read what the stage before it writes. When a program, or the
code that prepares its inputs, changes what a step writes, the bundles are made again
(see [WRF test data](#wrf-test-data) and
[Open Methane test data](#open-methane-test-data)).

When adding a test:

- Test what our code does, not whether a program's output is right for its
  inputs.
- Call the code under test in the test body. Fixtures only arrange, however
  expensive the call: the WRF test runs WRF in its body.
- Take the `au_test_config` fixture for configuration (see
  [Configuration](#configuration)).
- Take the `stub_programs` fixture if the code runs MCIP, ICON, BCON or the
  adjoint, unless the test is that program's contract test, or
  `linear_adjoint` if the adjoint's output has to follow its inputs.
- Make every check of what the code does a pytest test, so it runs locally
  as it does in CI.
- Put test data that is binary, or text over 50 KB, in a bundle (see
  [Test data bundles](#test-data-bundles)), not in git.
- Put a test that contacts a third-party service in
  `tests/integration/downloads/`, so an outage fails only those. Apart from
  the WRF test, which downloads FNL analyses its cache doesn't hold, and the
  geogrid tests, which download WPS's low-resolution geography data and USGS
  land use with lakes, other tests read only bundles.
- Mark the test with what it needs or costs (see [Markers](#markers)).

## Running the tests

The test suite needs the compiled models and command-line tools that only exist
in the container, so the canonical way to run it builds the image and runs
`pytest` inside:

```shell
make docker-test
```

Inside the container, run it directly. On a
[local install](local-install.md), put `uv run` before these `pytest`
commands:

```shell
pytest -r a -v
```

This runs everything, including the WRF integration test, which takes about 5
minutes and downloads the day's FNL analyses, about 3.4 GB, into `data/fnl` the
first time (see [WRF integration tests](#wrf-integration-tests)). The geogrid
tests download WPS's low-resolution geography data and USGS land use with
lakes, about 170 MB, into `data/test-cache/geog` the first time. Unpacked,
they take about 2.4 GB.

A single test:

```shell
pytest -v \
  tests/unit/wrf/test_config.py::test_reads_the_production_job_environment
```

Or from the host, without an interactive shell:

```shell
docker run --rm -v "$PWD":/app -v /app/.venv openmethane \
  pytest -v \
  tests/unit/wrf/test_config.py::test_reads_the_production_job_environment
```

Tests requiring binaries such as the CMAQ adjoint or `ncatted` will not pass
outside the container.

## Markers

A handful of tests do reach third-party services, and are marked `network`:
the download tests, the WRF test when its FNL cache is empty, and the geogrid
tests when the test cache has no geography data. Deselect them
to run offline, or to keep somebody else's outage from failing the suite:

```shell
pytest -r a -v -m "not network"
```

Markers say what a test needs or costs, so you can leave those tests out:

| Marker | The test |
| --- | --- |
| `network` | Can contact a third-party service when its cache is empty |
| `wrf` | Runs the WRF or WPS programs, which only exist in the image |
| `cmaq` | Runs MCIP, ICON or BCON, which only exist in the image |
| `adjoint` | Runs the CMAQ adjoint, which only exists in the image |
| `slow` | Takes over a minute |

For a quick run:

```shell
pytest -r a -v -m "not slow and not network"
```

Markers are registered in `pyproject.toml`, and a misspelt one on a test fails
collection. A marker that follows from a fixture, like `network` for the FNL
cache, is added in `tests/conftest.py`, so tests using the fixture don't repeat
it.

## Configuration

Tests set their own configuration, so `TARGET` and `.env` files are ignored. A
test that needs configuration takes the `au_test_config` fixture. An error
naming `/nonexistent-test-configuration` means a test read configuration
without it.

## Test data bundles

Test data too large or binary for git is in bundles in the Open Methane public
data store, listed with their hashes in `tests/test-data/bundles.yaml`. A test
that needs one downloads it the first time, through a fixture in
`tests/conftest.py` named after it, and unpacks it into `data/test-cache/`,
where later runs reuse it. `--test-cache` sets another folder. A bundle the
cache doesn't hold yet needs a connection, but our own bundles aren't marked
`network`: unlike a third-party service, a bundle in the data store never
changes.

| Bundle | Fixture | Contents |
| --- | --- | --- |
| `wrf` | `wrf_data` | The WRF step's published output for au-test on 2022-12-07; see [WRF test data](#wrf-test-data) |
| `openmethane` | `openmethane_data` | Inputs and outputs of the other steps of the daily workflow for the same day and the next, and of the monthly workflow over both, a folder for each kind (`mcip/`, `obs/`, `templates/` and so on), and the au-test domain files. `README.md` inside lists them; see [Open Methane test data](#open-methane-test-data) |

`au_test_config` points the configuration at the bundles: WRF output in
`wrf`, everything else in `openmethane`.

A bundle is date-stamped, so changing it doesn't change what older commits
fetch. To make `openmethane` again from fresh runs, follow
[Open Methane test data](#open-methane-test-data). For a small change, unpack the
current bundle into a folder outside the repository, make the change, update
its README, and pack it again:

```shell
tar -C openmethane-test-data --sort=name --owner=0 --group=0 --numeric-owner \
  -czf openmethane-test-data.$(date +%Y%m%d).tar.gz .
sha256sum openmethane-test-data.$(date +%Y%m%d).tar.gz
```

Upload it to `https://openmethane.s3.amazonaws.com/tests/openmethane/` beside the
old one, and in the same change update its `url`, `sha256` and `made_by` in
`tests/test-data/bundles.yaml`.

## Regression fixtures

Data-producing code is covered by
[pytest-regressions](https://pytest-regressions.readthedocs.io/), comparing
output against fixtures in a folder beside each test module, named after it.
When you change what a step
produces, regenerate the fixtures and read the diff carefully — an unexpected
change in a fixture is usually the bug, not the fixture being stale:

```shell
make test-regen
```

The `compare_dataset` fixture records a netCDF file's structure as YAML. The
`compare_summary` fixture records its values in the same YAML: each
variable's mean, minimum, maximum and standard deviation, to six significant
figures, and count of non-finite values, so the diff shows which variables
moved and by roughly how much. Where values must match exactly, compare the
file with `openmethane.util.compare.compare_netcdf` too, or, for a pickled
file such as the observations, its contents with `values_equal`.

## WRF integration tests

The test in `tests/integration/wrf/` runs `wrf run` with the real WRF and WPS
programs for au-test on 2022-12-07, checks the published output against the
[WRF output contract](../reference/wrf-outputs.md), and compares it with the
`wrf` bundle (see below). Its domain file is written by the test, beside the
`geo_em.d01.nc` in the bundle, so the run reads the geography the bundle was
made from. WRF's output differs at rounding level between CPUs, so the values
of the fields named in `CPU_TOLERANCES` (`src/openmethane/wrf/compare.py`) may
differ by a fraction of their spread; everything else must match exactly. It
takes about 5 minutes and needs the image. To run only it, after `make build`:

```shell
docker run --rm -v "$PWD":/app -v /app/.venv openmethane \
  pytest -r a -v tests/integration/wrf
```

The first run downloads the day's FNL analyses, about 3.4 GB, into `data/fnl`,
and later runs reuse them. When running pytest in a container yourself, as CI
does, `WRF_TEST_FNL_CACHE_PATH` sets another folder in the container to keep
them in.

## WRF test data

The WRF integration test compares its output with the `wrf` bundle,
`https://openmethane.s3.amazonaws.com/tests/wrf/wrf-test-data.<YYYYMMDD>.tar.gz`
in the Open Methane public data store. It holds the WRF step's published output
for the same day, with a README inside saying how it was made. The FNL analyses
aren't in it: the test downloads them from GDEX, and the `test-wrf` CI job
caches them.

The bundle is date-stamped, so changing it doesn't change what older commits
fetch. To change it, unpack the current bundle into a folder outside the
repository, make the change, update its README, and pack it again:

```shell
tar -C wrf-test-data -czf wrf-test-data.$(date +%Y%m%d).tar.gz .
sha256sum wrf-test-data.$(date +%Y%m%d).tar.gz
```

Upload it beside the old one, and in the same change update its `url`,
`sha256` and `made_by` in `tests/test-data/bundles.yaml`. A change that is
meant to change WRF's output needs a new bundle made from its own output, and
review as a change of input meteorology. Make it with `wrf run` and the
settings the test sets in its `wrf_environment` fixture, including `NCPUS=1`:
the rank count changes WRF's output at rounding level. Its `domain_file`
fixture makes the domain file with `create_domain` from the bundle's
`au-test/geo_em.d01.nc`, so a new bundle keeps that file unless the change is
meant to change the domain's geography. A new `wrf` bundle
means making `openmethane` again from it (see
[Open Methane test data](#open-methane-test-data)), or MCIP's inputs and outputs in
the two bundles stop matching. The output of a failed
test is kept under pytest's temporary folder, and in CI is uploaded as the
`wrf-output` artifact.

The unit tests in `tests/unit/wrf/test_namelists.py` do the same for the
namelists, against fixtures in `tests/unit/wrf/test_namelists/`, which
`make test-regen` rewrites.

## Open Methane test data

The `openmethane` bundle is made from runs of the daily workflow for au-test on
2022-12-07 and 2022-12-08, and of the monthly workflow over both days. It
takes about 45 minutes, most of it the prior and WRF. You need ADS credentials (`CDSAPI_URL`
and `CDSAPI_KEY`) in `.env`, and about 8 GB of disk for the runs, plus 5 GB of
FNL analyses unless they are linked from the WRF test's cache, `data/fnl`.

Build the image from the commit the bundle is for, and run the workflows with
one process, in a folder on disk (`/tmp` is memory on some machines):

```shell
make build
export DATA_ROOT=$PWD/data/e2e START_DATE=2022-12-07 END_DATE=2022-12-07 \
  NCPUS=1 OPENMETHANE_IMAGE=openmethane \
  OPENMETHANE_PRIOR_IMAGE=ghcr.io/openmethane/openmethane-prior:1.7.4
mkdir -p "$DATA_ROOT/fnl" && cp -l data/fnl/* "$DATA_ROOT/fnl/"
bash scripts/docker-e2e-daily.sh
START_DATE=2022-12-08 END_DATE=2022-12-08 bash scripts/docker-e2e-daily.sh
END_DATE=2022-12-08 bash scripts/docker-e2e-monthly.sh
```

The monthly run reads both daily runs, so it runs last.

Use the prior release you want the bundle made with. The prior downloads some
inputs from government services; if one is down, its step fails, and a copy
of the file in the run's `prior/inputs` folder is used instead of downloading
it.

The daily workflow runs the adjoint backward only in `make_template.py`'s
zero-forcing backward run, so record one gradient evaluation at the prior in the
2022-12-07 daily run, for the adjoint's contract test. It copies the
zero-forcing backward run to `run-cmaq/zero-forcing/`, then replaces the rest
of that run's `run-cmaq` folder:

```shell
docker run --rm --env-file "$DATA_ROOT/daily/au-test/v1/2022-12-07/.env" \
  -v "$PWD":/app -v /app/.venv -v "$DATA_ROOT":/app/data \
  openmethane python tests/test-data/record_gradient.py
```

Then make the bundle from the runs:

```shell
uv run python tests/test-data/make_openmethane_data.py
```

It stops if a bundle with its date stamp (`--stamp`, today by default) is
already uploaded, if the daily run's WRF output isn't the `wrf` bundle's, if
its adjoint forcing is all zero, or if the zero-forcing backward run is
missing or its sensitivities aren't all zero.
It collects the runs' outputs, with the files the workflows don't make carried
over from the current bundle, cuts the TropOMI granules to Australia, and adds
`tests/test-data/openmethane-README.md` as the bundle's README. It writes
`data/e2e/openmethane-test-data.<YYYYMMDD>.tar.gz`, unpacks it into the test cache
and points `openmethane` in `tests/test-data/bundles.yaml` at it, so the tests
use it before it's uploaded. Update `made_by` yourself, with the
commit and the prior release, and anything else that differs from the steps
here.

Run `make test-regen` and the full suite. Tests that assert values measured on
the old data fail until they are updated. Review the changes to them and to the regression
fixtures as a change of input meteorology, and upload the bundle as in
[Test data bundles](#test-data-bundles).
