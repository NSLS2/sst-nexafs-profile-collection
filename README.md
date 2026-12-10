# UCAL ipython profile

This profile depends on independent packages developed under the 
NSLS-II-SST organization.

To install a new custom package for repid development, clone the package into:
`/nsls2/data/sst/rsoxs/shared/config/bluesky/collection_packages`

This should be soft linked in the home directory. Directories will be automatically exposed to the bsui namespace.

If your package has requirements that are not met by the base environment, it is recommended that they be 
installed in a shared overlay. 
```${BS_PYTHONPATH}```

A specific dependency can similarly be installed from github with, for example:
```bash
pip install git+https://github.com/tacaswell/mpl-qtthread --prefix ${BS_PYTHONPATH%/lib*} --upgrade -I --no-dependencies
```
## Sim pods

`pixi run -e pods pods develop` starts the simulated beamline (presets in
`compose/pods.toml`). With locally built images, set
`NBS_IMAGE_REG=localhost/nexafs-` (`pixi run -e pods pods-build-local <service>`
builds one service per call). Sim-only services, all on the sim image:

- `map-ioc`: the beam map IOC (`startup/beam_map.toml`, plus `beam_map.sim.toml`
  in sim), serving `XF:07ID1-NEXAFSMap:<node>:...`.
- `optics-ioc`: traces the beam through `startup/beam_optics.sim.toml` (xrt,
  installed on start) and serves `NBS_OPTICS:...`.
- `camera-bridge`: renders the camera frames (`startup/cameras.sim.toml`): the
  screens from the optics rays, and the sample camera's view of the bar and
  its samples from the manipulator readbacks.
- `cameras`: stock synApps pvaDriver IOCs on the real fs6, dm7, dm8 and sample
  camera prefixes (BPM:6, 13, 14, 20), fed by the bridge.

In sim mode the startup also loads the sample bar from claude-pods
(`startup/samples/samples.csv`; the sim's ground truth, with each sample's
spectrum, is `samples/sim_truth.csv`, set in `sim_conf.toml`), sets the
alignment detector thresholds (`i1`, `sc`) and a 1 s detector exposure, and
fills `cycle`/`data_session` for the camera file paths when no proposal is set.
Calibrate the bar with `calibrate_beam_offset` and then `calibrate_bar`
(nbs-bl's plans, through ucal); the calibration is saved and restored at
startup.

`map-ioc`, `optics-ioc` and `camera-bridge` need `--dev` until the sim image
has an nbs-sim with their commands: they install nbs-sim from the
`NBS_COLLECTION_PACKAGES` checkout on start.
