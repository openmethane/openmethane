import datetime

import netCDF4
import numpy as np
import xarray as xr
from click.testing import CliRunner
from scripts.obs_preprocess import tropomi_methane_preprocess

from openmethane.fourdvar.util.file_handle import load_list

# Copied into the domain from MCIP's METCRO3D
MCIP_ATTRIBUTES = [
    "STIME",
    "TSTEP",
    "GDTYP",
    "P_ALP",
    "P_BET",
    "P_GAM",
    "XCENT",
    "YCENT",
    "XORIG",
    "YORIG",
    "XCELL",
    "YCELL",
    "NROWS",
    "NCOLS",
    "NLAYS",
    "VGTYP",
    "VGTOP",
    "VGLVLS",
    "NVARS",
    "VAR-LIST",
]

# The light-path weights differ in their last bits between CPUs, through numpy's
# trigonometry. On CI's runners, au-test's weights differed from the daily run's
# by up to 1.5e-9 (the largest weight is 0.05), and with numpy's AVX and FMA code
# turned off by up to 5e-10, crossing the same cells in the same order each time.
WEIGHT_TOLERANCE = 1e-8

# Copied into each observation from its sounding in the granule
GRANULE_FIELDS = {
    "time": "PRODUCT/time_utc",
    "latitude_center": "PRODUCT/latitude",
    "longitude_center": "PRODUCT/longitude",
    "latitude_corners": "PRODUCT/SUPPORT_DATA/GEOLOCATIONS/latitude_bounds",
    "longitude_corners": "PRODUCT/SUPPORT_DATA/GEOLOCATIONS/longitude_bounds",
    "ch4_column_precision": "PRODUCT/methane_mixing_ratio_precision",
    "obs_kernel": "PRODUCT/SUPPORT_DATA/DETAILED_RESULTS/column_averaging_kernel",
    "qa_value": "PRODUCT/qa_value",
    "surface_albedo_SWIR": "PRODUCT/SUPPORT_DATA/DETAILED_RESULTS/surface_albedo_SWIR",
    "aerosol_aod_SWIR": "PRODUCT/SUPPORT_DATA/DETAILED_RESULTS/aerosol_optical_thickness_SWIR",
}


def clean(value):
    """
    Clean values for regression testing

    Converts any numpy values to raw ints/floats/lists
    """

    if isinstance(value, np.ndarray):
        value = clean(value.tolist())
    elif hasattr(value, "item"):
        value = value.item()
    elif isinstance(value, dict):
        value = {key: clean(item) for key, item in value.items()}
    elif isinstance(value, tuple | list):
        value = [clean(item) for item in value]

    if isinstance(value, float):
        if value > 1e10 or value < 1e-10:
            # Use scientific notation for large/small numbers
            value = float(f"{value:.3g}")
        else:
            value = round(value, 3)
    return value


def same(a, b) -> bool:
    """Whether two pickled values are equal in type and value, NaN equal to NaN"""
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[key], b[key]) for key in a)
    if isinstance(a, list | tuple):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b, strict=True))
    if isinstance(a, np.ndarray):
        return (
            a.dtype == b.dtype
            and a.shape == b.shape
            and np.array_equal(np.ma.getmaskarray(a), np.ma.getmaskarray(b))
            and np.array_equal(np.ma.getdata(a), np.ma.getdata(b), equal_nan=a.dtype.kind == "f")
        )
    if isinstance(a, float | np.floating):
        return bool(a == b) or bool(np.isnan(a) and np.isnan(b))
    return bool(a == b)


