# Domain spec format

A domain spec is the YAML file `create-domain` creates domains from: one outer
domain, and any nests inside it. It's published beside each domain it creates,
as `domain-spec.yaml`, so it holds no local paths. If the spec doesn't specify
the outer domain's `btrim`, the default value will be added to the final spec
file. How to use it is in [Creating a custom domain](../guides/custom-domain.md).

A spec defines each domain's grid: the cells Open Methane's results are
produced for. The meteorology is modelled on a larger grid around it, with a
margin of `btrim` cells and one boundary cell on each side, which
`create-domain` works out.

```yaml
domains:
  - name: aust10km
    version: v1
    slug: "10"
    projection:
      map_proj: lambert
      ref_lat: -27.644
      ref_lon: 133.302
      truelat1: -15.0
      truelat2: -40.0
      stand_lon: 133.302
      ref_x: 227.5
      ref_y: 215.5
    dx: 10000
    dy: 10000
    ncols: 454
    nrows: 430
    btrim: 5
    geog_data_res: usgs_lakes+default
```

That is aust10km's grid, with USGS land use with lakes. A nest of it, for example, 31
aust10km cells square at 2 km:

```yaml
  - name: nsw2km
    version: v1
    parent: aust10km
    parent_grid_ratio: 5
    parent_col_offset: 344
    parent_row_offset: 114
    parent_ncols: 31
    parent_nrows: 31
```

## Fields

`domains` is a list, in any order. Domains are run parent first, keeping the
spec's order among siblings.

### Every domain

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The domain's name, used in file names and URLs |
| `version` | string | The domain's version, such as `v1` |
| `slug` | string, optional | A short name used in each cell's name, `<slug>.<x>.<y>`. Defaults to `name` |
| `geog_data_res` | string, optional | WPS's `geog_data_res`: the geography datasets geogrid reads. Defaults to `usgs_lakes+default` |

`name`, `version` and `slug` start with a letter or digit, and hold only
letters, digits, `-` and `_`. Names and slugs are unique within a spec. Quote a
slug that is a number, such as `"10"`. A domain's name and version, joined as
`<name>_<version>`, are its MCIP grid name, so together they have at most 16
characters.

### The outer domain

| Field | Type | Meaning |
| --- | --- | --- |
| `projection.map_proj` | string | `lambert`, the only projection supported |
| `projection.ref_lat`, `projection.ref_lon` | number | The reference point's latitude and longitude, degrees. The grid is centred on it unless `ref_x` and `ref_y` are given |
| `projection.truelat1`, `projection.truelat2` | number | The true latitudes, degrees |
| `projection.stand_lon` | number | The standard longitude, degrees. The grid's columns point due north along it |
| `projection.ref_x`, `projection.ref_y` | number, optional | The reference point's position on the grid, in cells from its south-west corner. Defaults to the grid's centre. See [Positioning the grid](#positioning-the-grid) |
| `dx`, `dy` | number | Cell size, metres |
| `ncols`, `nrows` | integer | The number of cells west to east and south to north |
| `btrim` | integer, optional | The margin, in cells on each side, where the meteorology is modelled but no results are produced. Defaults to 5, which keeps the grid clear of the 5 cells where the meteorological model's boundary conditions are applied. It is MCIP's `BTRIM` |

### Positioning the grid

If the projection gives only `ref_lat` and `ref_lon`, the grid is centred on
that point on the globe. The grid's columns point due north only along
`stand_lon`. Elsewhere they are rotated from north: with aust10km's true
latitudes, by about half the difference in longitude, so a grid centred 20°
east of `stand_lon` has its columns about 9° off north.

`ref_x` and `ref_y` shift the grid relative to that point, by saying where on
the grid the point is, counted in cells from the grid's south-west corner. This
is mainly useful for placing a grid on the cells of an existing grid, such as
aust10km, without making it a nest, as au-test does.

Whole numbers are cell centres and numbers ending in .5 are cell edges:

| `ref_x`, `ref_y` | Where the reference point is |
| --- | --- |
| 0.5, 0.5 | The grid's south-west corner |
| 1, 1 | The centre of the south-west cell |
| `ncols + 0.5`, `nrows + 0.5` | The grid's north-east corner |

If `ref_x` and `ref_y` are not specified, the reference point defaults to the
exact centre of the grid, `(ncols + 1) / 2` and `(nrows + 1) / 2`. With an even
number of cells that is the edge between the two middle cells, and with an odd
number the centre of the middle cell. aust10km's 454 columns give a `ref_x` of
227.5, the edge between cells 227 and 228, where 35 columns would give 18, the
centre of cell 18.

The reference point can lie outside the grid. To place a grid exactly on
another grid's cells, use the other grid's projection, including its `ref_lat`
and `ref_lon`, and its cell size. Then take the other grid's `ref_x` and
`ref_y`, and subtract the number of its columns west of your grid and rows
south of it. For au-test, inside aust10km:

| | Columns (`ref_x`) | Rows (`ref_y`) |
| --- | --- | --- |
| aust10km's reference point | 227.5 | 215.5 |
| aust10km cells au-test covers | 376 to 385 | 249 to 258 |
| aust10km cells west or south of au-test | 375 | 248 |
| au-test's reference point | −147.5 (227.5 − 375) | −32.5 (215.5 − 248) |

Keep the other grid's fraction: a whole number where it has .5 moves the grid
by half a cell. For a finer grid inside another, use a nest.

### A nest

A nest's place and size are counted in its parent's cells, so its grid always
lines up with whole parent cells.

| Field | Type | Meaning |
| --- | --- | --- |
| `parent` | string | The `name` of the domain it's nested in, which must be in the spec |
| `parent_grid_ratio` | integer | Nest cells per parent cell along each side. Odd, and at least 3 |
| `parent_col_offset`, `parent_row_offset` | integer | The parent's columns and rows before the nest's grid, so 0 would start the nest at the parent grid's south-west corner. The same as the domain file's `parent_cmaq_col_offset` and `parent_cmaq_row_offset` |
| `parent_ncols`, `parent_nrows` | integer | The nest's size in parent cells. It has `parent_grid_ratio` times as many cells of its own |

A nest has no projection, spacing or margin of its own. Its projection is the
outer domain's, its spacing is its parent's divided by the ratio, and its
`btrim` is the smallest of at least 4 for which `btrim + 1` is a multiple of the
ratio: 5 for ratio 3, 4 for ratio 5, 6 for ratio 7. So its margin and boundary
cell reach `(btrim + 1) / ratio` parent cells beyond its grid on each side: 2
for ratio 3, and 1 for ratios 5 and 7. Nests of the same parent can't overlap,
margins included, so there must be at least 4 parent cells between two ratio 3
nests, and 2 between two ratio 5 nests.

## Checks

`create-domain prepare` reports every problem with a spec at once, and writes
nothing if there are any. As well as the fields above, it checks that:

- a nest has at least one of its parent's cells beyond its grid on every side,
  since its boundary conditions are read from there;
- nests of the same parent don't overlap, margins included.

It warns, but carries on, when `geog_data_res` selects land use that isn't
USGS with lakes (`usgs_lakes`), or is coarser than 30″. Land and water can
only be derived from USGS with lakes, so `create-domain from-geogrid` stops on
other land use. See
[Land use and resolution](../guides/custom-domain.md#land-use-and-resolution)
for why MODIS isn't supported.
