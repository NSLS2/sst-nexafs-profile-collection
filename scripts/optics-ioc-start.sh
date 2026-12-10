#!/usr/bin/bash
# Start the optics IOC (sim only). With NBS_OPTICS_IOC_SRC set (dev mode),
# install nbs-sim from that checkout first; give hatch-vcs a version, since
# the checkout's git dir may not be mounted. The xrt backend needs xrt, which
# the image doesn't have yet: install it when the layout asks for it.
set -e
set -o xtrace
if [[ -n "${NBS_OPTICS_IOC_SRC:-}" ]]; then
    SETUPTOOLS_SCM_PRETEND_VERSION=0.2.99 pip install --no-deps -e "$NBS_OPTICS_IOC_SRC"
fi
if grep -Eq '^[[:space:]]*backend[[:space:]]*=[[:space:]]*"xrt"' startup/beam_optics.sim.toml 2>/dev/null \
        && ! python -c "import xrt" 2> /dev/null; then
    pip install --quiet "xrt>=2.0"
fi
if ! command -v nbs-optics-ioc > /dev/null; then
    echo "nbs-optics-ioc is not installed in this image; start optics-ioc with --dev" \
         "(see README, Sim pods). Exiting."
    exit 0
fi
nbs-optics-ioc --map startup/beam_map.toml --layout startup/beam_optics.sim.toml --list-pvs
