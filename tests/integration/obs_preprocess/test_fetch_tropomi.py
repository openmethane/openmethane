"""What fetch_tropomi asks the catalogue for, on the au-test domain"""

import xarray as xr
from scripts.obs_preprocess import fetch_tropomi

from openmethane.domain.reader import domain_bounding_box


def test_domain_bounding_box_covers_the_real_domain(au_test_domain):
    """
    The box has to cover the whole domain, not just its cell centres

    tropomi_methane_preprocess.py accepts observations out to the outermost cell
    corners, so a box drawn through the centres would exclude granules that only
    clip the edge of the domain.
    """
    with xr.open_dataset(au_test_domain) as ds:
        latitude = ds["lat"].to_numpy()
        longitude = ds["lon"].to_numpy()

    lon_min, lat_min, lon_max, lat_max = domain_bounding_box(
        au_test_domain, fetch_tropomi.CATALOGUE_CRS
    )

    assert lon_min < longitude.min()
    assert lat_min < latitude.min()
    assert lon_max > longitude.max()
    assert lat_max > latitude.max()
