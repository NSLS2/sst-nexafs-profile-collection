"""
Measured reference-ladder spectra for the NEXAFS sim, from real ucal scans.

The sim's ``ref`` detector reads the spectrum of the multimesh positions in
the beam (``references.csv``, nbs-sim ``RayMultiMesh``). ``nbs-sim-refspectra``
writes synthetic spectra (erf steps plus Lorentzian white lines); this script
replaces the edges we have measured on the real ladder with the measured
shape, and keeps the synthetic edges elsewhere.

Two steps, so the Tiled download (slow, needs a login) is separate from the
build (fast, repeatable):

``python measured.py download CACHE [N]``
    Save the scalar channels and baseline ladder position of the newest
    ``N`` (default 25) successful c_xas, n_xas, o_xas, fe_xas and ni_xas
    runs of ``ucal/raw`` on https://tiled.nsls2.bnl.gov as
    ``CACHE/<plan>_<uid8>.npz``.

``python measured.py build CACHE [OUTDIR]``
    For each edge: ref yield = ``nexafs_ref`` or ``nexafs_ref / |nexafs_i0up|``
    (per edge, see ``EDGES``), runs with the ladder on the edge's mesh only, bad runs dropped (i0
    sign change or near zero, no edge jump, noisy), each run shifted so its
    steepest rise sits at the nominal edge energy the knowledge base gives
    agents (C K 284.3, N K 399.4, O K 530.3, Fe L3 706.8, Ni L3 852.7 eV),
    normalised (linear pre-edge 0, edge jump 1), aligned to each other by
    shape, the median taken, and the median moved so its steepest rise at
    the sim's resolution (0.35 eV) is at the nominal energy. Each
    material's spectrum is then the synthetic one with every synthetic edge
    inside a measured window replaced by the measured curve, scaled to the
    sum of the steps it replaces. Writes ``OUTDIR/spectra/<material>.csv``
    (default: this folder) and ``OUTDIR/measured_edges.csv`` (the normalised
    curves and which runs went in, for checking).

Needs numpy and scipy (build) and tiled (download); nbs-sim on the path for
the synthetic spectra (``nbs_sim.refspectra``).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent

# plan: (mesh, ladder position range in mm, nominal edge eV, window eV, yield)
# yield "raw" is nexafs_ref itself, "ratio" is nexafs_ref / |nexafs_i0up|.
# The gold-mesh i0 carries its own C, N and O structure (contamination) and
# varies run to run, so dividing by it spoils those edges, while the raw ref
# repeats run to run; at Ni L the raw ref sits on a steep flux slope and the
# ratio is the cleaner of the two (2026-12-10, 20-odd runs per edge).
EDGES = {
    "c_xas": ("C", (16.0, 20.0), 284.3, (270.0, 340.0), "raw"),
    "n_xas": ("TiN", (54.2, 58.2), 399.4, (385.0, 475.0), "raw"),     # with Ti L
    "o_xas": ("CrFeCoNi", (110.9, 114.9), 530.3, (518.0, 597.0), "raw"),  # with Cr L
    "fe_xas": ("CrFeCoNi", (110.9, 114.9), 706.8, (695.0, 755.0), "raw"),
    "ni_xas": ("CrFeCoNi", (110.9, 114.9), 852.7, (840.0, 895.0), "ratio"),
    # HOPG, the C K calibration standard (Jamie): no ladder data, so the HOPG
    # samples measured on the manipulator (sample "sc" = nexafs_sc / |i0up|),
    # anchored on the sigma* exciton peak, 291.65 eV. The pi* height depends
    # on the angle (it varies ~3x between runs); the median is a middle one.
    "hopg": ("HOPG", None, 291.65, (270.0, 340.0), "sample"),
}
# Sources read from samples, not the ladder: name -> (plan, sample_name)
SAMPLE_SOURCES = {"hopg": ("c_xas", "HOPG")}
STEP = 0.05  # eV, as nbs-sim-refspectra
CHANNELS = ["en_energy", "nexafs_ref", "nexafs_i0up", "nexafs_sc", "nexafs_pey", "nexafs_i1", "ucal_i0", "ucal_sc"]


def download(cache: Path, n: int = 25) -> None:
    from tiled.client import from_uri
    from tiled.queries import Key

    cache.mkdir(parents=True, exist_ok=True)
    raw = from_uri("https://tiled.nsls2.bnl.gov")["ucal"]["raw"]
    for source in EDGES:
        plan, sample = SAMPLE_SOURCES.get(source, (source, None))
        found = raw.search(Key("plan_name") == plan)
        if sample:
            found = found.search(Key("sample_name") == sample)
        got = 0
        for uid, run in found.items_indexer[-1:-250:-1]:
            if got >= n:
                break
            path = cache / f"{source}_{uid[:8]}.npz"
            if path.exists():
                got += 1
                continue
            md = run.metadata
            stop = md.get("stop") or {}
            if stop.get("exit_status") != "success" or (stop.get("num_events") or {}).get("primary", 0) < 150:
                continue
            primary = run["primary"]
            primary = primary["data"] if "data" in primary else primary
            keys = set(primary)
            arrays = {k: np.asarray(primary[k].read(), dtype=float) for k in CHANNELS if k in keys}
            baseline = run["baseline"]
            baseline = baseline["data"] if "data" in baseline else baseline
            start = md["start"]
            meta = {"uid": uid, "scan_id": start.get("scan_id"), "plan": source, "time": start.get("time"),
                    "sample_name": start.get("sample_name"),
                    "baseline": {"i0upmultimesh_x": float(np.asarray(baseline["i0upmultimesh_x"].read())[0])}}
            np.savez_compressed(path, meta=json.dumps(meta), **arrays)
            got += 1
            print(source, got, start.get("scan_id"), flush=True)


def _smooth(y, n=5):
    k = np.ones(n) / n
    return np.convolve(np.pad(y, n // 2, mode="edge"), k, mode="valid")


def run_curve(path: Path, source: str):
    """``(meta, grid, normalised yield, reason)`` of one cached run of
    ``source`` (a key of ``EDGES``); reason is None when the run is usable."""
    d = np.load(path)
    meta = json.loads(str(d["meta"]))
    mesh, ladder, nominal, (w0, w1), kind = EDGES[source]
    if ladder is not None:
        x = meta["baseline"].get("i0upmultimesh_x")
        if x is None or not ladder[0] <= x <= ladder[1]:
            return meta, None, None, f"ladder at {x}, not on {mesh}"
    signal = "nexafs_sc" if kind == "sample" else "nexafs_ref"
    if signal not in d.files or "nexafs_i0up" not in d.files:
        return meta, None, None, f"no {signal} or i0"
    e, ref, i0 = d["en_energy"], d[signal], d["nexafs_i0up"]
    order = np.argsort(e)
    e, ref, i0 = e[order], ref[order], i0[order]
    keep = np.concatenate([[True], np.diff(e) > 1e-3])
    e, ref, i0 = e[keep], ref[keep], i0[keep]
    if np.sign(np.median(ref)) < 0:
        ref = -ref
    # beam lost: ref at ~0 for more than a couple of points (the pre-edge on
    # the C mesh is legitimately ~10x below the post-edge)
    if np.mean(ref < 0.02 * np.max(ref)) > 0.01:
        return meta, None, None, "ref drops to zero (beam lost?)"
    if kind in ("ratio", "sample"):
        sign = np.sign(np.median(i0))
        i0 = sign * i0
        if sign == 0 or np.min(i0) < 0.3 * np.median(i0):
            return meta, None, None, "i0 near zero or changes sign"
        y = ref / i0
    else:
        y = ref
    # find the edge: steepest rise of the smoothed yield near the nominal edge
    # (for samples: the peak, e.g. the HOPG exciton)
    near = (e > nominal - 8) & (e < nominal + 6)
    if near.sum() < 10:
        return meta, None, None, "scan does not cover the edge"
    ys = _smooth(y)
    if kind == "sample":
        near = np.abs(e - nominal) < 2.5
        edge = e[near][np.argmax(ys[near])]
    else:
        edge = e[near][np.argmax(np.gradient(ys, e)[near])]
    meta["kind"] = kind
    shift = nominal - edge
    if abs(shift) > 5:
        return meta, None, None, f"edge {edge:.1f} eV, {shift:+.1f} eV from nominal"
    e = e + shift
    if e[0] > w0 + 1 or e[-1] < w1 - 1:
        return meta, None, None, f"range {e[0]:.0f}-{e[-1]:.0f} eV short of the window"
    grid = np.arange(w0, w1 + STEP / 2, STEP)
    yg = np.interp(grid, e, y)
    pre = grid < (w0 + 10 if kind == "sample" else nominal - 6)
    if pre.sum() < 20:
        return meta, None, None, "no pre-edge"
    fit = np.polyfit(grid[pre], yg[pre], 1)
    base = np.polyval(fit, grid)
    post = grid > w1 - 5
    jump = np.mean(yg[post] - base[post])
    if jump <= 0.02 * abs(np.mean(yg[pre])):
        return meta, None, None, "no edge jump"
    norm = (yg - base) / jump
    noise = np.std(np.diff(np.interp(e, grid, norm)))
    meta["shift"] = round(float(shift), 2)
    meta["noise"] = float(noise)
    return meta, grid, norm, None


def _shifted(grid, y, de):
    """``y`` on ``grid`` moved up in energy by ``de`` eV."""
    return np.interp(grid - de, grid, y)


def _coalign(grid, curves, span=4.0, rounds=3):
    """Align the runs to each other: each run's shift (within +-``span`` eV)
    that best matches the slope of the running median. The steepest rise of
    single runs can land on different features of a structured edge (TiN N K
    has rises near 397 and 399 eV); matching the whole shape cannot.
    Returns the median of the aligned runs and each run's extra shift."""
    trial = np.arange(-span, span + STEP / 2, STEP)
    shifts = np.zeros(len(curves))
    for _ in range(rounds):
        median = np.median([_shifted(grid, c, d) for c, d in zip(curves, shifts)], axis=0)
        slope = np.gradient(median)
        for i, c in enumerate(curves):
            cost = [np.sum((np.gradient(_shifted(grid, c, d)) - slope) ** 2) for d in trial]
            shifts[i] = trial[int(np.argmin(cost))]
        shifts -= np.median(shifts)
    median = np.median([_shifted(grid, c, d) for c, d in zip(curves, shifts)], axis=0)
    return median, shifts


