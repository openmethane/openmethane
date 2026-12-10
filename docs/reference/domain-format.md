# Domain file format

A domain file, `domain.<name>.nc`, defines a domain: its projection, its WRF
grid, its trim, and so the grid every other step works on. This page specifies
format version 1, which `openmethane.domain.create_domain` writes.

A domain file is netCDF, following [CF-1.12](https://cfconventions.org/). Its
grid is the CMAQ grid. Each domain's `geo_em` file, geogrid's output, is
published beside it as `geo_em.<name>.nc`, and the domain file records its
checksum. The [spec](domain-spec.md) the domain was created from is published
beside it too, as `domain-spec.yaml`.

## Versions and older files

`domain_format_version` is the format's version, an integer. A file without
one is in the format openmethane-prior's `create_prior_domain.py` writes,
which has no WRF geometry, trim, land and water fractions, or `geo_em`
checksum.

| File's version | What openmethane does |
| --- | --- |
| None, or older than 1 | Reads it, and logs a warning |
| 1 | Reads it |
| Newer than 1 | Stops with an error, since a newer format may change what a field means |

aust10km v1 and au-test v1 are published in the older format.

## The grid

The CMAQ grid is the WRF mass grid with `btrim + nthik` cells removed from each
edge, as MCIP removes them: `btrim` is MCIP's `BTRIM`, and `nthik` is the
boundary cell, always 1. So the grid has `e_we − 1 − 2·(btrim + 1)` columns and
`e_sn − 1 − 2·(btrim + 1)` rows.

`x` and `y` are the cell centres in metres, in the projection given by the grid
mapping variable `lambert_conformal`. That is a Lambert conformal conic
projection on WRF's spherical Earth (radius 6,370 km), with its origin on the
standard longitude, at the midpoint of the two true latitudes, where MCIP
puts it. The grid mapping writes that origin as `latitude_of_projection_origin`
set to the outer domain's centre (`MOAD_CEN_LAT` in `geo_em`) plus a
`false_northing`, so read the projection from the whole grid mapping, not from
`latitude_of_projection_origin` alone.

## Global attributes

| Attribute | Type | Meaning |
| --- | --- | --- |
| `domain_format_version` | integer | The format's version, 1 |
| `domain_name` | string | The domain's name, such as `aust10km` |
| `domain_version` | string | The domain's published version, such as `v1` |
| `domain_slug` | string | A short, URL-safe name, used in `cell_name` |
| `wrf_map_proj` | string | WPS's `map_proj`. Always `lambert` |
| `wrf_ref_lat`, `wrf_ref_lon` | float | WPS's reference point, degrees |
| `wrf_ref_x`, `wrf_ref_y` | float | The reference point's position on the grid. Absent when WPS centres the domain on the reference point |
| `wrf_truelat1`, `wrf_truelat2`, `wrf_stand_lon` | float | The projection's true latitudes and standard longitude, degrees |
| `wrf_e_we`, `wrf_e_sn` | integer | The staggered grid size, as in the namelist: one more than the number of WRF cells |
| `wrf_dx`, `wrf_dy` | float | Grid spacing, metres |
| `btrim` | integer | MCIP's `BTRIM` for the domain |
| `nthik` | integer | MCIP's boundary cells, 1 |
| `wrf_geog_data_res` | string | The geography datasets geogrid used, such as `modis_30s_lake+default` |
| `wps_version` | string | The WPS version that made `geo_em` |
| `geo_em_file` | string | The `geo_em` file's published name, `geo_em.<name>.nc` |
| `geo_em_sha256` | string | SHA-256 of the `geo_em` file |
| `DX`, `DY`, `XCELL`, `YCELL` | float | Grid spacing, metres, as openmethane-prior reads it |
| `title`, `history`, `openmethane_version`, `Conventions` | string | Provenance |

`wrf_` attributes use WPS's names and units, so the namelist's geometry is a
direct copy of them.

### A nest's attributes

A nest also has these. An outer domain has none of them.

| Attribute | Type | Meaning |
| --- | --- | --- |
| `parent_domain_name`, `parent_domain_version` | string | The domain the nest sits in |
| `wrf_parent_grid_ratio` | integer | Parent cells per nest cell along each side |
| `wrf_i_parent_start`, `wrf_j_parent_start` | integer | The parent's column and row, 1-based, of the nest's lower-left corner |
| `parent_cmaq_col_offset`, `parent_cmaq_row_offset` | integer | Where the nest's CMAQ grid starts in its parent's CMAQ grid, counted in parent cells |

A nest's CMAQ grid lines up with whole parent cells, so `btrim + 1` is a
multiple of the ratio. The column offset is
`(wrf_i_parent_start − 1) − (parent's btrim + 1) + (btrim + 1) / ratio`, and the
row offset is the same with `wrf_j_parent_start`.

## Variables

Every variable is on the grid, dimensions `(y, x)`, unless shown otherwise.

| Variable | Type | Meaning |
| --- | --- | --- |
| `x`, `y` | double, `(x)` and `(y)` | Cell centres, metres, in the grid mapping's projection |
| `x_bounds`, `y_bounds` | double, `(x, cell_bounds)` and `(y, cell_bounds)` | Each cell's lower and upper edge |
| `lat`, `lon` | float | Each cell centre's latitude and longitude, degrees |
| `lambert_conformal` | scalar | The CF grid mapping |
| `cell_name` | string | A unique name for each cell, `<slug>.<x>.<y>` |
| `land_area_fraction` | float | The fraction of the cell that isn't ocean: land, lakes and wetlands, as CMIP's `sftlf` |
| `inland_water_area_fraction` | float | The fraction that is lakes, reservoirs and other inland water. Part of `land_area_fraction`. CF `area_fraction`, with `area_type` `lake_and_inland_sea` |
| `inland_water_area_type` | string, scalar | `lake_and_inland_sea`, the area type of `inland_water_area_fraction` |
| `land_mask` | byte | WRF's `LANDMASK` from `geo_em`: 1 where land without inland water is more than half the cell, otherwise 0, so lakes are 0 |
| `inventory_mask` | | Optional. 1 for cells the national inventory covers. Only the inventory domain, aust10km, has it, added by openmethane-prior |

Land without inland water, which keeps emissions off lakes and the sea, is
`land_area_fraction − inland_water_area_fraction`. The three land and water
variables each record where they came from in a `source` attribute.

Other land use categories are in the domain's `geo_em`, in `LANDUSEF`.
