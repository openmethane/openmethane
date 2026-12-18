import datetime

import numpy as np
import pytest
import xarray as xr

from openmethane.fourdvar.util.file_handle import save_list
from openmethane.postproc.alerts import create_alerts, create_alerts_baseline, map_enhance

NEAR_THRESHOLD = 0.2
FAR_THRESHOLD = 1.0


def reference_map_enhance(lat, lon, concs, near_threshold, far_threshold):
    """
    Straightforward implementation of map_enhance: scan every observation once
    per cell. Too slow for a real domain, but unambiguous, so the vectorised
    implementation is pinned against it.
    """
    n_concs = concs.shape[1] - 2
    near_field = np.full((n_concs, *lat.shape), np.nan)
    far_field = np.full((n_concs, *lat.shape), np.nan)

    for i in range(lat.shape[0]):
        for j in range(lat.shape[1]):
            diff = concs[:, 0:2] - np.array((lat[i, j], lon[i, j]))
            dist = (diff[:, 0] ** 2 + diff[:, 1] ** 2) ** 0.5
            near = dist < near_threshold
            far = (dist > near_threshold) & (dist < far_threshold)
            if near.sum() == 0 or far.sum() == 0:
                continue
            near_field[:, i, j] = concs[near, 2:].mean(axis=0)
            far_field[:, i, j] = concs[far, 2:].mean(axis=0)

    return near_field, far_field


def make_domain(n_rows=24, n_cols=28):
    lat = (np.linspace(-40, -12, n_rows)[:, None] * np.ones((1, n_cols))).astype("float32")
    lon = (np.linspace(115, 152, n_cols)[None, :] * np.ones((n_rows, 1))).astype("float32")
    return lat, lon


def make_concs(lat, lon, n_obs, seed=1, n_records=2):
    rng = np.random.default_rng(seed)
    columns = [
        rng.uniform(lat.min(), lat.max(), n_obs),
        rng.uniform(lon.min(), lon.max(), n_obs),
    ]
    columns += [rng.normal(1900, 20, n_obs) for _ in range(n_records)]
    return np.column_stack(columns)


@pytest.mark.parametrize("n_obs", [50, 500])
@pytest.mark.parametrize("chunk_size", [7, 4096])
def test_map_enhance_matches_reference(n_obs, chunk_size):
    lat, lon = make_domain()
    concs = make_concs(lat, lon, n_obs)

    near, far = map_enhance(lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD, chunk_size=chunk_size)
    expected_near, expected_far = reference_map_enhance(
        lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD
    )

    np.testing.assert_allclose(near, expected_near, rtol=1e-12, equal_nan=True)
    np.testing.assert_allclose(far, expected_far, rtol=1e-12, equal_nan=True)


def test_map_enhance_handles_observation_on_a_cell_centre():
    """A zero distance still has to be counted in the near field."""
    lat, lon = make_domain()
    concs = make_concs(lat, lon, 200, seed=2)
    # move some observations exactly onto cell centres
    for n, (i, j) in enumerate([(0, 0), (5, 9), (11, 3)]):
        concs[n, 0] = lat[i, j]
        concs[n, 1] = lon[i, j]

    near, far = map_enhance(lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD)
    expected_near, expected_far = reference_map_enhance(
        lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD
    )

    np.testing.assert_allclose(near, expected_near, rtol=1e-12, equal_nan=True)
    np.testing.assert_allclose(far, expected_far, rtol=1e-12, equal_nan=True)


def test_map_enhance_is_all_nan_without_observations():
    lat, lon = make_domain()
    concs = np.empty((0, 4))

    near, far = map_enhance(lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD)

    assert near.shape == (2, *lat.shape)
    assert np.isnan(near).all()
    assert np.isnan(far).all()


