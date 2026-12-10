#import sys
#from pathlib import Path

"""
paths = [
    path
    for path in Path(
        "/nsls2/data/sst/ucal/shared/config/bluesky/collection_packages"
    ).glob("*")
    if path.is_dir()
]
for path in paths:
    sys.path.append(str(path))
"""

from nbs_bl.configuration import load_and_configure_everything
from nbs_bl.beamline import GLOBAL_BEAMLINE



load_and_configure_everything()


print("Setting TES Path")
if 'tes' in GLOBAL_BEAMLINE.devices:
    def make_dynamic_path():
        yearstr = RE.md.get('cycle', None)
        datasession = RE.md.get('data_session', None)
        is_commissioning = "commissioning" in RE.md.get('proposal', {}).get("type", "").lower()
        if yearstr is None or datasession is None:
            print("Not enough info to set TES File Path")
            return None
        elif is_commissioning:
            #path_dated_subdir = ttime.strftime("%Y/%m/%d", ttime.localtime())
            #path = f"/nsls2/data/sst/proposals/{yearstr}/{datasession}/assets/ucal-1/{path_dated_subdir}"
            path = f"/nsls2/data/sst/proposals/commissioning/{datasession}/assets/ucal-1/%Y/%m/%2d"
            return path
        else:
            path = f"/nsls2/data/sst/proposals/{yearstr}/{datasession}/assets/ucal-1/%Y/%m/%2d"
            return path
    tes._dynamic_path = make_dynamic_path

# Sim only (NBS_SIM_MODE=1): the sample bar from claude-pods, as the beamline's
# sample list (the sim's ground truth is samples/sim_truth.csv, see
# sim_conf.toml), and edge-finding thresholds for the alignment detectors,
# which the real beamline keeps in its Redis. A threshold already in Redis
# (set_threshold) is kept.
if GLOBAL_BEAMLINE.settings.get("sim_mode"):
    from os.path import join as _join

    from nbs_bl.configuration import get_startup_dir as _get_startup_dir
    from nbs_bl.samples import load_samples as _load_samples

    _load_samples(_join(_get_startup_dir(), "samples", "samples.csv"))
    # The cameras (sst_base) write under <cycle>/<data_session>; without a
    # proposal set, staging sample_cam fails with KeyError 'cycle' and the
    # staged baseline skips it. Same placeholders as claude-pods.
    _md = GLOBAL_BEAMLINE.run_engine.md
    for _k, _v in {"cycle": "sim", "data_session": "pass-000000"}.items():
        if _k not in _md:
            _md[_k] = _v
    # Sim levels at 2026-12-10's defaults: i1 about 226 with the bar out of
    # the beam and 0 behind it; sc 0.34 on the bar and 0 off it. Edge finding
    # looks thresholds up by device name (nexafs_i1), not devices.toml key.
    SIM_THRESHOLDS = {"i1": 50, "sc": 0.1}
    _thresholds = GLOBAL_BEAMLINE.detectors.thresholds
    for _key, _value in SIM_THRESHOLDS.items():
        _dev = GLOBAL_BEAMLINE.detectors.devices.get(_key)
        if _dev is not None and _dev.name not in _thresholds:
            _thresholds[_dev.name] = _value
    # The ADC detectors' exposure_time is a soft signal that starts at 0, so
    # until a scan sets it every read averages nothing (NaN) and edge finding
    # fails. 1 s, as ucal's scans use.
    for _dev in GLOBAL_BEAMLINE.detectors.devices.values():
        _exposure = getattr(_dev, "exposure_time", None)
        if _exposure is not None and hasattr(_dev, "set_exposure") and not _exposure.get():
            try:
                _dev.set_exposure(1.0)
            except Exception as _e:
                print(f"Could not set {_dev.name} exposure: {_e}")
