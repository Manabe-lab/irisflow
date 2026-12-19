"""Bead calibration: fluorescence intensity -> molecules per cell (MESF, ABC).

A calibration names a bead sample, a parameter, a statistic and, for each bead population, the value the maker
assigned to it (MESF, antibody binding capacity, PE molecules per bead ...). The line is

    log10(assigned value) = slope x log10(intensity of the bead population) + intercept

by ordinary least squares (scipy.stats.linregress; user decision 2026-12-16: the log-log line, the way the bead
makers' own sheets do it). A blank bead has no assigned value and stays out. An intensity is converted with the same
line: 10 ** (intercept + slope x log10(intensity)); an intensity of 0 or below has no value.
The intensities are the statistics of the engine (compensated linear values), the same ones the table shows, so the
beads and the cells must have been acquired with the same settings.
"""
from __future__ import annotations

import math

import numpy as np
from scipy import stats as _st

from .engine import Engine
from .lang import tr

STATS = ("median", "geomean", "mean")


def find(engine: Engine, cid: str) -> dict:
    for c in engine.calibrations:
        if c.get("id") == cid:
            return c
    raise ValueError(tr("検量線がありません(削除された可能性があります)", "The calibration does not exist (it may have been deleted)"))


def fit(engine: Engine, calib: dict) -> dict:
    """The calibration line and, for every bead population, its intensity and the value the line gives back."""
    sample = engine.samples.get(calib.get("sample_id") or "")
    if sample is None:
        raise ValueError(tr("ビーズのサンプルを選んでください", "Choose the bead sample"))
    channel, stat = calib.get("channel") or "", calib.get("stat") or "median"
    if stat not in STATS:
        raise ValueError("unknown statistic in calibration")
    if not engine.has_channel(sample, channel):
        raise ValueError(tr(f"ビーズのサンプルにパラメータ {channel or '?'} がありません", f"The bead sample has no parameter {channel or '?'}"))
    points = []
    for p in calib.get("points") or []:
        gate = next((g for g in sample.gates.values() if g.lineage_id == p.get("lineage")), None)
        value = p.get("value")
        if gate is None:
            continue
        if value is not None and (not math.isfinite(value) or value <= 0):
            raise ValueError(tr("ビーズの表示値は 0 より大きい数で入れてください(ブランクのビーズは入れません)",
                                "Enter the assigned values of the beads as numbers above 0 (leave the blank bead out)"))
        row = engine.stats(sample.id, gate.id, [channel])[0]
        # a population without a value yet is listed with its intensity (to tell the peaks apart) and stays out of the line
        points.append({"lineage": gate.lineage_id, "name": gate.name, "value": None if value is None else float(value), "intensity": row[stat], "n": row["n"]})
    usable = [p for p in points if p["value"] is not None and p["intensity"] is not None and p["intensity"] > 0]
    if len(usable) < 2 or len({p["intensity"] for p in usable}) < 2:
        raise ValueError(tr("検量線には、表示値を入れたビーズの集団が 2 つ以上必要です(蛍光強度が 0 より大きいもの)",
                            "A calibration needs two or more bead populations with an assigned value (and an intensity above 0)"))
    if len({p["value"] for p in usable}) < 2:
        raise ValueError(tr("ビーズの表示値がすべて同じです。集団ごとの表示値を入れてください", "The assigned values of the beads are all the same. Enter the value of each population"))
    res = _st.linregress(np.log10([p["intensity"] for p in usable]), np.log10([p["value"] for p in usable]))
    line = {"slope": float(res.slope), "intercept": float(res.intercept)}
    for p in points:
        p["fitted"] = convert(line, p["intensity"])
        p["deviation"] = 100.0 * (p["fitted"] - p["value"]) / p["value"] if p["fitted"] is not None and p["value"] is not None else None
    return {**line, "r2": float(res.rvalue ** 2), "n": len(usable), "points": points,
            "lo": min(p["intensity"] for p in usable), "hi": max(p["intensity"] for p in usable),
            "value_lo": min(p["value"] for p in usable), "value_hi": max(p["value"] for p in usable)}


def convert(line: dict, intensity: float | None) -> float | None:
    if intensity is None or not math.isfinite(intensity) or intensity <= 0:
        return None
    return float(10.0 ** (line["intercept"] + line["slope"] * math.log10(intensity)))


def describe(engine: Engine) -> list[dict]:
    """Every calibration with its line, or the reason there is none yet."""
    out = []
    for c in engine.calibrations:
        try:
            out.append({**c, "fit": fit(engine, c), "error": None})
        except ValueError as e:
            out.append({**c, "fit": None, "error": str(e)})
    return out
