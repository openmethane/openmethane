# Parameters

Every Open Methane setting is an environment variable. This page lists them all.
For how they are loaded — targets, `.env` files, precedence, placeholders — see
[Configuration](configuration.md).

Variables with **no default** are required: an exception is raised on import if
they are not set. Variables are grouped by what they control rather than
alphabetically; a run typically only needs to set the first two groups
explicitly.

`{CMAQ_BASE}` below refers to `${STORE_PATH}/run-cmaq`.

## Run definition

What is being modelled. These are the settings that change between runs.

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `START_DATE` | date | First day of the run | `2022-07-01` |
| `END_DATE` | date | Last day of the run, inclusive | `2022-07-30` |
| `DOMAIN_NAME` | str | The domain to model | *required* |
| `DOMAIN_VERSION` | str | Version of that domain | *required* |
| `STORE_PATH` | path | Root directory for this run's data | *required* |
| `EXPERIMENT` | str | Name of the experiment, the prefix of archive directories (see [outputs](outputs.md#output-layout)) | `openmethane` |
| `TARGET` | str | Which `.env.${TARGET}` file to load | `docker` |

## Domain and grid

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `DOMAIN_FILE` | path | The domain definition NetCDF file. Required by the alerts scripts and by the TROPOMI fetch, which takes the area to search from it. | *required* |
| `DOMAIN_INDEX` | int | WRF domain index, i.e. the `d0N` nest | `1` |
| `DOMAIN_MCIP_SUFFIX` | str | Suffix in generated MCIP filenames. Conventionally `${DOMAIN_NAME}_${DOMAIN_VERSION}`. | `LamCon_34S_150E` in CMAQ preprocessing, `openmethane` in `fourdvar` |
| `DOMAIN_MAP_PROJECTION` | str | Projection name recorded in generated files | `LamCon_34S_150E` |
| `BOUNDARY_TRIM` | int | Cells trimmed from each domain edge for boundary conditions. Small domains need a smaller value — see [Creating a custom domain](../guides/custom-domain.md#grid). | `5` |

> [!NOTE]
> `DOMAIN_MCIP_SUFFIX` has two different defaults depending on which code path
> reads it, so relying on the default will produce filenames that don't match
> between stages. Set it explicitly.

## Input and output paths

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `MET_DIR` | path | MCIP output directory | *required* |
| `CTM_DIR` | path | CMAQ template/output directory | *required* |
| `WRF_DIR` | path | WRF output directory, from the [WRF step](wrf-outputs.md) | *required* |
| `GEO_DIR` | path | Directory containing the `geo_em.d??.nc` geometry file, from the [WRF step](wrf-outputs.md) | *required* |
| `TEMPLATE_DIR` | path | CMAQ template directory | `${STORE_PATH}/templates` |
| `CHK_PATH` | path | CMAQ checkpoint files. Large and frequently rewritten — use fast scratch disk. Cleared by the container entrypoint. | `{CMAQ_BASE}/chkpnt` |
| `PRIOR_FILE` | path | The prior emissions estimate, from openmethane-prior | *required* |
| `CAMS_FILE` | path | CAMS CH4 field used for boundary conditions | `${STORE_PATH}/cams/cams_{product}[_{release}]_methane_{DOMAIN_NAME}_{DOMAIN_VERSION}_{start}-{end}.nc`, with the release only for the inversion |
| `ICON_FILE` | path | ICON template file, the prior initial condition. `bias_correct_cams.py` shifts it in place, so run that once only; the inversion never modifies it, and CMAQ reads a copy plus the initial condition offset. | *required* |
| `BCON_FILE` | path | BCON template file. This is the prior boundary condition; the inversion adds its offsets to a copy in `{CMAQ_BASE}/bcon/` and never modifies it. | *required* |
| `EMIS_FILE` | path | Emissions files | `{CMAQ_BASE}/emissions/emis.<YYYY-MM-DD>.nc` |
| `FORCE_FILE` | path | Adjoint forcing template file | `{CMAQ_BASE}/force/ADJ_FORCE.<YYYYMMDD>.nc` |
| `OBS_FILE_GLOB` | str | Glob matching the processed observation files, relative to `STORE_PATH` | `input/test_obs.pic.gz` |
| `ROOT_DIR` | path | Repository root, used to locate the bundled CMAQ run scripts | derived from the installed package location |

Several of these accept date placeholders such as `<YYYY-MM-DD>`, expanded per
simulation day — see
[Configuration](configuration.md#date-placeholders).

## Models and execution

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `CMAQ_BIN` | path | Directory containing `mcip`, `ICON_CH4only`, `BCON_CH4only` and their `.nml` files | *required* |
| `ADJOINT_FWD` | path | CMAQ forward model executable | *required* |
| `ADJOINT_BWD` | path | CMAQ adjoint (backward) model executable | *required* |
| `NUM_PROC_TOTAL` | int | Number of MPI ranks to decompose the grid across. The shape of the decomposition is derived from the domain size — see [MPI domain decomposition](#mpi-domain-decomposition). | `1` |
| `NUM_PROC_ROWS` | int | MPI decomposition of the grid, rows. Pins the decomposition instead of deriving it. | derived |
| `NUM_PROC_COLS` | int | MPI decomposition of the grid, columns. Pins the decomposition instead of deriving it. | derived |
| `MIN_CELLS_PER_RANK` | int | Fewest grid cells a subdomain may span in either direction | `10` |
| `MPI_EXTRA_ARGS` | str | Extra arguments passed to `mpirun`, ahead of the CMAQ executable. Used to bind ranks to cores — see [Rank binding](performance.md#rank-binding). Ignored for a serial run. | unset |
| `NCPUS` | int | Parallelism for TROPOMI preprocessing and alerts | `1` |
| `CMAQ_KZMIN` | bool | Floor on the vertical eddy diffusivity. `true` sends CMAQ `KZMIN=Y`, flooring Kz at 0.01 m²/s away from urban cells; `false` sends `KZMIN=N`, flooring it at 1.0 m²/s everywhere — see [Vertical mixing](#vertical-mixing). | `true` |
| `USE_JOBFS` | bool | Put checkpoints on PBS job-local storage (`$PBS_JOBFS`). HPC only; warns and falls back if not run under `qsub`. | `false` |
| `EXECUTION_ID` | str | Unique identifier for this execution. Only required when `CHK_PATH` is exactly `/mnt/scratch`, where it is appended to keep concurrent runs apart. | *conditionally required* |

### Vertical mixing

`CMAQ_KZMIN` chooses between the two floors CMAQ can put under the vertical eddy
diffusivity `Kz`. The floor matters wherever the meteorology gives little
mixing of its own: overnight in the stable boundary layer, and through the free
troposphere.

- `true` (the default, and CMAQ's own) floors `Kz` at 0.01 m²/s and ramps it
  towards 1.0 m²/s with urban fraction below 500 m.
- `false` floors it at 1.0 m²/s at every level, everywhere.

On `aust10km` only 34 of 195,220 cells exceed 1% urban, so over 99.98% of the
domain the two settings differ by a factor of 100.

The setting changes where emitted methane ends up in the vertical, and through
that how far it is carried: methane lifted out of the surface layer meets faster
winds aloft and is redeposited further away. Measured on a month of June 2024
forward runs, `false` widens the monthly-mean emissions-to-column response from
492 km to 582 km at the surface layer, and raises the box-mean misfit against
TROPOMI by 1.4%. `true` is both the better-fitting and the less arbitrary
setting; `false` is retained for reproducing runs archived before this became
configurable.

### MPI domain decomposition

CMAQ splits the domain into a grid of `NUM_PROC_COLS` x `NUM_PROC_ROWS`
subdomains and runs one MPI rank per subdomain.

Normally only `NUM_PROC_TOTAL` needs to be set, to the number of cores the run
has available. The shape is then derived from the size of the domain, keeping
subdomains as square as possible and no smaller than `MIN_CELLS_PER_RANK` cells
in either direction. Fewer ranks than requested are used if the domain is too
small to be split that finely, down to a single rank for a domain that is
smaller than the minimum. This means the same `NUM_PROC_TOTAL` can be used for
every domain.

Setting `NUM_PROC_COLS` or `NUM_PROC_ROWS` pins the decomposition instead, and
`NUM_PROC_TOTAL` is then ignored. If neither is set, CMAQ runs in serial.

[Performance and hardware](performance.md) covers how to choose
`NUM_PROC_TOTAL` for a machine and how to measure whether it is the right
value.

## Inversion

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `MAX_ITERATIONS` | int | Cap on successful L-BFGS-B iterations | `20` |
| `ALLOW_NEGATIVE_EMISSIONS` | bool | Permit the inversion to produce negative emissions. Normally left off, since negative methane emissions are unphysical for most sources. Does not affect the boundary offsets, which always keep the boundary concentration non-negative. | `false` |

### Emission basis

The inversion solves for one multiplier per grid cell and emission time step,
and CMAQ reads the multiplier times a basis. By default the basis is the
prior emissions themselves and every prior multiplier is 1, so a cell whose
prior is zero stays zero. With `EMIS_BASIS=domain_mean` the basis is the
prior's domain mean, given each cell's day-to-day profile (a flat one where
the prior is zero over the whole time step), and the prior multipliers are
each cell's mean divided by the domain mean, so the prior emissions are
unchanged. Their uncertainty is `EMIS_UNC` times the larger of the prior
multiplier and `EMIS_UNC_FLOOR`, so the inversion can add emissions where the
prior has none. Away from the floor the inversion is the same problem as with
the default basis. The multipliers in `posterior-multipliers.nc` are then
relative to the domain mean, not to each cell's prior; `posterior-emissions.nc`
is in the same units either way. See `openmethane.fourdvar.emis_basis`.

All four are read by `make_prior.py`, which writes the basis files to
`basis/` in `TEMPLATE_DIR` and stores the multipliers and uncertainties in the
prior, so changing them takes a new prior. The inversion also reads
`EMIS_BASIS`, and refuses a prior made with the other basis.

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `EMIS_BASIS` | str | `prior` (multipliers of the prior emissions) or `domain_mean` (multipliers of the domain-mean basis) | `prior` |
| `EMIS_UNC` | float | Prior 1-sigma uncertainty of each multiplier, as a fraction of the prior multiplier | `0.6` |
| `EMIS_UNC_FLOOR` | float | With `domain_mean`: the smallest multiplier the uncertainty is a fraction of, in units of the domain mean. Must be positive. | `0.1` |
| `EMIS_UNC_FLOOR_SCOPE` | str | With `domain_mean`: the cells the floor applies to, `all` or `land` (by the land mask of `PRIOR_FILE`). Elsewhere a cell whose prior is zero is held at zero. | `all` |

### Boundary condition offsets

The inversion also solves for offsets, in ppm, on the boundary condition. The
boundary map and uncertainty are fixed when the prior is made: `make_prior.py`
and `make_bcon_map.py` read these settings, and the inversion reads the map and
uncertainty stored in the prior, so changing them takes a new prior. If
`BCON_MAP_FILE` is set, the map file's regions, steps and uncertainty are used
instead of the other settings. Only `BCON_OFFSET_BOUND` is read by the
inversion. See [Boundary conditions](boundary-conditions.md).

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `BCON_MAP_FILE` | path | A boundary map file from `make_bcon_map.py`, possibly edited by hand. If unset, `make_prior.py` builds one from the settings below and saves it next to the prior as `bcon_map.nc`. | unset |
| `BCON_SEGMENT_KM` | float | Target length of a boundary segment along each edge | `1000` |
| `BCON_STEP_DAYS` | float | Target length of a control time step, in days | `5` |
| `BCON_NBANDS` | int | Number of vertical bands, each holding about the same air mass | `4` |
| `BCON_REMAINDER` | str | How lengths that don't divide exactly are split: `spread` (nearest whole number of equal pieces) or `end` (full pieces plus a shorter last one) | `spread` |
| `BCON_UNC` | float | Prior 1-sigma uncertainty of each offset, in ppm. The default holds the offsets at 0, leaving the boundary as staged; set it to about `0.02` to solve for them. | `1e-9` |
| `BCON_OFFSET_BOUND` | float | If set, the minimiser keeps each boundary offset between minus and plus this many ppm, as well as keeping the boundary concentration non-negative. Read by the inversion only, so it can be changed without remaking the prior. If unset, the offsets are otherwise unbounded. | unset |

### Initial condition offset

The inversion also solves for one offset per species, in ppm, added to the
initial condition (ICON) on the first day. `ICON_UNC` is read by `make_prior.py`
and stored in the prior, so changing it takes a new prior. `INC_ICON` is read
by both, and `ICON_OFFSET_BOUND` by the inversion only. See
[The initial condition](boundary-conditions.md#the-initial-condition).

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `INC_ICON` | bool | Solve for the initial condition offset. With it off, CMAQ reads the staged ICON unchanged. A prior made with it on can be used with it off, but not the other way round. | `true` |
| `ICON_UNC` | float | Prior 1-sigma uncertainty of the offset, in ppm | `0.05` |
| `ICON_OFFSET_BOUND` | float | If set, the minimiser keeps the initial condition offset between minus and plus this many ppm, as well as keeping the initial condition non-negative. Read by the inversion only. If unset, the offset is otherwise unbounded. | unset |

## CMAQ preprocessing

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `FORCE_UPDATE` | bool | Regenerate CMAQ preprocessing outputs even when they already exist | `true` |
| `CAMS_PRODUCT` | str | Which CAMS product supplies boundary and initial conditions: `inversion` (the CAMS greenhouse gas inversion, constrained by surface and satellite observations), `forecasts` (the CAMS greenhouse gas forecasts, which assimilate satellite observations, from March 2024) or `eac4` (the reanalysis, whose CH4 is not assimilated). The inversion only covers dates up to the end of its latest release, so runs after that must set `forecasts` explicitly. The product is never chosen automatically, and a product that does not cover the run's dates fails it with an error. | `inversion` |
| `CAMS_INVERSION_VERSION` | str | Release of the CAMS inversion to download with `CAMS_PRODUCT=inversion`. Each release re-processes the whole record, so the values for a date change between releases. The release is stored in the downloaded file and in the `CAMS_RELEASE` attribute of the ICON and BCON files. | `v25r1` |
| `CAMS_TO_CMAQ_BIAS` | float | Fixed bias correction applied when interpolating CAMS onto the CMAQ grid | `0.0` |
| `DISABLE_CORRECT_BIAS_BY_REGION` | str | Set to exactly `"true"` to compute the CAMS bias over the whole domain instead of only the region sampled by observations. Any other value, including unset, uses regional correction. | unset |
| `SKIP_CAMS_DOWNLOAD` | str | Set to any non-empty value to skip the CAMS download in `run-cmaq-preprocess.sh` | unset |
| `SKIP_CMAQ_SETUP` | str | Set to any non-empty value to skip MCIP/ICON/BCON. Used by the monthly workflow, where the daily runs already produced them. | unset |
| `SKIP_TEMPLATE_GENERATION` | str | Set to any non-empty value to skip template generation | unset |
| `SKIP_TROPOMI_DOWNLOAD` | str | Set to any non-empty value to skip the TROPOMI download in `run-all.sh` | unset |

## WRF

Read by the `wrf` command. In the WRF job, `NCPUS` and `CHK_PATH` mean what
this table says, not what they mean elsewhere in this page.

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `START_DATE` | date | The day to run. One day is run; `END_DATE` is ignored | required |
| `DOMAIN_NAME` | str | The domain to run | required |
| `DOMAIN_VERSION` | str | Its published version, which chooses its geometry and `geo_em` | required |
| `STORE_PATH` | path | Output goes in `${STORE_PATH}/wrf/${DOMAIN_NAME}`. See [WRF outputs](wrf-outputs.md) | required |
| `CHK_PATH` | path | Scratch for the run is `${CHK_PATH}/wrf/${DOMAIN_NAME}`, removed after a successful run | required |
| `WRF_INSTALL_DIR` | path | WRF's install folder | required; `/opt/wrf` in the image |
| `WPS_INSTALL_DIR` | path | WPS's install folder | required; `/opt/wps` in the image |
| `FORCE_WRF` | bool | `true` to run a day whose output is already complete | `false` |
| `NCPUS` | int | MPI ranks for wrf.exe. Unset, the most that suit the grid and the physical cores, which ignores a container's CPU limit | worked out |
| `FNL_CACHE_PATH` | path | Where FNL analyses are kept. Set it outside scratch to share them between runs; left in scratch, every run downloads its own | `<scratch>/fnl` |
| `MET_EM_CACHE_PATH` | path | Where `met_em` files are kept between runs | `<scratch>/metem` |
| `FNL_DATASET_ROOT` | URL | Where FNL analyses are downloaded from | GDEX, `https://data.gdex.ucar.edu/d083003/` |

## Observation preprocessing

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `DEFAULT_WS1` | int | Smoothing window size along the second axis, used to remove low-frequency stripes from TROPOMI retrievals. Default recommended by SRON. | `7` |
| `DEFAULT_WS2` | int | Smoothing window size along the first axis, for the same destriping. Default recommended by SRON. | `100` |
| `OPENMETHANE_MODEL_UNCERTAINTY` | float | Model-side observation uncertainty in ppb, combined in quadrature with twice the TropOMI retrieval precision to give each observation's uncertainty | `10.0` |

## Alerts

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `ALERTS_BASELINE_FILE` | path | The alerts baseline. Written by `alerts_baseline.py`, read by `create_alerts.py`. The workflow scripts set it to `${DATA_ROOT}/${ALERTS_BASELINE_NAME}` so one baseline is shared by every day of a domain. | `alerts-baseline.nc` |
| `ALERTS_BASELINE_DIRS` | str | Glob matching the daily run directories to build the baseline from | *required by `alerts_baseline.py`* |
| `ALERTS_DAILY_DIR` | path | Daily run directory to raise alerts for. Falls back to `STORE_PATH`. | `${STORE_PATH}` |
| `ALERTS_OUTPUT_FILE` | path | Where to write the alerts | `alerts.nc` |
| `ALERTS_OBS_FILE_TEMPLATE` | str | Observed-concentration file, relative to each daily directory | `input/test_obs.pic.gz` |
| `ALERTS_SIM_FILE_TEMPLATE` | str | Simulated-concentration file, relative to each daily directory | `simulobs.pic.gz` |
| `ALERTS_NEAR_THRESHOLD` | float | Near-field radius. Euclidean distance in degrees of latitude/longitude from the target cell. | `0.2` |
| `ALERTS_FAR_THRESHOLD` | float | Far-field outer radius, in the same units. The far field is the annulus between the two thresholds. | `1.0` |
| `ALERTS_THRESHOLD` | float | Enhancement, in ppb, above which a cell is flagged | `5.0` |
| `SIGNIFICANCE_THRESHOLD` | float | Statistical significance required to flag a cell | `3.0` |
| `ALERTS_COUNT_THRESHOLD` | int | Minimum observations in a cell before it can be flagged. Small test domains need this lowered. | `30` |

See [Outputs](outputs.md#alerts) for what the resulting file contains.

## Logging

| Variable | Type | Description | Default |
| --- | --- | --- | --- |
| `LOG_LEVEL` | str | One of the standard Python [logging levels](https://docs.python.org/3/library/logging.html#logging-levels) | `INFO` |
| `LOG_FILE` | path | Write logs to this file in addition to stdout. Absolute, or relative to `STORE_PATH`. Existing files are rotated to `000.filename`, `001.filename`, … | unset |
| `OM_LOGGING_FILE` | path | **Deprecated.** Use `LOG_FILE`. Logs a warning if set. | unset |
| `OM_METRICS` | bool | Log a `[om-metrics]` resource usage line when a container starts and finishes. Temporary, see [Measuring a run](performance.md#measuring-a-run). Set to `0` to turn off. | `1` |
| `OM_METRICS_INTERVAL` | int | Seconds between memory samples taken for those lines | `30` |

See [Troubleshooting](../troubleshooting.md#logging).

## Credentials

| Variable | Description |
| --- | --- |
| `CDSAPI_KEY`, `CDSAPI_URL` | Copernicus **Atmosphere** Data Store (ADS) API credentials, for downloading CAMS data. Create an account at [ads.atmosphere.copernicus.eu](https://ads.atmosphere.copernicus.eu/). Not interchangeable with Climate Data Store (CDS) credentials. |
| `CDSE_USERNAME`, `CDSE_PASSWORD` | Copernicus Data Space Ecosystem account, used by `fetch_tropomi.py` only to download a granule directly from CDSE when the copy in the MEEO mirror is unusable. Optional: neither the catalogue search nor the mirror download needs credentials. Create a free account at [dataspace.copernicus.eu](https://dataspace.copernicus.eu/). |

These belong in `.env`, not in a target file — see
[Configuration](configuration.md#credentials).

## Workflow script variables

Read by the `scripts/docker-*.sh` workflow scripts on the host — mostly in the
shared `scripts/docker-common.sh` — rather than by the Python code. They are not
part of the model configuration.

| Variable | Description | Default |
| --- | --- | --- |
| `DATA_ROOT` | Host directory holding all runs, mounted into each container at `/app/data` | `/tmp/openmethane-e2e` |
| `OPENMETHANE_IMAGE` | Image used for openmethane steps, including WRF | `ghcr.io/openmethane/openmethane:stable`, or `openmethane` with `BUILD_LOCAL_DOCKER=true` |
| `OPENMETHANE_PRIOR_IMAGE` | Image used for the prior | `ghcr.io/openmethane/openmethane-prior:stable`, or `openmethane-prior` with `BUILD_LOCAL_DOCKER=true` |
| `BUILD_LOCAL_DOCKER` | Set `true` to build the two images from local checkouts and run them instead of pulling | `false` |
| `ALERTS_BASELINE_NAME` | Filename of the domain's shared alerts baseline, at the root of `DATA_ROOT` | `alerts-baseline.${DOMAIN_NAME}-${DOMAIN_VERSION}.nc` |
| `RUN_TYPE` | `daily` or `monthly`, set by each script | — |

The run parameters `START_DATE`, `END_DATE`, `DOMAIN_NAME`, `DOMAIN_VERSION`,
`NCPUS` and `BOUNDARY_TRIM` are also defaulted here (to a single day of
`au-test`) and written into the env file passed to each container.
`docker-e2e-daily.sh` sets the WRF job's `FNL_CACHE_PATH` to `fnl/` at the root
of `DATA_ROOT`, so that every day shares the analyses.
