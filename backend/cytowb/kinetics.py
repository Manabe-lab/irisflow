"""Kinetics: a parameter along the acquisition time of one population (FlowJo: Kinetics platform), e.g. a calcium flux.

What is computed, and with what:
  bins      the time of the population's events is cut into `bins` intervals of equal width (numpy.linspace)
  median    of the linear values (compensated) of the parameter in each interval (numpy.median); an interval
            with fewer than MIN_EVENTS events is left empty
  smooth    a centred moving average of the medians over `window` intervals (pandas rolling().mean(),
            min_periods=1; empty intervals are skipped); window 1 = none
  baseline  the mean of the interval medians whose centre lies in [b0, b1] (numpy.nanmean)
  peak      the highest value of the curve (the smoothed one when smoothing is on) after the baseline, and its time
  auc       the signed area between the curve and the baseline after the baseline (below it counts as negative), by the trapezoidal rule
            (scipy.integrate.trapezoid) over the intervals that have a value; unit: value x seconds
No model is fitted and nothing is tested. Time is in seconds, as the app holds it.
"""

from __future__ import annotations

import csv
import io

import numpy as np

from .engine import Engine
from .lang import tr

MIN_EVENTS = 5


def run(engine: Engine, sample_id: str, channel: str, gate_id: str | None = None, bins: int = 100, window: int = 1,
        b0: float | None = None, b1: float | None = None) -> dict:
    import pandas as pd
    from scipy.integrate import trapezoid

    sample = engine.samples[sample_id]
    time = next((c.name for c in sample.data.channels if c.kind == "time"), None)
    if time is None:
        raise ValueError(tr("このサンプルには Time のパラメータがありません", "This sample has no Time parameter"))
    if not engine.has_channel(sample, channel):
        raise ValueError(tr(f"パラメータ {channel} がありません", f"Parameter {channel} does not exist"))
    if not 5 <= bins <= 1000 or not 1 <= window <= 101 or window % 2 == 0:
        raise ValueError(tr("区間の数は 5〜1000、平滑化の幅は 1〜101 の奇数にしてください", "Use 5 to 1000 intervals and an odd smoothing width from 1 to 101"))
    t = np.asarray(engine.values(sample, time), dtype=np.float64)
    v = np.asarray(engine.values(sample, channel), dtype=np.float64)
    m = engine.mask(sample, gate_id) if gate_id else None
    if m is not None:
        m = np.asarray(m, dtype=bool)
        t, v = t[m], v[m]
    if t.size < MIN_EVENTS or float(np.ptp(t)) <= 0:
        raise ValueError(tr("この集団には、時間の幅のあるイベントがありません", "This population has no events spread over time"))
    edges = np.linspace(float(t.min()), float(t.max()), bins + 1)
    idx = np.clip(np.searchsorted(edges, t, side="right") - 1, 0, bins - 1)
    centre = (edges[:-1] + edges[1:]) / 2.0
    n = np.bincount(idx, minlength=bins)
    med = np.full(bins, np.nan)
    order = np.argsort(idx, kind="stable")
    for k, part in enumerate(np.split(v[order], np.cumsum(n)[:-1])):
        if part.size >= MIN_EVENTS:
            med[k] = float(np.median(part))
    smooth = pd.Series(med).rolling(window, center=True, min_periods=1).mean().to_numpy() if window > 1 else med.copy()
    smooth[np.isnan(med)] = np.nan
    out = {"sample": sample.name, "channel": channel, "time": time, "bins": bins, "window": window, "n_events": int(t.size),
           "t": centre.tolist(), "n": n.tolist(), "median": [None if np.isnan(x) else float(x) for x in med],
           "smooth": [None if np.isnan(x) else float(x) for x in smooth], "metrics": None}
    if b0 is not None and b1 is not None:
        if not b0 < b1:
            raise ValueError(tr("基線の区間は、開始 < 終了 で指定してください", "Give the baseline as start < end"))
        base_sel = (centre >= b0) & (centre <= b1) & ~np.isnan(med)
        after = (centre > b1) & ~np.isnan(smooth)
        if not base_sel.any():
            raise ValueError(tr("基線の区間に、値のある区間がありません", "No interval with a value lies in the baseline"))
        base = float(np.nanmean(med[base_sel]))
        metrics = {"b0": float(b0), "b1": float(b1), "baseline": base, "curve": "smooth" if window > 1 else "median",
                   "peak": None, "peak_time": None, "rise": None, "auc": None}
        if after.any():
            k = int(np.nanargmax(np.where(after, smooth, np.nan)))
            metrics.update(peak=float(smooth[k]), peak_time=float(centre[k]), rise=float(smooth[k] - base),
                           auc=float(trapezoid(smooth[after] - base, centre[after])) if after.sum() > 1 else None)
        out["metrics"] = metrics
    return out


def to_csv(result: dict) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_s", "events", f"median_{result['channel']}", f"smoothed_window_{result['window']}"])
    for t, n, a, b in zip(result["t"], result["n"], result["median"], result["smooth"]):
        w.writerow([t, n, "" if a is None else a, "" if b is None else b])
    if result["metrics"]:
        w.writerow([])
        for k, val in result["metrics"].items():
            w.writerow([k, "" if val is None else val])
    return buf.getvalue()