def test_map_enhance_leaves_cells_without_nearby_observations_undefined():
    lat, lon = make_domain()
    # observations only in the south-west corner of the domain
    in_corner = (lat < -35) & (lon < 125)
    corner_lat, corner_lon = lat[in_corner], lon[in_corner]
    concs = make_concs(corner_lat, corner_lon, 500, seed=3)

    near, far = map_enhance(lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD)

    beyond_far_field = (lat > corner_lat.max() + FAR_THRESHOLD) | (
        lon > corner_lon.max() + FAR_THRESHOLD
    )
    assert (~np.isnan(near[:, in_corner])).any()
    assert np.isnan(near[:, beyond_far_field]).all()
    assert np.isnan(far[:, beyond_far_field]).all()


def test_map_enhance_masks_near_and_far_fields_consistently():
    """
    create_alerts_baseline rejects inconsistent masking between the two fields,
    so a cell must either have both fields or neither.
    """
    lat, lon = make_domain()
    concs = make_concs(lat, lon, 120, seed=4)

    near, far = map_enhance(lat, lon, concs, NEAR_THRESHOLD, FAR_THRESHOLD)

    assert (np.isnan(near) == np.isnan(far)).all()


def make_domain_dataset(n_rows=3, n_cols=4, land=1.0):
    """A minimal domain dataset, just complete enough for the alerts functions to read."""
    x = np.arange(n_cols, dtype="float64")
    y = np.arange(n_rows, dtype="float64")
    lat, lon = make_domain(n_rows=n_rows, n_cols=n_cols)
    land_mask = np.full((n_rows, n_cols), land)

    return xr.Dataset(
        coords={"x": x, "y": y},
        data_vars={
            "x_bounds": (("x", "nv"), np.stack([x - 0.5, x + 0.5], axis=1)),
            "y_bounds": (("y", "nv"), np.stack([y - 0.5, y + 0.5], axis=1)),
            "lat": (("y", "x"), lat),
            "lon": (("y", "x"), lon),
            "land_mask": (("y", "x"), land_mask),
            "crs": ((), 0, {"grid_mapping_name": "lambert_conformal_conic"}),
        },
        attrs={
            "DX": 10000.0,
            "DY": 10000.0,
            "XCELL": 10000.0,
            "YCELL": 10000.0,
            "domain_name": "test",
            "domain_version": "v1",
            "domain_slug": "test-v1",
        },
    )


def make_alerts_baseline_file(path, n_rows=3, n_cols=4, land=1.0):
    """A minimal alerts-baseline.nc, just complete enough for create_alerts to read."""
    ds = make_domain_dataset(n_rows=n_rows, n_cols=n_cols, land=land)
    ds = ds.assign(
        obs_baseline_mean_diff=(("time", "y", "x"), np.zeros((1, n_rows, n_cols))),
        obs_baseline_std_diff=(("time", "y", "x"), np.ones((1, n_rows, n_cols))),
        sim_baseline_mean_diff=(("time", "y", "x"), np.zeros((1, n_rows, n_cols))),
        sim_baseline_std_diff=(("time", "y", "x"), np.ones((1, n_rows, n_cols))),
        baseline_count=(("time", "y", "x"), np.full((1, n_rows, n_cols), 100)),
    )
    ds.attrs["alerts_near_threshold"] = NEAR_THRESHOLD
    ds.attrs["alerts_far_threshold"] = FAR_THRESHOLD
    ds.to_netcdf(path)


def make_obs_sim_records(lat_bounds, lon_bounds, n_obs, seed):
    """Paired obs/sim records, as read_obs_file would return them for one day."""
    rng = np.random.default_rng(seed)
    lats = rng.uniform(*lat_bounds, n_obs)
    lons = rng.uniform(*lon_bounds, n_obs)
    obs_values = rng.normal(1900, 20, n_obs)
    sim_values = rng.normal(1900, 20, n_obs)

    obs_records = [
        {
            "lite_coord": i,
            "latitude_center": lats[i],
            "longitude_center": lons[i],
            "value": obs_values[i],
            "weight_grid": None,
        }
        for i in range(n_obs)
    ]
    sim_records = [
        {"lite_coord": i, "value": sim_values[i], "weight_grid": None} for i in range(n_obs)
    ]
    return obs_records, sim_records


