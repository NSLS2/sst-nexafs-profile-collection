# TES sim, step 1: BAHAMA -> dastard -> tes-ioc

> Note (2026-12-11, after step 1): BAHAMA was renamed BERMUDA (Better Runtime
> Mutable Data Assembler, repo NSLS-II-SST/bermuda). This document keeps the
> old name as written.

Date: 2026-12-11. Thread slug: `tes-sim`. Status: approved by Jamie 2026-12-11.

## Intent

The UCAL/NEXAFS TES microcalorimeter needs a working simulation again, for two
reasons:

1. **Test `tes-ioc` before it goes to the beamline.** `tes-ioc`
   (`~/work/nsls-ii-sst/tes-ioc`) is the newer replacement for
   `tes_scan_server`: a caproto IOC that drives dastard. It has only been run
   locally, never against a realistic data stream.
2. **Later, let the TES take spectra from the beamline sim** (step 2, not this
   document): hand BAHAMA a 1-d emission spectrum and an intensity and have it
   generate pulse heights from them.

The work is step-by-step. Step 1 gets the DAQ chain running with **no
connection to simulated intensities**:

```
BAHAMA (new, standalone)  --UDP Resonator packets-->  dastard (latest)
dastard  --JSON-RPC 5500 / ZMQ status 5501-->  tes-ioc  --CA-->  caget/caput
```

Step 1 is done when `tes-ioc`, driven by hand with caget/caput inside its
container, shows dastard **connected, running, triggering and writing files**
on BAHAMA data.

## History and current state (why this is needed)

- `ucal-pods` is deprecated: all pods work lives in this profile. The profile's
  `compose/tes` was copied from `ucal-pods` and never made to work. Its
  `tes-server` service blocks on `tail -f /dev/null`, runs an unmounted
  `tes_scan_server`, and reads a `tes_server.toml` the profile doesn't have.
- `images/microcal-daq` is a single 5 GB image that clones unpinned HEADs of
  microcal-daq, dastard (`cjtitus/dastard@bahama_hostname`), dastard-commander,
  mass, mass2 and microscope. Nothing records what went into a build.
- BAHAMA lives in dastard's `cmd/bahama`. It replays a fixed 40,000-sample
  buffer: each channel repeats four identical pulses, with no random arrivals.
  It used a lot of CPU. The `bahama_hostname` commits are already in upstream
  dastard (v0.3.10), and Jamie wants BAHAMA rewritten from scratch, not
  rebased.
- Upstream dastard v0.3.10 (2026-11-06) renamed the Abaco source to
  **Resonator**: the RPC calls are now `SourceControl.ConfigureResonatorSource`
  and `SourceControl.Start "RESONATORSOURCE"`. `tes-ioc` still sends
  `ConfigureAbacoSource` / `"ABACOSOURCE"`, so it cannot start a source on
  current dastard.

## Goals

1. A new, standalone **BAHAMA** program (Go) that generates realistic raw
   µmux TES data as dastard Resonator UDP packets, efficiently, in real time.
2. **Pinned, separate images** for dastard, BAHAMA and tes-ioc, each built
   from a recorded version.
3. **tes-ioc updated** to latest dastard (Resonator) and fixed enough to show
   connected/running/triggering/writing.
4. **Profile `compose/tes`** rewritten to run the three services on the
   bluesky-services network, with a `--dev` overlay that mounts local
   worktrees.
5. A written, repeatable **manual check** (caget/caput) of the chain.

## Non-goals (later steps)

- Any link to nbs-sim intensities or emission spectra (step 2). BAHAMA's
  amplitude input is designed so that step 2 can plug in, but step 1 only
  takes amplitudes from its config.
- The ophyd class for `tes-ioc`, and `tes-ioc`'s scan PVs (`SCAN_START`,
  `SCAN_END`, `ACQUIRE`), which do nothing today. They are designed together
  with the ophyd class later.
- The ROI/MCA histogram IOC (`ucal_caproto`), projectors, calibration, mass /
  mass2 / microscope, dastard-commander (`compose/dcom`).
