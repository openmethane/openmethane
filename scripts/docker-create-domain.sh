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
#   GEOG_DATA_PATH  WPS's static geography data. Default data/geog/WPS_GEOG,
#                   downloaded with scripts/download-geog.sh if it's missing.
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

GEOG_DATA_PATH=${GEOG_DATA_PATH:-"data/geog/WPS_GEOG"}
if [[ ! -d "$GEOG_DATA_PATH" ]]; then
  if [[ "$GEOG_DATA_PATH" != "data/geog/WPS_GEOG" ]]; then
    echo "Error: the geography data folder $GEOG_DATA_PATH doesn't exist" >&2
    exit 2
  fi
  echo "Downloading WPS's geography data into data/geog"
  bash "$SCRIPT_DIR/download-geog.sh"
fi
GEOG_DATA_PATH=$(realpath "$GEOG_DATA_PATH")

WORK_DIR=$(realpath -m "${WORK_DIR:-"data/create-domain/$(basename "$SPEC" .yaml)-$(date +%Y%m%dT%H%M%S)"}")
mkdir -p "$WORK_DIR" "$OUTPUT_DIR"

# The same paths inside the container
run() {
  docker run --rm \
    -v "$SPEC":/app/data/spec.yaml:ro \
    -v "$GEOG_DATA_PATH":/app/data/geog:ro \
    -v "$WORK_DIR":/app/data/work \
    -v "$OUTPUT_DIR":/app/data/domains \
    "$OPENMETHANE_IMAGE" create-domain "$@"
}

echo "Creating the domains in $SPEC, working in $WORK_DIR"
run prepare /app/data/spec.yaml /app/data/work
run geogrid /app/data/work --geog-data-path /app/data/geog
run from-geogrid /app/data/work /app/data/domains
echo "Wrote the domains to $OUTPUT_DIR"
