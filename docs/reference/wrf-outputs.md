# WRF outputs

The `wrf` command runs the WRF weather model and publishes its output for MCIP,
in CMAQ preprocessing, to read. This page is the contract between the two: what
the WRF step promises, and so what MCIP may rely on. Changing anything here
needs both sides changed together.

## Where the output goes

Everything is under `${STORE_PATH}/wrf/<name>/`, where `<name>` is the domain
file's `domain_name`. It is `WRF_DIR` and `GEO_DIR` in CMAQ preprocessing.

| Path | What it holds |
| --- | --- |
| `<YYYYMMDD>00/` | One folder per day of output, named for its first hour |
| `<YYYYMMDD>00/WRFOUT_d01_<YYYY-MM-DD>T<HHMM>Z.nc` | One hour of meteorology for one domain. See below |
| `<YYYYMMDD>00/namelist.wps`, `namelist.input` | The namelists WPS, real.exe and wrf.exe ran with |
| `<YYYYMMDD>00/logs/` | Each program's log |
| `<YYYYMMDD>00/real-rsl/` | real.exe's per-rank logs |
| `<YYYYMMDD>00/rsl.out.*`, `rsl.error.*` | wrf.exe's per-rank logs |
| `geo_em.d01.nc` | The domain's static geography: a copy of the `geo_em` file beside the domain file. MCIP reads it as `file_geo` |
| `metem/met_em.d01.<YYYY-MM-DD_HH:MM:SS>.nc` | metgrid's output, every 6 hours. Reused by a later run of the same day |

`d01` is WRF's number for the domain in a run. Every run has one domain today,
so it is always `d01`.

## The averaged files

A complete day has **26** files per domain: one for each hour from 23Z on the
day before to 00Z on the next day, inclusive.

| Files | Contents |
| --- | --- |
| 23Z on the day before, the lead-in hour | The last hour of the spin-up, averaged like the hours after it. MCIP reads it only to work out the rain in the day's first hour |
| 00Z to 23Z | Each holds one time step: the mean of the twelve 5-minute frames starting at the labelled time. For 13Z, the mean of 13:00, 13:05, … 13:55 |
| 00Z on the next day | One frame, so its values are instantaneous, not a mean |

The variables are WRF's history output, with the additions and removals in
`src/openmethane/wrf/model_config/add_remove_var.txt`. Each file is netCDF-4;
`float32` variables are compressed with zlib and no others are. `Times` holds
the labelled time, the start of the averaging period.

The day's WRF run starts 12 hours earlier, at 12Z the day before, so the model
has spun up by 00Z. Only the lead-in hour of the spin-up is published. MCIP
takes each hour's rain from the change in accumulated rain since the hour
before, and `SIMULATION_START_DATE` keeps the run's real start, so MCIP needs
the lead-in hour for 00Z.

## Vertical levels

WRF runs on terrain-following sigma levels (`hybrid_opt = 0`), not WRF 4's
default hybrid levels, and every file has the global attribute
`HYBRID_OPT = 0`. CMAQ-Adjoint, from CMAQ 5.0.2, assumes sigma levels, and so do
the inversion and its preprocessing where they turn `VGLVLS` into pressure, as
`p = sigma * (p_s - p_top) + p_top`. MCIP accepts WRF output on hybrid levels, and
sets `VGTYP = -9999` in its own output. To stop that reaching the inversion,
CMAQ preprocessing halts with an error before running MCIP if any WRF file has
a `HYBRID_OPT` other than 0. To remake such a day, run `wrf run --force` (or
set `FORCE_WRF=true`). The check runs only where MCIP runs, in the daily
workflow. A monthly run reads the
daily runs' MCIP output, so it needs daily runs made from sigma-level WRF.
[openmethane/openmethane#398](https://github.com/openmethane/openmethane/issues/398)
covers what running on hybrid levels would take.

## When a day is complete

A day is complete when all 26 averaged files exist for every domain, and no raw
`wrfout_*` file is left beside them, which would mean averaging didn't finish.
`wrf run` exits straight away, without running anything, if every day it was
asked for is complete, unless `FORCE_WRF=true` or `--force` is given.

## After a failure

If any program fails, the WRF step publishes only the logs and the `metem/`
files, and no averaged output, so an incomplete day is never mistaken for a
complete one. A retry reuses the published `metem/` files, and the FNL
analyses in `FNL_CACHE_PATH` when it is outside the scratch folder. Run outside the image, the scratch folder is
left in place, and a retry also reuses real.exe's output there. In the image,
the entrypoint empties `CHK_PATH` when the command ends.
