# syntax=docker/dockerfile:1
# Adapted from https://github.com/astral-sh/uv-docker-example/blob/main/standalone.Dockerfile

# Secret management
FROM segment/chamber:2 AS chamber

# The models: CMAQ, CMAQ-Adjoint, and WRF with WPS, as Debian packages attached
# to their GitHub releases. Each is fetched into its own stage, pinned by URL
# and checksum, and installed from a bind mount on that stage below, so the .deb
# never becomes part of an image layer.
#
# Changing a version changes the model that produces the results, so treat it
# as a possible change to science outputs. To try an unmerged model change,
# replace a stage when building, without editing this file; see "Testing an
# unmerged model change" in docs/guides/development.md. A pin to a `dev-pr`
# pre-release is for testing only, and CI fails if one is merged.

# https://github.com/openmethane/CMAQ: MCIP, ICON and BCON
FROM scratch AS cmaq-deb
ADD --checksum=sha256:c33db19dba4d78d8b66c5c48da167ba0c45d0f270d7b86b0f9226e9c2173256b \
    https://github.com/openmethane/CMAQ/releases/download/v1.2.0/openmethane-cmaq_1.2.0_amd64.deb /

# https://github.com/openmethane/CMAQ-Adjoint: ADJOINT_FWD and ADJOINT_BWD
FROM scratch AS cmaq-adjoint-deb
ADD --checksum=sha256:6ca0028960aec72ff8d8380500c93b776977203bca4129d9cf0d54fe9307486c \
    https://github.com/openmethane/CMAQ-Adjoint/releases/download/v2.2.0/openmethane-cmaq-adjoint_2.2.0_amd64.deb /

# https://github.com/openmethane/build-wrf: WRF and WPS, in /opt/wrf and /opt/wps
FROM scratch AS wrf-deb
ADD --checksum=sha256:e45b2a0aa45fb69a90798ac1444ead2e59d528690e220dcc616f8d92fb771500 \
    https://github.com/openmethane/build-wrf/releases/download/v4.5.1-1/openmethane-wrf_4.5.1-1_amd64.deb /

# First, build the application in the `/app` directory
FROM ghcr.io/astral-sh/uv:trixie-slim AS builder
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy

# Configure the Python directory so it is consistent
ENV UV_PYTHON_INSTALL_DIR=/python

# Only use the managed Python version
ENV UV_PYTHON_PREFERENCE=only-managed

WORKDIR /app

# Install Python before the project for caching
RUN --mount=type=bind,source=.python-version,target=.python-version \
    uv python install

# install dependencies from pyproject.toml without the app, to create a
# cacheable layer that changes less frequently than the app code
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --locked --no-install-project --no-dev

# install the app + dependencies using the uv cache from the previous step
COPY . /app
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev

# Then, use a final image without uv for our runtime environment
FROM debian:trixie-slim

# These will be overwritten in GHA due to https://github.com/docker/metadata-action/issues/295
# These must be duplicated in .github/workflows/build_docker.yaml
LABEL org.opencontainers.image.title="Open Methane"
LABEL org.opencontainers.image.description="Open Methane model and tools"
LABEL org.opencontainers.image.authors="Peter Rayner <peter.rayner@superpowerinstitute.com.au>, Jared Lewis <jared.lewis@climate-resource.com>"
LABEL org.opencontainers.image.vendor="The Superpower Institute"

# OPENMETHANE_VERSION will be overridden in release builds with semver vX.Y.Z
ARG OPENMETHANE_VERSION=development
# Make the $OPENMETHANE_VERSION available as an env var inside the container
ENV OPENMETHANE_VERSION=$OPENMETHANE_VERSION

LABEL org.opencontainers.image.version="${OPENMETHANE_VERSION}"

# Setup the environment variables required to run the project
# These can be overwritten at runtime
ENV TARGET=docker

# Setup a non-root user
RUN groupadd --system --gid 1000 app \
 && useradd --system --gid 1000 --uid 1000 --create-home app

# Install the models. apt installs the libraries, mpich and csh they declare in
# their Depends, so nothing here lists them. The bind mounts mean the .deb files
# are not left in the image. The file names are matched, rather than every .deb,
# because a CMAQ build also makes openmethane-cmaq-dev, which isn't wanted here.
RUN --mount=type=bind,from=cmaq-deb,target=/debs/cmaq \
    --mount=type=bind,from=cmaq-adjoint-deb,target=/debs/cmaq-adjoint \
    --mount=type=bind,from=wrf-deb,target=/debs/wrf <<EOT
set -e
apt-get update -qy
apt-get install -qyy \
    -o APT::Install-Recommends=false \
    -o APT::Install-Suggests=false \
    /debs/cmaq/openmethane-cmaq_*.deb \
    /debs/cmaq-adjoint/openmethane-cmaq-adjoint_*.deb \
    /debs/wrf/openmethane-wrf_*.deb

apt-get clean
rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*
EOT

# Install the bare minimum software requirements. make is only for running the
# tests inside the image (`make test`); nothing here compiles, so there is no
# compiler. csh comes in with the models above.
RUN <<EOT
set -e
apt-get update -qy
apt-get install -qyy \
    -o APT::Install-Recommends=false \
    -o APT::Install-Suggests=false \
    make \
    nco \
    jq \
    curl \
    tree \
    tini

apt-get clean
rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*
EOT

