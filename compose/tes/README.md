# TES sim pods (step 1)

`dastard`, `bermuda` and `tes-ioc` on `bluesky-services_bluesky`:

    BERMUDA (simulated uMUX data, UDP :4000) -> dastard v0.3.10 -> tes-ioc (caproto, prefix XF:07ID-ES{UCAL}:)

BERMUDA (Better Runtime Mutable Data Assembler) is the standalone rewrite of
dastard's old BAHAMA simulator (repo NSLS-II-SST/bermuda).

- `bermuda.sim.toml`: BERMUDA defaults (4 channels, 200 kHz); the pulse rate
  comes from `BERMUDA_PULSE_RATE` (pulses/s/channel, default 20, 0 = noise only).
- `tes-ioc.sim.toml`: tes-ioc config (same layout as its packaged config.toml);
  the comment above `[dastard.pulseTrigger]` has the EdgeMultiLevel arithmetic.
- dastard config lives in the named volume `tes-dastard-config`
  (`/root/.dastard`). Data goes to the host directory `TES_DATA_DIR` (default
  `/tmp/tes-data`, mounted at `/data`; tes-ioc sees it read-only), so LJH files
  survive `pods stop` (which deletes named volumes) and can be read from the host.

## Host prerequisite

Dastard needs a big UDP receive buffer, or it panics when the source starts:

    sysctl net.core.rmem_max          # must be >= 4194304
    sudo sysctl -w net.core.rmem_max=67108864

## Build the images (local only, not published)

    cd <this profile checkout>
    export NBS_IMAGE_REG=localhost/nexafs-
    pixi run -e pods pods-build-local dastard bermuda tes-ioc

bermuda and tes-ioc are built from the committed ref, not the working
directory: the script makes a `git archive` export of `BERMUDA_REF` /
`TES_IOC_REF` (default `agent-dev`) and builds from that, so untracked files,
`.pixi` and local edits never enter the image. Repos are `BERMUDA_SRC` /
`TES_IOC_SRC` (default `~/work/nsls-ii-sst/{bermuda,tes-ioc}`; a worktree path
also works). To test unintegrated branches:

    BERMUDA_REF=t/tes-sim TES_IOC_REF=t/tes-sim pixi run -e pods pods-build-local bermuda tes-ioc

`BUILD_IMAGES_DRY_RUN=1` prints the resolved ref/sha without building.

Tags: dastard `v0.3.10`, bermuda and tes-ioc the short sha of the resolved
ref; each is also tagged `latest`, which compose uses (override with
`TES_DASTARD_TAG`, `TES_BERMUDA_TAG`, `TES_IOC_TAG`).

## Start / stop

From this profile checkout (check the queue server is idle and take the pods
lock first, see claude-pods):

    export BEAMLINE_PODS_DIR=$PWD NBS_IMAGE_REG=localhost/nexafs-
    mkdir -p ${TES_DATA_DIR:-/tmp/tes-data}
    pixi run -e pods pods start tes            # or: pods start tes --dev
    pixi run -e pods pods stop tes

Noise-only data (no pulses), e.g. for noise records before a pulse run:

    BERMUDA_PULSE_RATE=0 pixi run -e pods pods start tes

`--dev` mounts a local tes-ioc checkout (`TES_IOC_SRC`, default
`~/work/nsls-ii-sst/tes-ioc`) over `/opt/tes-ioc`. BERMUDA and dastard are
compiled: rebuild their images after changes (`pixi run -e pods pods-build-local bermuda`).

Containers are named `tes_dastard_1`, `tes_bermuda_1`, `tes_tes-ioc_1`
(`<compose dir>_<service>_1`, as for `map-ioc_map-ioc_1`).

## Manual check (definition of done)

`caproto-get`/`caproto-put` are on PATH in the tes-ioc container. Bool PVs
are ENUMs and read `On`/`Off`. Set up once:

    P='XF:07ID-ES{UCAL}:'
    IOC=tes_tes-ioc_1; DAS=tes_dastard_1
    get() { podman exec $IOC caproto-get "$@"; }
    put() { podman exec $IOC caproto-put "$@"; }

0. Precondition: `cat /proc/sys/net/core/rmem_max` >= 4194304 (see above).
   `podman ps` shows the three containers; `podman logs tes_bermuda_1` shows
   its report and status lines; `podman logs $DAS` shows no panic.

1. Connected within 10 s of dastard being up:

       get "${P}CONNECTED"                        # On

2. Start the source:

       put "${P}START_SOURCE" 1
       sleep 3
       get "${P}RUNNING" "${P}NCHAN" "${P}SOURCE" # On, 4, Resonator source

3. Triggers (BERMUDA generates about 4 x 20 = 80 pulses/s, but expect
   TRIGGERRATE around 45-60/s: dastard's 10 ms record dead time loses about
   20-40% at these rates; trial: 47-60/s. Poisson noise is large per 1 s
   window, so average several reads):

       put "${P}SET_PULSE_TRIGGER" 1
       for i in 1 2 3 4 5 6; do sleep 2; get --terse "${P}TRIGGERRATE"; done
       put "${P}SET_NOISE_TRIGGER" 1              # rate changes to the auto-trigger rate
       for i in 1 2 3 4 5 6; do sleep 2; get --terse "${P}TRIGGERRATE"; done
       put "${P}SET_PULSE_TRIGGER" 1              # back to pulse trigger