- Dastard's built-in `SIMPULSESOURCE` (Jamie: ignore it; we test the UDP path
  the beamline uses).
- Changes to the profile's `devices*.toml` or the sim's `MCASIM`.

## Anti-goals

- BAHAMA must not become a CPU hog again: a sim that eats a core per few
  channels and starves the other pods counts as a failure, even if dastard
  accepts its data.
- Do not test through dastard's sim source or a mocked dastard. Step 1 is
  only worth having if dastard parses real Resonator packets and runs its
  real phase unwrap and triggering.
- No unpinned `git clone` of HEAD in any image.
- Do not disturb the running NEXAFS pods (see Constraints).

## Constraints

- Branching per `~/work/xraygui/CLAUDE.md`: thread worktrees under
  `~/work/xraygui/wt/tes-sim/<repo>` on `t/tes-sim`, from `agent-dev`. Never
  edit main checkouts. Commit trailer `Task: tes-sim`. Never push.
  - profile_collection_ucal: `wt/tes-sim/profile_collection_ucal` (exists).
  - tes-ioc is not onboarded: create `agent-dev` from `master` (Jamie's
    checkout has untracked `.gitattributes`, `.gitignore`,
    `test_udp_recv.py`; leave them alone), then `wt/tes-sim/tes-ioc`.
  - BAHAMA is a new local repo (see Decisions).
- Live trials follow CLAUDE.md: take `~/work/xraygui/claude-pods/.pods-lock`
  before starting TES containers. Starting the TES pod adds containers to the
  `bluesky-services_bluesky` network; it must not restart or reconfigure any
  existing NEXAFS service.