def make_daily_dir(daily_dir, obs_records, sim_records):
    """A daily run directory, holding just what get_obs_sim reads."""
    save_list([{"is_lite": False}, *obs_records], str(daily_dir / "input" / "test_obs.pic.gz"))
    save_list([{"is_lite": False}, *sim_records], str(daily_dir / "simulobs.pic.gz"))


def test_create_alerts_handles_a_day_with_no_observations(tmp_path):
    """A TROPOMI outage day has zero observations. openmethane#227 stopped that
    from failing obs_preprocess, which made this a reachable path for
    create_alerts: it must produce a valid, all-nan output for the requested
    day rather than crashing on a missing observation period.
    """
    baseline_file = tmp_path / "alerts-baseline.nc"
    make_alerts_baseline_file(baseline_file)

    daily_dir = tmp_path / "daily"
    make_daily_dir(daily_dir, obs_records=[], sim_records=[])

    output_file = tmp_path / "alerts.nc"
    run_date = datetime.date(2024, 1, 1)

    create_alerts(
        baseline_file=baseline_file,
        daily_dir=daily_dir,
        run_date=run_date,
        output_file=str(output_file),
        count_threshold=2,
    )

    with xr.open_dataset(output_file) as ds:
        assert ds.sizes["time"] == 1
        assert ds["time"].to_numpy()[0] == np.datetime64(run_date)
        assert np.isnan(ds["alerts"].to_numpy()).all()
        assert np.isnan(ds["obs_enhancement"].to_numpy()).all()


@pytest.mark.filterwarnings("ignore:Mean of empty slice:RuntimeWarning")
@pytest.mark.filterwarnings("ignore:Degrees of freedom <= 0 for slice:RuntimeWarning")
def test_create_alerts_baseline_handles_a_day_with_no_observations(tmp_path):
    """A baseline spans many days, so a single TROPOMI outage day within that
    range is a normal occurrence, not an edge case. create_alerts_baseline must
    not crash folding that day's missing observation period into the others'.

    Most cells in this tiny domain have no near-field observation on any day,
    so never get a valid enhancement, which is what nanmean/nanstd are for; the "empty slice"
    warning that comes with it is expected here, not something this test is
    checking for.
    """
    domain_file = tmp_path / "domain.nc"
    make_domain_dataset().to_netcdf(domain_file)

    good_day = tmp_path / "daily" / "2024-01-01"
    obs_records, sim_records = make_obs_sim_records(
        lat_bounds=(-40, -12), lon_bounds=(115, 152), n_obs=200, seed=10
    )
    # cell (0, 1) at (lat=-40, lon=127.33): pin one observation on its
    # centre (near field) and one 0.6 degrees away (far field), so this cell
    # has a defined baseline rather than every cell landing on nanmean([]).
    for i, (lat, lon) in enumerate([(-40, 127.333336), (-40.6, 127.333336)]):
        obs_records.append(
            {
                "lite_coord": f"pinned-{i}",
                "latitude_center": lat,
                "longitude_center": lon,
                "value": 1900.0,
                "weight_grid": None,
            }
        )
        sim_records.append({"lite_coord": f"pinned-{i}", "value": 1900.0, "weight_grid": None})
    make_daily_dir(good_day, obs_records, sim_records)

    outage_day = tmp_path / "daily" / "2024-01-02"
    make_daily_dir(outage_day, obs_records=[], sim_records=[])

    output_file = tmp_path / "alerts-baseline.nc"
    start_date = datetime.date(2024, 1, 1)
    end_date = datetime.date(2024, 1, 2)

    create_alerts_baseline(
        domain_file=domain_file,
        dir_list=[str(good_day), str(outage_day)],
        start_date=start_date,
        end_date=end_date,
        near_threshold=NEAR_THRESHOLD,
        far_threshold=FAR_THRESHOLD,
        output_file=str(output_file),
    )

    with xr.open_dataset(output_file) as ds:
        assert ds.sizes["time"] == 1
        assert ds["time"].to_numpy()[0] == np.datetime64(start_date)
        assert ds["time_bounds"].to_numpy()[0, 1] == np.datetime64(
            end_date + datetime.timedelta(days=1)
        )
        # the outage day contributed nothing, so at most the good day's obs count
        assert ds["baseline_count"].to_numpy().max() <= 1


