"""
Check GDEX still serves the FNL analyses where `fnl_url` says they are

Each analysis is about 480 MB, so the test asks only for its headers. The WRF
test downloads them, but only when its cache is empty.
"""

import datetime

import pytest

from openmethane.util.download import TIMEOUT_SECONDS, create_session
from openmethane.wrf.fnl import fnl_url

pytestmark = pytest.mark.network


@pytest.mark.parametrize(
    "time",
    [
        # The au-test day the WRF test runs
        datetime.datetime(2022, 12, 7),
        # A recent analysis, as the daily runs fetch
        datetime.datetime(2026, 11, 1),
    ],
    ids=str,
)
def test_gdex_serves_the_analysis(time):
    response = create_session().head(fnl_url(time), allow_redirects=True, timeout=TIMEOUT_SECONDS)

    assert response.status_code == 200
    assert int(response.headers["Content-Length"]) > 0