4. File writing:

       put "${P}FILE_START" 1
       sleep 5
       get "${P}WRITING"                          # On
       podman exec $IOC caproto-get -S "${P}FILENAME"   # a path under /data (CHAR waveform, -S prints it as text)
       podman exec $DAS sh -c 'ls -l /data/*/* | head; sleep 3; ls -l /data/*/* | head'   # sizes grow
       put "${P}FILE_END" 1
       sleep 2
       get "${P}WRITING"                          # Off
       podman exec $DAS sh -c 'ls -l /data/*/*; sleep 3; ls -l /data/*/*'                 # sizes stable

5. Stop and restart the source:

       put "${P}STOP_SOURCE" 1
       sleep 2; get "${P}RUNNING"                 # Off
       put "${P}START_SOURCE" 1
       sleep 3; get "${P}RUNNING"                 # On

6. Ten minutes running: no data drops, and BERMUDA CPU within the benchmark
   prediction (bermuda repo, Task 5):

       sleep 600
       podman logs $DAS 2>&1 | grep -c DATADROP   # 0
       podman stats --no-stream tes_bermuda_1

7. Restart robustness: dastard alone, tes-ioc untouched:

       podman restart $DAS
       sleep 3;  get "${P}CONNECTED"              # may briefly read Off during the restart
       sleep 15; get "${P}CONNECTED"              # On again
       sleep 10                                   # let BERMUDA pick up dastard's new address
       put "${P}START_SOURCE" 1
       sleep 3;  get "${P}RUNNING" "${P}NCHAN"    # On, 4

CONNECTED goes Off only if dastard is silent for more than 10 s, so it may
read On or Off right after the restart; it must be On again afterwards.

BERMUDA re-resolves `dastard` every 2 s and logs `target dastard:4000 now
<new ip> (was <old ip>)` when the restarted dastard gets a new address. A
START_SOURCE issued before that line appears times out (seen in the trial);
issue it again after the line appears (trial: RUNNING On, NCHAN 4). If
dastard's log instead shows "address already in use" for UDP :4000 (an
upstream v0.3.10 leak after a failed Resonator start), restart dastard and
then START_SOURCE.

## End-to-end check with MASS

Record a noise run, then a pulse run (each: `pods start tes`, START_SOURCE,
trigger, FILE_START, wait, FILE_END, `pods stop tes`):

    BERMUDA_PULSE_RATE=0 ... ; put "${P}SET_NOISE_TRIGGER" 1   # run NNNN (noise, ~20 s)
    ...                      ; put "${P}SET_PULSE_TRIGGER" 1   # run NNNN+1 (pulses, ~60 s)

Then run `mass_check.py` in the old microcal-daq image (mass 0.8.9 under
/root/daq; `-w /tmp` matters, from /root/caldaq the source dirs shadow the
packages):

    podman run --rm -w /tmp -v ${TES_DATA_DIR:-/tmp/tes-data}:/data \
        -v $PWD/compose/tes/mass_check.py:/mass_check.py:ro \
        localhost/microcal-daq:latest \
        /root/daq/bin/python /mass_check.py /data/<date>/<noise run> /data/<date>/<pulse run>

It writes `records.png` (raw pulses and noise records) and
`filtered_hist.png` (5-lag optimal-filtered pulse heights) under
`<pulse run>/mass_check/`. Expect five sharp peaks per channel (BERMUDA's
C/O/Fe/Ni/Cu lines), compressed at the high end by the saturating gain curve.
MASS caches results in `*_mass.hdf5` next to the data; delete them to recompute.

2026-12-11 (runs 0000 noise / 0001 pulses, 20 s / 60 s): 848-886 pulses per
channel, all good; 2310 noise records; predicted V/dV 5000-6000; five peaks
per channel as expected.

## Results

Live trial 2026-12-11 on grettir (rmem_max 67108864), images
nexafs-dastard:v0.3.10, nexafs-bahama:f31fff5 (BERMUDA before its rename from BAHAMA), nexafs-tes-ioc:5e7e955.

| Step | Result |
|------|--------|
| 0 | three containers up, BERMUDA report/status lines, no dastard panic |
| 1 | CONNECTED On |
| 2 | RUNNING On, NCHAN 4, SOURCE Resonator |
| 3 | pulse trigger 47-60/s (80/s generated; about 20% lost to the 10 ms record dead time); noise trigger 388/s |
| 4 | WRITING On, FILENAME `/data/20261211/0000/20261211_run0000_chan1.off`, LJH files grow; FILE_END -> WRITING Off, sizes stable |
| 5 | STOP -> RUNNING Off, NCHAN 0; START -> RUNNING On, NCHAN 4 |
| 6 | 10 min soak: 0 DATADROP, no BERMUDA drops/behind; CPU bermuda 5.8%, dastard 5.1%, tes-ioc 5.2%; RUNNING still On, TRIGGERRATE 47 |
| 7 | CONNECTED Off then On; BERMUDA followed dastard's new IP; second START_SOURCE -> RUNNING On, NCHAN 4, no BERMUDA restart |

Known quirks:

- FILENAME ends in `.off` even when only LJH files are written (tes-ioc
  reports dastard's OFF base name; pre-existing).
- dastard v0.3.10 (upstream): if a Resonator start fails, the UDP :4000 bind
  leaks ("address already in use") until dastard is restarted.
