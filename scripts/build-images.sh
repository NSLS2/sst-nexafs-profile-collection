#!/usr/bin/env bash
# Build profile images with podman-compose.
#   no args : the pre-existing services only (DEFAULT_SERVICES below)
#   <svc>...: the named services (also the TES images, which are built only
#             when named: dastard, bermuda, tes-ioc)
# TES images are pinned and built from git, never from a working directory:
#   dastard -> DASTARD_REF (below, single source of truth)
#   bermuda  -> `git archive` of $BERMUDA_REF in $BERMUDA_SRC
#              (default ref agent-dev; default dir ~/work/nsls-ii-sst/bermuda)
#   tes-ioc -> `git archive` of $TES_IOC_REF in $TES_IOC_SRC
#              (default ref agent-dev; default dir ~/work/nsls-ii-sst/tes-ioc)
# The ref is resolved to a sha; the image tag and version label are its short
# sha. The build context is a temp export of exactly that commit (removed on
# exit), so untracked files, .pixi and local edits cannot enter the image.
# A worktree path also works as SRC (git archive reads the shared repo).
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd -- "${SCRIPT_DIR}/.." && pwd)"

cd -- "${ROOT_DIR}"

DASTARD_REF="v0.3.10"
DEFAULT_SERVICES=(bluesky queueserver gui sim microcal-daq)

BERMUDA_SRC="${BERMUDA_SRC:-${HOME}/work/nsls-ii-sst/bermuda}"
TES_IOC_SRC="${TES_IOC_SRC:-${HOME}/work/nsls-ii-sst/tes-ioc}"
BERMUDA_REF="${BERMUDA_REF:-agent-dev}"
TES_IOC_REF="${TES_IOC_REF:-agent-dev}"
export DASTARD_REF

services=("$@")
if [[ ${#services[@]} -eq 0 ]]; then
  services=("${DEFAULT_SERVICES[@]}")
fi
want() { local s; for s in "${services[@]}"; do [[ $s == "$1" ]] && return 0; done; return 1; }

# resolve_sha <dir> <ref>: full commit sha, or fail loudly.
resolve_sha() {
  local dir="$1" ref="$2" sha
  if ! sha="$(git -C "${dir}" rev-parse --verify "${ref}^{commit}" 2>/dev/null)"; then
    echo "build-images.sh: cannot resolve ref '${ref}' in ${dir} (set the *_SRC / *_REF env vars)" >&2
    exit 1
  fi
  echo "${sha}"
}

TMP_EXPORTS=""
cleanup() { [[ -n "${TMP_EXPORTS}" ]] && rm -rf -- "${TMP_EXPORTS}"; return 0; }
trap cleanup EXIT

# export_ctx <dir> <sha>: print path of a fresh export of that commit.
export_ctx() {
  local dir="$1" sha="$2" out
  out="$(mktemp -d "${TMP_EXPORTS}/ctx.XXXXXX")"
  git -C "${dir}" archive "${sha}" | tar -x -C "${out}"
  echo "${out}"
}

# Compose build args / additional contexts (see docker-compose.build.yml).
export BERMUDA_SHA="" TES_IOC_SHA="" BERMUDA_CTX="" TES_IOC_CTX=""
if want bermuda; then
  full="$(resolve_sha "${BERMUDA_SRC}" "${BERMUDA_REF}")"
  BERMUDA_SHA="$(git -C "${BERMUDA_SRC}" rev-parse --short "${full}")"
fi
if want tes-ioc; then
  full="$(resolve_sha "${TES_IOC_SRC}" "${TES_IOC_REF}")"
  TES_IOC_SHA="$(git -C "${TES_IOC_SRC}" rev-parse --short "${full}")"
fi

if [[ -n "${BUILD_IMAGES_DRY_RUN:-}" ]]; then
  echo "services: ${services[*]}"
  echo "DASTARD_REF=${DASTARD_REF}"
  [[ -z "${BERMUDA_SHA}" ]] || echo "bermuda: ref=${BERMUDA_REF} sha=${BERMUDA_SHA} context=git archive of ${BERMUDA_SRC}"
  [[ -z "${TES_IOC_SHA}" ]] || echo "tes-ioc: ref=${TES_IOC_REF} sha=${TES_IOC_SHA} context=git archive of ${TES_IOC_SRC}"
  exit 0
fi

# Created here, not in export_ctx: that runs in a $(...) subshell and the
# EXIT trap must see the variable.
if [[ -n "${BERMUDA_SHA}${TES_IOC_SHA}" ]]; then TMP_EXPORTS="$(mktemp -d)"; fi
if [[ -n "${BERMUDA_SHA}" ]]; then BERMUDA_CTX="$(export_ctx "${BERMUDA_SRC}" "${BERMUDA_SHA}")"; fi
if [[ -n "${TES_IOC_SHA}" ]]; then TES_IOC_CTX="$(export_ctx "${TES_IOC_SRC}" "${TES_IOC_SHA}")"; fi

podman-compose --podman-build-args="--ulimit nofile=65536:65536" -f docker-compose.build.yml build "${services[@]}"

# Add the version tag next to :latest (compose only sets one tag).
if want dastard; then podman tag nexafs-dastard:latest "nexafs-dastard:${DASTARD_REF}"; fi
if want bermuda; then podman tag nexafs-bermuda:latest "nexafs-bermuda:${BERMUDA_SHA}"; fi
if want tes-ioc; then podman tag nexafs-tes-ioc:latest "nexafs-tes-ioc:${TES_IOC_SHA}"; fi
