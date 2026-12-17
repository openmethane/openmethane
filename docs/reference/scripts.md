# Scripts

Every stage of Open Methane is a script that reads its configuration from the
environment. This page is the inventory: what each script does, what it needs
first, and what it leaves behind.

Most scripts assume they are run **from the repository root**, since some
configuration is resolved relative to it. All of them require the environment to
be configured — see [Configuration](configuration.md).

## Workflow orchestration

Run whole workflows. These are the entry points for most users.

| Script | Description |
| --- | --- |
| `scripts/docker-e2e-daily.sh` | Runs the complete [daily workflow](../overview.md#daily-workflow) as a sequence of containers. Pulls published images by default. |
| `scripts/docker-e2e-monthly.sh` | Runs the complete [monthly workflow](../overview.md#monthly-workflow), including the inversion. |
| `scripts/docker-alerts-baseline.sh` | Builds the [alerts baseline](../overview.md#alerts-workflows) for a domain from the daily runs between `START_DATE` and `END_DATE`. |
| `scripts/docker-create-alerts.sh` | Creates alerts for the single day `START_DATE`, from that day's daily run and the domain's baseline. |
| `scripts/docker-build-all.sh` | Builds the `openmethane-prior` and `openmethane` images from local checkouts. Invoked by the above when `BUILD_LOCAL_DOCKER=true`. |
| `scripts/run-all.sh` | Runs CMAQ preprocessing, TROPOMI fetch and preprocessing, bias correction and the inversion in one process, inside a single container. Simpler than the e2e scripts but assumes WRF output and the prior already exist. |

All four `docker-*` workflow scripts source `scripts/docker-common.sh`, which
holds the settings and helpers they share: image names, `DATA_ROOT`, the run
parameters (`START_DATE`, `DOMAIN_NAME`, …), loading `.env`, downloading the
domain file, and writing the per-run env file passed to each container. Every
variable in it is set with `:-`, so anything already in the environment wins.
It is sourced, not run directly.

`scripts/environment.sh` is sourced by the shell scripts to load
`.env.${TARGET}` without clobbering existing environment variables. It is not run
directly.

`scripts/docker-entrypoint.sh` is the container entrypoint. It runs the given
command and clears `CHK_PATH` afterwards, including on failure.

## WRF

Produces the meteorology that drives CMAQ. Configured by the [WRF
variables](parameters.md#wrf); the output is described in [WRF
outputs](wrf-outputs.md).

| Command | Description |
| --- | --- |
| `wrf run` | Runs the whole WRF step and publishes the output: downloads the FNL analyses, runs ungrib and metgrid, real.exe and wrf.exe, and averages each hour. Exits early if the output is complete; `--force` runs it anyway. Exit code 1 if a stage fails, 2 if the configuration is invalid. `uv run wrf run` from a checkout |
| `wrf prepare`, `fetch`, `wps`, `real`, `wrf`, `average` | One stage at a time, for development. Each finds earlier stages' output in scratch |

## Domains

How to create a domain is in [Creating a custom
domain](../guides/custom-domain.md), and the spec it starts from in [Domain
spec format](domain-spec.md).

| Command | Description |
| --- | --- |
| `create-domain prepare SPEC WORK_DIR` | Checks a domain spec, reporting every problem, and writes `namelist.wps` for geogrid and a copy of the spec in an empty working folder. Warns of land use other than USGS with lakes, or coarser than 30″. Exit code 2 for an invalid spec |
| `create-domain geogrid WORK_DIR` | Runs geogrid in the working folder, with WPS from `--wps-dir` or `WPS_INSTALL_DIR`. Downloads the geography data the spec needs into `--geog-cache`, default `data/geog-cache`, unless `--geog-data-path` names a folder to use as it is |
| `create-domain from-geogrid WORK_DIR OUTPUT_DIR` | Writes each domain's file, its `geo_em` and the spec to `OUTPUT_DIR/<name>/<version>/`. Never replaces a domain already there |
| `scripts/docker-create-domain.sh SPEC [OUTPUT_DIR]` | Runs the three steps in the `openmethane` image, writing the domains to `OUTPUT_DIR`, default `$DATA_ROOT/domains`. Keeps downloaded geography data in `GEOG_CACHE`, default `$DATA_ROOT/geog-cache`, or uses the folder `GEOG_DATA_PATH` names |

## CMAQ preprocessing

Turns WRF meteorology and the prior into inputs CMAQ can read. See
[CMAQ preprocessing](cmaq-preprocess.md) for detail.

| Script | Description |
| --- | --- |
| `scripts/cmaq_preprocess/run-cmaq-preprocess.sh` | Runs the whole stage in order. Honours `SKIP_CMAQ_SETUP`, which also skips the CAMS download, and `SKIP_TEMPLATE_GENERATION`. |
| `scripts/cmaq_preprocess/download_cams_input.py` | Downloads CAMS methane for the date range, from the product chosen by `CAMS_PRODUCT`. Needs ADS credentials. Takes `-s`/`-e` and an optional output path, which defaults to `CAMS_FILE`. |
| `scripts/cmaq_preprocess/setup_for_cmaq.py` | Runs MCIP, ICON and BCON, and interpolates CAMS onto the CMAQ grid, according to `CAMS_PRODUCT`. Requires WRF output, the CAMS file and `DOMAIN_FILE`, whose `btrim` sets the boundary width MCIP trims. |
| `scripts/cmaq_preprocess/make_emis_template.py` | Builds the CMAQ emissions template from the prior. |
| `scripts/cmaq_preprocess/make_template.py` | Prepares CMAQ run directories and the concentration, forcing and sensitivity templates (including the boundary sensitivity), by running one day of CMAQ forward, then backward with a forcing of zero. Requires the adjoint binaries. |
| `scripts/cmaq_preprocess/make_bcon_map.py` | Builds the map from boundary condition offsets to the BCON grid: boundary segments, vertical bands, control time steps and their uncertainty. Optional, since `make_prior.py` builds one from the `BCON_*` settings if `BCON_MAP_FILE` is unset. See [Boundary conditions](boundary-conditions.md). |
| `scripts/cmaq_preprocess/make_prior.py` | Builds the prior in the form `fourdvar` consumes, including zero boundary offsets laid out by the boundary map. |
| `scripts/cmaq_preprocess/bias_correct_cams.py` | Corrects the bias between the simulated CAMS background and the satellite columns, measured with one forward run over the month. Shifts the staged ICON and BCON in place, so run it once only. Requires the adjoint binaries. |

The last three template steps can be run together:

```shell
make prepare-templates
```

`scripts/cmaq/run.mcip`, `run.icon` and `run.bcon` are the csh run scripts that
`setup_for_cmaq.py` invokes. They are not run by hand, but are where to look when
MCIP, ICON or BCON fail — the arguments passed to them come from
`src/openmethane/cmaq_preprocess/run_scripts.py`.

## Observation preprocessing

| Script | Description |
| --- | --- |
| `scripts/obs_preprocess/fetch_tropomi.py` | Finds TROPOMI methane granules crossing the domain in the CDSE catalogue and downloads them whole from the public `meeo-s5p` S3 mirror. Takes `-s`/`-e` datetimes and an output directory; the area comes from `DOMAIN_FILE`. Needs no credentials, except to fall back to CDSE for a granule that is unusable in the mirror. |
| `scripts/obs_preprocess/fetch_tropomi.sh` | Wrapper used by the daily workflow. Fetches into `data/tropomi/${START_DATE}`. |
| `scripts/obs_preprocess/tropomi_methane_preprocess.py` | Converts raw granules into the observation format `fourdvar` reads, dropping observations outside the model grid. Takes `--source` as a glob. |
| `scripts/obs_preprocess/process_tropomi.sh` | Wrapper used by the daily workflow. |

Granules already present in the output directory are skipped, so rerunning a
failed fetch only downloads what is missing. See
[TROPOMI data](tropomi.md) for which products are served and how far back they
go.

## Inversion

| Script | Description |
| --- | --- |
| `runscript.py` | **The inversion.** Runs the L-BFGS-B optimisation to convergence or `MAX_ITERATIONS`. This is the monthly workflow's main step. |
| `scripts/fourdvar/run_daily_step.py` | One forward simulation from the prior, producing simulated observations. The daily workflow's main step; performs no optimisation. |
| `scripts/fourdvar/singlestep.py` | A single forward and adjoint step. Useful for debugging the transform chain without a full optimisation. |
| `python -m openmethane.analysis.grad_cmaq` | Checks the real CMAQ adjoint's emission sensitivity against finite differences of forward runs. Run by hand with a run's configuration and inputs; writes to the run's archive. |
| `python -m openmethane.analysis.pert_pert` | A pert-pert test of the inversion against the real adjoint, run by hand. Its docstring says what it does as written. |
| `scripts/fourdvar/archive_cmaq_input.py` | Archives the CMAQ input files for a run. |
| `restart_script.py` | Resumes an inversion from a previous run's state. |

## Alerts

| Script | Description |
| --- | --- |
| `scripts/alerts/alerts_baseline.py` | Builds the alert baseline from a set of completed daily runs, matched by the `ALERTS_BASELINE_DIRS` glob. Run by `docker-alerts-baseline.sh`. |
| `scripts/alerts/create_alerts.py` | Raises alerts for one day by comparing it against the baseline. Run by `docker-create-alerts.sh`. |

Both read the outputs of daily runs rather than of the inversion, and the
baseline must exist before alerts can be created. The two `docker-*` wrappers
above check their inputs up front and name the command to run if something is
missing.

## Post-processing

| Script | Description |
| --- | --- |
| `scripts/manual_postproc.py` | Converts posterior multipliers into posterior emissions by hand, for a run whose post-processing did not complete. Takes `-f` for the multipliers file. |

## Unmaintained scripts

`extra_scripts/` holds one-off and exploratory scripts kept for reference. They
are not part of any workflow, are not covered by tests, and may not work against
the current code:

- `cost_function.py`, `make_icon_bcon_template.py`, `plot_obs_coverage.py`,
  `reset_dates.py`

`examples/nci/` holds the PBS job scripts from when Open Methane ran on NCI
(Gadi). NCI is no longer supported — see
[`examples/nci/README.md`](../../examples/nci/README.md).

`src/analysis/` holds diagnostics for looking at a run's inputs and outputs —
currently `analyse_iters.py`, which reads the archived iterations and derives
quantities such as the local enhancement. Useful, but held to a lower standard
than the rest of the codebase.

## Make targets

`make` wraps the most common invocations. `make help` is not defined, so the
[`Makefile`](../../Makefile) itself is the list; the useful ones are:

| Target | Description |
| --- | --- |
| `install` | `uv sync` |
| `build` | Build the `openmethane` Docker image from `debian:trixie-slim`, installing the CMAQ models from their release packages. |
| `test` | Run the test suite, including WRF for a real au-test day, about 5 minutes. Downloads the day's FNL analyses into `data/fnl` the first time. Requires the container. |
| `docker-test` | Build the image, then run the tests inside it. |
| `test-regen` | Regenerate regression fixtures. |
| `prepare-templates` | Run the three template generation scripts. |
| `fetch-domains` | Download the WRF geometry and Open Methane domain files for `aust10km` and `au-test` from the public data store into `data/`. |
| `changelog-draft` | Preview the next release's changelog. |
| `clean` | Delete generated files under `data/`, preserving `data/tropomi`. |
