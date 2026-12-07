"""Fixtures shared by the integration tests"""

import pytest


@pytest.fixture
def au_test_domain(openmethane_data, monkeypatch):
    """Point DOMAIN_FILE at the au-test domain, as `au_test_config` does"""
    domain_file = openmethane_data / "domains" / "au-test" / "v1" / "domain.au-test.nc"
    monkeypatch.setenv("DOMAIN_FILE", str(domain_file))

    return domain_file
