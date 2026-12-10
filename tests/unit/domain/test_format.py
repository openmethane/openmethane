import logging

import numpy as np
import pytest
import xarray as xr

from openmethane.domain import DOMAIN_FORMAT_VERSION, DomainFormatError, open_domain


def write_domain_file(path, attributes):
    xr.Dataset({"land_mask": (("y", "x"), np.ones((2, 2)))}, attrs=attributes).to_netcdf(path)
    return path


def test_opens_a_file_without_a_format_version_with_a_warning(tmp_path, caplog):
    path = write_domain_file(tmp_path / "domain.old.nc", {"domain_name": "old"})

    with caplog.at_level(logging.WARNING), open_domain(path) as ds:
        assert ds.attrs["domain_name"] == "old"

    assert "has no domain_format_version" in caplog.text


def test_opens_a_file_in_the_current_format_without_a_warning(tmp_path, caplog):
    path = write_domain_file(
        tmp_path / "domain.new.nc", {"domain_format_version": DOMAIN_FORMAT_VERSION}
    )

    with caplog.at_level(logging.WARNING), open_domain(path) as ds:
        assert ds.attrs["domain_format_version"] == DOMAIN_FORMAT_VERSION

    assert caplog.text == ""


def test_refuses_a_file_in_a_newer_format(tmp_path):
    path = write_domain_file(
        tmp_path / "domain.future.nc", {"domain_format_version": DOMAIN_FORMAT_VERSION + 1}
    )

    with pytest.raises(DomainFormatError, match="reads up to version"):
        open_domain(path)
