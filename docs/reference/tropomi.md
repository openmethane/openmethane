
# TropOMI data

The `scripts/obs_preprocess/fetch_tropomi.py` script finds granules with the
[Copernicus Data Space Ecosystem catalogue](https://documentation.dataspace.copernicus.eu/APIs/OData.html)
and downloads them from the public `meeo-s5p` S3 bucket, which MEEO publish under the
[AWS Open Data Sponsorship Program](https://registry.opendata.aws/sentinel5p/).

Neither service requires credentials for the normal path. Searching the CDSE
catalogue is unauthenticated, and requests to the bucket are sent unsigned, so
any AWS credentials in the environment are ignored. Only the fallback described
in [Unreliable objects in the mirror](#unreliable-objects-in-the-mirror) needs a
login.

The catalogue matches on each granule's swath footprint, so only granules
crossing the bounding box of the `DOMAIN_FILE` domain are downloaded.

Whichever product the catalogue holds for a date is the one fetched. It keeps a
single current product per orbit and deletes superseded ones, recording a
`DeletionCause` of `Reprocessed product`, so it serves reprocessed (`RPRO`)
products where ESA's full mission reprocessing replaced the originals — up to
2022-07-25 — and offline (`OFFL`) products from 2022-07-26 onwards. Nothing needs
to be configured to choose between them.

Near real time (`NRTI`) products are excluded, because they cover the same orbits
in much shorter granules and would put the same observations into the inversion
twice. Since two products for one orbit would do the same, `fetch_tropomi.py`
keeps only one per orbit, preferring the later processor version, and warns when it
has to choose.

Products are catalogued from 2018-04-30 and lag acquisition by about 2 to 3 days,
so the most recent days are not yet available.

Granules are downloaded whole, since the bucket offers no server-side subsetting.
`tropomi_methane_preprocess.py` then drops the observations that fall outside the
model grid, and filters them to `START_DATE` and `END_DATE`.

## Unreliable objects in the mirror

A small number of granules never synced correctly from ESA into the mirror, and
are either zero bytes or a non-zero size still short of the real granule. Both
are caught before the transfer, by comparing the size the mirror reports for an
object against the size the CDSE catalogue records for the same granule.

Such a granule is downloaded directly from CDSE instead. That is the one part of
the fetch that needs an account: set `CDSE_USERNAME` and `CDSE_PASSWORD` in
`.env` (see [Configuration](configuration.md#credentials)) to enable it. Without
them the fetch fails and names the objects it could not retrieve, rather than
silently leaving a day short of observations.

## Observation filters

`tropomi_methane_preprocess.py` keeps a sounding only if it passes all of these
cutoffs, each of which can be overridden on the command line:

| Option | Keeps soundings with | Default |
| --- | --- | --- |
| `--qa-cutoff` | `qa_value` above this | 0.5 |
| `--swir-albedo-cutoff` | SWIR surface albedo above this | 0.03 |
| `--swir-aod-cutoff` | SWIR aerosol optical depth below this | 0.07 |

The SWIR aerosol optical depth cutoff removes soundings affected by aerosol.
Retrieved XCH4 has a heavy low tail at high aerosol optical depth: soundings
tens to over a hundred ppb too low, far more often than the scatter elsewhere
predicts, and clustered in space. The analysis is in
[this #249 comment](https://github.com/openmethane/openmethane/issues/249#issuecomment-6009229613),
and the experiment that tested the 0.07 cutoff is
[#277](https://github.com/openmethane/openmethane/pull/277), with
[results here](https://github.com/openmethane/openmethane/pull/277#issuecomment-6264169993).

## The observation operator

`tropomi_methane_preprocess.py` does more than reformat the retrieval: it builds
the observation operator, which fourdvar then applies as a weighted sum over the
CMAQ concentration field plus a constant. The vertical part of that operator —
mapping the model onto the retrieval's pressure levels, applying the column
averaging kernel, and filling the part of the column above the CMAQ model top —
lives in `openmethane.obs_preprocess.column_operator`, which documents the
equations and the conventions. Each retrieval layer is weighted by its share of
the retrieval's dry-air sub-columns, as the product user manual prescribes
(SRON-S5P-LEV2-MA-001, issue 2.9.1, section 8.5.1); these shares are stored
with each observation as `sat_pressure_weight`.
`tropomi_averaging_kernel_operator.md` in the repository root records why the
operator is built this way and what it replaced.

The horizontal part of the operator, `weight_grid`, spreads each layer's weight
over the model cells the sounding's light path crosses, on the way in from the
sun and on the way out to the satellite, in proportion to the volume of each
cell inside the beam. `openmethane.obs_preprocess.plane` computes these volumes
exactly as the volume of the intersection of the beam and the cell, so running
the preprocessing twice on the same granules gives the same weights, and the
records are written in the same order.