def test_preprocess(tmp_path, daily_run_data, au_test_config, data_regression, compare_summary):
    recorded = load_list(daily_run_data / "obs" / "test_obs_2022-12-07.pic.gz")
    output_file = tmp_path / "out" / "obs.pic.gz"

    result = CliRunner().invoke(
        tropomi_methane_preprocess.run_tropomi_preprocess,
        [
            "--source",
            str(daily_run_data / "tropomi" / "2022-12-07" / "*.nc"),
            "--output-file",
            str(output_file),
        ],
    )

    assert result.exit_code == 0, result.output
    obs_list = load_list(output_file)
    # First item is the domain, the rest are observations
    domain, observations = obs_list[0], obs_list[1:]
    assert len(observations) == 165

    # The domain copies the grid from MCIP's output
    with netCDF4.Dataset(
        daily_run_data / "mcip" / "2022-12-07" / "d01" / "METCRO3D_au-test_v1"
    ) as mcip:
        assert {name: np.asarray(domain[name]).tolist() for name in MCIP_ATTRIBUTES} == {
            name: np.asarray(mcip.getncattr(name)).tolist() for name in MCIP_ATTRIBUTES
        }, "the domain's grid differs from MCIP's"
    # The version is dynamic, so remove it from this test
    written = {
        name: value
        for name, value in domain.items()
        if name not in MCIP_ATTRIBUTES and name != "openmethane_version"
    }
    data_regression.check(clean(written), basename="tropomi_methane_domain")

    # The fields copied from the granule, each checked against its sounding there.
    # Soundings are found by position, since an observation's index isn't kept
    granule_file = next((daily_run_data / "tropomi" / "2022-12-07").glob("*.nc"))
    with netCDF4.Dataset(granule_file) as granule:
        pixels = {
            field: np.ma.getdata(granule[path][0]).reshape(-1, *granule[path].shape[3:])
            for field, path in GRANULE_FIELDS.items()
        }
    pixels["time"] = np.repeat(
        pixels["time"], pixels["latitude_center"].size // pixels["time"].size
    )
    pixel_at = {
        (lat, lon): index
        for index, (lat, lon) in enumerate(
            zip(pixels["latitude_center"], pixels["longitude_center"], strict=True)
        )
    }
    copied = {}
    for index, obs in enumerate(observations):
        pixel = pixel_at[(obs["latitude_center"], obs["longitude_center"])]
        expected = {field: pixels[field][pixel] for field in GRANULE_FIELDS}
        expected["time"] = datetime.datetime.strptime(expected["time"][:19], "%Y-%m-%dT%H:%M:%S")
        differ = [
            field
            for field in GRANULE_FIELDS
            if not np.array_equal(np.ma.getdata(obs[field]), expected[field])
        ]
        if differ:
            copied[index] = differ
    assert copied == {}, "observations differ from their soundings in the granule, by index"

    # The retrieval precision is stored alongside the uncertainty the inversion
    # weights by, which is a constant standing in for the whole error budget.
    assert [
        index
        for index, obs in enumerate(observations)
        if not 0.0 < obs["ch4_column_precision"] < 100.0
        or obs["ch4_column_precision"] == obs["uncertainty"]
    ] == []

    # Summaries of what the stage computes, so a new bundle's diff shows which moved
    computed = [
        name
        for name, value in observations[0].items()
        if name not in GRANULE_FIELDS
        and np.ndim(value) <= 1
        and np.asarray(value).dtype.kind in "iuf"
    ]
    summary = xr.Dataset(
        {
            name: (
                ("obs", f"{name}_level")[: np.ndim(observations[0][name]) + 1],
                np.stack([np.asarray(obs[name]) for obs in observations]),
            )
            for name in computed
        }
        | {
            "weight_grid": (
                "weight",
                np.concatenate([list(obs["weight_grid"].values()) for obs in observations]),
            )
        }
    )
    compare_summary({"tropomi_methane_obs": summary})

    # The daily run's observations, which the daily step and the forcing recordings
    # were made from, processed from the full granules rather than the bundle's cut.
    # Paired by time and position, so a missing observation is named
    recorded_domain = recorded[0]
    del domain["openmethane_version"], recorded_domain["openmethane_version"]
    assert [
        name
        for name in domain.keys() | recorded_domain.keys()
        if not same(domain.get(name), recorded_domain.get(name))
    ] == [], "the domain differs from the daily run's"

    def by_sounding(records):
        return {
            (obs["time"], obs["latitude_center"], obs["longitude_center"]): obs for obs in records
        }

    made, expected = by_sounding(observations), by_sounding(recorded[1:])
    assert len(made) == len(observations)
    assert {
        "missing": sorted(expected.keys() - made.keys()),
        "extra": sorted(made.keys() - expected.keys()),
        "differ": {
            sounding: sorted(
                name
                for name in obs.keys() | expected[sounding].keys()
                if name != "weight_grid" and not same(obs.get(name), expected[sounding].get(name))
            )
            for sounding, obs in made.items()
            if sounding in expected
        },
    } == {
        "missing": [],
        "extra": [],
        "differ": {sounding: [] for sounding in made.keys() & expected.keys()},
    }, "observations differ from the daily run's, by sounding"

    # The light-path weights: their cells and order exactly, their values to a tolerance
    weights = {}
    for sounding in made.keys() & expected.keys():
        made_weights = made[sounding]["weight_grid"]
        expected_weights = expected[sounding]["weight_grid"]
        if list(made_weights) != list(expected_weights):
            weights[sounding] = "cells differ"
            continue
        largest = max(abs(made_weights[cell] - expected_weights[cell]) for cell in made_weights)
        if largest > WEIGHT_TOLERANCE:
            weights[sounding] = largest
    assert weights == {}, (
        f"weight_grid differs from the daily run's by more than {WEIGHT_TOLERANCE}, by sounding"
    )


def test_preprocess_no_input_files(tmp_path, daily_run_data, au_test_config):
    """A day with no TROPOMI granules must still produce a domain-metadata file.

    Downstream steps (ObservationData.from_file, the obs operator) read this
    file unconditionally, so a day with an instrument outage or no overpass
    must not be silently skipped.
    """

    output_file = tmp_path / "out.pkl.gz"
    runner = CliRunner()
    result = runner.invoke(
        tropomi_methane_preprocess.run_tropomi_preprocess,
        [
            "--source",
            str(tmp_path / "no-such-dir" / "*.nc4"),
            "--output-file",
            str(output_file),
        ],
    )

    assert result.exit_code == 0, result.output
    assert output_file.exists()

    obs_list = load_list(output_file)
    assert len(obs_list) == 1

    domain = obs_list[0]
    assert domain["is_lite"] is False
