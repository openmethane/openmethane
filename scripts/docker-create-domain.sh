#!/usr/bin/env bash
#
# Create the domains in a spec, running `create-domain prepare`, `geogrid` and
# `from-geogrid` in the openmethane image.
#
#   scripts/docker-create-domain.sh SPEC OUTPUT_DIR
#
# Each domain is written to OUTPUT_DIR/<name>/<version>/. Settings, from the
# environment:
#
#   GEOG_DATA_PATH  WPS's static geography data, used as it is. Without it,
#                   the data the spec needs is downloaded into GEOG_CACHE.
#   GEOG_CACHE      Where downloaded geography data is kept. Default data/geog.
#   WORK_DIR        The working folder, which must not exist or be empty.
#                   Default data/create-domain/<spec name>-<time>.
#   OPENMETHANE_IMAGE, BUILD_LOCAL_DOCKER  As for the other docker-* scripts.

set -Eeo pipefail

if (( $# != 2 )); then
  echo "Usage: $0 SPEC OUTPUT_DIR" >&2
  exit 2
fi

SCRIPT_DIR=$( cd -- "$( dirname -- "${BASH_SOURCE[0]}" )" &> /dev/null && pwd )
source "$SCRIPT_DIR/docker-common.sh"

SPEC=$(realpath "$1")
OUTPUT_DIR=$(realpath -m "$2")
if [[ ! -f "$SPEC" ]]; then
  echo "Error: the spec $SPEC doesn't exist" >&2
  exit 2
fi

# A folder given is mounted read-only and used as it is; otherwise geogrid
# fetches what the spec needs into the cache.
if [[ -n "$GEOG_DATA_PATH" ]]; then
  if [[ ! -d "$GEOG_DATA_PATH" ]]; then
    echo "Error: the geography data folder $GEOG_DATA_PATH doesn't exist" >&2
    exit 2
  fi
  GEOG_MOUNT=(-v "$(realpath "$GEOG_DATA_PATH")":/app/data/geog:ro)
  GEOG_ARGS=(--geog-data-path /app/data/geog)
else
  GEOG_CACHE=$(realpath -m "${GEOG_CACHE:-data/geog}")
  mkdir -p "$GEOG_CACHE"
  GEOG_MOUNT=(-v "$GEOG_CACHE":/app/data/geog)
  GEOG_ARGS=(--geog-cache /app/data/geog)
fi

WORK_DIR=$(realpath -m "${WORK_DIR:-"data/create-domain/$(basename "$SPEC" .yaml)-$(date +%Y%m%dT%H%M%S)"}")
mkdir -p "$WORK_DIR" "$OUTPUT_DIR"

# The same paths inside the container
run() {
  docker run --rm \
    -v "$SPEC":/app/data/spec.yaml:ro \
    "${GEOG_MOUNT[@]}" \
    -v "$WORK_DIR":/app/data/work \
    -v "$OUTPUT_DIR":/app/data/domains \
    "$OPENMETHANE_IMAGE" create-domain "$@"
}

echo "Creating the domains in $SPEC, working in $WORK_DIR"
run prepare /app/data/spec.yaml /app/data/work
run geogrid /app/data/work "${GEOG_ARGS[@]}"
run from-geogrid /app/data/work /app/data/domains
echo "Wrote the domains to $OUTPUT_DIR"
