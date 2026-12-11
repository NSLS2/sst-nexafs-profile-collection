"""End-to-end check of the TES sim pod with MASS (v1).

Reads a noise run and a pulse run written by dastard (BERMUDA -> dastard),
plots raw pulses and noise records, builds 5-lag optimal filters from the
noise run, filters the pulse run and histograms the filtered pulse heights.
BERMUDA's default lines (C, O, Fe La, Ni La, Cu La) should appear as five
peaks per channel, spaced non-linearly (gain curve).

Run in the microcal-daq image (it has mass 0.8.9 under /root/daq); the
working directory must not be /root/caldaq:

    podman run --rm -w /tmp -v /tmp/tes-data:/data \\
        -v $PWD/compose/tes/mass_check.py:/mass_check.py:ro \\
        localhost/microcal-daq:latest \\
        /root/daq/bin/python /mass_check.py /data/20261211/0000 /data/20261211/0001

Plots go to <pulse run dir>/mass_check/.
"""

import glob
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

import mass  # noqa: E402


def ljh_files(run_dir):
    files = sorted(glob.glob(os.path.join(run_dir, "*_chan*.ljh")))
    if not files:
        sys.exit(f"no LJH files in {run_dir}")
    return files


def main(noise_dir, pulse_dir):
    out = os.path.join(pulse_dir, "mass_check")
    os.makedirs(out, exist_ok=True)

    data = mass.TESGroup(ljh_files(pulse_dir), ljh_files(noise_dir))
    data.summarize_data()

    # Raw records: a few pulses and a few noise records per channel.
    fig, axes = plt.subplots(2, data.n_channels, figsize=(4 * data.n_channels, 6), squeeze=False)
    for i, ds in enumerate(data):
        for j in range(min(5, ds.nPulses)):
            axes[0, i].plot(ds.read_trace(j), lw=0.7)
        axes[0, i].set_title(f"chan {ds.channum}: pulses")
        for j in range(min(5, ds.noise_records.nPulses)):
            axes[1, i].plot(ds.noise_records.datafile.alldata[j], lw=0.7)
        axes[1, i].set_title(f"chan {ds.channum}: noise")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "records.png"), dpi=100)

    data.compute_noise()
    data.avg_pulses_auto_masks()
    data.compute_5lag_filter()
    data.filter_data()

    fig, axes = plt.subplots(data.n_channels, 1, figsize=(10, 2.5 * data.n_channels), squeeze=False)
    for i, ds in enumerate(data):
        good = ds.good()
        pfv = ds.p_filt_value[good]
        hi = np.percentile(pfv, 99.5) * 1.05
        axes[i, 0].hist(pfv, bins=1000, range=(0, hi), histtype="step")
        axes[i, 0].set_title(f"chan {ds.channum}: filtered pulse height ({good.sum()} good of {ds.nPulses})")
        print(f"chan {ds.channum}: {ds.nPulses} pulses, {good.sum()} good, "
              f"{ds.noise_records.nPulses} noise records, "
              f"filter predicted V/dV {float(ds.filter.predicted_v_over_dv):.0f}")
    axes[-1, 0].set_xlabel("p_filt_value (arb)")
    fig.tight_layout()
    fig.savefig(os.path.join(out, "filtered_hist.png"), dpi=100)
    print(f"plots in {out}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
