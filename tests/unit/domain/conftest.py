import pathlib

import pytest

from openmethane.domain import geography
from openmethane.domain.geography import HIGH_RES, LOW_RES, MODIS_15S_LAKE

# The dataset folders each stub archive unpacks to
DATASETS = {
    HIGH_RES.name: ["albedo_modis", "modis_landuse_20class_30s_with_lakes", "topo_gmted2010_30s"],
    LOW_RES.name: ["albedo_modis", "modis_landuse_20class_5m_with_lakes"],
    MODIS_15S_LAKE.name: ["modis_landuse_20class_15s_with_lakes"],
}


@pytest.fixture
def stub_fetch(monkeypatch):
    """
    Replace the download with one that unpacks each archive's dataset folders
    at once, recording the URL and hash it was asked for.
    """
    calls = []

    def fetch_archive(url, sha256, dest, *, session=None):
        calls.append((url, sha256, pathlib.Path(dest)))
        archive = next(a for a in geography.ARCHIVES if a.url == url)
        for name in DATASETS[archive.name]:
            (pathlib.Path(dest) / archive.root / name).mkdir(parents=True, exist_ok=True)
        return pathlib.Path(dest)

    monkeypatch.setattr(geography, "fetch_archive", fetch_archive)
    return calls