def pinned_obs_sim_records(positions):
    """Paired obs/sim records at the given (lat, lon) positions, all 1900 ppb."""
    obs_records = [
        {
            "lite_coord": i,
            "latitude_center": lat,
            "longitude_center": lon,
            "value": 1900.0,
            "weight_grid": None,
        }
        for i, (lat, lon) in enumerate(positions)
    ]
    sim_records = [
        {"lite_coord": i, "value": 1900.0, "weight_grid": None} for i in range(len(positions))
    ]
    return obs_records, sim_records


# cell (0, 1) of make_domain_dataset's grid, with one position in its near
# field (on its centre) and one in its far field (0.6 degrees south)
CELL = (0, 1)
CELL_NEAR_AND_FAR = [(-40.0, 127.333336), (-40.6, 127.333336)]


@pytest.mark.filterwarnings("ignore:Mean of empty slice:RuntimeWarning")
@pytest.mark.filterwarnings("ignore:Degrees of freedom <= 0 for slice:RuntimeWarning")
def test_create_alerts_baseline_covers_cells_outside_the_land_mask(tmp_path):
    domain_file = tmp_path / "domain.nc"
    make_domain_dataset(land=0.0).to_netcdf(domain_file)
    daily_dir = tmp_path / "daily" / "2024-01-01"
    make_daily_dir(daily_dir, *pinned_obs_sim_records(CELL_NEAR_AND_FAR))
    output_file = tmp_path / "alerts-baseline.nc"
    with xr.open_dataset(domain_file) as ds:
        assert ds["land_mask"].to_numpy()[CELL] == 0

    create_alerts_baseline(
        domain_file=domain_file,
        dir_list=[str(daily_dir)],
        start_date=datetime.date(2024, 1, 1),
        end_date=datetime.date(2024, 1, 1),
        near_threshold=NEAR_THRESHOLD,
        far_threshold=FAR_THRESHOLD,
        output_file=str(output_file),
    )

    with xr.open_dataset(output_file) as ds:
        assert ds["baseline_count"].to_numpy()[(0, *CELL)] == 1
        assert ds["obs_baseline_mean_diff"].to_numpy()[(0, *CELL)] == 0
        assert "land_mask" not in ds


def test_create_alerts_covers_cells_outside_the_land_mask(tmp_path):
    """Baselines made before alerts covered every cell carry the domain's land_mask."""
    baseline_file = tmp_path / "alerts-baseline.nc"
    make_alerts_baseline_file(baseline_file, land=0.0)
    daily_dir = tmp_path / "daily"
    make_daily_dir(daily_dir, *pinned_obs_sim_records(CELL_NEAR_AND_FAR))
    output_file = tmp_path / "alerts.nc"
    with xr.open_dataset(baseline_file) as ds:
        assert ds["land_mask"].to_numpy()[CELL] == 0

    create_alerts(
        baseline_file=baseline_file,
        daily_dir=daily_dir,
        run_date=datetime.date(2024, 1, 1),
        output_file=str(output_file),
        count_threshold=2,
    )

    with xr.open_dataset(output_file) as ds:
        assert ds["obs_enhancement"].to_numpy()[(0, *CELL)] == 0
        assert ds["alerts"].to_numpy()[(0, *CELL)] == 0
        assert "land_mask" not in ds
