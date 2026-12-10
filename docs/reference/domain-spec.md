# Domain spec format

A domain spec is the YAML file `create-domain` creates domains from: one outer
domain, and any nests inside it. It's published beside each domain it creates,
as `domain-spec.yaml`, so it holds no local paths. How to use it is in
[Creating a custom domain](../guides/custom-domain.md).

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
      ref_x: 233.5
      ref_y: 221.5
    dx: 10000
    dy: 10000
    e_we: 467
    e_sn: 443
    btrim: 5
    geog_data_res: usgs_lakes+default
```

That is aust10km's grid, with USGS land use with lakes. A nest of it, for example:

```yaml
  - name: nsw2km
    version: v1
    parent: aust10km
    parent_grid_ratio: 5
    i_parent_start: 350
    j_parent_start: 120
    e_we: 166
    e_sn: 166
```

## Fields

`domains` is a list, in any order. WRF numbers them parent first, keeping the
spec's order among siblings.

### Every domain

| Field | Type | Meaning |
| --- | --- | --- |
| `name` | string | The domain's name, used in file names and URLs |
| `version` | string | The domain's version, such as `v1` |
| `slug` | string, optional | A short name used in each cell's name, `<slug>.<x>.<y>`. Defaults to `name` |
| `e_we`, `e_sn` | integer | WPS's grid size: one more than the number of WRF cells west to east and south to north |
| `geog_data_res` | string, optional | WPS's `geog_data_res`: the geography datasets geogrid reads. Defaults to `usgs_lakes+default` |

`name`, `version` and `slug` start with a letter or digit, and hold only
letters, digits, `-` and `_`. Names and slugs are unique within a spec. Quote a
slug that is a number, such as `"10"`.

### The outer domain

| Field | Type | Meaning |
| --- | --- | --- |
| `projection.map_proj` | string | `lambert`, the only projection supported |
| `projection.ref_lat`, `projection.ref_lon` | number | The reference point, degrees |
| `projection.truelat1`, `projection.truelat2` | number | The true latitudes, degrees |
| `projection.stand_lon` | number | The standard longitude, degrees |
| `projection.ref_x`, `projection.ref_y` | number, optional | The reference point's grid position, 1-based on the mass grid. Without them WPS centres the grid on the reference point |
| `dx`, `dy` | number | Grid spacing, metres |
| `btrim` | integer | MCIP's `BTRIM`: cells removed from each edge, before one more boundary cell, to give the CMAQ grid |

### A nest

| Field | Type | Meaning |
| --- | --- | --- |
| `parent` | string | The `name` of the domain it's nested in, which must be in the spec |
| `parent_grid_ratio` | integer | Parent cells per nest cell along each side. Odd, and at least 3 |
| `i_parent_start`, `j_parent_start` | integer | The parent's column and row, 1-based, of the nest's lower-left corner |

A nest has no projection, spacing or trim of its own. Its projection is the
outer domain's, its spacing is its parent's divided by the ratio, and its trim
is the smallest of at least 4 for which `btrim + 1` is a multiple of the ratio:
5 for ratio 3, 4 for ratio 5, 6 for ratio 7.

## Checks

`create-domain prepare` reports every problem with a spec at once, and writes
nothing if there are any. As well as the fields above, it checks that:

- each trim leaves at least one cell;
- a nest's `e_we − 1` and `e_sn − 1` are multiples of its ratio;
- a nest lies inside its parent, with at least one of the parent's CMAQ cells
  beyond its own CMAQ grid on every side, since its boundary conditions are
  read from there;
- nests of the same parent don't overlap.

It warns, but carries on, when `geog_data_res` selects land use that isn't
USGS with lakes (`usgs_lakes`), or is coarser than 30″. Land and water can
only be derived from USGS with lakes, so `create-domain from-geogrid` stops on
other land use. See
[Land use and resolution](../guides/custom-domain.md#land-use-and-resolution)
for why MODIS isn't supported.