# Where the WRF step finds them
ENV WRF_INSTALL_DIR=/opt/wrf \
  WPS_INSTALL_DIR=/opt/wps

# The models are also checked at the paths the WRF step and .env.docker* point
# at, in case a package changes where it installs.
COPY docker/check-binaries.sh /usr/local/bin/check-binaries.sh
RUN check-binaries.sh --command mpirun --command csh \
    --package openmethane-cmaq --package openmethane-cmaq-adjoint \
    --package openmethane-wrf \
    /opt/wrf /opt/wps /opt/cmaq/bin \
 && test -x /opt/wrf/main/wrf.exe \
 && test -x /opt/wrf/main/real.exe \
 && test -x /opt/wps/ungrib.exe \
 && test -x /opt/wps/metgrid.exe \
 && test -x /opt/wps/link_grib.csh \
 && test -x /opt/wps/geogrid.exe \
 && test -f /opt/wps/geogrid/GEOGRID.TBL \
 && test -f /opt/wps/metgrid/METGRID.TBL \
 && test -f /opt/wps/ungrib/Variable_Tables/Vtable.GFS \
 && test -n "$(ls /opt/wrf/run)" \
 && test -x /opt/cmaq/bin/mcip.exe \
 && test -x /opt/cmaq/bin/ICON_CH4only/ICON_CH4only \
 && test -x /opt/cmaq/bin/BCON_CH4only/BCON_CH4only \
 && test -x /opt/cmaq/bin/ADJOINT_FWD \
 && test -x /opt/cmaq/bin/ADJOINT_BWD

# Secret management
COPY --from=chamber /chamber /bin/chamber

# Copy python and the virtual environment
COPY --from=builder --chown=python:python /python /python

ENV PYTHONFAULTHANDLER=1 \
  PYTHONUNBUFFERED=1 \
  PYTHONHASHSEED=random

# Copy the application from the builder
COPY --from=builder --chown=app:app /app /app

# Install ca-certificates after the application, unlike the packages above, so
# any change to the repo reinstalls it and picks up trust store updates
RUN <<EOT
set -e
apt-get update -qy
apt-get install -qyy \
    -o APT::Install-Recommends=false \
    -o APT::Install-Suggests=false \
    ca-certificates

apt-get clean
rm -rf /var/lib/apt/lists/* /tmp/* /var/tmp/*
EOT

# Place executables in the environment at the front of the path
ENV PATH="/app/.venv/bin:$PATH"

# EXPERIMENT for #421/#422, not for merging: replace real.exe and wrf.exe with
# the build the earlier successful runs used, WRF 4.5.1 built with conda
# gfortran 10.4 and MPICH 4.2.1, as shipped in setup-wrf 0.8.0. WPS stays the
# gfortran 14 build above, so met_em files are made as in the failing runs.
#
# The old binaries need the conda runtime they ran with in setup-wrf, its
# /opt/venv. It isn't put on the global LD_LIBRARY_PATH, which would also load
# conda's HDF5 and netCDF into openmethane's Python. A wrapper mpirun, ahead of
# Debian's on PATH, sets it for the ranks only: in the WRF stage only real.exe
# and wrf.exe run under mpirun. setup-wrf kept the WRF tree in /opt/wrf/WRF.
RUN rm -rf /opt/wrf
COPY --from=ghcr.io/openmethane/setup-wrf:0.8.0 /opt/wrf/WRF /opt/wrf
COPY --from=ghcr.io/openmethane/setup-wrf:0.8.0 /opt/venv /opt/venv
COPY --chmod=755 <<'EOF' /usr/local/bin/mpirun
#!/bin/sh
# Runs real.exe and wrf.exe with the conda runtime they were built against
export LD_LIBRARY_PATH="/opt/venv/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
echo "experiment #425: running $* with conda MPICH and the gfortran 10.4 WRF" >&2
exec /opt/venv/bin/mpirun "$@"
EOF
# Fail the build unless the swapped binaries resolve their Fortran runtime and
# MPI from the conda runtime. The rest is printed for the build log.
RUN <<EOT
set -ex
test "$(command -v mpirun)" = /usr/local/bin/mpirun
for exe in /opt/wrf/main/wrf.exe /opt/wrf/main/real.exe; do
  LD_LIBRARY_PATH=/opt/venv/lib ldd "$exe"
  ! LD_LIBRARY_PATH=/opt/venv/lib ldd "$exe" | grep "not found"
  LD_LIBRARY_PATH=/opt/venv/lib ldd "$exe" | grep -q "libgfortran.so.5 => /opt/venv/lib/"
  LD_LIBRARY_PATH=/opt/venv/lib ldd "$exe" | grep -q "libmpi.* => /opt/venv/lib/"
done
strings /opt/wrf/main/wrf.exe | grep "GCC: (" | sort -u || true
ls /opt/venv/conda-meta | grep -E "^(gfortran|libgfortran|mpich|hdf5|libnetcdf|netcdf-fortran)" || true
LD_LIBRARY_PATH=/opt/venv/lib /opt/venv/bin/mpirun --version | head -3
EOT

# Use the non-root user to run our application
USER app

WORKDIR /app

# tini forwards all signals to real entrypoint
# The debug entrypoint is temporary, and wraps docker-entrypoint.sh to log what
# each container costs. Point this back at docker-entrypoint.sh to remove it.
ENTRYPOINT ["tini", "--", "/app/scripts/docker-entrypoint-debug.sh"]
CMD ["/bin/bash"]
