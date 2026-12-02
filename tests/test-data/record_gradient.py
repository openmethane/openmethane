"""
Record one gradient evaluation at the prior in a daily run's folder, for the
adjoint's contract test.

The daily workflow runs the adjoint forward only, and the monthly workflow
deletes each iteration's CMAQ files, so neither leaves a backward run with
the forcing our code writes. This runs the transforms that
`openmethane.fourdvar._main_driver.gradient_func` runs up to the backward run,
from the prior, without cleaning up, and leaves their files in
`${STORE_PATH}/run-cmaq`. It repeats the daily run's forward run, which gives
the same output.

First it copies `make_template.py`'s zero-forcing backward run (see its
docstring) to `${STORE_PATH}/run-cmaq/zero-forcing`, since the gradient
evaluation replaces it. The stub adjoint replays that copy when its forcing
is all zero.

Run it in the image after the daily workflow, with the daily run's
configuration, as in "Open Methane test data" in docs/guides/testing.md.
"""

import os
import shutil
import sys

import netCDF4

import openmethane.fourdvar.datadef as d
import openmethane.fourdvar.util.date_handle as dt
from openmethane.fourdvar._transform import transform
from openmethane.fourdvar.params import cmaq_config, date_defn
from openmethane.fourdvar.params.input_defn import obs_file, prior_file


def save_zero_forcing_run():
    """Copy the backward output make_template.py left, after checking its forcing was zero"""
    day = date_defn.start_date
    destination = os.path.join(cmaq_config.cmaq_base, "zero-forcing")
    if os.path.exists(destination):
        sys.exit(
            f"{destination} exists, so this run is recorded already. Make the daily run again."
        )
    force = dt.replace_date(cmaq_config.force_file, day)
    with netCDF4.Dataset(force) as dataset:
        if dataset["CH4"][:].any():
            sys.exit(f"{force} isn't all zero. Run record_gradient.py after make_template.py.")
    os.makedirs(destination)
    for template in cmaq_config.wipeout_bwd_list:
        path = dt.replace_date(template, day)
        if os.path.exists(path):
            shutil.copy2(path, destination)


def main():
    save_zero_forcing_run()
    physical = d.PhysicalData.from_file(prior_file)
    observed = d.ObservationData.from_file(obs_file)

    model_input = transform(physical, d.ModelInputData)
    model_output = transform(model_input, d.ModelOutputData)
    simulated = transform(model_output, d.ObservationData)

    residual = d.ObservationData.get_residual(observed, simulated)
    weighted_residual = d.ObservationData.error_weight(residual)
    forcing = transform(weighted_residual, d.AdjointForcingData)
    transform(forcing, d.SensitivityData)


if __name__ == "__main__":
    main()
