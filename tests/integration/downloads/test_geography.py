"""
Check UCAR still serves the geography data archives `create-domain` fetches

The high-resolution archive is 2.8 GB, so the test asks only for each
archive's headers. A changed archive shows as a different size here; the
geogrid test downloads the low-resolution one and USGS land use with lakes,
but only when its cache is empty.
"""

import pytest

from openmethane.domain.geography import ARCHIVES, GeographyArchive
from openmethane.util.download import TIMEOUT_SECONDS, create_session

pytestmark = pytest.mark.network


@pytest.mark.parametrize("archive", ARCHIVES, ids=lambda archive: archive.name)
def test_ucar_serves_the_archive(archive: GeographyArchive):
    response = create_session().head(archive.url, allow_redirects=True, timeout=TIMEOUT_SECONDS)

    assert response.status_code == 200
    assert int(response.headers.get("Content-Length", 0)) == archive.size
