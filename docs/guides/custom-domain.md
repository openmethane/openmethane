# Creating a custom domain

A domain defines the area Open Methane will model, the grid it is divided into,
and the map projection that grid sits on. A domain is identified by
`DOMAIN_NAME` and `DOMAIN_VERSION`, and the same pair is used by this
repository and the prior.

Check whether an [existing domain](running-a-domain.md#1-choose-or-create-a-domain)
already covers your area before creating one. Existing domains are already
validated against WRF, MCIP and the prior.

## Default domain: aust10km

Open Methane was designed to estimate methane emissions over all of Australia,
so the default domain, `aust10km`, covers the entire Australian land mass in
10km x 10km grid cells. Its files are fetched automatically from our data store
when a run uses the following settings:

```dotenv
DOMAIN_NAME=aust10km
DOMAIN_VERSION=v1
```

## Creating a domain

The `create-domain` command creates domains from a spec, a YAML file holding
each domain's projection and CMAQ grid. One spec can create an outer domain and
nests inside it. [Domain spec format](../reference/domain-spec.md) describes
every field, and starts with aust10km's spec, which is the easiest place to
start your own.

`create-domain` runs in three steps, sharing a working folder:

1. `create-domain prepare SPEC WORK_DIR` checks the spec, reporting every
   problem at once, and writes `namelist.wps` for geogrid.
2. `create-domain geogrid WORK_DIR` runs WPS's geogrid, which reads WRF's
   static geography data (see [Geography data](#geography-data)).
3. `create-domain from-geogrid WORK_DIR OUTPUT_DIR` writes each domain to
   `OUTPUT_DIR/<name>/<version>/`: its domain file `domain.<name>.nc` (see
   [Domain file format](../reference/domain-format.md)), geogrid's output
   `geo_em.<name>.nc`, and the spec, `domain-spec.yaml`.

It never replaces a domain already in `OUTPUT_DIR`. A changed domain is a new
version.

### With Docker

```shell
scripts/docker-create-domain.sh my-domains.yaml
```

This runs the three steps in the `openmethane` image, which has WPS. Like the
end-to-end scripts, it keeps its data under `DATA_ROOT`: the domains in
`$DATA_ROOT/domains`, unless a second argument names another folder, the
geography data in `$DATA_ROOT/geog-cache`, or `GEOG_CACHE`, and the working
folder, with geogrid's log, in `$DATA_ROOT/create-domain/`. Set
`GEOG_DATA_PATH` to use a geography folder of your own instead.

### With WPS installed locally

Run the three steps with `uv run create-domain` from a checkout. The geogrid
step takes WPS's install folder from `--wps-dir` or `WPS_INSTALL_DIR`, and
uses its `geogrid.exe` and `geogrid/GEOGRID.TBL`.

### Geography data

`create-domain geogrid` downloads the geography data the spec needs into
`data/geog-cache`, or `--geog-cache`, the first time, and reuses it after that:

| Archive | Downloaded for | Size |
| --- | --- | --- |
| WPS's mandatory high-resolution data | Every domain not using `lowres` | 2.8 GB, about 30 GB unpacked |
| WPS's mandatory low-resolution data | `lowres` | 150 MB, about 1.5 GB unpacked |
| USGS land use with lakes at 30″ | `usgs_lakes` | 21 MB, about 890 MB unpacked |

The archive and its unpacked data are on disk together while it unpacks. To
use data you already have, such as a
[download of WPS's](https://www2.mmm.ucar.edu/wrf/users/download/get_sources_wps_geog.html),
give its folder with `--geog-data-path`. It's used as it is, and nothing is
downloaded into it, so it must also hold `landuse_30s_with_lakes`, which isn't
in WPS's mandatory data: unpack
[`landuse_30s_with_lakes.tar.bz2`](https://www2.mmm.ucar.edu/wrf/src/wps_files/landuse_30s_with_lakes.tar.bz2)
into it.

### Land use and resolution

Each domain records how much of each cell is land and how much is inland
water, derived from geogrid's land use. They can only be derived from USGS
land use with lakes, `usgs_lakes`, so `geog_data_res` defaults to
`usgs_lakes+default`. `prepare` warns when a spec selects other land use, and
`from-geogrid` stops on it.

`usgs_lakes` is about 900 m, and there's no finer USGS land use with lakes, so
a nest of 1 km cells gets about one source pixel per cell. `prepare` also warns for land use coarser than
30″, whose fractions are smoothed rather than true areas.

> [!WARNING]
> Don't use MODIS land use, though it's WPS's default: `default` and `lowres`
> on their own select it. MCIP can't process MODIS when WRF runs its urban
> canopy model, as Open Methane's WRF runs do. It blends WRF's urban
> Monin-Obukhov length into its own only for USGS land use, and stops on any
> other ([#394](https://github.com/openmethane/openmethane/issues/394)). The
> latest MCIP from the US EPA
> [does the same](https://github.com/USEPA/CMAQ/blob/13c473c8e834ca6ee5fcff468e16b015362e83be/PREP/mcip/src/rdwrfem.f90#L1424-L1451).

## Domain area and settings

A spec describes each domain's CMAQ grid, the grid Open Methane's results are
on. `create-domain` works out the WRF grid around it. Key settings are:
- the projection and its reference point;
- the cell size in x and y, in metres;
- the number of cells in x and y.

### Projection

aust10km uses a Lambert conformal conic projection, the only one supported,
with its reference point at the centre of its 454 x 430 grid:

```yaml
    projection:
      map_proj: lambert
      truelat1: -15.0
      truelat2: -40.0
      stand_lon: 133.302
      ref_lat: -27.644
      ref_lon: 133.302
      ref_x: 227.5
      ref_y: 215.5
```

Without `ref_x` and `ref_y`, the grid is centred on the reference point. A
domain that shares this projection, with only `ref_lat` and `ref_lon` moved, is
the simplest to start from. To place a domain on aust10km's grid instead, keep
aust10km's reference point and set `ref_x` and `ref_y` to its position
relative to the new grid, as au-test does with `ref_x: -147.5`.

### Grid

aust10km's cells are 10,000 m x 10,000 m, and its grid is 454 x 430 cells:

```yaml
    dx: 10000
    dy: 10000
    ncols: 454
    nrows: 430
    btrim: 5
```

WRF runs on a grid larger by `btrim` cells, and one more boundary cell, on each
side, which MCIP removes. `btrim` defaults to 5, which keeps the CMAQ grid
clear of WRF's boundary zone. A smaller trim makes WRF's grid smaller, but
leaves the edges of the CMAQ grid closer to where WRF's boundary conditions are
applied.

### Nests

A nest's place and size are counted in its parent's CMAQ cells:
`parent_col_offset` and `parent_row_offset` are the parent cells before it, and
`parent_ncols` and `parent_nrows` the parent cells it covers. A nest of 31 x 31
aust10km cells at ratio 5 is 155 x 155 cells of 2 km. `prepare` picks the
nest's trim, and rejects a nest with no parent cell beyond it on some side, or
whose WRF grid overlaps a sibling's.

Placing it well is up to you, as
[WPS recommends](https://www2.mmm.ucar.edu/wrf/users/namelist_best_prac_wps.html):

- leave about a third of the parent on each side of the nest;
- keep its edges away from the parent's edges and from steep terrain;
- place it further from the upwind boundary than the downwind one;
- give it at least about 100 x 100 cells;
- use a ratio of 3, 5 or 7.

## Using your domain

> [!NOTE]
> The WRF step doesn't read the domain file yet
> ([#327](https://github.com/openmethane/openmethane/issues/327)), and can't
> run nests. It also reads `num_land_cat` from its model configuration, which
> is set for the published domains' 24 USGS land use categories, so real.exe
> stops on a domain created with USGS land use with lakes, which has 28.

Once the domain file exists, point a run at it:

- Set `DOMAIN_NAME` and `DOMAIN_VERSION` to match the names in the spec.
- Set `DOMAIN_FILE` to the path of `domain.{DOMAIN_NAME}.nc`. The workflow
  scripts expect it inside `STORE_PATH`.
- Set `BOUNDARY_TRIM` to the domain's `btrim`, which its domain file records.
- Add the domain's WRF geometry to this repository as
  `src/openmethane/wrf/domains/{DOMAIN_NAME}/{DOMAIN_VERSION}.yaml`, holding
  the domain file's `wrf_` attributes (see aust10km's), and run an image built
  from that checkout, with `BUILD_LOCAL_DOCKER=true` or
  `OPENMETHANE_IMAGE=openmethane` after `make build`. The published image only
  knows the published domains.
- Copy `geo_em.{DOMAIN_NAME}.nc` to
  `${STORE_PATH}/wrf/${DOMAIN_NAME}/geo_em.d01.nc`. The `wrf` command uses a
  file it finds there, and otherwise downloads it from the data store, where a
  custom domain isn't. The end-to-end scripts give each day its own
  `STORE_PATH`, so for them this is
  `${DATA_ROOT}/daily/${DOMAIN_NAME}/${DOMAIN_VERSION}/${START_DATE}/wrf/${DOMAIN_NAME}/`,
  for every day.

Domain files for existing domains are served from the public data store at
`https://openmethane.s3.amazonaws.com/domains/{DOMAIN_NAME}/{DOMAIN_VERSION}/domain.{DOMAIN_NAME}.nc`,
which is where the end-to-end scripts fetch them from. A custom domain has to be
placed in the expected location manually prior to running workflows.

Publishing a domain there, so that it is served to everyone rather than kept
locally, is a maintainer step done by hand. Everything `from-geogrid` wrote for
the domain belongs under its prefix:

```shell
aws s3 sync data/domains/${DOMAIN_NAME}/${DOMAIN_VERSION} \
  s3://openmethane/domains/${DOMAIN_NAME}/${DOMAIN_VERSION}
```

This needs write access to the `openmethane` bucket in the production account,
and an `aws` CLI on `PATH` -- it is not a project dependency, so install it
separately.

Before committing to a long run, do a single day on the new domain and confirm
the MCIP output has the grid dimensions you expect.
