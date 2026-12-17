# Changelog

Versions follow [Semantic Versioning](https://semver.org/) (`<major>.<minor>.<patch>`).

Backward incompatible (breaking) changes will only be introduced in major versions
with advance notice in the **Deprecations** section of releases.


<!--
You should *NOT* be adding new changelog entries to this file, this
file is managed by towncrier. See changelog/README.md.

You *may* edit previous changelogs to fix problems like typo corrections or such.
To add a new changelog entry, please see
https://pip.pypa.io/en/latest/development/contributing/#news-entries,
noting that we use the `changelog` directory instead of news, md instead
of rst and use slightly different categories.
-->

<!-- towncrier release notes start -->

## openmethane v1.9.1 (2026-12-17)

### ⚠️ Breaking Changes

- Removed `SKIP_CAMS_DOWNLOAD`. `run-cmaq-preprocess.sh` now downloads CAMS only when it runs CMAQ setup, the only step that reads the CAMS file, so `SKIP_CMAQ_SETUP` skips the download as well.

  - Previously, the download ran unless `SKIP_CAMS_DOWNLOAD` was set, even when CMAQ setup was skipped. The monthly workflow, which sets `SKIP_CMAQ_SETUP`, downloaded a CAMS file it never read. It no longer contacts the ADS.
  - A run that does CMAQ setup still downloads the CAMS file unless `CAMS_FILE` already exists. To use a CAMS file of your own, point `CAMS_FILE` at it instead of setting `SKIP_CAMS_DOWNLOAD`.

  Note: a `SKIP_CAMS_DOWNLOAD` left in a configuration is ignored.

  ([#418](https://github.com/openmethane/openmethane/pull/418))

### 🆕 Features

- Added `CAMS_CACHE_PATH`, a folder that keeps the global monthly files of the CAMS inversion so that later runs reuse them instead of downloading each 2.2 GB month again. Runs for any domain can share it, and each release is kept in its own `inversion_<release>` folder. When unset, runs download each month to a temporary folder as before. See [CMAQ preprocessing](https://github.com/openmethane/openmethane/blob/main/docs/reference/cmaq-preprocess.md#download_cams_input). ([#417](https://github.com/openmethane/openmethane/pull/417))

### 🐛 Bug Fixes

- Fixed CAMS downloads from the ADS failing after hours when connections drop. A dropped connection now resumes from its last byte instead of restarting its byte range, and a range that stalls is tried again once the others finish, instead of failing the download and discarding what was fetched. Downloads now open 4 connections at once instead of 16. ([#416](https://github.com/openmethane/openmethane/pull/416))


## openmethane v1.9.0 (2026-12-17)

### ⚠️ Breaking Changes

- Changed the `wrf` command to read its domain from `DOMAIN_FILE`, in place of `DOMAIN_NAME` and `DOMAIN_VERSION`.

  - It reads the domain's WRF geometry from the domain file, which must be in [domain format](https://github.com/openmethane/openmethane/blob/main/docs/reference/domain-format.md) version 1 or later. Older domain files, including those published before au-test and aust10km were remade with `create-domain`, are refused.
  - It reads the domain's `geo_em` file from beside the domain file, as `geo_em.<name>.nc`, and checks it against the domain file, rather than downloading `geo_em.d01.nc` from the data store.
  - `num_land_cat` is taken from `geo_em`, so WRF runs domains with USGS land use with lakes, which has 28 categories and which `create-domain` makes.
  - Output still goes to `${STORE_PATH}/wrf/<name>`, with the name taken from the domain file.

  To run WRF, set `DOMAIN_FILE` and put the domain's `geo_em` file beside it. The end-to-end scripts and `make fetch-domains` now download both.

  Note: au-test and aust10km are republished in the new format for this release, and the scripts need those files. Delete any domain files you downloaded before, including those from `make fetch-domains`, so that they are fetched again.

  ([#395](https://github.com/openmethane/openmethane/pull/395))
- Changed CMAQ preprocessing to take MCIP's trim from the `btrim` attribute of the domain file named by `DOMAIN_FILE`, rather than from `BOUNDARY_TRIM`, so MCIP's grid is the domain file's.

  - Previously the trim was `BOUNDARY_TRIM`, or 5 if it wasn't set, whatever the domain file recorded. Domain files made by `create-domain` record `btrim`, so a run with one of those now uses its `btrim`, which changes MCIP's grid where the two differed.
  - If `BOUNDARY_TRIM` is set and differs from the domain file's `btrim`, CMAQ preprocessing now stops. Unset `BOUNDARY_TRIM`.

  Note: domain files without `btrim` still use `BOUNDARY_TRIM`, as the deprecation below describes.

  ([#407](https://github.com/openmethane/openmethane/pull/407))

### 🗑️ Deprecations

- Deprecated `BOUNDARY_TRIM`, and running CMAQ preprocessing with no `DOMAIN_FILE` or with a domain file that has no `btrim` attribute. For now, in those cases the trim still comes from `BOUNDARY_TRIM`, or is 5 if that isn't set, and a warning is logged. Domain files from before [domain format](https://github.com/openmethane/openmethane/blob/main/docs/reference/domain-format.md) version 1 have no `btrim`. A coming release will require the domain file's `btrim`.

  To add `btrim` to an existing domain file without making it again, run NCO's `ncatted` with the trim you use now (your `BOUNDARY_TRIM`, or 5 if you don't set it), then unset `BOUNDARY_TRIM`:

  ```shell
  ncatted -O -h -a btrim,global,o,i,5 domain.aust10km.nc
  ```

  Note: a different trim changes MCIP's grid. Adding `btrim` doesn't bring a domain file up to format version 1, which `wrf run` needs. ([#407](https://github.com/openmethane/openmethane/pull/407))


## openmethane v1.8.1 (2026-12-17)

### ⚠️ Breaking Changes

- Removed the scalar `inland_water_area_type` variable from domain files written by `create-domain`, so that xarray no longer adds it to every variable read from a domain, or writes it into the `coordinates` attribute of every variable in files made from them.

  - Before: `inland_water_area_fraction` had the CF standard name `area_fraction`, with `inland_water_area_type` (`lake_and_inland_sea`) as its scalar `area_type` coordinate.
  - Now: `inland_water_area_fraction` has the long name "inland water area fraction" and no standard name, and a domain has no coordinates other than `x` and `y`.
  - Find the inland water fraction by its variable name, `inland_water_area_fraction`, rather than by its standard name and area type.

  Note: `domain_format_version` is still 1. Domain files written by v1.8.0 are read as before.

  ([#408](https://github.com/openmethane/openmethane/pull/408))


## openmethane v1.8.0 (2026-12-16)

### ⚠️ Breaking Changes

- Changed the inversion's boundary condition term from an emission flux at the domain edge into a correction to the boundary condition itself.

  - Previously, the `bcon` group of the prior and posterior files was a flux in ppm/s added to the ring of cells at the domain edge, over 8 fixed regions (4 edges by 2 layer bands) and a single time step. Its uncertainty was fixed at 1e-9 ppm/s, which left it effectively frozen.
  - It is now an offset in ppm added to the boundary condition CMAQ reads, laid out by a boundary map of regions and time steps stored in the `bcon` group. The CAMS boundary condition is the prior, so the prior offset is 0.
  - Its uncertainty is `BCON_UNC`, by default 1e-9 ppm, which holds every offset at 0 so that CMAQ reads the boundary condition as staged, as before. To solve for the boundary, set `BCON_UNC` to about 0.02 ppm (20 ppb) when making the prior with `make_prior.py`, which stores it in the prior.
  - The offsets are always bounded so that the boundary concentration stays non-negative, whatever `ALLOW_NEGATIVE_EMISSIONS` is set to.
  - The inversion needs `ADJOINT_BWD` from CMAQ-Adjoint 2.1.0 or later, which writes the boundary sensitivity, `ADJ_LGRID_BC`. The Docker image has included CMAQ-Adjoint 2.2.0 since release 1.7.0, so only a local install with an older `ADJOINT_BWD` needs updating. `ADJOINT_FWD`, and MCIP, ICON and BCON from CMAQ, are unchanged.
  - Prior and template files made by earlier releases can't be used. Rerun `make_prior.py`, since the inversion rejects priors with the old `bcon` group, and `make_template.py`, which now also writes the boundary sensitivity template, `sense_bcon_template.nc`.

  Note: see [Boundary conditions](https://github.com/openmethane/openmethane/blob/main/docs/reference/boundary-conditions.md) and [Installing locally](https://github.com/openmethane/openmethane/blob/main/docs/guides/local-install.md).

  ([#285](https://github.com/openmethane/openmethane/pull/285))
- Changed the inversion to solve for the initial condition by default, as an offset added to the CAMS initial condition.

  - Previously, the initial condition was fixed: `inc_icon` was hard-coded off, and the prior and posterior files had no `icon` group.
  - Now one offset per species, in ppm, is added to every cell and layer of the initial condition CMAQ reads on the first day. The CAMS initial condition is the prior, so the prior offset is 0, and its uncertainty is `ICON_UNC`, by default 0.05 ppm (50 ppb). The offset is always bounded so that the initial concentration stays non-negative.
  - The prior and posterior files have a new `icon` group holding the offset and its uncertainty. Priors without it are rejected while `INC_ICON` is on. Regenerate them with `make_prior.py`.
  - To keep the previous behaviour, set `INC_ICON=false`.

  Note: posterior emissions differ from earlier releases, since part of the mismatch between model and observations on the first days can now be attributed to the initial condition. See [Boundary conditions](https://github.com/openmethane/openmethane/blob/main/docs/reference/boundary-conditions.md#the-initial-condition).

  ([#286](https://github.com/openmethane/openmethane/pull/286))
- Changed the daily boundary condition files to follow CAMS through the day.

  - Previously, each day's BCON held the CAMS methane field from the start of the day for all 24 hours, so the boundary jumped at each midnight.
  - Each day's BCON now has a record at every CAMS time from 00:00 to 24:00 (3-hourly for EAC4, 6-hourly for the inversion and forecasts), and CMAQ interpolates between them. Runs can have any number of boundary control steps, and steps need not start at midnight.
  - BCON files staged by earlier releases have no time axis. A run with more than one boundary control step, which with the default `BCON_STEP_DAYS` is any run longer than about a week, stops at the first such file and names it. Rerun `setup_for_cmaq.py` for each day of the run, with `FORCE_UPDATE=true` or after deleting the old files, then rerun `make_template.py`, whose boundary sensitivity template takes its time axis from the BCON.
  - The monthly workflow reads the BCON its daily runs staged, so a monthly run needs daily runs whose CMAQ preprocessing was done with this release.

  Note: the boundary methane changes, so posterior emissions differ from earlier releases. See [Boundary conditions](https://github.com/openmethane/openmethane/blob/main/docs/reference/boundary-conditions.md).

  ([#291](https://github.com/openmethane/openmethane/pull/291))
- Removed the `docker-test` configuration target (`.env.docker-test`) and `make fetch-test-data`.

  - `.env.docker-test` pointed at test data tracked in the repository, so a step could run locally without a previous run. That data is now downloaded by the tests, and there is no replacement target: to run a step locally, use the `docker` or `docker-monthly` target and set `STORE_PATH`, the dates and the domain, with the outputs of the earlier steps under `STORE_PATH`.
  - The tests fetch the domain files they need themselves, so nothing needs fetching before running them. `make fetch-domains` still downloads the domain files into `data/domains/`.

  Note: `make docker-test`, which runs the tests in the image, is unchanged.

  ([#358](https://github.com/openmethane/openmethane/pull/358))
- Changed how TROPOMI preprocessing calculates the observation weights, so two runs of the same day write identical observations.

  - Previously, the share of each model cell crossed by a sounding's light path was estimated from 100 random points per cell, with a different random draw each run. The weights (`weight_grid`) and, for some soundings, `model_vis` differed between runs, so the simulated observations, the monthly bias correction and the posterior emissions depended on which run of the dailies a monthly loaded. These volumes are now calculated exactly.
  - Observations are now written in the order they are read from the granules, instead of the order they finished processing.

  Note: the weights, and so the simulated observations and posterior emissions, differ from those of runs made before this change. The differences are smaller than the differences between two runs made before it. Rerun the dailies before comparing a monthly with one made by this version.

  ([#366](https://github.com/openmethane/openmethane/pull/366))
- Removed the `make format` target, which ran `uv format` with uv's own ruff rather than the project's. Run `uv run ruff check --fix .` and `uv run ruff format .` instead, as described in [Linting and formatting](https://github.com/openmethane/openmethane/blob/main/docs/guides/development.md#linting-and-formatting). ([#369](https://github.com/openmethane/openmethane/pull/369))
- Moved the hand-run checks of the inversion out of the tests, and removed the other 4D-Var integration tests, which made no assertions.

  - Previously, the check of the CMAQ adjoint against finite differences of forward runs and the pert-pert test were pytest modules in `tests/integration/fourdvar/`, run by naming them on the command line, and `examples/nci/` had PBS jobs for two other modules there.
  - They now run as `python -m openmethane.analysis.grad_cmaq` and `python -m openmethane.analysis.pert_pert`, with a run's configuration and inputs, and write their results to the run's archive instead of `/opt/project/data`. The other modules, and the NCI jobs `submit_test_grad_finite_diff.sh` and `submit_test_grad_step.sh`, are removed.

  Note: see [Scripts](https://github.com/openmethane/openmethane/blob/main/docs/reference/scripts.md).

  ([#378](https://github.com/openmethane/openmethane/pull/378))
- Removed `scripts/download-geog.sh`. `create-domain geogrid` now downloads the WPS geography data a domain spec needs, and keeps it for later runs, in `data/geog-cache` or, for `scripts/docker-create-domain.sh`, `$DATA_ROOT/geog-cache`. To keep using data the old script downloaded, give its folder with `--geog-data-path data/geog/WPS_GEOG`, or set `GEOG_DATA_PATH` for `scripts/docker-create-domain.sh`, after unpacking [`landuse_30s_with_lakes.tar.bz2`](https://www2.mmm.ucar.edu/wrf/src/wps_files/landuse_30s_with_lakes.tar.bz2) into it, since the old script didn't download USGS land use with lakes; otherwise it's downloaded again into the cache. See [Creating a custom domain](https://github.com/openmethane/openmethane/blob/main/docs/guides/custom-domain.md#geography-data). ([#396](https://github.com/openmethane/openmethane/pull/396))
- Changed WRF to run on terrain-following sigma levels (`hybrid_opt = 0`) instead of WRF 4's default hybrid levels, which CMAQ-Adjoint and the inversion's pressure calculations don't support. Meteorology, and so every output after it, changes.

  - CMAQ preprocessing now stops before running MCIP if any of the day's WRF output has `HYBRID_OPT` other than 0. Run WRF again for those days with `wrf run --force`.
  - Monthly runs use the daily runs' MCIP output without this check, so run the dailies again after upgrading before running a monthly over them.

  See [WRF outputs](https://github.com/openmethane/openmethane/blob/main/docs/reference/wrf-outputs.md#vertical-levels).

  ([#399](https://github.com/openmethane/openmethane/pull/399))
- Changed CMAQ preprocessing from MCIP 4.2 to MCIP 5.5, installed from `openmethane-cmaq` 1.2.0. Values CMAQ-Adjoint reads are unchanged apart from rounding, and the grid is the same.

  - MCIP stops if WRF output has no `DZS`, so WRF output now keeps `ZS` and `DZS`. WRF output published before this has neither: run WRF again for those days with `wrf run --force`.
  - MCIP also writes `LUFRAC_CRO` and `SOI_CRO`. Land-use fractions are no longer in `GRIDCRO2D` and `GRIDBDY2D`, `QFX` in `METCRO2D` is renamed `LH`, and `SNOWH` and `CFRAC_3D` are added.

  ([#402](https://github.com/openmethane/openmethane/pull/402))
- Changed the WRF step to publish 26 files a day instead of 25. The first, 23Z on the day before, is the last hour of spin-up, which MCIP reads to work out the rain in the day's first hour. That hour's rain now comes from the model instead of being zero, and the WRF output keeps its real `SIMULATION_START_DATE`.

  - `wrf run` treats a day published with 25 files as incomplete and runs WRF for it again, so reprocessing a past date now includes a WRF run.
  - CMAQ preprocessing stops if the lead-in file is missing, and says to run `wrf run --force` for that day.

  See [WRF outputs](https://github.com/openmethane/openmethane/blob/main/docs/reference/wrf-outputs.md#the-averaged-files).

  ([#402](https://github.com/openmethane/openmethane/pull/402))

### 🆕 Features

- Added a script, `make_bcon_map.py`, that writes the boundary map. The map can be edited and given to `make_prior.py` with `BCON_MAP_FILE`. See [Boundary conditions](https://github.com/openmethane/openmethane/blob/main/docs/reference/boundary-conditions.md). ([#285](https://github.com/openmethane/openmethane/pull/285))
- Added settings for the resolution of the boundary condition correction: `BCON_SEGMENT_KM`, `BCON_STEP_DAYS` and `BCON_NBANDS` (by default about 1000 km along the boundary, 5 days and 4 bands of equal air mass), and `BCON_REMAINDER` for lengths that don't divide exactly. See [Boundary conditions](https://github.com/openmethane/openmethane/blob/main/docs/reference/boundary-conditions.md). ([#285](https://github.com/openmethane/openmethane/pull/285))
- Added the `INC_ICON` setting, which turns the initial condition correction on or off, and `ICON_UNC`, its prior uncertainty in ppm. See [Parameters](https://github.com/openmethane/openmethane/blob/main/docs/reference/parameters.md#initial-condition-offset). ([#286](https://github.com/openmethane/openmethane/pull/286))
- Added two optional settings, `BCON_OFFSET_BOUND` and `ICON_OFFSET_BOUND`, that keep the boundary and initial condition offsets within plus or minus the given number of ppm during the inversion. Each is set separately, and when unset (the default) that offset is bounded only to keep concentrations non-negative. See [boundary condition offsets](https://github.com/openmethane/openmethane/blob/main/docs/reference/parameters.md#boundary-condition-offsets) and [initial condition offset](https://github.com/openmethane/openmethane/blob/main/docs/reference/parameters.md#initial-condition-offset) in Parameters. ([#363](https://github.com/openmethane/openmethane/pull/363))
- Added a specification of the domain file format, with a `domain_format_version`, and `openmethane.domain.create_domain`, which writes a domain file from its WRF geometry and geogrid's `geo_em` output, with no MCIP run. See the [domain file format](https://github.com/openmethane/openmethane/blob/main/docs/reference/domain-format.md). ([#391](https://github.com/openmethane/openmethane/pull/391))
- Added the `create-domain` command, which creates domains, including nests, from a YAML spec of each domain's grid, the cells results are produced for, using WPS's geogrid. It works out the larger grid the meteorology is modelled on, checks the spec against WRF's nesting rules and Open Methane's own rules before running anything, and derives each domain's land and water fractions from USGS land use with lakes. `scripts/docker-create-domain.sh` runs it in Docker. See [Creating a custom domain](https://github.com/openmethane/openmethane/blob/main/docs/guides/custom-domain.md) and the [domain spec format](https://github.com/openmethane/openmethane/blob/main/docs/reference/domain-spec.md). ([#396](https://github.com/openmethane/openmethane/pull/396))

### 🎉 Improvements

- Changed CI to tag images `latest`, `stable` or with their version, and push them to ECR, from `main` and release tags only once every required check passed, including the WRF test. Pull request images still reach ECR once the unit and integration tests pass. ([#385](https://github.com/openmethane/openmethane/pull/385))
- Added a check of a domain file's format version when it is read. Files in an older format, or with none, including the currently published aust10km and au-test domains, are still read, with a warning. A file in a newer format than this version of Open Methane supports stops the run. ([#391](https://github.com/openmethane/openmethane/pull/391))

### 🐛 Bug Fixes

- Fixed `docker run -it openmethane`, which exited at once instead of starting a shell. Ctrl-C now also stops commands run from that shell. ([#357](https://github.com/openmethane/openmethane/pull/357))
- Fixed `scripts/docker-e2e-monthly.sh`, which failed to copy the daily runs' outputs in locales and time zones where `date` couldn't read back the dates it printed. ([#359](https://github.com/openmethane/openmethane/pull/359))
- Fixed the check that observations were processed on the model's grid, which never took effect. 4D-Var and the CAMS bias correction now stop with an error naming the grid attributes that differ, including when one day's observation file in a monthly run is on another grid than the others. ([#375](https://github.com/openmethane/openmethane/pull/375))
- `scripts/manual_postproc.py -f` takes the multipliers file by path again; it always failed with `FileNotFoundError` because it passed an open text file to `netCDF4.Dataset`. ([#388](https://github.com/openmethane/openmethane/pull/388))

### 📚 Improved Documentation

- Updated the documentation to say that production now runs WRF from Open Methane, and that setup-wrf is archived. ([#343](https://github.com/openmethane/openmethane/pull/343))
- Moved running the tests, markers, test data bundles, regression fixtures and the WRF test data out of the development guide into a new [testing guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/testing.md). ([#354](https://github.com/openmethane/openmethane/pull/354))
- Described how Open Methane is tested in the [testing guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/testing.md#how-we-test): what the tests check and what they leave to the models' own maintainers, the kinds of test in the suite, and what a new test should do. ([#354](https://github.com/openmethane/openmethane/pull/354))
- Removed the step setting `PYTHONPATH` from the [local install guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/local-install.md), since the project is installed into the environment `uv sync` creates, and corrected how the [development guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/development.md) gets a shell in the container. ([#355](https://github.com/openmethane/openmethane/pull/355))
- Fixed the commands in the [testing guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/testing.md#running-the-tests) for running tests inside the container and from the host with `docker run`. They used `uv run`, which the image doesn't have, and named a test file that doesn't exist. ([#355](https://github.com/openmethane/openmethane/pull/355))
- Added the steps for making the `openmethane` test data from the daily and monthly workflows to the testing guide. See [Open Methane test data](https://github.com/openmethane/openmethane/blob/main/docs/guides/testing.md#open-methane-test-data). ([#359](https://github.com/openmethane/openmethane/pull/359))
- Explained what the CMAQ templates are for in [CMAQ preprocessing](https://github.com/openmethane/openmethane/blob/main/docs/reference/cmaq-preprocess.md#template-generation), and corrected the folder [Outputs](https://github.com/openmethane/openmethane/blob/main/docs/reference/outputs.md) gives for them, which is `TEMPLATE_DIR`. ([#374](https://github.com/openmethane/openmethane/pull/374))

### 🔧 Trivial/Internal Changes

- [#345](https://github.com/openmethane/openmethane/pull/345), [#347](https://github.com/openmethane/openmethane/pull/347), [#349](https://github.com/openmethane/openmethane/pull/349), [#350](https://github.com/openmethane/openmethane/pull/350), [#351](https://github.com/openmethane/openmethane/pull/351), [#355](https://github.com/openmethane/openmethane/pull/355), [#355](https://github.com/openmethane/openmethane/pull/355), [#356](https://github.com/openmethane/openmethane/pull/356), [#358](https://github.com/openmethane/openmethane/pull/358), [#359](https://github.com/openmethane/openmethane/pull/359), [#360](https://github.com/openmethane/openmethane/pull/360), [#361](https://github.com/openmethane/openmethane/pull/361), [#362](https://github.com/openmethane/openmethane/pull/362), [#364](https://github.com/openmethane/openmethane/pull/364), [#365](https://github.com/openmethane/openmethane/pull/365), [#369](https://github.com/openmethane/openmethane/pull/369), [#370](https://github.com/openmethane/openmethane/pull/370), [#371](https://github.com/openmethane/openmethane/pull/371), [#372](https://github.com/openmethane/openmethane/pull/372), [#373](https://github.com/openmethane/openmethane/pull/373), [#374](https://github.com/openmethane/openmethane/pull/374), [#376](https://github.com/openmethane/openmethane/pull/376), [#377](https://github.com/openmethane/openmethane/pull/377), [#378](https://github.com/openmethane/openmethane/pull/378), [#382](https://github.com/openmethane/openmethane/pull/382), [#385](https://github.com/openmethane/openmethane/pull/385), [#406](https://github.com/openmethane/openmethane/pull/406)


## openmethane v1.7.1 (2026-11-26)

### 🎉 Improvements

- Removed the C and C++ compilers and other build tools from the Docker image, which made it about 270 MB smaller. `make` is still installed. If you compiled code or unpacked `.bz2` or `.xz` files inside the image, install the tools you need on top of it. ([#342](https://github.com/openmethane/openmethane/pull/342))


## openmethane v1.7.0 (2026-11-26)

### ⚠️ Breaking Changes

- Changed `scripts/docker-e2e-daily.sh` to run WRF with the `wrf run` command from the `openmethane` image, rather than from setup-wrf's image ([#316](https://github.com/openmethane/openmethane/issues/316)).

  - `SETUP_WRF_IMAGE` has been removed. Set `OPENMETHANE_IMAGE` to choose the image WRF runs from; it needs a version that includes the `wrf` command.
  - WRF's geography data is no longer downloaded, since a WRF run doesn't read it. An existing `${DATA_ROOT}/geog` folder, about 33 GB, can be deleted.
  - FNL analyses are kept in `${DATA_ROOT}/fnl`, as before, and shared by every day.
  - `BUILD_LOCAL_DOCKER=true` no longer builds setup-wrf, so a setup-wrf checkout beside this repository is no longer needed.

  ([#338](https://github.com/openmethane/openmethane/pull/338))
- Changed the `openmethane` image to be built from `debian:trixie-slim`, with the CMAQ models and WRF and WPS installed from Debian packages, rather than built on the `ghcr.io/openmethane/cmaq-adjoint` image and copying WRF and WPS out of the `ghcr.io/openmethane/wrf` image ([#315](https://github.com/openmethane/openmethane/issues/315), [#331](https://github.com/openmethane/openmethane/issues/331)).

  - Previously the image inherited the models, their libraries and everything else in the `cmaq` and `cmaq-adjoint` images. Now `openmethane-cmaq` 1.1.0, `openmethane-cmaq-adjoint` 2.2.0 and `openmethane-wrf` 4.5.1-1 are installed from their GitHub releases, pinned by URL and checksum, and apt installs the libraries they declare. The image build fails if a model binary can't find a library.
  - The CMAQ-Adjoint version changed from 2.0.1 to 2.2.0. The CMAQ binaries (MCIP, ICON and BCON) and `ADJOINT_FWD` are unchanged. `ADJOINT_BWD` can now write the sensitivity to the lateral boundary conditions when `ADJ_LGRID_BC` is set, and does nothing different when it isn't.
  - The I/O API build tree (`/opt/lib`), the CMAQ sources, `wget`, and the `M3HOME`, `M3LIB`, `BIN_DIR`, `CMAQ_ADJOINT_VERSION` and `OPENMETHANE_CMAQ_VERSION` environment variables are no longer in the image. Open Methane doesn't use any of them. Anything built on the `openmethane` image that does must install or set them itself.

  Note: `dpkg-query -W 'openmethane-*'` in an image lists the model versions it contains.

  ([#340](https://github.com/openmethane/openmethane/pull/340))

### 🆕 Features

- Added the WRF and WPS programs to the openmethane image, ahead of running WRF from Open Methane ([#316](https://github.com/openmethane/openmethane/issues/316)). The image is about 290 MB larger. The build now fails if any WRF, WPS or CMAQ binary is missing a shared library. ([#334](https://github.com/openmethane/openmethane/pull/334))
- Added the `wrf` command, which runs the WRF weather model for Open Methane ([#316](https://github.com/openmethane/openmethane/issues/316)): it downloads the FNL analyses, runs WPS, real.exe and wrf.exe, averages each hour of output and publishes it in the layout CMAQ preprocessing reads. Its output is identical to setup-wrf's. Production still runs WRF from setup-wrf.

  The output is described in [WRF outputs](https://github.com/openmethane/openmethane/blob/main/docs/reference/wrf-outputs.md). ([#336](https://github.com/openmethane/openmethane/pull/336))

### 🐛 Bug Fixes

- Fixed `BUILD_LOCAL_DOCKER=true` in the workflow scripts, which built local images but then ran the published `stable` ones. It now runs the images it built, unless `OPENMETHANE_IMAGE` or `OPENMETHANE_PRIOR_IMAGE` is set. ([#338](https://github.com/openmethane/openmethane/pull/338))
- Fixed the workflow scripts and `make fetch-domains` saving an error page as the domain file when a domain wasn't published. They now stop with an error naming the domain and URL, and leave no file behind. ([#338](https://github.com/openmethane/openmethane/pull/338))

### 📚 Improved Documentation

- Added guidance on deciding whether a pull request needs review, and a review line at the top of the pull request template. ([#314](https://github.com/openmethane/openmethane/pull/314))
- Updated the documentation for running WRF from the `openmethane` image. The [custom domain guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/custom-domain.md) now describes the WRF geometry file a domain needs in this repository, and uses setup-wrf only to make a new domain's `geo_em.d01.nc` until the domain creation tool ([#298](https://github.com/openmethane/openmethane/issues/298)) is available. ([#338](https://github.com/openmethane/openmethane/pull/338))
- Documented how the models get into the image ([architecture](https://github.com/openmethane/openmethane/blob/main/docs/reference/architecture.md#how-the-models-get-into-the-image)), and how to build an image with an unmerged CMAQ, CMAQ-Adjoint or WRF change ([development guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/development.md#testing-an-unmerged-model-change)). The [local install guide](https://github.com/openmethane/openmethane/blob/main/docs/guides/local-install.md) now takes the CMAQ, WRF and WPS binaries from the release packages instead of the `cmaq-adjoint` image, links to the models' build documents, and says Debian trixie instead of bookworm. ([#340](https://github.com/openmethane/openmethane/pull/340))

### 🔧 Trivial/Internal Changes

- [#332](https://github.com/openmethane/openmethane/pull/332), [#333](https://github.com/openmethane/openmethane/pull/333), [#335](https://github.com/openmethane/openmethane/pull/335)


## openmethane v1.6.1 (2026-10-28)

### ⚠️ Breaking Changes

- EAC4 is now downloaded only over the domain, so `CAMS_PRODUCT=eac4` needs
  `DOMAIN_FILE`, as the default product, the inversion, already did. ([#279](https://github.com/openmethane/openmethane/pull/279))

### 🆕 Features

- Added the CAMS greenhouse gas forecasts as a source of boundary and initial
  conditions, selected with `CAMS_PRODUCT=forecasts`. They assimilate TROPOMI,
  GOSAT and IASI and are available from March 2024, so they cover dates after
  the end of the CAMS inversion's release (2025-12-31 for v25r1). The product is
  never chosen automatically: runs from 2026-01-01 must set it explicitly. ([#279](https://github.com/openmethane/openmethane/pull/279))
- Added a Kobayashi decomposition of chisq to the log line printed on each forward run. The squared bias (`sb`), squared difference of standard deviations (`sdsd`) and lack of correlation (`lcs`) are computed on uncertainty-weighted observations, so they sum to `chisq`. The signed `bias` is still printed. ([#281](https://github.com/openmethane/openmethane/pull/281))
- Added `gradient_iter{NNNN}.ncf` to the inversion archive, holding the gradient of the cost function at each iteration, and `gradient_iter0000.ncf` holding the gradient at the prior. See [outputs](https://github.com/openmethane/openmethane/blob/main/docs/reference/outputs.md#gradient_iternnnnncf) for how to interpret it. ([#281](https://github.com/openmethane/openmethane/pull/281))

### 🎉 Improvements

- Sped up the search for the nearest CAMS cell to each CMAQ cell, which took
  about 21 minutes per date on `aust10km` with EAC4, by using a KD-tree. It now
  runs only for the first date, whose ICON is the only file that uses it. ([#279](https://github.com/openmethane/openmethane/pull/279))
- EAC4 is now cut to the domain on the ADS and fetched with parallel range
  requests, like the forecasts. A day over `aust10km` shrinks from 54 MB to
  4.1 MB, and ICON and BCON are unchanged. ([#279](https://github.com/openmethane/openmethane/pull/279))
- CAMS files are cut to the domain, so the default `CAMS_FILE` now includes
  `DOMAIN_NAME` and `DOMAIN_VERSION`, and a file cut for another domain is never
  reused. ([#279](https://github.com/openmethane/openmethane/pull/279))

### 🐛 Bug Fixes

- The image no longer trusts the CA roots involved in the October 2026 eMudhra key compromise (`emSign ECC Root CA - G3`, `AAA Certificate Services`): certifi was bumped to 2026.10.23 and boto3/botocore to 1.43.121, and `ca-certificates` is now reinstalled on every code change so builds pick up the current trust store. ([#287](https://github.com/openmethane/openmethane/pull/287))


## openmethane v1.6.0 (2026-10-20)

### ⚠️ Breaking Changes

- Removed `scripts/cmaq_preprocess/upload-domains.py` and the `sync-domains-from-cf`
  make target, which mirrored domain files to a CloudFlare R2 bucket. Domain files
  are served from the public data store at
  `https://openmethane.s3.amazonaws.com/domains/`, which `make fetch-domains` and the
  end-to-end scripts already use. Publishing a domain is now a manual upload, described
  in [Creating a custom domain](https://github.com/openmethane/openmethane/blob/main/docs/guides/custom-domain.md#using-your-domain).

  The `awscli` development dependency went with them, since nothing in the project
  shells out to the `aws` CLI any more. The manual upload above needs an `aws` CLI
  installed separately. ([#246](https://github.com/openmethane/openmethane/pull/246))
- The minimum vertical eddy diffusivity CMAQ applies is now read from the
  `CMAQ_KZMIN` environment variable, and **its default has changed from off to
  on**. Previously it was hard-coded off, which floored the diffusivity at
  1.0 m²/s at every level; it now defaults to CMAQ's own setting, a floor of
  0.01 m²/s away from urban cells. Measured over June 2024 on `aust10km`, the new
  default gives a 1.4% smaller box-mean misfit against TROPOMI and a monthly-mean
  emissions-to-column response 90 km narrower at the surface layer. Concentrations
  and posterior emissions will differ from runs made before this change; set
  `CMAQ_KZMIN=false` to reproduce the old behaviour. See
  [Vertical mixing](https://github.com/openmethane/openmethane/blob/main/docs/reference/parameters.md#vertical-mixing). ([#267](https://github.com/openmethane/openmethane/pull/267))
- Changed fourdvar to write each run to its own archive directory instead of `archive/<EXPERIMENT>`.

  - Previously, a run wrote to `archive/<EXPERIMENT>` and a re-run wrote to
    `archive/<EXPERIMENT>_vsn<N>`, so the location of the latest result depended on how
    many runs had come before it.
  - Now, every run writes to `archive/<EXPERIMENT>-<YYYYMMDD>-<HHMMSS>` (UTC start time),
    and earlier runs are never moved or overwritten.
  - Anything reading from `archive/<EXPERIMENT>` or `archive/<EXPERIMENT>_vsn<N>` will find
    only older runs, or nothing, and must be updated.
  - The `overwrite` and `extension` archive settings were removed.

  Note: `archive/<EXPERIMENT>-latest` is a relative symlink to the most recent run. Tools
  which follow symlinks, such as `aws s3 sync` and `cp -r`, will copy that run twice unless
  the link is excluded. See the
  [output layout](https://github.com/openmethane/openmethane/blob/main/docs/reference/outputs.md#output-layout).

  ([#270](https://github.com/openmethane/openmethane/pull/270))
- Changed the EAC4 boundary and initial conditions to interpolate in log-pressure
  onto each CMAQ column's own layer pressures, in place of the nearest pressure
  level taken from a single corner cell of the domain. On the test data this moves
  the layer means by under 1 ppb, except in the top layer, which moves by about
  32 ppb. ([#271](https://github.com/openmethane/openmethane/pull/271))
- Changed the default CAMS product for boundary and initial conditions from EAC4
  to the CAMS greenhouse gas inversion. Set `CAMS_PRODUCT=eac4` to keep the
  previous behaviour. The inversion needs about 2.2 GB of temporary disk per
  month of the run, and only covers dates up to the end of its latest release.
  `CAMS_FILE` is now optional and defaults to a name that includes the product
  and, for the inversion, its release, so an existing EAC4 file is never reused
  as the inversion. ([#271](https://github.com/openmethane/openmethane/pull/271))
- Made the CAMS to CMAQ interpolation fail with an error when the CAMS file does
  not cover the dates of the run. EAC4 files previously fell back to the nearest
  time with a warning. ([#271](https://github.com/openmethane/openmethane/pull/271))
- Lowered the default `--swir-aod-cutoff` in `tropomi_methane_preprocess.py`
  from 0.13 to 0.07, removing more soundings that are biased low by aerosol
  ([#249](https://github.com/openmethane/openmethane/issues/249)). Pass
  `--swir-aod-cutoff 0.13` to keep the previous behaviour. See
  [Observation filters](https://github.com/openmethane/openmethane/blob/main/docs/reference/tropomi.md#observation-filters).

  Note: daily workflows that have already run keep the old cutoff, and must be
  re-run to use the new value. ([#280](https://github.com/openmethane/openmethane/pull/280))

### 🆕 Features

- Added the CAMS greenhouse gas inversion as a source of boundary and initial
  conditions, selected with `CAMS_PRODUCT=inversion`. EAC4, the default, does not
  assimilate methane and has a surface-heavy profile and a flat near-surface
  north-south gradient over Australia that the bias correction cannot remove. The
  inversion is downloaded with parallel range requests and cut to the domain, and
  its release is recorded in the ICON and BCON files. ([#271](https://github.com/openmethane/openmethane/pull/271))

### 🎉 Improvements

- Measure the CAMS bias correction with a single forward run instead of
  differencing an ICON-only surrogate against a zero-emissions run. The surrogate
  pushed one time-invariant field through each sounding's column operator, so it
  carried no transport, no vertical mixing and no time evolution, and the old
  decomposition overcorrected by however far it fell short of the forward run.
  The correction is now the mean observed column minus the mean simulated column
  over every sounding, and it costs one forward run per month rather than two. ([#254](https://github.com/openmethane/openmethane/pull/254))
- Weight each TROPOMI retrieval layer by its share of the retrieval's dry-air
  column in the observation operator, as the S5P CH4 product user manual
  prescribes, rather than by its pressure thickness. Water vapour and the fall in
  gravity with altitude put slightly more dry air in the upper layers than an
  equal pressure split allows, so the old weights put simulated columns over
  Australia around 0.2-0.3 ppb high. Observation files must be regenerated;
  `OBS_OPERATOR_VERSION` is bumped to 4 so that stale files are flagged on load. ([#274](https://github.com/openmethane/openmethane/pull/274))

### 🐛 Bug Fixes

- Fixed `create_alerts` and `create_alerts_baseline` crashing on a day with no
  TROPOMI observations (e.g. an instrument outage), producing a valid all-nan
  `alerts.nc` for the day, or a correctly dated baseline that ignores the
  outage day, instead. ([#264](https://github.com/openmethane/openmethane/pull/264))

### 🔧 Trivial/Internal Changes

- [#243](https://github.com/openmethane/openmethane/pull/243), [#257](https://github.com/openmethane/openmethane/pull/257), [#275](https://github.com/openmethane/openmethane/pull/275)


## openmethane v1.5.0 (2026-09-14)

### 🗑️ Deprecations

- Moved the NCI (Gadi) job scripts and example configuration into `examples/nci`, where they are
  provided as-is and are no longer officially supported. The default `TARGET` is now `docker`
  instead of `nci`, and the `.env.nci`, `.env.nci-nsw` and `.env.nci-test` files must be copied
  from `examples/nci` to the repository root to be used. See `examples/nci/README.md` for details. ([#201](https://github.com/openmethane/openmethane/pull/201))

### 🆕 Features

- CMAQ MP ranks can now be specified as a single number with the `NUM_PROC_TOTAL`
  env var, as an alternative to setting `NUM_PROC_COLS` and `NUM_PROC_ROWS`.
  `NUM_PROC_TOTAL` is treated as a maximum number of desired cores, and is used
  to calculate an optimal `NUM_PROC_COLS` and `NUM_PROC_ROWS` decomposition based
  on the size of the domain. ([#235](https://github.com/openmethane/openmethane/pull/235))
- Added `MPI_EXTRA_ARGS`, passed through to `mpirun` ahead of the CMAQ executable,
  so ranks can be bound to cores with `MPI_EXTRA_ARGS="-bind-to core"`. Binding
  stays off by default; `docs/reference/performance.md` covers when it helps. ([#241](https://github.com/openmethane/openmethane/pull/241))

### 🎉 Improvements

- Stop the bias correction writing adjoint checkpoints nothing reads ([#234](https://github.com/openmethane/openmethane/pull/234))
- The Docker image temporarily starts through a debugging entrypoint,
  `scripts/docker-entrypoint-debug.sh`, which logs resource metrics. Set `OM_METRICS=0` to turn the
  logging off. ([#235](https://github.com/openmethane/openmethane/pull/235))

### 📚 Improved Documentation

- Removed the warnings that building the `openmethane` Docker image needs access to a private
  CMAQ-Adjoint base image, which has since been made public, and documented copying the compiled
  binaries out of that image as an alternative to building them for a local install. ([#205](https://github.com/openmethane/openmethane/pull/205))
- Restructured the documentation around running Open Methane rather than developing it.
  `README.md` is now a short project description with signposting, and `docs/` is split into
  task-oriented guides (`docs/guides/`) and look-up reference (`docs/reference/`), indexed by
  `docs/README.md`. Added a quickstart for running the published Docker images, a guide to
  running your own domain and time period, a guide to installing locally without Docker, and
  references for configuration, scripts, outputs and the inversion architecture. The convergence notes moved to `docs/reference/assessing-convergence.md`. Corrected the
  parameter reference, which was missing around half of the supported environment variables and
  listed several that no longer exist. ([#205](https://github.com/openmethane/openmethane/pull/205))
- Added a performance and hardware reference (`docs/reference/performance.md`). ([#235](https://github.com/openmethane/openmethane/pull/235))


## openmethane v1.4.0 (2026-09-11)

### 🎉 Improvements

- Add fallback TROPOMI granule fetch from authenticated CDSE data store when a granule in the MEEO S3 mirror is empty or does not match its expected size ([#228](https://github.com/openmethane/openmethane/pull/228))
- adding documentation of convergence criteria ([#233](https://github.com/openmethane/openmethane/pull/233))
- adding analysis functions for openmethane, especially local enhancements ([#239](https://github.com/openmethane/openmethane/pull/239))

### 🐛 Bug Fixes

- The daily workflow no longer fails when TROPOMI has no data for the day (e.g. an instrument outage). A metadata-only observation file is produced instead, so WRF, prior and simulated observation outputs are still generated. ([#227](https://github.com/openmethane/openmethane/pull/227))
- Use offset_term from observations in bias_correct ([#231](https://github.com/openmethane/openmethane/pull/231))
- Fill the column above CMAQ's top from the retrieval prior rather than from CMAQ's topmost layer, so the simulated column no longer depends on the one layer CMAQ cannot hold. Observation files must be regenerated; `OBS_OPERATOR_VERSION` is bumped to 3 so that stale files are flagged on load. ([#238](https://github.com/openmethane/openmethane/pull/238))


## openmethane v1.3.0 (2026-09-03)

### ⚠️ Breaking Changes

- Update Dockerfile to use base image based on openmethane/CMAQ

  If using the Dockerfile, no manual changes should be necessary. If running
  locally or in an environment that doesn't support docker, CMAQ will need
  to be provided in such a way that all CMAQ tools (MCIP, BCON, ICON) are built
  into a single location, specified in CMAQ_BIN.

  See https://github.com/openmethane/CMAQ Dockerfile for an example of how to
  configure and build CMAQ binaries into a single location like /opt/cmaq/bin. ([#190](https://github.com/openmethane/openmethane/pull/190))
- Fetch TropOMI methane data from the public `meeo-s5p` S3 bucket instead of the
  NASA GES DISC subsetting API, which no longer performs spatial cropping.

  The bucket is anonymously readable, so `EARTHDATA_USERNAME` and
  `EARTHDATA_PASSWORD` are no longer needed and have been removed from
  the project.

  Granules are now downloaded whole rather than cropped to the bounding box,
  and `tropomi_methane_preprocess.py` drops out-of-domain observations
  as it already did.

  This changes retrieved methane values for small domains. `destripe_smoothing`
  estimates the stripe pattern from a median over +/-100 scanlines along track, so
  only pixels within 100 scanlines of a crop boundary can change; pixels further
  in are unaffected. The practical effect is that there is no change to processed
  observations in the `aust10km` domain where the boundaries fall over ocean.
  For a domain shorter than 200 scanlines, such as `au-test`, every pixel is
  within the band and values shift by of order the single-pixel precision. The
  `destripe_smoothing` was actually intended for whole granules, so the new
  values are the more correct ones.

  Take the area to fetch TropOMI data for from the domain definition file named by
  the `DOMAIN_FILE` environment variable, as `scripts/alerts/alerts_baseline.py`
  already does, rather than from a bounding box in `config/obs_preprocess/`. ([#209](https://github.com/openmethane/openmethane/pull/209))
- Fetched TROPOMI files now go directly into the specified output directory with
  no nested directories, instead of into a subdirectory named after the period
  and bounding box, since whole granules are now fetched.

  The output directory is no longer emptied before a fetch, which could have
  deleted the contents of a directory chosen by the caller. Granules already
  present are skipped instead, so a rerun after a failure only fetches what is
  missing. This is possible because S3 fetches write files to a temp location and
  only move them to the destination when they're complete, so incomplete fetches
  will never appear in the output folder. ([#209](https://github.com/openmethane/openmethane/pull/209))
- The `fetch_tropomi` script now uses the bounding box of the domain for its
  search constraint instead of generic bounds in `config/obs_preprocess/config.json`.
  Domain path should be specified in the `DOMAIN_FILE` environment variable.
  Config files in `config/obs_preprocess` are no longer needed and are removed. ([#209](https://github.com/openmethane/openmethane/pull/209))
- Commands in the docker container now run as `app` user (uid: 1000, gid: 1000) ([#213](https://github.com/openmethane/openmethane/pull/213))
- Required python version is now 3.12. Realistically everything still works with 3.10 and 3.11, but the project will only officially support newer versions moving forward. ([#213](https://github.com/openmethane/openmethane/pull/213))
- Project is moved from `/opt/project` to `/app` in the docker image, to ensure no downstream breakage:
  - data directory should now be mounted under `/app/data`
  - external references to `/opt/project` should be replaced with `/app`

  ([#214](https://github.com/openmethane/openmethane/pull/214))
- Apply the TropOMI column averaging kernel when simulating observations. ([#222](https://github.com/openmethane/openmethane/pull/222))

### 🎉 Improvements

- Replace templated run scripts with environment variables ([#191](https://github.com/openmethane/openmethane/pull/191))
- Change default output folder to "archive/openmethane" from "archive_Pert/202207_test" ([#195](https://github.com/openmethane/openmethane/pull/195))
- Official docker images from GitHub Container Registry are now the default for
  `docker-e2e-daily.sh` and `docker-e2e-monthly.sh` scripts. The scripts can be
  configured to build and use local images (the previous behaviour) with:
  ```shell
  OPENMETHANE_IMAGE=openmethane OPENMETHANE_PRIOR_IMAGE=openmethane-prior \
    SETUP_WRF_IMAGE=setup-wrf BUILD_LOCAL_DOCKER=true \
    scripts/docker-e2e-daily.sh
  ``` ([#197](https://github.com/openmethane/openmethane/pull/197))
- Move alerts-baseline and create-alerts out of docker-e2e scripts into their own workflows. Resolves #202. ([#206](https://github.com/openmethane/openmethane/pull/206))
- Sped up the alerts baseline by two to three orders of magnitude. Observations
  are now indexed spatially instead of being scanned once per grid cell, and
  `NCPUS` spreads the work over days rather than over grid cells, where it was
  previously sending hundreds of gigabytes between processes and made the run
  slower than using a single core. A month of `aust10km` inputs takes minutes
  rather than hours. ([#217](https://github.com/openmethane/openmethane/pull/217))
- Store the TropOMI column mixing ratio precision with each observation, and build
  the observation uncertainty from it as
  `sqrt(model_uncertainty**2 + (2 * ch4_column_precision)**2)`. The model term
  covers everything that is not retrieval noise, defaults to 10 ppb and is set by
  the new `OPENMETHANE_MODEL_UNCERTAINTY` environment variable, replacing the
  hard-coded 20 ppb. This reweights every observation in the cost function. ([#222](https://github.com/openmethane/openmethane/pull/222))

### 🐛 Bug Fixes

- Fix "patch" version bump adding an extra increment during release ([#193](https://github.com/openmethane/openmethane/pull/193))
- generalised test_grad_cmaq.py and matched sensitivity units to CMAQ-Adjoint-2.0.0 ([#215](https://github.com/openmethane/openmethane/pull/215))
- `alerts_baseline` now fails with a clear error when `ALERTS_BASELINE_DIRS` is
  unset or matches no directories, instead of failing later with a confusing
  error. ([#217](https://github.com/openmethane/openmethane/pull/217))
- fix emission sensitivity units to match new CMAQ ([#219](https://github.com/openmethane/openmethane/pull/219))


## openmethane v1.2.0 (2026-01-28)

### ⚠️ Breaking Changes

- Archive scripts (`scripts/archive.py`, `scripts/load_from_archive.py`), which
  are specific to Open Methane production infrastructure, have been removed and
  are now part of the om-infra repo. ([#184](https://github.com/openmethane/openmethane/pull/184))
- Move sub-packages in src/ into top-level "openmethane" package ([#185](https://github.com/openmethane/openmethane/pull/185))
- Replace poetry with uv for tool and dependency management ([#185](https://github.com/openmethane/openmethane/pull/185))

### 🐛 Bug Fixes

- Fix docker-e2e-daily and docker-e2e-monthly using incorrect prior env vars ([#188](https://github.com/openmethane/openmethane/pull/188))


## openmethane v1.1.1 (2025-10-06)

### 🎉 Improvements

- Allow manual_postproc.py to be configured via environment variables ([#178](https://github.com/openmethane/openmethane/pull/178))


## openmethane v1.1.0 (2025-08-31)

### 🎉 Improvements

- Fetch domain file in load_from_archive.py for daily workflow ([#176](https://github.com/openmethane/openmethane/pull/176))


## openmethane v1.0.0 (2025-08-25)

### ⚠️ Breaking Changes

- Default output filenames have changed to use - instead of _, including:
  - posterior_emissions.nc to posterior-emissions.nc
  - posterior_multipliers.nc to posterior-multipliers.nc
  - alerts_baseline.nc to alerts-baseline.nc

  ([#170](https://github.com/openmethane/openmethane/pull/170))

### 🎉 Improvements

- Update archive scripts to support new 'baseline' workflow ([#156](https://github.com/openmethane/openmethane/pull/156))
- Adding archiving of first-guess simulation of observations ([#158](https://github.com/openmethane/openmethane/pull/158))
- Support new openmethane-prior output format ([#168](https://github.com/openmethane/openmethane/pull/168))
- Fix errors and inconsistencies in CF attributes and variables:
  - replace integer grid cell coordinates in `x` and `y` with grid projection coordinates
  - remove `lat_bounds` and `lon_bounds` from output in favour of `x_bounds` and `y_bounds`
  - fix and add required CF attributes such as `history` and `Conventions`

  ([#168](https://github.com/openmethane/openmethane/pull/168))
- Add prior sector estimates to posterior output file ([#169](https://github.com/openmethane/openmethane/pull/169))
- Update openmethane to support new domain format ([#173](https://github.com/openmethane/openmethane/pull/173))
- Remove create_prior_domain script which has moved to openmethane-prior ([#173](https://github.com/openmethane/openmethane/pull/173))

### 🐛 Bug Fixes

- setting non-neg emissions and configuring via environment ([#157](https://github.com/openmethane/openmethane/pull/157))
- Fix typo in `do_ICs` fork of `interpolate_from_cams_to_cmaq_grid` ([#165](https://github.com/openmethane/openmethane/pull/165))

### 🔧 Trivial/Internal Changes

- [#175](https://github.com/openmethane/openmethane/pull/175)


## openmethane v0.9.5 (2025-03-13)

### 🐛 Bug Fixes

- Fix archive.py store path when run after a workflow failure ([#155](https://github.com/openmethane/openmethane/pull/155))


## openmethane v0.9.4 (2025-03-10)

### 🐛 Bug Fixes

- Skip tropomi files with no `methane_mixing_ratio_bias_corrected` data ([#154](https://github.com/openmethane/openmethane/pull/154))


## openmethane v0.9.3 (2025-03-06)

### 🐛 Bug Fixes

- Fix `long_name` attributes on CH4 and prior_CH4 variables in results file ([#152](https://github.com/openmethane/openmethane/pull/152))


## openmethane v0.9.2 (2025-03-04)

### 🔧 Trivial/Internal Changes

- [#151](https://github.com/openmethane/openmethane/pull/151)


## openmethane v0.9.1 (2025-03-04)

### 🎉 Improvements

- Upload alerts to public data store when daily run is successful ([#150](https://github.com/openmethane/openmethane/pull/150))


## openmethane v0.9.0 (2025-02-27)

### 🎉 Improvements

- Add ability to filter out observations where albedo was below a threshold ([#147](https://github.com/openmethane/openmethane/pull/147))
- Adding SWIR aod filter and storing SWIR aod in obs output ([#148](https://github.com/openmethane/openmethane/pull/148))


## openmethane v0.8.9 (2025-02-26)

### 🐛 Bug Fixes

- Fix multiple threads reading METCRO2D file simultaneously ([#146](https://github.com/openmethane/openmethane/pull/146))

### 🔧 Trivial/Internal Changes

- [#145](https://github.com/openmethane/openmethane/pull/145)


## openmethane v0.8.8 (2025-02-20)

### 🎉 Improvements

- Add common logging module which can be controlled via environment vars ([#139](https://github.com/openmethane/openmethane/pull/139))
- Update alerts baseline file format to follow CF conventions ([#142](https://github.com/openmethane/openmethane/pull/142))

### 🐛 Bug Fixes

- fixing indexing error ([#143](https://github.com/openmethane/openmethane/pull/143))
- Fix alerts baseline creation being dependent on uncertain x, y coordinates ([#144](https://github.com/openmethane/openmethane/pull/144))


## openmethane v0.8.7 (2025-02-18)

### 🎉 Improvements

- calculating alerts with new baseline methodology ([#141](https://github.com/openmethane/openmethane/pull/141))


## openmethane v0.8.6 (2025-02-17)

### 🐛 Bug Fixes

- Fix alerts baseline not handling NaN values ([#140](https://github.com/openmethane/openmethane/pull/140))


## openmethane v0.8.5 (2025-02-13)

### 🎉 Improvements

- Update create_alerts output to follow CF Conventions ([#138](https://github.com/openmethane/openmethane/pull/138))


## openmethane v0.8.4 (2025-02-12)

### 🐛 Bug Fixes

- Fix incorrect s3 path if TARGET_BUCKET doesn't contain a trailing slash ([#137](https://github.com/openmethane/openmethane/pull/137))


## openmethane v0.8.3 (2025-02-12)

### 🎉 Improvements

- Add logging to alerts scripts ([#136](https://github.com/openmethane/openmethane/pull/136))


## openmethane v0.8.2 (2025-02-11)

### 🐛 Bug Fixes

- Fix incorrect paths in _s3_object_fetch calls (41af1e3)

## openmethane v0.8.1 (2025-02-11)

### 🐛 Bug Fixes

- Make `ALERTS_BASELINE_REMOTE` env optional in `load_from_archive.py` (e04bb95)

## openmethane v0.8.0 (2025-02-11)

### 🆕 Features

- Add methane alerts baseline and detection ([#131](https://github.com/openmethane/openmethane/pull/131))

### 🐛 Bug Fixes

- Fix failing tests due to xarray-datatree ([#135](https://github.com/openmethane/openmethane/pull/135))

## openmethane v0.7.1 (2025-02-02)

### 🐛 Bug Fixes

- Fix bug in cmaq_preprocess when mcip folder is loaded from archive without wrf folder ([#130](https://github.com/openmethane/openmethane/pull/130))


## openmethane v0.7.0 (2025-01-29)

### 🎉 Improvements

- Add "daily" sync type to sync a single daily folder during daily reprocessing ([#120](https://github.com/openmethane/openmethane/pull/120))
- Improving bias correction ([#129](https://github.com/openmethane/openmethane/pull/129))


## openmethane v0.6.6 (2025-01-15)

### 🎉 Improvements

- More updates to debug output and logging when running cmaq ([#124](https://github.com/openmethane/openmethane/pull/124))


## openmethane v0.6.5 (2025-01-13)

### 🎉 Improvements

- Collect more debug output and logging in cmaq_preprocess ([#123](https://github.com/openmethane/openmethane/pull/123))


## openmethane v0.6.4 (2025-01-13)

### 🐛 Bug Fixes

- Revert bwd wipeout change in cmaq_preprocess ([#122](https://github.com/openmethane/openmethane/pull/122))


## openmethane v0.6.3 (2025-01-08)

No significant changes.


## openmethane v0.6.2 (2025-01-08)

### 🐛 Bug Fixes

- Fix OPENMETHANE_VERSION being incorrectly populated in container images ([#119](https://github.com/openmethane/openmethane/pull/119))


## openmethane v0.6.1 (2025-01-08)

### 🐛 Bug Fixes

- Fix GitHub Actions script to support dash shell syntax ([#118](https://github.com/openmethane/openmethane/pull/118))


## openmethane v0.6.0 (2025-01-08)

### 🎉 Improvements

- Make OPENMETHANE_VERSION environment variable available inside the container ([#108](https://github.com/openmethane/openmethane/pull/108))
- Set top of model domain to top pressure level. Removes impact of
  unmodelled top of atmosphere on observation operator. Resolves #111. ([#112](https://github.com/openmethane/openmethane/pull/112))
- Add scripts for running dockerised workflows locally ([#113](https://github.com/openmethane/openmethane/pull/113))
- Add post-processing integration test ([#115](https://github.com/openmethane/openmethane/pull/115))
- Adding regional bias correction ([#116](https://github.com/openmethane/openmethane/pull/116))
- Improve monthly results format to adopt more of CF Conventions and make the file plottable in panoply ([#117](https://github.com/openmethane/openmethane/pull/117))


## openmethane v0.5.3 (2024-11-21)

### 🐛 Bug Fixes

- Fix release images failing docker push because they have no valid tags ([#109](https://github.com/openmethane/openmethane/pull/109))


## openmethane v0.5.2 (2024-11-21)

### 🐛 Bug Fixes

- Fix docker build to only push stable image tags when container tests pass.

### 🎉 Improvements

- Combine bump and release workflows into a simplified release process.
- Update container tagging strategy for latest and stable tags ([#103](https://github.com/openmethane/openmethane/pull/103)).

### 🔧 Trivial/Internal Changes

- Small changes to GHA workflows to bring them inline with improvements made in other repos.


## openmethane v0.5.1 (2024-11-19)

### 🐛 Bug Fixes

- Update ADS API URLs from ads-beta to new production domain ads.atmosphere.copernicus.eu in CI/CD.


## openmethane v0.5.0 (2024-11-19)

### ⚠️ Breaking Changes

- `fetch_tropomi_data` now fails if any network requests fail.
  This is more robust than the previous behavior, which would silently ignore any failed requests leading
  to an incomplete or missing observational dataset. ([#89](https://github.com/openmethane/openmethane/pull/89))

### 🆕 Features

- Add retry behaviour when fetching tropomi data
- Add `CHK_PATH` environment variable for defining the location of checkpoint files in CMAQ. ([#89](https://github.com/openmethane/openmethane/pull/89))

### 🎉 Improvements

- Enhanced the verbosity of the minimiser to provide more information about the minimisation process. ([#84](https://github.com/openmethane/openmethane/pull/84))
- Be more specific about the expected MCIP filename when running cmaq_preprocess ([#91](https://github.com/openmethane/openmethane/pull/91))
- Add option to not recalculate the initial/boundary conditions during the CMAQ preprocessing step. ([#93](https://github.com/openmethane/openmethane/pull/93))
- Automatically clean up the directory specified via the `CHK_PATH` environment variable when running via docker.
  This `CHK_PATH` directory is a scratch directory that is used to store temporary files. ([#98](https://github.com/openmethane/openmethane/pull/98))

### 🐛 Bug Fixes

- Correct issue with multi-day monthly bias correction ([#83](https://github.com/openmethane/openmethane/pull/83))
- Correct an error in the calculation of the chi-squared value on each cost-function evaluation. ([#84](https://github.com/openmethane/openmethane/pull/84))
- The checkpoint directory is automatically created which running the model ([#94](https://github.com/openmethane/openmethane/pull/94))
- Handle archiving log streams that are no longer available ([#97](https://github.com/openmethane/openmethane/pull/97))


## openmethane v0.4.1 (2024-09-23)

### 🆕 Features

- Adds configuration for running the `aust-nsw` domain on Gadi
  using the results from an existing daily run. ([#79](https://github.com/openmethane/openmethane/pull/79))

### 🎉 Improvements

- add calculation of posterior emissions for front end ([#71](https://github.com/openmethane/openmethane/pull/71))


## openmethane v0.4.0 (2024-09-23)

### ⚠️ Breaking Changes

- Move `scripts/cmaq_preprocess/upload-domains.py` from Bash to Python ([#48](https://github.com/openmethane/openmethane/pull/48))

### 🆕 Features

- Add archive script to copy the results fo the daily and monthly AWS workflows to S3

  This script is used to archive the daily and monthly outputs to AWS S3, in the case of both a successful
  run and a failure. The failed runs will use a prefix of `/failed/$DOMAIN_NAME/$EXECUTION_ID`,
  while the daily and monthly results are stored in `/results/$DOMAIN_NAME/daily/$YEAR/$MONTH/$DAY` and
  `/results/$DOMAIN_NAME/monthly/$YEAR/$MONTH`, respectively.

  These data can then be fetched from S3 and used for any local analysis or postmortems. ([#47](https://github.com/openmethane/openmethane/pull/47))
- Add script which loads previous results of daily runs for the monthly run. ([#52](https://github.com/openmethane/openmethane/pull/52))
- Move `scripts/archive.py` from Bash to Python, add more error handling, make it runnable when started from
  EventBridge. ([#53](https://github.com/openmethane/openmethane/pull/53))
- Support loading observations from multiple input files using a glob.

  Adds new environment parameter, `TEMPLATE_DIR`, to set the directory containing the CMAQ template files
  and `OBS_FILE_GLOB` to enable override the path of the input observation file/s. ([#55](https://github.com/openmethane/openmethane/pull/55))

### 🎉 Improvements

- Removed a duplicate global entry for the start/end date of a simulation
  and unified how parameters are named throughout `fourdvar`. ([#54](https://github.com/openmethane/openmethane/pull/54))
- Load previous MCIP data when loading from the archive.
- Added support for using fourdvar date identifiers in the CMAQ preprocessing directories.
- Removed an ununsed `diurnal` parameter from `fourdvar`. ([#57](https://github.com/openmethane/openmethane/pull/57))
- Log chi squared and bias values during the cost function execution ([#59](https://github.com/openmethane/openmethane/pull/59))
- Don't clean up data for failed runs to make runs easily restartable ([#60](https://github.com/openmethane/openmethane/pull/60))
- Added bias correction step for CAMS data.

  Fixes shock caused by discontinuity between CAMS free-running model
  and TROPOMI data. 
  the bias_correct_cams script should be included in the monthly
  workflow. It probably isn't necessary for the daily workflow provided
  we use local enhancement as our alerts algorithm. ([#63](https://github.com/openmethane/openmethane/pull/63))
- Added CMAQ gradient test

  This addes a test for the CMAQ adjoint using a simple cost function of
  the sum of squares of model concentrations. the test uses the same
  logic as test_grad_finite_diff but is limited to the steps between
  model input and model output, i.e tests a shorter loop. Provided the
  run_model and run_adjoint are numerical no-ops this *should* be a
  direct test of the cmaq adjoint. ([#67](https://github.com/openmethane/openmethane/pull/67))
- Print logs to stdout when CMAQ fails. ([#68](https://github.com/openmethane/openmethane/pull/68))
- Added destriping function for TROPOMI data ([#72](https://github.com/openmethane/openmethane/pull/72))

### 🐛 Bug Fixes

- Update the prior file location for the docker target ([#46](https://github.com/openmethane/openmethane/pull/46))
- Update `scripts/load_from_archive.py` to use an inclusive end date
  which is a convention used throughout this project. ([#56](https://github.com/openmethane/openmethane/pull/56))

### 📚 Improved Documentation

- Updated the diagrams for the `daily` workflow and added the `monthly` workflow. ([#58](https://github.com/openmethane/openmethane/pull/58))

### 🔧 Trivial/Internal Changes

- [#64](https://github.com/openmethane/openmethane/pull/64), [#66](https://github.com/openmethane/openmethane/pull/66), [#68](https://github.com/openmethane/openmethane/pull/68), [#69](https://github.com/openmethane/openmethane/pull/69), [#73](https://github.com/openmethane/openmethane/pull/73), [#74](https://github.com/openmethane/openmethane/pull/74)


# ## openmethane v0.3.1 (2024-08-07)

No significant changes.


# ## openmethane v0.3.0 (2024-08-07)

### ⚠️ Breaking Changes

- Merge `sat_data` and `obs_preprocess` script directories. ([#33](https://github.com/openmethane/openmethane/pull/33))
- Moves to use a common set of environment variables throughout the repository. 
  This removes the cmaq_preprocess json files in preference to a .env file. 
  The `TARGET` environment variable is used to load the appropriate environment variable still.

  `setup_for_cmaq` now processes a single domain at a time which simplifies the whole process. 
  Running nested domains would likely require other changes throughout the codebase. 
  We now have a clean slate to add that feature if it was needed. ([#42](https://github.com/openmethane/openmethane/pull/42))
- Migrates to use the `wrf` directory for the WRF outputs and domains. ([#45](https://github.com/openmethane/openmethane/pull/45))

### 🆕 Features

- Move prior domain generation to this repository from openmethane-prior.

  Adds scripts to upload the prior domains to the CloudFlare R2 bucket (requires credentials).
  The domains are uploaded with the naming convention of domains/{name}/{version}/prior_domain_{name}_{version}.d01.nc.
  These files can then be retrieved by `openmethane-prior` in the same fashion as the input data. ([#31](https://github.com/openmethane/openmethane/pull/31))
- Adds a shell script for runnning tropomi ([#39](https://github.com/openmethane/openmethane/pull/39))
- Adds towncrier to manage the changelog of the project.

  This is a tool that helps automate the process of updating the changelog.
  See the documentation for adding changelogs in `changes/README.md`.
  The changelog is updated by running `towncrier` which is done automatically on tagged releases.

  This PR also adds a GitHub action to automate the process of updating the changelog on tagged releases
  and for bumping new releases. ([#44](https://github.com/openmethane/openmethane/pull/44))

### 🎉 Improvements

- Remove unused cmaq preprocessing configuration values.

  Namely:

  * templateDir
  * sufadj
  * nhoursPerRun
  * printFreqHours
  * mechCMAQ
  * prepareRunScripts
  * add_qsnow
  * forceUpdateMcip
  * forceUpdateICandBC
  * forceUpdateRunScipts
  * doCompress
  * compressScript
  * cctmExec
  * scripts.cctmRun
  * scripts.cmaqRun

  This also removes the CMAQ run scripts as they were also unused in this particular application and required a bunch of extra configuration.

  The forceUpdateXXX parameters were combined into a single forceUpdate flag.

  ([#29](https://github.com/openmethane/openmethane/pull/29))
- Add a parameter to specify the value of BTRIM,
  which is used to remove cells at the edge of the meteorology grid.

  For the full domain `5` is the default, 
  but for the 10x10 test grid this would leave no remaining cells so a value of 1 is used. ([#32](https://github.com/openmethane/openmethane/pull/32))
- Refactor to use a common function for running subprocesses.

  This improves the logging of subprocesses and allows for easier debugging of issues. ([#41](https://github.com/openmethane/openmethane/pull/41))
- Support the use of environment variables instead of command line arguments
  in `create_prior_domain.py`.

  Improved the flexibility of the upload domains script. ([#45](https://github.com/openmethane/openmethane/pull/45))


## openmethane 0.2.0 (2024-07-09)

### ⚠️ Breaking Changes

- Moves setup_for_cmaq script into the openmethane repo. 

  This aligns better with the other CMAQ preprocessing steps
  which are in this repo and are tightly coupled to the output from running setup_for_cmaq. ([#22](https://github.com/openmethane/openmethane/pull/22))

- Refactor the scripts that are in the repository into the scripts directory. ([#11](https://github.com/openmethane/openmethane/pull/11), [#15](https://github.com/openmethane/openmethane/pull/15))

### 🐛 Bug Fixes

- Removed the hand-rolled logging implementation in preference for the standard logger.
  ([#6](https://github.com/openmethane/openmethane/pull/6))

### 🎉 Improvements

- Verify and document the new approach to running OpenMethane on GADI.
  
  See `docs/nci.md` for more information about the required steps. ([#28](https://github.com/openmethane/openmethane/pull/28))

- Add an end-to-end test for running OpenMethane (`scripts/run-all.sh`).
  ([#25](https://github.com/openmethane/openmethane/pull/25))

- Images that are built and pass the testsuite are pushed to ECR for use by the AWS workflow.
  ([#21](https://github.com/openmethane/openmethane/pull/21))


- Dockerize the project and run via CI

  ([#10](https://github.com/openmethane/openmethane/pull/10), [#18](https://github.com/openmethane/openmethane/pull/18))

- Use the `TARGET` environment to specify the configuration used.

  Adds the concept of targets, defined using the `TARGET` env variable and the .env.${TARGET}` file.
  The parameters that can be stored in this file are located in `docs/parameters.md`.
  ([#7](https://github.com/openmethane/openmethane/pull/7))

- Add tests to capture/track the state of the fourdvar parameters

  ([#5](https://github.com/openmethane/openmethane/pull/10), [#18](https://github.com/openmethane/openmethane/pull/5))

## openmethane 0.1.0 (2024-08-01)

Initial state of the OpenMethane repository.