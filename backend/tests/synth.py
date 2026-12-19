"""Deterministic synthetic FCS files for tests and benchmarks."""

from __future__ import annotations

from pathlib import Path

import flowio
import numpy as np

CHANNELS = ["FSC-A", "SSC-A", "BV421-A", "APC-A", "Time"]
LABELS = ["", "", "CD4", "CD8", ""]


def make_events(n: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    comp = rng.choice(4, size=n, p=[0.55, 0.15, 0.2, 0.1])
    fsc_mu = np.array([80_000, 130_000, 20_000, 160_000])[comp]
    ssc_mu = np.array([40_000, 85_000, 12_000, 160_000])[comp]
    fsc = rng.normal(fsc_mu, fsc_mu * 0.12)
    ssc = rng.normal(ssc_mu, ssc_mu * 0.15)
    kind = rng.choice(4, size=n, p=[0.6, 0.3, 0.08, 0.02])  # CD4+, CD8+, DN, DP
    cd4_pos = (kind == 0) | (kind == 3)
    cd8_pos = (kind == 1) | (kind == 3)
    cd4 = np.where(cd4_pos, rng.lognormal(np.log(20_000), 0.35, n), rng.normal(50, 180, n))
    cd8 = np.where(cd8_pos, rng.lognormal(np.log(30_000), 0.4, n), rng.normal(30, 200, n))
    time = np.sort(rng.uniform(0, 100_000, n))
    ev = np.column_stack([fsc, ssc, cd4, cd8, time])
    return np.clip(ev, -5_000, 262_143).astype(np.float32)


# fraction of each fluorochrome's signal seen in the other detector (rows = fluorochromes)
SPILL = np.array([[1.0, 0.12], [0.05, 1.0]])


def write_fcs(path: Path, n: int, seed: int = 0, spill: bool = True) -> np.ndarray:
    """Write a synthetic FCS. With spill=True the two fluorescence channels are mixed by SPILL
    and the matrix is stored in $SPILLOVER, as an instrument would."""
    ev = make_events(n, seed)
    meta = None
    if spill:
        ev[:, 2:4] = (ev[:, 2:4].astype(np.float64) @ SPILL).astype(np.float32)
        items = ["2", CHANNELS[2], CHANNELS[3], *(repr(float(v)) for v in SPILL.ravel())]
        meta = {"SPILLOVER": ",".join(items)}
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), CHANNELS, opt_channel_names=LABELS, metadata_dict=meta)
    return ev


# ---- synthetic spectral data: 16 detectors, 4 fluorochromes with overlapping spectra plus autofluorescence ----
SPEC_DETECTORS = [f"D{i + 1}-A" for i in range(16)]
SPEC_FLUORS = ["F1", "F2", "F3", "F4"]


def spectra() -> tuple[np.ndarray, np.ndarray]:
    """(fluorochrome spectra (4, 16) scaled to a peak of 1, autofluorescence spectrum (16,) scaled to a peak of 1)."""
    x = np.arange(16)
    s = np.array([np.exp(-0.5 * ((x - c) / w) ** 2) + 0.15 * np.exp(-0.5 * ((x - c - 5) / 2.0) ** 2)
                  for c, w in ((2, 1.6), (5, 1.8), (8, 1.5), (12, 2.0))])
    af = np.exp(-0.5 * ((x - 3.5) / 5.0) ** 2)
    return s / s.max(axis=1, keepdims=True), af / af.max()


def write_spectral(path: Path, n: int, seed: int, stained: tuple[int, ...] = (0, 1, 2, 3)) -> np.ndarray:
    """Spectral FCS (FSC-A, SSC-A, 16 detectors, Time). Each event has autofluorescence and, for every
    fluorochrome in `stained`, either a bright or no signal. Returns the true abundances (n, 5): 4 fluorochromes
    in peak-detector units, then autofluorescence."""
    rng = np.random.default_rng(seed)
    s, af = spectra()
    ab = np.zeros((n, 5))
    for k in stained:
        pos = rng.random(n) < 0.45
        ab[:, k] = np.where(pos, rng.lognormal(np.log(30_000), 0.4, n), 0.0)
    ab[:, 4] = rng.lognormal(np.log(800), 0.25, n)
    signal = ab[:, :4] @ s + ab[:, 4:5] * af
    raw = signal + rng.normal(0, 25, signal.shape) + rng.normal(0, 1, signal.shape) * np.sqrt(np.abs(signal)) * 0.5
    ev = np.column_stack([rng.normal(90_000, 9_000, n), rng.normal(45_000, 6_000, n), raw, np.sort(rng.uniform(0, 1e5, n))])
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.astype(np.float32).flatten(), ["FSC-A", "SSC-A", *SPEC_DETECTORS, "Time"])
    return ab


def af_pair() -> np.ndarray:
    """Two autofluorescence spectra (2, 16) of different shape, each scaled to a peak of 1."""
    x = np.arange(16)
    a = np.exp(-0.5 * ((x - 3.5) / 5.0) ** 2)
    b = np.exp(-0.5 * ((x - 10.0) / 3.0) ** 2) + 0.3 * np.exp(-0.5 * ((x - 1.0) / 2.0) ** 2)
    return np.array([a / a.max(), b / b.max()])


def write_spectral_two_af(path: Path, n: int, seed: int, stained: tuple[int, ...] = (0, 1, 2, 3)) -> np.ndarray:
    """Like write_spectral, but every event carries one of two kinds of autofluorescence (30 % of the events the
    second, brighter kind), as in a tissue sample. Returns the true fluorochrome abundances (n, 4)."""
    rng = np.random.default_rng(seed)
    s, _ = spectra()
    af = af_pair()
    ab = np.zeros((n, 4))
    for k in stained:
        ab[:, k] = np.where(rng.random(n) < 0.45, rng.lognormal(np.log(30_000), 0.4, n), 0.0)
    kind = rng.random(n) < 0.3
    amount = np.where(kind, rng.lognormal(np.log(6_000), 0.4, n), rng.lognormal(np.log(800), 0.25, n))
    signal = ab @ s + amount[:, None] * af[kind.astype(int)]
    raw = signal + rng.normal(0, 25, signal.shape)
    ev = np.column_stack([rng.normal(90_000, 9_000, n), rng.normal(45_000, 6_000, n), raw, np.sort(rng.uniform(0, 1e5, n))])
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.astype(np.float32).flatten(), ["FSC-A", "SSC-A", *SPEC_DETECTORS, "Time"])
    return ab
