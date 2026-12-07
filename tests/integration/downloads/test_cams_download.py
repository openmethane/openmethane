"""
Check the ADS still serves the CAMS inversion as `cams_download` asks for it

Needs ADS credentials, from `~/.cdsapirc` or `CDSAPI_URL` and `CDSAPI_KEY`. The
month is a 2.2 GB global file, so the test downloads only its first bytes.
"""

import pytest

from openmethane.cmaq_preprocess.cams_download import (
    INVERSION_DEFAULT_VERSION,
    download_in_ranges,
    request_inversion_month,
)

# The ADS queues the request, which took 82 s when this was written
pytestmark = [pytest.mark.network, pytest.mark.slow]


def test_the_ads_serves_a_month_of_the_inversion_in_byte_ranges(tmp_path):
    destination = tmp_path / "start.zip"

    result = request_inversion_month(2022, 12, INVERSION_DEFAULT_VERSION)
    download_in_ranges(result.location, destination, size=4)

    # A global month, so far larger than any domain's cut
    assert result.content_length > 1_000_000_000
    # A zip's signature, since retrieve_inversion_month unzips what it downloads
    assert destination.read_bytes() == b"PK\x03\x04"