- Dastard needs Go >= 1.25, and cgo with libzmq + libsodium (`pebbe/zmq4`).
- Dastard v0.3.10 **panics** when the Resonator source starts
  (`ResonatorSource.Sample`, resonator.go) if the host's
  `net.core.rmem_max` is below its minimum (about 4 MB). Rootless podman
  can't change it, so it is a host prerequisite (`sysctl
  net.core.rmem_max=...` as root). grettir has 64 MB, also inside rootless
  netns. Step 1 targets grettir only; the README and the manual check state
  the prerequisite. Dastard never calls `SetReadBuffer`, so the socket gets
  `rmem_default` (212992 B): default data rates must stay low enough that
  dastard reports no `DATADROP`.
- `tes-ioc` has a pixi table in `pyproject.toml` but no committed
  `pixi.lock`. One must be added for a pinned image.

## Approaches considered

**BAHAMA**
- **A. New standalone Go program (chosen).** Its own repo; imports only
  `github.com/usnistgov/dastard/packets`, pinned in `go.mod` to the dastard
  version we run, so the packet format always matches. Fast enough for real
  channel counts.
- B. Python/numpy rewrite. Easier to couple to nbs-sim in step 2, but it would
  struggle at real sample rates. Rejected, given the CPU history.
- C. Keep it in the dastard repo. Rejected: Jamie wants it de-linked.

**Images**
- **A. Separate multi-stage images, each pinned (chosen).** `dastard` (Go
  build -> small runtime), `bahama` (same pattern), `tes-ioc` (pixi, from its
  lockfile). Each is tagged with the version it carries.
- B. One `microcal-daq` image with pinned clones. Rejected: a 5 GB rebuild
  for any change, and the sim would be tied to the analysis tools.

## Design

### 1. BAHAMA (new repo)

**Signal model.** Per channel, a continuous signal in units of flux quanta
(φ0), sampled at `rate`:

```
phi(t) = baseline_c + noise(t) + sum_k A_k * template(t - t_k)
```

- `baseline_c`: a per-channel constant (random within a configured range, from
  a seeded RNG), so channels differ.
- `noise`: white Gaussian, σ configurable (φ0).
- Pulse arrivals `t_k`: a Poisson process, configurable rate per channel
  (counts/s). Pulses pile up naturally because they are summed.
- Pulse template: two exponentials (rise τr, fall τf), normalised to a peak of
  1, precomputed once and truncated where it falls below a small fraction of
  its peak.
- Pulse **energies** `E_k` (eV) come from an **energy source** interface,
  which is where step 2 plugs in (an emission spectrum in eV plus an
  intensity). Step 1 ships one implementation: a list of lines `(energy eV,
  relative weight, natural Gaussian σ eV)` from the config, a stand-in for a
  calibration line set.
- **Gain curve (Jamie, 2026-12-11).** Each channel turns energy into pulse
  height through its own non-linear gain curve, `A_k = G_c(E_k)` (φ0), because
  real TES pixels are non-linear (they saturate towards high energy). The
  config gives a shared curve shape, either as a table of `(eV, φ0)` points
  interpolated monotonically, or as a parametric form (e.g. polynomial, or a
  saturating `A = A_sat * (1 - exp(-E/E_sat))`). A per-channel spread (a
  random scale factor and, optionally, a random variation of the non-linear
  term, from the seeded RNG) makes each pixel need its own calibration, as on
  the beamline. The curve must be monotonic over the configured energy range
  (checked at startup). Detector energy resolution is applied in eV before
  the gain (`E_k` + Gaussian with the configured detector FWHM), so it is
  distorted by the non-linearity the way a real pixel's is. BAHAMA writes the
  per-channel curves it used to a file/log at startup, so a later calibration
  can be compared with the truth.

**Output encoding.** The Resonator data dastard expects is µmux phase: in
int16 samples, 2^16 counts = 1 φ0 and the value wraps. BAHAMA emits
`int16(round(phi * 65536))` taking the low 16 bits (wrapped), so dastard's
`Unwrap`/`Bias`/`RescaleRaw` path (`ResonatorUnwrapOptions`) runs as on the
beamline. At startup BAHAMA checks that the steepest per-sample step of the
largest configured pulse plus a few noise σ stays under dastard's unwrap step
limit, and warns if not. Pulse sign is configurable to match `PulseSign`. A
`raw` mode (counts, no wrapping) is kept for `Unwrap=false` configs.

**Packets and channels.** Use `packets.NewPacket` / `NewData` /
`MakeTimestamp` from the pinned dastard module. Keep the old knobs: `nchan`
per UDP source, `nsource` sources on consecutive ports from `port`,
`firstchan`, `gaps`. Payload <= 8000 bytes per packet. The timestamp comes
from a sample counter, and the sequence number increments per packet.
Optional `droppct` stays for testing dastard's drop handling.

**Efficiency (the core requirement).**
- Generate in blocks (about 10 ms of samples per channel group) into reused
  buffers. Nothing is allocated per sample or per packet in steady state.
- Pulses are added by adding the template into a per-channel carry buffer
  only where a pulse lands. Cost scales with the number of pulses, not with
  samples × pulses. The tail that spills past a block carries into the next.
- Noise comes from a fast RNG (`math/rand/v2` PCG + `NormFloat64`), one stream
  per goroutine. If benchmarks show noise dominates, the builder may switch to
  a precomputed noise table read at random offsets.
- Pacing runs off an absolute schedule from the sample clock (start time +
  samples sent / rate), not "sleep 10 ms" per block, so there is no drift or
  catch-up burst. If generation falls behind, BAHAMA logs it and the effective
  rate instead of silently slowing down.
- Channel groups run in parallel goroutines (bounded by `GOMAXPROCS`).
- `go test -bench` measures CPU time per channel-second. That number goes in
  the README, along with a recommended maximum channel count per core.

**Config and CLI.** A TOML config file (channels, rate, noise, pulse shape,
pulse rate, lines, encoding, host/port, seed), with CLI flags overriding the
common fields (`-host`, `-port`, `-nchan`, `-rate`, `-config`). It prints a
startup report, then every few seconds a status line: packets/s, pulses/s,
behind-schedule warnings. It shuts down cleanly on SIGINT/SIGTERM. Runtime
control (changing the spectrum while running) is step 2; leave the amplitude
source behind an interface so it can be swapped.

**Tests.**
- Packets round-trip through dastard's `packets` reader (header,
  `chanOffset`, sequence numbers, timestamps).
- Arrival statistics match the configured rate; the pulse-height histogram
  matches the configured lines pushed through each channel's gain curve; a
  non-monotonic curve is rejected at startup.
- Unwrapping the encoded int16 stream (a test helper mirroring dastard's
  algorithm) recovers `phi(t)` exactly, for pulses near the step limit.
- Block boundaries: a pulse straddling two blocks has the same shape as one
  inside a block.
- Benchmark as above.

### 2. Images (profile `images/`)

- `images/dastard/Containerfile`: builder stage `golang:1.25` + `libzmq3-dev
  libsodium-dev pkg-config`. `ARG DASTARD_REF=v0.3.10`; clone that tag
  (`--depth 1 --branch`), `make build`. Runtime `ubuntu:24.04` with `libzmq5
  libsodium23` and the binary. The image gets a label with the dastard ref.
- `images/bahama/Containerfile`: same pattern, `ARG BAHAMA_REF`. Until BAHAMA
  has a remote, build from the local repo through a named build context, and
  record the commit in a label.
- `images/tes-ioc/Containerfile`: pixi base, `ARG TES_IOC_REF`, `pixi install
  --locked` from tes-ioc's (new) `pixi.lock`.
- `docker-compose.build.yml` gets the three images (`nexafs-dastard`,
  `nexafs-bahama`, `nexafs-tes-ioc`), tagged with the version and also
  `latest`, buildable one at a time with `pods-build-local <service>`.
- `images/microcal-daq` is left in place but no longer used by
  `compose/tes`. It still serves `compose/dcom`. Retiring it is a later call.

### 3. tes-ioc changes (repo `tes-ioc`, branch `t/tes-sim`)

- Abaco -> Resonator: `start_abaco` -> `start_resonator` calling
  `ConfigureResonatorSource` and `Start "RESONATORSOURCE"`. Config section
  `[dastard.resonator]`; `default_source = "resonator"`. No Abaco fallback:
  tes-ioc targets dastard >= v0.3.10 only, so the beamline upgrades dastard
  when tes-ioc is deployed there (README note). The packaged `config.toml`
  keeps the real hardware address under the new section name.
- Fix `pyproject.toml` dependencies (`asyncio` and `zmq` are wrong PyPI
  names: drop `asyncio`, use `pyzmq`) before adding `pixi.lock`.
- `--config PATH` (or env `TES_IOC_CONFIG`) to load a config file other than
  the packaged `config.toml`, so the profile supplies the sim config. The
  `[epics] prefix` in the config is used unless `--prefix` is given. The sim
  uses the real prefix `XF:07ID-ES{UCAL}:`, like the other NEXAFS sim pods.
- Fix the defects that block step 1:
  - `CHANNELNAMES` never updates `self._channel_names`, so `NDISABLED` is
    wrong.
  - `AsyncDastardModel.update_messages` unpacks a Task, and `reset` calls it
    without awaiting. Fix or remove it.
  - `FILE_START` reads `write_ljh.value == "On"`: check this against
    caproto's bool representation.
  - If dastard is not up at IOC start, the IOC reconnects (`CONNECTED`
    follows), and does not crash.
  - Any other defect found while running the manual check gets fixed the
    same way.
- Add `pixi.lock`. Add a small test that starts the IOC against a fake
  JSON-RPC/ZMQ dastard where practical; the authoritative test is the manual
  check below.

### 4. Profile `compose/tes`

- `docker-compose.yml`: services `dastard`, `bahama`, `tes-ioc` on
  `bluesky-services_bluesky`, images
  `${NBS_IMAGE_REG:-...}<name>` exactly as the other services in this
  profile do (README: `NBS_IMAGE_REG=localhost/nexafs-` locally), with no
  extra `nexafs-` prefix.
  - dastard: config dir `/root/.dastard` and data dir `/data` on named volumes
    or a pods-managed host path (builder's call). Listens for UDP on
    `0.0.0.0:4000`.
  - bahama: `-config /etc/bahama/sim.toml -host dastard -port 4000`; the
    config file comes from `startup/` or `compose/tes/` (builder's call).
  - tes-ioc: `--config` pointing at a profile-owned sim config with `host =
    "dastard"`, `[dastard.resonator] HostPortUDP = ["0.0.0.0:4000"]`, and
    record lengths and trigger settings matching BAHAMA's pulses.
- `docker-compose.development.yml`: mount the `wt` checkout of tes-ioc
  (path via env var with a default), so `--dev` runs local code. BAHAMA is
  compiled, so `--dev` for BAHAMA means rebuilding its image from the local
  repo (`pods-build-local bahama`); no Go toolchain in the runtime image.
- `pods.toml`: `tes` runs on its own (`pods start tes`, `--dev` for local
  code). It is not added to `develop`/`demo` until step 1 passes.
- Remove the dead `tes-server`/`bahama` blocks.

### 5. Manual check (definition of done)

Run inside the `tes-ioc` container with caproto's `caproto-get` /
`caproto-put` (or `caget`/`caput` if present). `P = XF:07ID-ES{UCAL}:`.

1. `P CONNECTED` = 1 within 10 s of dastard being up.
2. `caput P START_SOURCE 1` -> `P RUNNING` = 1, `P NCHAN` = BAHAMA's
   channel count, `P SOURCE` names the Resonator source.
3. `caput P SET_PULSE_TRIGGER 1` -> `P TRIGGERRATE` is the configured pulse
   rate × channels, within Poisson error. `SET_NOISE_TRIGGER` also works.
4. `caput P FILE_START 1` -> `P WRITING` = 1, `P FILENAME` set, files in
   dastard's `/data` growing. `caput P FILE_END 1` -> `WRITING` = 0, files
   closed.
5. `caput P STOP_SOURCE 1` -> `RUNNING` = 0. Restarting works.
0. Precondition: `sysctl net.core.rmem_max` >= dastard's minimum on the
   host (else dastard panics at step 2).
6. Dastard's log shows no `DATADROP` over 10 minutes at default settings
   (tes-ioc has no PV for it).
   BAHAMA's CPU (`podman stats`) is within the benchmark's prediction.
7. Restart robustness: restarting `dastard` alone -> `CONNECTED` drops then
   recovers, without restarting tes-ioc.

The check is recorded in the profile (`compose/tes/README.md` or
`docs/`), so the same steps can be rerun after changes.

## Decisions made (Jamie)

- Use the latest dastard (v0.3.10) and update tes-ioc to it.
- Ignore dastard's sim pulse source.
- BAHAMA: a from-scratch Go rewrite, standalone (1A). Do a good job on the
  rewrite; test afterwards.
- Images: separate and pinned (2A).
- Step 1 = BAHAMA -> dastard -> tes-ioc, tested by hand with caget/caput. The
  ophyd class comes later.
- Start with 4 channels (default `nchan = 4`, one UDP source).
- BAHAMA takes a per-channel non-linear gain curve (energy -> pulse height),
  not a single gain.
- Design approved 2026-12-11.
- The profile is the home of the TES pods; ucal-pods is deprecated.

## Calls made by the designer (Jamie to check)

- BAHAMA repo: `~/work/nsls-ii-sst/bahama`, Go module path
  `github.com/NSLS-II-SST/bahama`. Local only until Jamie creates a remote.
- BAHAMA emits wrapped µmux phase by default, so dastard's unwrap path gets
  exercised.
- The sim tes-ioc uses the real PV prefix `XF:07ID-ES{UCAL}:`.
- TES is not added to the existing presets until step 1 passes.
- `images/microcal-daq` stays for `compose/dcom`.
- tes-ioc is Resonator-only (no Abaco fallback); the beamline's dastard is
  upgraded to >= v0.3.10 together with the tes-ioc deployment.
- Step 1 runs on grettir only; other hosts need the `rmem_max` sysctl.

## Left to the builder

Internal package layout of BAHAMA. Exact defaults (rate, pulse
time constants, noise, lines), within the CPU and UDP-drop limits above. Volume
vs host-path storage for dastard. Where the sim config files live in the
profile. Test framework details. Whether to precompute noise.
