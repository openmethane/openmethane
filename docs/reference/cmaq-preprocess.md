# CMAQ preprocessing

CMAQ preprocessing turns WRF meteorology, from the `wrf` command, and the prior
emissions estimate, from openmethane-prior, into the specific set of files the
CMAQ adjoint expects to find on disk.

This is the stage that most commonly fails on a new domain, because it is where
grid geometry, file naming conventions and the compiled models all have to agree.

The whole stage runs via:

```shell
bash scripts/cmaq_preprocess/run-cmaq-preprocess.sh
```

## Prerequisites

Before this stage can run:

- **WRF has been run** for the period, producing output in `WRF_DIR`, and the
  domain geometry file `geo_em.d??.nc` is in `GEO_DIR`. Both come from the
  `wrf` command, as described in [WRF outputs](wrf-outputs.md). Example WRF
  output for the `au-test` domain is in the `wrf` test data bundle (see
  [Test data bundles](../guides/testing.md#test-data-bundles)).
- **The prior has been generated**, at `PRIOR_FILE`, by
  [openmethane-prior](https://github.com/openmethane/openmethane-prior).
- **The CMAQ binaries are available** in `CMAQ_BIN`, and the adjoint executables
  at `ADJOINT_FWD` and `ADJOINT_BWD`.

## Steps

`run-cmaq-preprocess.sh` runs the following in order. Each can be skipped with an
environment variable, which is how the monthly workflow avoids repeating work the
daily runs already did. The CAMS download is skipped along with `setup_for_cmaq`.

### download_cams_input

Downloads global methane fields from CAMS to `CAMS_FILE`, which defaults to
`${STORE_PATH}/cams/cams_{product}[_{release}]_methane_{domain}_{version}_{start}-{end}.nc`.
The file is cut to the domain, so `DOMAIN_NAME` and `DOMAIN_VERSION` are in
the name, and the inversion's release is too. A file from another domain or
release is therefore never reused. The fields supply what
methane is entering the domain from outside, which the regional model cannot
know on its own. `CAMS_PRODUCT` chooses the product. The inversion is the
default, but only covers dates up to the end of its release: v25r1 ends on
2025-12-31. For later dates, set `CAMS_PRODUCT=forecasts` explicitly. The product
is never switched automatically, so every run's boundary source is the one its
operator chose, and it is recorded in the ICON and BCON files.

| `CAMS_PRODUCT` | Product | Notes |
| --- | --- | --- |
| `eac4` | [CAMS global reanalysis (EAC4)](https://www.copernicus.eu/en/access-data/copernicus-services-catalogue/cams-global-reanalysis-eac4), 25 pressure levels, 3-hourly | CH4 is not assimilated: it is a free-running model field, about 110–120 ppb below the satellite-constrained products over the domain. |
| `inversion` (default) | [CAMS greenhouse gas inversion](https://ads.atmosphere.copernicus.eu/datasets/cams-global-greenhouse-gas-inversion), surface and satellite, 34 hybrid levels, 6-hourly | Constrained by the NOAA surface network and TROPOMI. Covers up to the end of the latest release's last year. Releases re-process past dates, so `CAMS_INVERSION_VERSION` is pinned and recorded. |
| `forecasts` | [CAMS greenhouse gas forecasts](https://ads.atmosphere.copernicus.eu/datasets/cams-global-greenhouse-gas-forecasts), 17 pressure levels from 1000 to 50 hPa, 6-hourly | Assimilates TROPOMI, GOSAT and IASI. Available from March 2024. Within a few ppb of the inversion in the troposphere; the two differ mainly above 100 hPa, about 5% of the column. The 00, 06, 12 and 18 h leads of each day's 00Z forecast give valid times at the same hours as the inversion. |

The inversion cannot be subset on the ADS. Each month is a 2.2 GB global file,
which the script cuts to the domain, plus 3° of padding, before saving. It needs
that much temporary disk next to `CAMS_FILE`, unless `CAMS_CACHE_PATH` is set.
The file is fetched with parallel range requests. A dropped connection resumes
from its last byte, and a range that stalls is tried again once the others
finish. If the dates are beyond the inversion's coverage the download fails with
an error that says so and suggests `CAMS_PRODUCT=forecasts`.

Set `CAMS_CACHE_PATH` to keep the global monthly files at
`<CAMS_CACHE_PATH>/inversion_<release>/<YYYY>-<MM>.nc`, so that later runs in
the same month, for any domain, reuse them instead of downloading them again. A
month already in the folder is used without contacting the ADS, and a run stops
with an error if a month's file is from a different release than the folder's
name.

A month is downloaded and extracted in a hidden folder beside its final path,
then linked into place, so a run never reads a partly downloaded file. The zip
and the extracted file are both in the hidden folder until then, so each
download needs room for both. Runs that start before a month is saved each
download it, and the first one saved is kept. A run deletes its hidden folder
when the download succeeds or fails, but a run that is killed part-way, for
example when a spot host is reclaimed, leaves it behind. A left-over hidden
folder is safe to delete once nothing is downloading. Saved months are never
deleted automatically.

EAC4 and the forecasts are cut on the ADS to the domain in `DOMAIN_FILE`, plus
3° of padding, so both need `DOMAIN_FILE` as the inversion does. The script
requests a month at a time and fetches each month with parallel range requests.
The forecasts' forecast start and lead time are joined into one valid-time axis
before saving.

Requires ADS credentials. Nothing is downloaded if `CAMS_FILE` already exists.
Runs only when `setup_for_cmaq` does, since that is the only step that reads
`CAMS_FILE`, so `SKIP_CMAQ_SETUP` skips it too.

### setup_for_cmaq

The substantial step. `scripts/cmaq_preprocess/setup_for_cmaq.py`:

- checks the required WRF output files exist
- runs **MCIP** to extract meteorology from the WRF output and interpolate it
  onto the CMAQ grid
- prepares initial and boundary conditions using **ICON** and **BCON**
- interpolates the CAMS data onto the CMAQ grid. A reader for each product
  (`cams_readers.py`) returns methane in ppmV and the pressure of every level, on
  the CAMS grid and levels. This is a common intermediate, not the CMAQ format,
  so both products take the same path from there: the nearest CAMS cell for each
  CMAQ column, then linear interpolation in log-pressure from that cell's levels
  onto the column's own CMAQ layer pressures. The result is written to the ICON
  and BCON files on CMAQ's own cells and layers, with `CAMS_PRODUCT` and, for the
  inversion, `CAMS_RELEASE` as global attributes. ICON is the CAMS field at the
  start of the run. Each day's BCON has a record at every CAMS time from 00:00 to
  24:00, each using that hour's MCIP surface pressure, and CMAQ interpolates
  linearly between them. The 24:00 record uses the next day's 00:00 CAMS field
  where the CAMS file has one. EAC4 and forecast files stop at the last day's
  final step before midnight, and so does the inversion when the run ends on
  the last day of a month, because each monthly inversion file stops at 18:00
  on its last day. In those cases the last day's 24:00 record repeats that
  final field.

Afterwards there are results in `MET_DIR` and `CTM_DIR`.

Skip with `SKIP_CMAQ_SETUP`, which also skips the CAMS download. The monthly
workflow sets it because the daily runs already produced MCIP, ICON and BCON.

> [!NOTE]
> MCIP trims cells from the edge of the domain to use as boundary conditions,
> with the boundary width taken from the `btrim` attribute of the domain file
> named by `DOMAIN_FILE`. The output grid is therefore smaller than the WRF
> grid — see [Creating a custom domain](../guides/custom-domain.md#grid) for
> the arithmetic.

This step invokes the csh run scripts in `scripts/cmaq/` (`run.mcip`, `run.icon`,
`run.bcon`), with arguments assembled in
`src/openmethane/cmaq_preprocess/run_scripts.py`. When MCIP, ICON or BCON fail,
the error comes from those scripts, and the generated script plus its log in the
run directory is the place to look.

#### Domain files without `btrim`

Domain files from before domain format version 1 have no `btrim`, and CMAQ
preprocessing logs a warning when it runs with one, or with no `DOMAIN_FILE`.
To update a domain, either:

1. Make it again with `create-domain`, as in
   [Creating a custom domain](../guides/custom-domain.md#creating-a-domain).
   This brings it up to the current format, which the WRF step also needs.
2. Add `btrim` to the existing domain file with NCO's `ncatted`, using the
   trim you use now: your `BOUNDARY_TRIM`, or 5 if you don't set it. A
   different trim changes MCIP's grid. The file stays in its older format, so
   the WRF step still refuses it.

   ```shell
   ncatted -O -h -a btrim,global,o,i,5 domain.aust10km.nc
   ```

Until then, the boundary width comes from the deprecated `BOUNDARY_TRIM`
environment variable, or is 5 if it isn't set. `BOUNDARY_TRIM` will be removed
in a future release, and setting it logs a warning. If it is set and differs
from the domain file's `btrim`, this step stops.

### Template generation

Three scripts, skipped together with `SKIP_TEMPLATE_GENERATION`:

**`make_emis_template.py`** creates the CMAQ emissions template from the prior.

**`make_template.py`** runs **one day of CMAQ, forward and then backward with a
forcing of zero**, and saves the output in `TEMPLATE_DIR` as the concentration,
forcing and sensitivity templates. `fourdvar` creates CMAQ's input files from
them and checks CMAQ's output against them; only their structure is used, not
their values. The script's docstring says what reads each.

Because it runs CMAQ, this step needs the adjoint binaries and takes real time.
It also means a failure here may be a CMAQ configuration problem rather than a
template problem.

**`make_prior.py`** creates the prior in the form `fourdvar` consumes, including
the initial condition offset if `INC_ICON` is on (the default).

These three can be run on their own:

```shell
make prepare-templates
```

### bias_correct_cams

Not part of `run-cmaq-preprocess.sh`, but part of the same stage in the
workflows, run afterwards as
`scripts/cmaq_preprocess/bias_correct_cams.py`.

CAMS and CMAQ disagree systematically about background methane concentration.
Left uncorrected, that offset is indistinguishable from a domain-wide emissions
signal, and the inversion would attempt to explain it by adjusting emissions.

The correction is measured by running the forward model once over the month at
the prior emissions and differencing the mean simulated column from the mean
observed column, over every sounding. That residual is the same quantity the
inversion driver reports as its first-guess `bias`, so applying it to the ICON
and BCON fields drives that report to zero. Because each sounding's column
operator puts a total weight of `W` on the model, the residual is divided by `W`
to express it as a shift of the concentration field. `O`, `F` and `W` are all
logged.

The correction is confined to what the observations see by construction: only
cells carrying observation weight enter the simulated mean, so no separate
regional masking is applied. A fixed additional offset can be applied with
`CAMS_TO_CMAQ_BIAS`.

The size of the correction is logged. Against EAC4 it is about +108 ppb. The
inversion and the forecasts are already anchored to TROPOMI, so expect a few ppb
with either: a large value points to a units or mapping error.

## Verifying the output

After a successful run, `MET_DIR` and `CTM_DIR` are populated, and
`run-cmaq-preprocess.sh` prints a tree of both.

Worth checking on a new domain, before running anything expensive:

- The MCIP grid dimensions match the domain file's CMAQ grid.
- Filenames contain the `DOMAIN_MCIP_SUFFIX` that later stages will look for.
  This variable has different defaults in different code paths, so mismatched
  names here are a common cause of "file not found" much later.
- `GRIDDESC` in the MCIP output directory describes the intended projection.
