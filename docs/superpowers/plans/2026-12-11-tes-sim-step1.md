# TES sim step 1 (BAHAMA -> dastard -> tes-ioc) Implementation Plan

> Note (2026-12-11, after step 1): BAHAMA was renamed BERMUDA (Better Runtime
> Mutable Data Assembler, repo NSLS-II-SST/bermuda). This document keeps the
> old name as written.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run a new standalone BAHAMA (simulated µmux TES data) into pinned upstream dastard v0.3.10, driven by an updated tes-ioc, as pods in the NEXAFS profile, and prove the chain is connected, running, triggering and writing with caget/caput.

**Architecture:** BAHAMA is a Go program: per-channel phase signal (noise + Poisson pulses whose energies pass through a per-channel non-linear gain curve), generated in blocks, wrapped to int16 µmux phase, packed with dastard's own `packets` package and paced in real time over UDP. dastard, BAHAMA and tes-ioc each get a pinned multi-stage image; the profile's `compose/tes` runs them on the bluesky-services network.

**Tech Stack:** Go >= 1.25 (via pixi), `github.com/usnistgov/dastard/packets` v0.3.10, `github.com/BurntSushi/toml`; Python caproto + pyzmq (tes-ioc, pixi); podman-compose (nbs-pods `pods`).

**Spec:** `docs/superpowers/specs/2026-12-11-tes-sim-step1-design.md` (this worktree). Read it first.

## Global Constraints

- Branching (`~/work/xraygui/CLAUDE.md`): edit only in `~/work/xraygui/wt/tes-sim/<repo>` on `t/tes-sim`; never in main checkouts; trailer `Task: tes-sim` + `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`; never push; never `branch -f/-D`, `reset --hard`, force, amend on shared branches; no uncommitted changes at end of a turn (`wip:` commits).
- dastard pinned to tag `v0.3.10` everywhere (image ARG and BAHAMA `go.mod`).
- No unpinned `git clone` of HEAD in any image.
- BAHAMA default: `nchan = 4`, one UDP source, port 4000.
- Per-channel non-linear gain curve maps energy (eV) -> pulse height (φ0); must be monotonic over the configured energy range (checked at startup).
- Encoding: wrapped int16 phase, 2^16 counts = 1 φ0. dastard drops 4 low bits (`µMUXBitsToDrop = 4`): after unwrap 1 φ0 = 4096, total range 16 φ0. With `Bias=true` and `PulseSign=+1` the allowed per-sample step is about **+0.88 φ0 up, −0.12 φ0 down** (bias 0.38 φ0 ± 0.5 φ0).
- tes-ioc: Resonator only (`ConfigureResonatorSource`, `Start "RESONATORSOURCE"`), no Abaco fallback.
- Sim tes-ioc PV prefix `XF:07ID-ES{UCAL}:`.
- Host prerequisite: `net.core.rmem_max >= 4194304` (dastard `minimum_buffer_size`); target host grettir only.
- Live trials: hold `~/work/xraygui/claude-pods/.pods-lock`; never restart or reconfigure running NEXAFS services.
- Go commands run as `pixi run <task>` inside the bahama repo (Task 1 defines the tasks); ad hoc: `pixi exec --spec "go>=1.25" go ...`.

## Review Focus

1. **Pulse near the unwrap limit** (largest line through the steepest gain curve): BAHAMA must refuse to start (or warn loudly, per flag) instead of sending data dastard will mis-unwrap — test in Task 3 (`TestUnwrapSafetyRejectsFastPulse`).
2. **Generation falls behind real time** (slow host, many channels): BAHAMA must log the shortfall and keep timestamps consistent with samples sent, not burst to catch up — test in Task 5 (`TestPacerReportsBehind`).
3. **dastard not up when tes-ioc starts / dastard restarted**: `CONNECTED` goes 0 then back to 1 without restarting the IOC — test in Task 6 (`test_reconnects_after_dastard_restart`) and Task 9 check 7.
4. **Pulse straddling a block boundary / pile-up of two pulses**: shape identical to an in-block pulse; overlapping pulses sum — test in Task 3 (`TestBlockBoundaryPulse`, `TestPileupSums`).
5. **Gain curve table out of order or non-monotonic, energy outside table range**: rejected at config load with a message naming the channel/curve — test in Task 2 (`TestTableRejectsNonMonotonic`, `TestHeightOutsideTableRange`).

---

### Task 1: BAHAMA repo, worktree and config

**Files (repo `~/work/nsls-ii-sst/bahama`, worktree `~/work/xraygui/wt/tes-sim/bahama`):**
- Create: `README.md`, `.gitignore`, `pixi.toml`, `go.mod`, `internal/config/config.go`, `internal/config/config_test.go`, `configs/default.toml`