def _anchor(grid, curve, nominal, fwhm=0.35, span=4.0, peak=False):
    """Move ``curve`` so its steepest rise (``peak``: its maximum), seen at
    the sim's resolution (``fwhm`` eV, slit C at 1200 l/mm), sits at ``nominal``."""
    sigma = fwhm / 2.355
    x = np.arange(-3 * sigma, 3 * sigma + STEP / 2, STEP)
    kernel = np.exp(-0.5 * (x / sigma) ** 2)
    smooth = np.convolve(np.pad(curve, len(x) // 2, mode="edge"), kernel / kernel.sum(), mode="valid")
    near = np.abs(grid - nominal) <= span
    if peak:
        near = np.abs(grid - nominal) <= 1.5
        edge = grid[near][int(np.argmax(smooth[near]))]
    else:
        edge = grid[near][int(np.argmax(np.gradient(smooth, grid)[near]))]
    return _shifted(grid, curve, nominal - edge), float(nominal - edge)


def measured_edges(cache: Path):
    """``{plan: (grid, median normalised curve, [meta of the runs used], [(meta, reason)] dropped)}``."""
    out = {}
    for plan in EDGES:
        good, dropped = [], []
        for path in sorted(cache.glob(f"{plan}_*.npz")):
            meta, grid, norm, reason = run_curve(path, plan)
            if reason:
                dropped.append((meta, reason))
            else:
                good.append((meta, grid, norm))
        if good:
            noise = np.array([m["noise"] for m, _, _ in good])
            cut = 2.0 * np.median(noise)
            for m, g, n in good:
                if m["noise"] > cut:
                    dropped.append((m, f"noisy ({m['noise']:.3g} > {cut:.3g})"))
            good = [(m, g, n) for m, g, n in good if m["noise"] <= cut]
        if not good:
            out[plan] = (None, None, [], dropped)
            continue
        grid = good[0][1]
        curve, shifts = _coalign(grid, [n for _, _, n in good])
        for (m, _g, _n), extra in zip(good, shifts):
            m["shift"] = round(m["shift"] + extra, 2)
        curve, anchor = _anchor(grid, curve, EDGES[plan][2], peak=EDGES[plan][4] == "sample")
        for m, _g, _n in good:
            m["shift"] = round(m["shift"] + anchor, 2)
        out[plan] = (grid, curve, [m for m, _, _ in good], dropped)
    return out


def build(cache: Path, outdir: Path = HERE) -> None:
    from nbs_sim.refspectra import BASELINE, GRID, MATERIALS

    edges = measured_edges(cache)
    energy = np.arange(GRID[0], GRID[1] + GRID[2] / 2, GRID[2])
    (outdir / "spectra").mkdir(parents=True, exist_ok=True)
    for material, synthetic in MATERIALS.items():
        windows = [(plan, edges[plan]) for plan, (mesh, *_rest) in EDGES.items()
                   if mesh == material and edges[plan][0] is not None]
        y = np.full_like(energy, BASELINE)
        replaced = set()
        for plan, (grid, curve, used, _dropped) in windows:
            w0, w1 = EDGES[plan][3]
            inside = [edge for edge in synthetic if w0 <= edge.energy <= w1]
            replaced.update(id(edge) for edge in inside)
            step = sum(edge.step for edge in inside) or 1.0
            part = np.interp(energy, grid, curve, left=0.0, right=float(curve[-1]))
            # beyond the window the measured edge keeps its post-edge level
            y += step * np.where(energy > w1, curve[-1], part)
        for edge in synthetic:
            if id(edge) not in replaced:
                y += edge(energy)
        path = outdir / "spectra" / f"{material}.csv"
        np.savetxt(path, np.column_stack([energy, y]), delimiter=",", header="energy,yield",
                   comments="", fmt="%.2f,%.5f")
        print(f"{material}: {', '.join(p for p, _ in windows) or 'synthetic only'}")
    with open(outdir / "measured_edges.csv", "w") as f:
        f.write("# Normalised measured reference edges (median of the runs listed); see measured.py\n")
        for plan, (grid, curve, used, dropped) in edges.items():
            f.write(f"# {plan} on {EDGES[plan][0]}: {len(used)} runs used: "
                    + " ".join(f"{m['scan_id']}({m['shift']:+.2f}eV)" for m in used) + "\n")
            for m, reason in dropped:
                f.write(f"#   dropped scan {m.get('scan_id')}: {reason}\n")
        f.write("plan,energy,norm\n")
        for plan, (grid, curve, used, _d) in edges.items():
            if grid is None:
                continue
            for e, v in zip(grid[::4], curve[::4]):
                f.write(f"{plan},{e:.2f},{v:.4f}\n")
    for plan, (_g, _c, used, dropped) in edges.items():
        print(f"{plan}: {len(used)} runs used, {len(dropped)} dropped")


if __name__ == "__main__":
    cmd, cache = sys.argv[1], Path(sys.argv[2])
    if cmd == "download":
        download(cache, int(sys.argv[3]) if len(sys.argv) > 3 else 25)
    elif cmd == "build":
        build(cache, Path(sys.argv[3]) if len(sys.argv) > 3 else HERE)
    else:
        sys.exit(__doc__)
