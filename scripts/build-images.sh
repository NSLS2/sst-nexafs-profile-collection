#!/usr/bin/env bash
# Build profile images with podman-compose. For the TES images, the pinned
# ref is computed here and passed as a build arg / used as an extra tag:
#   dastard -> v0.3.10 (DASTARD_REF in docker-compose.build.yml)
#   bahama  -> short sha of $BAHAMA_SRC   (default ~/work/nsls-ii-sst/bahama)
#   tes-ioc -> short sha of $TES_IOC_SRC  (default ~/work/nsls-ii-sst/tes-ioc)
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

cd -- "${ROOT_DIR}"

export BAHAMA_SRC="${BAHAMA_SRC:-${HOME}/work/nsls-ii-sst/bahama}"
export TES_IOC_SRC="${TES_IOC_SRC:-${HOME}/work/nsls-ii-sst/tes-ioc}"

services=("$@")
want() { [[ ${#services[@]} -eq 0 ]] && return 1; local s; for s in "${services[@]}"; do [[ $s == "$1" ]] && return 0; done; return 1; }

if want bahama; then
  BAHAMA_REF="$(git -C "${BAHAMA_SRC}" rev-parse --short HEAD)"
  export BAHAMA_REF
fi
if want tes-ioc; then
  TES_IOC_REF="$(git -C "${TES_IOC_SRC}" rev-parse --short HEAD)"
  export TES_IOC_REF
fi

podman-compose --podman-build-args="--ulimit nofile=65536:65536" -f docker-compose.build.yml build "${services[@]}"

# Add the version tag next to :latest (compose only sets one tag).
if want dastard; then podman tag nexafs-dastard:latest nexafs-dastard:v0.3.10; fi
if want bahama; then podman tag nexafs-bahama:latest "nexafs-bahama:${BAHAMA_REF}"; fi
if want tes-ioc; then podman tag nexafs-tes-ioc:latest "nexafs-tes-ioc:${TES_IOC_REF}"; fi