**Interfaces:**
- Produces (package `config`):
  ```go
  type Line struct { EnergyEV, Weight, SigmaEV float64 }
  type Gain struct {
      Kind string          // "saturating" | "polynomial" | "table"
      ASat, ESat float64   // saturating: A = ASat*(1-exp(-E/ESat))  (φ0, eV)
      Coeffs []float64     // polynomial in E (eV): A = Σ c_i E^i
      Table [][2]float64   // [[eV, φ0], ...]
      ScaleSpread float64  // per-channel σ of a multiplicative scale (fraction)
      NonlinSpread float64 // per-channel σ of the non-linear parameter (ESat, or c_2) (fraction)
  }
  type Config struct {
      Host string; Port, NChan, NSource, FirstChan, Gaps int
      RateHz float64            // samples/s/channel
      NoiseSigma float64        // φ0
      BaselineRange float64     // φ0, baselines uniform in ±range/2
      PulseRateHz float64       // pulses/s/channel
      RiseS, FallS float64      // template time constants (s)
      PulseSign int             // +1 | -1
      Encoding string           // "phase" | "raw"
      DetectorFWHMEV float64
      Lines []Line; Gain Gain
      Seed int64; DropPct float64
      StatusEvery float64       // seconds
      UnwrapCheck string        // "error" | "warn"
      CurvesOut string          // path for per-channel curve dump ("" = stdout)
  }
  func Default() Config
  func Load(path string) (Config, error) // Default() overlaid by TOML
  func (c Config) Validate() error
  ```

