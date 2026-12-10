"""
Add synthetic O K edges to the sim sample spectra (spectra/*.csv).

The sample spectra come from the claude-pods C K composition test (six
standards, seven coupons U1-U7 that are mixtures of them) and stop at
360 eV, so above that every sample reads flat. That is fine for C K work;
this adds an O K edge to the samples that contain oxygen, so an O K scan of
them shows something sensible (Jamie, 2026-12-10). Everything up to 360 eV
is left untouched.

- PMMA (STD3, C5O2H8) and calcite (STD4, CaCO3) get O K spectra from their
  known features (positions in eV; widths and heights are made up, like the
  C K side): an erf step at the ionisation edge plus Lorentzian peaks.
- Carbon black (STD5) gets a weak surface-oxide edge.
- Polystyrene and polyethylene (STD1, STD2, STD6) have no oxygen.
- Each coupon U1-U7 gets the O K of the standards it is a mixture of, with
  the weights of a non-negative least squares fit of its C K spectrum
  (250-360 eV) to the standards' (residuals 3-7%).

The O K step is the sample's C K step (yield at 340 eV minus 270 eV) times
the O/C atom ratio times 0.65, roughly the ratio of the O and C K edge jumps
per atom. Between 360 eV and the O K pre-edge the yield stays at its
360 eV value.

Run from this folder: ``python add_o_edges.py``. Idempotent: rows above
360 eV are dropped and rebuilt every time.
"""

from pathlib import Path

import numpy as np
from scipy.optimize import nnls
from scipy.special import erf

HERE = Path(__file__).resolve().parent
SPECTRA = HERE / "spectra"
C_END = 360.0
GRID = np.arange(360.1, 600.0 + 0.05, 0.1)
O_PER_C_JUMP = 0.65

STANDARDS = ["STD1", "STD2", "STD3", "STD4", "STD5", "STD6"]
COUPONS = ["U1", "U2", "U3", "U4", "U5", "U6", "U7"]


def step(e, energy, width):
    return 0.5 * (1.0 + erf((e - energy) / width))


def peak(e, energy, gamma):
    return gamma**2 / ((e - energy) ** 2 + gamma**2)


# O/C atom ratio, ionisation edge (eV), [(peak eV, height per unit step, half width eV)]
O_K = {
    # PMMA: pi* C=O 531.4, sigma*(O-CH3) / Rydberg 535.4, broad sigma* C-O ~540 and ~545
    "STD3": (2 / 5, 537.5, [(531.4, 1.6, 0.45), (535.4, 0.7, 0.9), (539.8, 0.8, 2.5), (545.5, 0.4, 4.0)]),
    # Calcite: carbonate pi* 534.2, then 537.6, sigma* 540.3 and 545
    "STD4": (3.0, 538.5, [(534.2, 2.6, 0.45), (537.6, 0.6, 0.9), (540.3, 0.9, 2.0), (545.0, 0.6, 4.0)]),
    # Carbon black: a little surface oxide (carbonyl / hydroxyl)
    "STD5": (0.03, 537.5, [(531.5, 0.8, 0.8), (534.5, 0.6, 1.2), (540.0, 0.6, 3.0)]),
}


def load(name):
    data = np.loadtxt(SPECTRA / f"{name}.csv", delimiter=",", skiprows=1)
    return data[data[:, 0] <= C_END + 1e-9]


def o_part(name, c_step, e):
    """O K yield above the C K post-edge level, for a standard."""
    if name not in O_K:
        return np.zeros_like(e)
    ratio, edge, peaks = O_K[name]
    o_step = c_step * ratio * O_PER_C_JUMP
    y = step(e, edge, 1.5)
    for energy, height, gamma in peaks:
        y = y + height * peak(e, energy, gamma)
    return o_step * y


def main():
    c = {name: load(name) for name in STANDARDS + COUPONS}
    energy = c["STD1"][:, 0]
    basis = np.column_stack([c[s][:, 1] for s in STANDARDS])
    c_steps = {s: float(np.interp(340, energy, c[s][:, 1]) - np.interp(270, energy, c[s][:, 1])) for s in STANDARDS}
    parts = {s: o_part(s, c_steps[s], GRID) for s in STANDARDS}
    weights = {s: {s: 1.0} for s in STANDARDS}
    for u in COUPONS:
        w, _ = nnls(basis, c[u][:, 1])
        weights[u] = {s: float(x) for s, x in zip(STANDARDS, w) if x > 0.005}
    for name in STANDARDS + COUPONS:
        low = c[name]
        y = low[-1, 1] + sum(w * parts[s] for s, w in weights[name].items())
        out = np.vstack([low, np.column_stack([GRID, y])])
        np.savetxt(SPECTRA / f"{name}.csv", out, delimiter=",", header="energy,yield", comments="", fmt="%.2f,%.5f")
        mix = ", ".join(f"{s} {w:.2f}" for s, w in weights[name].items())
        print(f"{name}: O K step {float(y[-1] - low[-1, 1]):.3f} ({mix})")


if __name__ == "__main__":
    main()
