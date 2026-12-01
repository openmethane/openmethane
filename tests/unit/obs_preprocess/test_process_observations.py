"""Tests for running the observation operator over a granule's soundings."""

import time

from scripts.obs_preprocess import tropomi_methane_preprocess


class _FakeObs:
    valid = True

    def __init__(self, index):
        self.index = index


def _slow_first(val):
    """Stand-in for time_wrapper: earlier observations take longer to finish."""
    _, obs_variables, _ = val
    time.sleep(0.05 * (5 - obs_variables["index"]))
    return _FakeObs(obs_variables["index"])


def test_process_observations_keeps_input_order(monkeypatch):
    """Observations are written in input order, whatever order they finish in.

    With several workers, the later observations here finish first, so the
    records would come back reversed if the pool returned them as they finished
    (issue #341).
    """
    monkeypatch.setattr(tropomi_methane_preprocess, "N_CPUS", 4)
    monkeypatch.setattr(tropomi_methane_preprocess, "time_wrapper", _slow_first)

    obs_collection = [({"index": i}, None) for i in range(6)]
    obs_list = tropomi_methane_preprocess.process_observations(obs_collection, max_process_time=5)

    assert [obs.index for obs in obs_list] == list(range(6))
