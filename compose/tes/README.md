# TES sim pods (step 1)

`dastard`, `bahama` and `tes-ioc` on `bluesky-services_bluesky`:

    BAHAMA (simulated uMUX data, UDP :4000) -> dastard v0.3.10 -> tes-ioc (caproto, prefix XF:07ID-ES{UCAL}:)

- `bahama.sim.toml`: BAHAMA defaults (4 channels, 200 kHz, 20 pulses/s/channel).
- `tes-ioc.sim.toml`: tes-ioc config (same layout as its packaged config.toml);
  the comment above `[dastard.pulseTrigger]` has the EdgeMultiLevel arithmetic.
- dastard config and data live in the named volumes `tes-dastard-config` and
  `tes-data` (`/root/.dastard`, `/data`); tes-ioc sees `/data` read-only.

## Host prerequisite

Dastard needs a big UDP receive buffer, or it panics when the source starts:

    sysctl net.core.rmem_max          # must be >= 4194304
    sudo sysctl -w net.core.rmem_max=67108864

## Build the images (local only, not published)

    cd <this profile checkout>
    export NBS_IMAGE_REG=localhost/nexafs-
    scripts/build-images.sh dastard bahama tes-ioc

Tags: dastard `v0.3.10`, bahama and tes-ioc the source short sha; each is
also tagged `latest`, which compose uses (override with `TES_DASTARD_TAG`,
`TES_BAHAMA_TAG`, `TES_IOC_TAG`). Defaults for the sources are
`~/work/nsls-ii-sst/{bahama,tes-ioc}` (`BAHAMA_SRC`, `TES_IOC_SRC`).

## Start / stop

From this profile checkout (check the queue server is idle and take the pods
lock first, see claude-pods):

    export BEAMLINE_PODS_DIR=$PWD NBS_IMAGE_REG=localhost/nexafs-
    pixi run -e pods pods start tes            # or: pods start tes --dev
    pixi run -e pods pods stop tes

`--dev` mounts a local tes-ioc checkout (`TES_IOC_SRC`, default
`~/work/nsls-ii-sst/tes-ioc`) over `/opt/tes-ioc`. BAHAMA and dastard are
compiled: rebuild their images after changes (`scripts/build-images.sh bahama`).

Containers are named `tes_dastard_1`, `tes_bahama_1`, `tes_tes-ioc_1`
(`<compose dir>_<service>_1`, as for `map-ioc_map-ioc_1`).

## Manual check (definition of done)

`caproto-get`/`caproto-put` are on PATH in the tes-ioc container. Bool PVs
are ENUMs and read `On`/`Off`. Set up once:

    P='XF:07ID-ES{UCAL}:'
    IOC=tes_tes-ioc_1; DAS=tes_dastard_1
    get() { podman exec $IOC caproto-get "$@"; }
    put() { podman exec $IOC caproto-put "$@"; }

0. Precondition: `cat /proc/sys/net/core/rmem_max` >= 4194304 (see above).
   `podman ps` shows the three containers; `podman logs tes_bahama_1` shows
   its report and status lines; `podman logs $DAS` shows no panic.

1. Connected within 10 s of dastard being up:

       get "${P}CONNECTED"                        # On

2. Start the source:

       put "${P}START_SOURCE" 1
       sleep 3
       get "${P}RUNNING" "${P}NCHAN" "${P}SOURCE" # On, 4, Resonator source

3. Triggers (expect about 4 x 20 = 80/s; Poisson error 3*sqrt(80) ~ 27 per
   1 s window, so average several reads):

       put "${P}SET_PULSE_TRIGGER" 1
       for i in 1 2 3 4 5 6; do sleep 2; get --terse "${P}TRIGGERRATE"; done
       put "${P}SET_NOISE_TRIGGER" 1              # rate changes to the auto-trigger rate
       for i in 1 2 3 4 5 6; do sleep 2; get --terse "${P}TRIGGERRATE"; done
       put "${P}SET_PULSE_TRIGGER" 1              # back to pulse trigger

4. File writing:

       put "${P}FILE_START" 1
       sleep 5
       get "${P}WRITING" "${P}FILENAME"           # On, a path under /data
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

6. Ten minutes running: no data drops, and BAHAMA CPU within the benchmark
   prediction (bahama repo, Task 5):

       sleep 600
       podman logs $DAS 2>&1 | grep -c DATADROP   # 0
       podman stats --no-stream tes_bahama_1

7. Restart robustness: dastard alone, tes-ioc untouched:

       podman restart $DAS
       sleep 3;  get "${P}CONNECTED"              # Off (silent for 10 s)
       sleep 15; get "${P}CONNECTED"              # On again
       put "${P}START_SOURCE" 1
       sleep 3;  get "${P}RUNNING"                # On

(BAHAMA keeps sending to `dastard:4000` across the dastard restart.)

## Results

Recorded by the live trial (Task 9); none yet.
