# Open Methane daily_run test data

Inputs and outputs of each step of the daily and monthly workflows for the
au-test v1 domain on 2022-12-07, read by the tests through the `daily_run_data`
fixture.

Made by `tests/test-data/make_daily_run.py` in openmethane from runs of
`scripts/docker-e2e-daily.sh` and `scripts/docker-e2e-monthly.sh`, as in
"Daily run test data" in `docs/guides/testing.md`. `made_by` in
`tests/test-data/bundles.yaml`, in the commit that names this bundle, says
which commit and prior release made it. The daily run's WRF output was
identical to the `wrf` test data bundle named there.

| Folder | Contents |
| --- | --- |
| `cams/` | CAMS methane cut to au-test, for 2022-12-07: the inversion (v25r1) from the daily run's download step, renamed `cams_inversion_v25r1_2022-12-07.nc`. Also smaller cuts of EAC4 and of the forecasts (2024-12-07, relabelled as 2022-12-07), carried over from earlier bundles for the CAMS unit tests |
| `cmaq/` | ICON and BCON templates made from profiles, and in `2022-12-07/d01/` the ICON and BCON files made from CAMS |
| `daily-run/` | The daily run's 4D-Var step: `input/` (prior in multiplier space and observations) and `simulobs.pic.gz`; and in `run-cmaq/`, one gradient evaluation at the prior, recorded after the daily run by openmethane's `tests/test-data/record_gradient.py`: emissions, the copies of ICON and BCON that CMAQ reads (`icon/`, `bcon/`), the adjoint forcing, and the adjoint's forward and backward output and logs, including the boundary sensitivity; and in `run-cmaq/zero-forcing/`, the backward output and logs of `make_template.py`'s run, with zero forcing, from which the sensitivity templates were made, except `XFIRST.bwd`, which `make_template.py` deletes |
| `domains/au-test/v1/` | `geo_em.d01.nc` and `domain.au-test.nc`, as published at `https://openmethane.s3.amazonaws.com/domains/au-test/v1/` |
| `fourdvar/` | Posterior multipliers from the monthly run's inversion, with the boundary and initial condition offsets |
| `mcip/2022-12-07/d01/` | MCIP output |
| `obs/` | TropOMI observations processed for the obs operator: 2022-12-07 from the daily run, and 2022-12-08 in an older format, carried over for the legacy-format test |
| `prior/` | The prior for 2022-12-07, from the daily run's openmethane-prior step |
| `templates/` | Templates made by `make_template.py` and `make_emis_template.py` in the daily run, and in `record/` the emissions record for 2022-12-08 from a daily run for that day, for the multi-day post-processing test. That day's WRF output isn't in the `wrf` bundle |
| `tropomi/2022-12-07/` | The TropOMI granules crossing au-test that day, cut to the scanlines crossing 104° to 162° E, 47° to 6° S |

The observations were processed from the full granules. Processing the cut
granules gives the same records.