- [ ] **Step 1: Set up repos.** `git init -b main ~/work/nsls-ii-sst/bahama`; commit a one-line README (trailers as Global Constraints); `git branch agent-dev`; `git worktree add -b t/tes-sim ~/work/xraygui/wt/tes-sim/bahama agent-dev`. Onboard tes-ioc too: in `~/work/nsls-ii-sst/tes-ioc` `git branch agent-dev master` and `git worktree add -b t/tes-sim ~/work/xraygui/wt/tes-sim/tes-ioc agent-dev` (do not touch its untracked files). Update `~/work/xraygui/wt/tes-sim/TASK.md` repos list.
- [ ] **Step 2: Scaffold.** `go.mod`: `module github.com/NSLS-II-SST/bahama`, `go 1.25`, require `github.com/usnistgov/dastard v0.3.10`, `github.com/BurntSushi/toml`. `pixi.toml` (conda-forge, linux-64) with `go >=1.25` and `libzmq`/`pkg-config` NOT needed (packets is pure Go; confirm `go build` does not pull cgo — if `go mod tidy` drags in zmq4 only as an unused module requirement that's fine). Tasks: `test = "go test ./..."`, `bench = "go test -run=^$ -bench=. -benchtime=5s ./..."`, `build = "go build -o bin/bahama ./cmd/bahama"`, `vet = "go vet ./..."`.
- [ ] **Step 3: Write failing tests** in `config_test.go`:
  - `TestDefaults`: `Default()` has `NChan==4`, `NSource==1`, `Port==4000`, `Encoding=="phase"`, `PulseSign==1`, `UnwrapCheck=="error"`, `Gain.Kind=="saturating"`, `len(Lines)>=3`, and `Validate()==nil`.
  - `TestLoadOverlay`: a TOML with only `nchan = 8` and `[gain] kind="table" table=[[0,0],[1000,3]]` yields NChan 8, table gain, other fields default.
  - `TestValidateRejects`: table form for each — `NChan` 0 or 513, `NSource` 0 or 5, `RateHz` 500 or 600000, `PulseSign` 0, unknown `Encoding`, unknown `Gain.Kind`, empty `Lines`, negative weight, `DropPct` 101 — each returns a non-nil error whose text names the field.
- [ ] **Step 4: Run** `pixi run test` → FAIL (undefined).
- [ ] **Step 5: Implement** `config.go`. Defaults (step-1 values; spec leaves exact values to builder): Host `localhost`, Port 4000, NChan 4, NSource 1, RateHz 200000, NoiseSigma 0.002, BaselineRange 0.2, PulseRateHz 20, RiseS 50e-6, FallS 1e-3, PulseSign 1, Encoding phase, DetectorFWHMEV 2.0, Lines C Kα 277 / O Kα 525 / Fe Lα 705 / Ni Lα 851 / Cu Lα 930 eV (weights 1, σ 0.5 eV), Gain saturating ASat 8 φ0 ESat 2000 eV, ScaleSpread 0.05, NonlinSpread 0.05, Seed 0 (= time-based), StatusEvery 5, UnwrapCheck error. Limits as in `TestValidateRejects` (old bahama's coercion ranges). TOML keys are snake_case (`nchan`, `rate_hz`, `pulse_rate_hz`, `[[lines]] energy_ev`, `[gain] a_sat`...). Write the defaults out as `configs/default.toml`.
- [ ] **Step 6: Run** `pixi run test` → PASS; `pixi run vet` clean.
- [ ] **Step 7: Commit** `feat: bahama config with 4-channel defaults` (README states purpose, Go via pixi, dastard v0.3.10 pin).

### Task 2: Gain curves and energy source

**Files:** Create `internal/gain/gain.go`, `internal/gain/gain_test.go`, `internal/energy/energy.go`, `internal/energy/energy_test.go`

**Interfaces:**
- Consumes: `config.Gain`, `config.Line`.
- Produces:
  ```go
  // package gain
  type Curve interface { Height(eV float64) float64; Describe() string }
  func New(g config.Gain) (Curve, error)                       // nominal curve
  func PerChannel(g config.Gain, n int, r *rand.Rand) ([]Curve, error)
  func CheckMonotonic(c Curve, eMin, eMax float64) error       // sampled at 1 eV steps
  func MaxHeight(c Curve, eMax float64) float64
  // package energy
  type Source interface { Next(r *rand.Rand) float64 }        // eV, before detector resolution
  func NewLines(lines []config.Line) (Source, error)
  func Range(lines []config.Line, nsigma float64) (eMin, eMax float64)
  ```

- [ ] **Step 1: Failing tests (gain):**
  - `TestSaturating`: ASat 8, ESat 2000: `Height(0)==0`, `Height(2000)` ≈ `8*(1-e^-1)` (1e-9), strictly increasing over 0..3000.
  - `TestPolynomial`: coeffs `[0, 0.004, -2e-7]` gives `Height(1000)` = 3.8.
  - `TestTableInterpolates`: table `[[0,0],[500,2],[1000,3.5]]`: `Height(250)==1`, `Height(750)==2.75`.
  - `TestTableRejectsNonMonotonic`: `[[0,0],[500,2],[1000,1.5]]` → `New` error mentions "monotonic"; unsorted energies → error mentions "sorted".
  - `TestHeightOutsideTableRange`: energy above the last point extrapolates linearly from the last segment (documented), below 0 returns 0; `CheckMonotonic` over the lines' range passes.
  - `TestPerChannelSpread`: 4 channels, seed 1, ScaleSpread 0.05: curves differ, all within ±25% of nominal at 1000 eV, same seed → identical; ScaleSpread 0 and NonlinSpread 0 → all equal nominal.
  - `TestPerChannelNonMonotonicRejected`: polynomial with c2 large enough that the spread makes a channel turn over inside `Range` → `PerChannel`+`CheckMonotonic` error names the channel index.
- [ ] **Step 2: Failing tests (energy):** `TestLinesHistogram`: lines 277 (w 1) and 525 (w 3), σ 0.5, 200k draws, seed 1: fraction near 525 is 0.75 ± 0.01; per-line mean within 0.01 eV and std within 2% of σ. `TestLinesRejectZeroWeight`: all weights 0 → error. `TestRange`: returns min−nσ·σ, max+nσ·σ.
- [ ] **Step 3: Run** `pixi run test` → FAIL.
- [ ] **Step 4: Implement.** Table interpolation is piecewise linear (spec allows "monotonic interpolation"; linear is monotonic). Per-channel: scale `s = 1 + ScaleSpread*N(0,1)`; non-linear parameter perturbed by `1 + NonlinSpread*N(0,1)` (saturating: ESat; polynomial: c2 if present; table: energy axis stretched by that factor). `Describe()` returns a one-line human string (kind + parameters) used for the curves dump. Lines: alias-free weighted choice via cumulative weights + `sort.SearchFloat64s`.
- [ ] **Step 5: Run** `pixi run test` → PASS.
- [ ] **Step 6: Commit** `feat: per-channel non-linear gain curves and line energy source`.

### Task 3: Pulse template and channel signal generator

**Files:** Create `internal/signal/template.go`, `internal/signal/channel.go`, `internal/signal/unwrapsafe.go`, `internal/signal/signal_test.go`

**Interfaces:**
- Consumes: `gain.Curve`, `energy.Source`, `config.Config`.
- Produces:
  ```go
  type Template struct { Samples []float64 }                  // peak exactly 1, truncated at < 1e-4 of peak
  func NewTemplate(riseS, fallS, rateHz float64) Template
  func (t Template) MaxRise() float64                         // max t[i+1]-t[i] (>0)
  func (t Template) MaxFall() float64                         // max t[i]-t[i+1] (>0)
  type Channel struct { /* baseline, carry buffer, next arrival, rng, curve */ }
  func NewChannel(cfg config.Config, idx int, curve gain.Curve, src energy.Source, tmpl Template, r *rand.Rand) *Channel
  func (c *Channel) Fill(phi []float64) (npulses int)          // writes the next len(phi) samples (φ0)
  func UnwrapSafe(maxHeight float64, tmpl Template, noiseSigma float64, sign int) error
  ```

- [ ] **Step 1: Failing tests:**
  - `TestTemplatePeakAndLength`: rise 50 µs, fall 1 ms, 200 kHz: max == 1 (1e-12), first sample 0, last sample < 1e-4, length < 20*fall*rate.
  - `TestPoissonRate`: one channel, PulseRateHz 100, fill 200 s of samples in 2000-sample blocks: total pulses 20000 ± 4·√20000.
  - `TestBlockBoundaryPulse`: inject a pulse (test hook `c.forcePulse(sampleIdx, height)`) at sample 1990 with block size 2000, vs the same at 10 in a fresh channel: the 2·len(template) samples after the pulse are equal (1e-12), baseline subtracted.
  - `TestPileupSums`: two forced pulses 30 samples apart equal the sum of each alone.
  - `TestHeightsFollowGain`: noise 0, FWHM 0, single line 1000 eV σ 0, saturating gain: every detected peak (local max above baseline+0.5·expected) equals `curve.Height(1000)` within 1e-6 when isolated.
  - `TestDetectorResolution`: FWHM 4 eV, line σ 0, linear gain 0.003 φ0/eV: std of peak heights / 0.003 ≈ 4/2.3548 eV within 5% (isolated pulses only).
  - `TestUnwrapSafetyRejectsFastPulse`: `UnwrapSafe(20, tmpl, 0.002, +1)` → error (exceeds 16 φ0 range); rise 1 µs with height 5 → error mentioning "rise"; defaults → nil. Limits: up step `height*MaxRise + 4σ√2 < 0.88`, down step `height*MaxFall + 4σ√2 < 0.12`, `height + baselineRange/2 < 14` (φ0; leaves 2 φ0 headroom of the 16 φ0 range). Swap up/down for sign −1.
- [ ] **Step 2: Run** `pixi run test` → FAIL.
- [ ] **Step 3: Implement.** Template: `exp(-t/fall) - exp(-t/rise)` sampled at `1/rateHz`, normalised by its max. Channel keeps a carry `[]float64` of length `len(template)`: `Fill` copies carry into the block start, zeroes the rest of the carry, then for each arrival in the block (exponential inter-arrival times in samples, continuing across blocks) adds `sign*height*template` into a scratch `block+template` buffer; afterwards copies the overflow into the carry. Noise: `r.NormFloat64()*NoiseSigma` per sample; baseline added last. Energy: `src.Next(r) + N(0, FWHM/2.3548)`, clamp ≥ 0, height `curve.Height(E)`. No allocations in `Fill` after construction (`testing.AllocsPerRun` == 0 in a `TestFillNoAlloc`).
- [ ] **Step 4: Run** `pixi run test` → PASS.
- [ ] **Step 5: Commit** `feat: block-based TES channel signal with pile-up and unwrap safety check`.

### Task 4: Encoding and packets

**Files:** Create `internal/stream/encode.go`, `internal/stream/packetizer.go`, `internal/stream/stream_test.go`

**Interfaces:**
- Consumes: `[]float64` blocks from `Channel.Fill`.
- Produces:
  ```go
  func EncodePhase(phi float64) int16          // int16(uint16(int64(math.Round(phi*65536)) & 0xffff))
  func EncodeRaw(phi float64) int16            // clamp(round(phi*4096)) to int16 (raw mode, 1 φ0 = 4096)
  type Packetizer struct { /* per source: packets.Packet, seq, sample counter, nchan, chanOffset */ }
  func NewPacketizer(nchan, chanOffset int, rateHz float64, seed int64) *Packetizer
  func (p *Packetizer) Pack(interleaved []int16, emit func([]byte)) // splits into ≤8000-byte payloads, whole frames only
  ```
  Interleaving: `interleaved[ch + nchan*j]` = channel `ch`, sample `j` (same as old bahama). Header: version 10, sourceID 20, random initial sequence number, `dims=[nchan]`, timestamp `packets.MakeTimestamp(uint16(c>>32), uint32(c), 1e8)` with `c` = samples sent × round(1e8/rateHz).

- [ ] **Step 1: Failing tests:**
  - `TestEncodePhaseWraps`: 0 → 0; 0.25 → 16384; 0.5 → −32768; 1.25 → 16384; −0.25 → −16384.
  - `TestUnwrapRecoversPhi` (test helper `unwrapLikeDastard(raw []int16, bias bool, sign int) []float64` mirroring dastard `PhaseUnwrapper` with drop 4, resetAfter 20000): a default channel's 1 s of phi, encoded, unwrapped, equals phi minus a constant integer φ0 offset within 1/4096 φ0.
  - `TestPacketRoundTrip`: 4 chans, 3 blocks of 2000 samples: every emitted buffer parses with `packets.ReadPacket(bytes.NewReader(b))`; `ChannelInfo()` = (4, chanOffset); sequence numbers consecutive; `Frames()` sums to 6000; timestamps strictly increasing by frames×500 counts at 200 kHz; payload ≤ 8000 bytes; samples equal the input.
  - `TestPacketSizeManyChannels`: nchan 512 → each packet holds whole frames and ≤ 8000 bytes.
- [ ] **Step 2: Run** `pixi run test` → FAIL.
- [ ] **Step 3: Implement** (reuse one `packets.Packet` per source; `NewData` on sub-slices; `Bytes()` copied by caller only if needed — document whether `emit` may retain the slice).
- [ ] **Step 4: Run** `pixi run test` → PASS.
- [ ] **Step 5: Commit** `feat: wrapped-phase encoding and dastard Resonator packets`.

### Task 5: Real-time streaming, CLI, benchmark

**Files:** Create `internal/stream/pacer.go`, `internal/stream/run.go`, `internal/stream/run_test.go`, `internal/stream/bench_test.go`, `cmd/bahama/main.go`; Modify `README.md`

**Interfaces:**
- Consumes: everything above.
- Produces:
  ```go
  type Pacer struct { /* start time, rateHz, samples released */ }
  func NewPacer(rateHz float64, now func() time.Time, sleep func(time.Duration)) *Pacer
  func (p *Pacer) Wait(nsamples int) (behind time.Duration)    // sleeps until start+(released+n)/rate
  type Stats struct { Packets, Pulses, Dropped uint64; Behind time.Duration }
  func Run(ctx context.Context, cfg config.Config, curves []gain.Curve, out func(source int, b []byte), stats *Stats) error
  ```
  CLI `bahama -config FILE [-host H] [-port P] [-nchan N] [-rate R] [-seed S]` (flags override file); prints the report (all config + per-channel `Describe()` + unwrap check result), writes per-channel curves (`CurvesOut` or stdout) as a TOML table `[[channel]] index, curve, points=[[eV,φ0]...]` every 50 eV over `Range`, then streams UDP to `host:port+source`; status line every `StatusEvery` s: `packets/s pulses/s behind=..`; exits 0 on SIGINT/SIGTERM.

- [ ] **Step 1: Failing tests:**
  - `TestPacerSchedule`: fake clock; 10 waits of 2000 samples at 200 kHz sleep to exactly 10 ms marks (no drift).
  - `TestPacerReportsBehind`: fake clock advanced 15 ms between 10 ms waits: `Wait` returns positive `behind`, does not sleep, schedule stays anchored to start (no catch-up burst beyond the deficit).
  - `TestRunUDPLoopback`: `Run` with host 127.0.0.1 and an ephemeral UDP listener, 4 chans, 0.5 s context: listener receives > 0.4·(0.5 s × 200 kHz × 4 × 2 B / 8000 B) packets, all parse, sequence numbers consecutive (no drops at DropPct 0); `stats.Pulses` ≈ 4×20×0.5 within Poisson bounds.
  - `TestRunRejectsUnsafe`: config with ASat 30 and `UnwrapCheck="error"` → `Run` returns the unwrap error before sending; `"warn"` → runs.
  - `BenchmarkChannelSecond`: one channel-second of `Fill`+encode+pack at 200 kHz; report ns/op.
- [ ] **Step 2: Run** `pixi run test` → FAIL.
- [ ] **Step 3: Implement.** One goroutine per source; per source: `[]*Channel`, per-block `[]float64` buffers per channel, interleave+encode into one reused `[]int16`, `Packetizer.Pack`, `Pacer.Wait` before sending each block; block = 10 ms of samples (rounded to whole frames). `DropPct`: skip emit but advance sequence number. `out` default writes to a `net.UDPConn` per source.
- [ ] **Step 4: Run** `pixi run test` and `pixi run bench` → PASS; record ns per channel-second in README with a computed "channels per core at 200 kHz" figure. Acceptance: 4 channels at 200 kHz use < 10% of one core (i.e. < 25 ms CPU per channel-second).
- [ ] **Step 5: Smoke run** `pixi run build && timeout 5 bin/bahama -config configs/default.toml -host 127.0.0.1` → report printed, ≥ 1 status line, exit 0/124 without panic.
- [ ] **Step 6: Commit** `feat: real-time UDP streaming, CLI, benchmark`.

### Task 6: tes-ioc to dastard v0.3.10 and step-1 fixes

**Files (worktree `~/work/xraygui/wt/tes-sim/tes-ioc`):**
- Modify: `tes_ioc/ioc.py`, `tes_ioc/dastard_model.py`, `tes_ioc/config.toml`, `pyproject.toml`
- Create: `pixi.lock`, `tests/fake_dastard.py`, `tests/test_ioc.py`, `README.md`

**Interfaces:**
- Produces: CLI `tes-ioc [--config PATH] [caproto ioc args]` (env `TES_IOC_CONFIG` fallback; default packaged `config.toml`); prefix from `--prefix` if given, else config `[epics] prefix`, else `XF:07ID-ES{UCAL}:`. `AsyncDastardModel.start_resonator() -> bool`. Config section `[dastard.resonator]` (same keys as old `abaco`), `default_source = "resonator"`. PV names unchanged.

- [ ] **Step 1: pyproject.** Dependencies `caproto`, `pyzmq` (drop `asyncio`, `zmq`); pixi `[tool.pixi.feature.test.dependencies] pytest, pytest-asyncio`, env `test`; task `test = "pytest -q tests"`. `pixi install` → writes `pixi.lock`.
- [ ] **Step 2: Fake dastard** `tests/fake_dastard.py`: asyncio TCP JSON-RPC server on a free port answering `SourceControl.*` (records calls; `WriteControl Start` publishes `WRITING {"Active":true,"FilenamePattern":"/data/x_%s.%s"}`), plus a ZMQ PUB on port+1 publishing `ALIVE {"Running":bool}` every 0.5 s, `STATUS`, `CHANNELNAMES ["chan1",...,"chan4"]`, `TRIGGERRATE {"CountsSeen":[..], "Duration":1e9}`. `stop()`/`start()` methods for restart tests.
- [ ] **Step 3: Failing tests** `tests/test_ioc.py` (run IOC in-process via `caproto.asyncio.server` on an ephemeral prefix, client `caproto.threading.client` or `caproto.sync.client` with `EPICS_CA_*` set to localhost):
  - `test_start_source_uses_resonator`: put `START_SOURCE` 1 → fake recorded `ConfigureResonatorSource` with `HostPortUDP` from config, then `Start` with `"RESONATORSOURCE"`; no call contains "Abaco".
  - `test_connected_and_running`: `CONNECTED` 1 within 3 s; fake `Running=true` → `RUNNING` 1, `NCHAN` 4.
  - `test_channel_names_tracked`: after `CHANNELNAMES`, `ioc._channel_names` == fake list.
  - `test_file_start_writes`: config `WriteLJH22=true` → `FILE_START` sends `WriteControl` with `WriteLJH22: true`, `FILENAME` = `/data/x_chan1.off`, `WRITING` 1.
  - `test_trigger_rate`: `TRIGGERRATE` = Σcounts/duration.
  - `test_reconnects_after_dastard_restart`: fake stop → `CONNECTED` 0 within 12 s; fake start → 1 within 12 s; IOC task still alive.
  - `test_config_option`: `--config` file with prefix `TEST:` and host value is used (unit-test the config-loading function `load_config(path: str | None) -> dict`).
- [ ] **Step 4: Run** `pixi run -e test test` → FAIL.
- [ ] **Step 5: Implement.** Rename `start_abaco`→`start_resonator` (`ConfigureResonatorSource`, `"RESONATORSOURCE"`, config `resonator`); `load_config`; argparse wrapper around `ioc_arg_parser` for `--config`; `CHANNELNAMES` updates `self._channel_names`; delete broken `update_messages`/`reset` (unused) ; fix `FILE_START` bool check to match caproto's bool enum value (assert via test, not guess); reconnect: on ZMQ timeout keep the SUB socket (ZMQ reconnects itself) and set `CONNECTED` 0, re-request status when messages resume. `config.toml`: rename section, keep real address `10.0.15.100:4000`. README: Resonator-only, requires dastard >= v0.3.10, `--config`.
- [ ] **Step 6: Run** `pixi run -e test test` → PASS.
- [ ] **Step 7: Commit** `feat: Resonator source for dastard v0.3.10, --config, reconnect and status fixes`.

### Task 7: Pinned images

**Files (profile worktree):** Create `images/dastard/Containerfile`, `images/bahama/Containerfile`, `images/tes-ioc/Containerfile`; Modify `docker-compose.build.yml`

**Interfaces:**
- Produces images `nexafs-dastard:v0.3.10` + `:latest`, `nexafs-bahama:<bahama short sha>` + `:latest`, `nexafs-tes-ioc:<tes-ioc short sha>` + `:latest`, each with label `org.opencontainers.image.revision` = the pinned ref/commit and `org.opencontainers.image.source`. Runtime commands: `dastard` on PATH; `bahama` on PATH; `tes-ioc` via `pixi run --manifest-path /opt/tes-ioc/pyproject.toml tes-ioc` (or an activated shell-hook entrypoint) plus `caproto-get`/`caproto-put` available.

- [ ] **Step 1: dastard.** Builder `docker.io/library/golang:1.25-bookworm` + `apt-get install libzmq3-dev libsodium-dev pkg-config`; `ARG DASTARD_REF=v0.3.10`; `git clone --depth 1 --branch ${DASTARD_REF} https://github.com/usnistgov/dastard.git`; `make build` (check the Makefile target name in the tag). Runtime `debian:bookworm-slim` + `libzmq5 libsodium23 ca-certificates`; copy binary to `/usr/local/bin/dastard`; `VOLUME /root/.dastard /data`; `EXPOSE 5500-5504 4000/udp`.
- [ ] **Step 2: bahama.** Same builder (no zmq); source from named build context `bahama` (`additional_contexts: bahama: ${BAHAMA_SRC:-../../../xraygui/wt/tes-sim/bahama}` or a pinned clone once a remote exists; `ARG BAHAMA_REF` recorded in label from `git rev-parse --short HEAD` passed by the build script); `CGO_ENABLED=0 go build`; runtime `debian:bookworm-slim`; also copy `configs/default.toml` to `/etc/bahama/default.toml`.
- [ ] **Step 3: tes-ioc.** `ghcr.io/prefix-dev/pixi:<pinned version tag matching host pixi 0.83>`; copy tes-ioc source from build context (`${TES_IOC_SRC}`, same pattern) ; `pixi install --locked`; entrypoint runs `pixi run tes-ioc`.
- [ ] **Step 4: docker-compose.build.yml** entries `dastard`, `bahama`, `tes-ioc` (image names above; args/contexts). Check podman-compose supports `additional_contexts`; if not, have `scripts/build-images.sh` accept `bahama`/`tes-ioc` and call `podman build --build-context` directly — keep `pixi run -e pods pods-build-local <service>` working for all three.
- [ ] **Step 5: Build and verify** each: `NBS_IMAGE_REG=localhost/nexafs- pixi run -e pods pods-build-local dastard` (then bahama, tes-ioc), one service per call. Check: `podman run --rm localhost/nexafs-dastard dastard --version` prints v0.3.10; `podman run --rm localhost/nexafs-bahama bahama -h` exits 0; `podman run --rm localhost/nexafs-tes-ioc ... tes-ioc --help` exits 0; `podman image inspect` shows the revision labels; sizes noted (expect each < 500 MB except tes-ioc).
- [ ] **Step 6: Commit** `feat: pinned dastard, bahama and tes-ioc images`.

### Task 8: Profile `compose/tes`, sim configs, preset, docs

**Files (profile worktree):** Rewrite `compose/tes/docker-compose.yml`, `compose/tes/docker-compose.development.yml`; Create `compose/tes/bahama.sim.toml`, `compose/tes/tes-ioc.sim.toml`, `compose/tes/README.md`; Modify `compose/pods.toml`

**Interfaces:**
- Consumes: images from Task 7; tes-ioc `--config`; bahama `-config`.
- Produces: `pixi run -e pods pods start tes` (+ `--dev`) brings up `dastard`, `bahama`, `tes-ioc` on `bluesky-services_bluesky`.

- [ ] **Step 1: compose.** Pattern of `compose/map-ioc` (network external, `dns: 10.89.0.1`). Images `${NBS_IMAGE_REG:-localhost/nexafs-}dastard:${TES_DASTARD_TAG:-latest}` etc. dastard: named volumes `tes-dastard-config:/root/.dastard`, `tes-data:/data`, command `dastard`. bahama: mounts `./bahama.sim.toml:/etc/bahama/sim.toml:ro`, command `bahama -config /etc/bahama/sim.toml -host dastard -port 4000`, `depends_on: [dastard]`. tes-ioc: mounts `./tes-ioc.sim.toml:/etc/tes-ioc/sim.toml:ro` and `tes-data:/data:ro`, command `tes-ioc --config /etc/tes-ioc/sim.toml --list-pvs`. Remove the old `tes-server`/commented `bahama`.
- [ ] **Step 2: sim configs.** `bahama.sim.toml` = BAHAMA defaults (4 channels). `tes-ioc.sim.toml`: `host="dastard"`, `port=5500`, `[dastard.resonator] HostPortUDP=["0.0.0.0:4000"] Unwrap=true RescaleRaw=true Bias=true PulseSign=1 ResetAfter=20000 InvertChan=[]`, `pulseLengths Nsamp=2048 Npre=512` (10 ms record at 200 kHz covers the 1 ms fall), `pulseTrigger EdgeMulti=true EdgeMultiLevel` chosen from BAHAMA's smallest pulse slope in unwrapped units (document the arithmetic in a comment), `writeControl WriteLJH22=true WriteOFF=false Path="/data"`, `[epics] prefix="XF:07ID-ES{UCAL}:"`.
- [ ] **Step 3: development overlay.** tes-ioc: mount `${TES_IOC_SRC:-${HOME}/work/xraygui/wt/tes-sim/tes-ioc}` over `/opt/tes-ioc` and run `pixi run tes-ioc ...` from it. dastard/bahama: no overlay (note in README: rebuild image for BAHAMA changes).
- [ ] **Step 4: pods.toml.** Add a comment block and `tes = ["bluesky-services", "tes"]` preset (and nothing added to `demo`/`develop`/`test`). Verify `pods` accepts it: `pixi run -e pods pods --help` / dry listing if available.
- [ ] **Step 5: README** `compose/tes/README.md`: what runs, host prerequisite `sysctl net.core.rmem_max>=4194304`, build commands, start/stop, and the manual check (Task 9 list) as copy-paste caproto-get/put commands run via `podman exec tes_tes-ioc_1 pixi run caproto-get ...` (exact container name confirmed in Task 9).
- [ ] **Step 6: Validate** `podman-compose -f compose/tes/docker-compose.yml config` parses (and with the dev overlay).
- [ ] **Step 7: Commit** `feat: TES pods (dastard, bahama, tes-ioc) in compose/tes`.

### Task 9: Live trial: the manual check

**Files:** Modify `compose/tes/README.md` (results/corrections), `~/work/xraygui/wt/tes-sim/TASK.md`, `~/work/xraygui/STAGE` only if a main checkout changes (it should not: the trial runs from the worktree).

- [ ] **Step 1: Preconditions.** `cat /proc/sys/net/core/rmem_max` ≥ 4194304. `mkdir ~/work/xraygui/claude-pods/.pods-lock` with note (who: Claude tes-sim, why: TES pods trial, date). If it exists, stop and ask Jamie. Do not touch running NEXAFS containers.
- [ ] **Step 2: Start** from the profile worktree: `BEAMLINE_PODS_DIR=$PWD NBS_IMAGE_REG=localhost/nexafs- pixi run -e pods pods start tes` (bluesky-services already up: if `pods start` would recreate it, start only the `tes` service set). `podman ps` shows the three TES containers up; BAHAMA logs its report and status lines; dastard logs no panic.
- [ ] **Step 3: Run the check** (P = `XF:07ID-ES{UCAL}:`), recording each value:
  1. `P CONNECTED` = 1 within 10 s.
  2. put `P START_SOURCE` 1 → `RUNNING` 1, `NCHAN` 4, `SOURCE` names the Resonator source.
  3. put `P SET_PULSE_TRIGGER` 1 → `TRIGGERRATE` ≈ 4 × 20 = 80/s (± 3·√80 over a 1 s window; average several reads). put `SET_NOISE_TRIGGER` 1 → rate changes to the auto-trigger rate; then back to pulse trigger.
  4. put `P FILE_START` 1 → `WRITING` 1, `FILENAME` set; `podman exec` into dastard: files under `/data` growing. put `P FILE_END` 1 → `WRITING` 0; LJH files closed (size stable).
  5. put `P STOP_SOURCE` 1 → `RUNNING` 0; `START_SOURCE` again → `RUNNING` 1.
  6. 10 minutes running: dastard log has no `DATADROP`; `podman stats` BAHAMA CPU within Task 5's benchmark prediction (+ overhead).
  7. `podman restart` the dastard container only → `CONNECTED` 0 then 1 without touching tes-ioc; `START_SOURCE` works again.
- [ ] **Step 4: Fix and repeat.** Any failure: fix in the owning repo's worktree (commit), rebuild that image, rerun the check from step 3.1.
- [ ] **Step 5: Finish.** `pods stop tes` (only the TES services); `rmdir` the lock; record results (values, CPU, any deviations) in `compose/tes/README.md` and TASK.md status ("step 1 passed, awaiting Jamie's OK to integrate"); commit in each repo. Report to Jamie per repo what is ready to integrate; integration only after Jamie's OK.
