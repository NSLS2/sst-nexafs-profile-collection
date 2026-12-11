#!/usr/bin/env bash
# Build profile images with podman-compose.
#   no args : the pre-existing services only (DEFAULT_SERVICES below)
#   <svc>...: the named services (also the TES images, which are built only
#             when named: dastard, bahama, tes-ioc)
# TES images are pinned:
#   dastard -> DASTARD_REF (below, single source of truth)
#   bahama  -> short sha of $BAHAMA_SRC   (default ~/work/nsls-ii-sst/bahama)
#   tes-ioc -> short sha of $TES_IOC_SRC  (default ~/work/nsls-ii-sst/tes-ioc)
# with "-dirty" appended when the source tree has uncommitted changes.
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

cd -- "${ROOT_DIR}"

DASTARD_REF="v0.3.10"
DEFAULT_SERVICES=(bluesky queueserver gui sim microcal-daq)

export BAHAMA_SRC="${BAHAMA_SRC:-${HOME}/work/nsls-ii-sst/bahama}"
export TES_IOC_SRC="${TES_IOC_SRC:-${HOME}/work/nsls-ii-sst/tes-ioc}"
export DASTARD_REF

services=("$@")
if [[ ${#services[@]} -eq 0 ]]; then
  services=("${DEFAULT_SERVICES[@]}")
fi
want() { local s; for s in "${services[@]}"; do [[ $s == "$1" ]] && return 0; done; return 1; }

# src_ref <dir> <marker-file>: short sha (+ -dirty), or fail loudly.
src_ref() {
  local dir="$1" marker="$2" ref
  if [[ ! -f "${dir}/${marker}" ]]; then
    echo "build-images.sh: ${dir}/${marker} not found; set the source dir env var to a checkout" >&2
    exit 1
  fi
  if ! ref="$(git -C "${dir}" rev-parse --short HEAD 2>/dev/null)"; then
    echo "build-images.sh: ${dir} is not a git repo with commits; cannot compute ref" >&2
    exit 1
  fi
  if [[ -n "$(git -C "${dir}" status --porcelain)" ]]; then
    ref="${ref}-dirty"
  fi
  echo "${ref}"
}

if want bahama; then
  BAHAMA_REF="$(src_ref "${BAHAMA_SRC}" go.mod)"
  export BAHAMA_REF
fi
if want tes-ioc; then
  TES_IOC_REF="$(src_ref "${TES_IOC_SRC}" pyproject.toml)"
  export TES_IOC_REF
fi

if [[ -n "${BUILD_IMAGES_DRY_RUN:-}" ]]; then
  echo "services: ${services[*]}"
  echo "DASTARD_REF=${DASTARD_REF} BAHAMA_REF=${BAHAMA_REF:-} TES_IOC_REF=${TES_IOC_REF:-}"
  exit 0
fi

podman-compose --podman-build-args="--ulimit nofile=65536:65536" -f docker-compose.build.yml build "${services[@]}"

# Add the version tag next to :latest (compose only sets one tag).
if want dastard; then podman tag nexafs-dastard:latest "nexafs-dastard:${DASTARD_REF}"; fi
if want bahama; then podman tag nexafs-bahama:latest "nexafs-bahama:${BAHAMA_REF}"; fi
if want tes-ioc; then podman tag nexafs-tes-ioc:latest "nexafs-tes-ioc:${TES_IOC_REF}"; fi
