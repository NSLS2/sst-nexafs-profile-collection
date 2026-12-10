#!/usr/bin/bash
# Start the camera bridge (sim only). With NBS_CAMERA_SRC set (dev mode),
# install nbs-sim from that checkout first; give hatch-vcs a version, since
# the checkout's git dir may not be mounted.
set -e
set -o xtrace
if [[ -n "${NBS_CAMERA_SRC:-}" ]]; then
    SETUPTOOLS_SCM_PRETEND_VERSION=0.2.99 pip install --no-deps -e "$NBS_CAMERA_SRC"
fi
if ! command -v nbs-sim-camera > /dev/null; then
    echo "nbs-sim-camera is not installed in this image; start camera-bridge with --dev" \
         "(see README, Sim pods). Exiting."
    exit 0
fi
exec nbs-sim-camera --config startup/cameras.sim.toml
