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

Run it in the image after the daily workflow, with the daily run's
configuration, as in "Daily run test data" in docs/guides/testing.md.
"""

import openmethane.fourdvar.datadef as d
from openmethane.fourdvar._transform import transform
from openmethane.fourdvar.params.input_defn import obs_file, prior_file


def main():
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
