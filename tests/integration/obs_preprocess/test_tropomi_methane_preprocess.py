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

    # The retrieval precision is stored alongside the uncertainty the inversion
    # weights by, which is a constant standing in for the whole error budget.
    for obs in observations:
        assert 0.0 < obs["ch4_column_precision"] < 100.0
        assert obs["ch4_column_precision"] != obs["uncertainty"]

    # Summaries of the values, so a new bundle's diff shows which moved
    numeric = [
        name
        for name, value in observations[0].items()
        if np.ndim(value) <= 1 and np.asarray(value).dtype.kind in "iuf"
    ]
    summary = xr.Dataset(
        {
            name: (
                ("obs", f"{name}_level")[: np.ndim(observations[0][name]) + 1],
                np.stack([np.asarray(obs[name]) for obs in observations]),
            )
            for name in numeric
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
    # were made from, processed from the full granules rather than the bundle's cut
    recorded_domain, recorded_observations = recorded[0], recorded[1:]
    del domain["openmethane_version"], recorded_domain["openmethane_version"]
    assert same(domain, recorded_domain), "the domain differs from the daily run's"
    assert len(observations) == len(recorded_observations)
    differences = {
        index: sorted(
            name
            for name in obs.keys() | expected.keys()
            if not same(obs.get(name), expected.get(name))
        )
        for index, (obs, expected) in enumerate(
            zip(observations, recorded_observations, strict=True)
        )
    }
    assert {index: names for index, names in differences.items() if names} == {}, (
        "observations differ from the daily run's, by index: fields that differ"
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
