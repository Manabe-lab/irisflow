"""Axis transforms.

Every transform maps raw values to a display coordinate where the nominal
plot range is [0, 1]. The non-linear transforms are the FlowUtils C
implementations (logicle, asinh, log) and FlowKit's WSPBiexTransform (the
FlowJo 10 biexponential, ported from cytolib); nothing is re-derived here.

Default for fluorescence is FlowJo's: Biex with width basis -10, positive
decades 4.42, extra negative decades 0.
"""

from __future__ import annotations

import threading
from functools import lru_cache
from typing import Literal

import numpy as np
from flowutils import transforms as _fu
from pydantic import BaseModel, model_validator

from .lang import tr


class TransformSpec(BaseModel):
    kind: Literal["linear", "log", "logicle", "asinh", "biex"] = "linear"
    t: float = 262144.0  # top of scale
    m: float = 4.5  # decades (log / logicle / asinh)
    w: float = 0.5  # logicle linearisation width
    a: float = 0.0  # additional negative decades (logicle / asinh)
    # FlowJo biex parameters
    width: float = -10.0  # width basis
    pos: float = 4.41854  # positive decades (shown as 4.42 in FlowJo)
    neg: float = 0.0  # extra negative decades
    lo: float = 0.0  # linear only: bottom of the axis (FlowJo's "Min"); the other scales derive theirs

    @model_validator(mode="after")
    def _linear_range(self):
        if self.kind == "linear" and not self.t > self.lo:
            raise ValueError(tr("軸の最大は最小より大きくしてください", "The axis maximum must be greater than the minimum"))
        return self


BIEX_CHANNELS = 4096.0  # output range of the FlowJo biex lookup table


_FLOWKIT = threading.Lock()


def load_flowkit() -> None:
    """Import FlowKit (slow) once, under a lock: to be called before any import from it. At start-up a thread loads
    it ahead of the first plot (warm_up). A request that entered the package by another of its modules at the same
    time made the two imports wait for each other; Python breaks that up by failing one of them, and FlowKit stayed
    unusable in that server (seen when a .wsp was opened right after the start)."""
    with _FLOWKIT:
        import flowkit  # noqa: F401


@lru_cache(maxsize=64)
def _biex(t: float, width: float, pos: float, neg: float):
    load_flowkit()
    from flowkit import transforms as _fk  # slow import, done on first use

    WSPBiexTransform = _fk.WSPBiexTransform

    return WSPBiexTransform(negative=neg, width=width, positive=pos, max_value=t)


def warm_up() -> None:
    """Import FlowKit and build the default biex table ahead of the first plot."""
    _biex(262144.0, -10.0, 4.41854, 0.0)


WIDE_RANGE = 4 * 262144.0  # above this the 4.42-decade default would leave the data in a corner of the plot


def diva_biex(r: float, force_logicle: bool = False) -> TransformSpec:
    """The axis FACSDiva shows for its biexponential scale value r (P#BS in the FCS file, biexp_scale in the
    experiment XML): Logicle(T = 262144, M = 4.5, W = (4.5 - log10(262144 / |r|)) / 2, not below 0); r = 0 is a
    plain log axis of 4.5 decades unless force_logicle. This is CytoML's generate_trans ("the equation suggested
    by BD engineer"); FACSDiva's own formula is not published."""
    r = abs(float(r))
    if r == 0 and not force_logicle:
        return TransformSpec(kind="log", t=262144.0, m=4.5)
    w = max((4.5 - float(np.log10(262144.0 / r))) / 2.0, 0.0) if r > 0 else 0.0
    return TransformSpec(kind="logicle", t=262144.0, m=4.5, w=w, a=0.0)


def default_transform(kind: str, channel_range: float, log_decades: float = 0.0, log_zero: float = 0.0,
                      display: str = "", hi: float = 0.0, diva_scale: float = 0.0) -> TransformSpec:
    """FlowJo defaults: Biex for fluorescence, linear for scatter and time.

    `display` / `hi` are the instrument's own display hints ($PnD, Diva P#DISPLAY): a channel the instrument
    shows on a log axis gets Biex even if it is not a fluorescence detector, and a linear channel uses the
    suggested upper limit when there is one.

    Wide-range instruments (e.g. FACSDiscover, $PnR = 2^31): the positive decades grow with the range so the
    bottom of the log region stays where it is for 262144, and the width basis is -1000. This is a display
    default chosen here, not a documented FlowJo value.

    `diva_scale` is FACSDiva's biexponential scale of the parameter (fcs.Channel.diva_scale), 0 if none.

    Channels the instrument stored log-amplified ($PnE decades > 0, analog cytometers) get a log
    axis spanning exactly the stored range: bottom = $PnE f2, top = f2 * 10^decades.
    """
    if log_decades > 0:
        return TransformSpec(kind="log", t=(log_zero or 1.0) * 10.0**log_decades, m=log_decades)
    if diva_scale > 0 and display == "log" and channel_range == 262144.0:
        # FACSDiva saved the biexponential scale it showed this parameter with: the plot opens as it looked there
        return diva_biex(diva_scale)
    t = channel_range if channel_range and channel_range > 0 else 262144.0
    if kind in ("fluoro", "detector") or (display == "log" and kind in ("scatter", "other")):
        if t > WIDE_RANGE:
            return TransformSpec(kind="biex", t=t, pos=4.41854 + float(np.log10(t / 262144.0)), width=-1000.0)
        if t < 262144.0:
            # FlowJo keeps the bottom of the log region in place for a smaller range too: the Basic Tutorial data
            # ($PnR = 82897) is shown with 3.92 positive decades = 4.42 + log10(82897 / 262144)
            return TransformSpec(kind="biex", t=t, pos=4.41854 + float(np.log10(t / 262144.0)))
        return TransformSpec(kind="biex", t=t)
    return TransformSpec(kind="linear", t=hi if hi > 0 else t)


def _col(values: np.ndarray) -> np.ndarray:
    return np.asarray(values, dtype=np.float64).reshape(-1, 1)


def to_display(spec: TransformSpec, values: np.ndarray) -> np.ndarray:
    """Raw values -> display coordinate (float64, 1-D)."""
    if spec.kind == "linear":
        return (np.asarray(values, dtype=np.float64) - spec.lo) / (spec.t - spec.lo)
    if spec.kind == "biex":
        tr = _biex(spec.t, spec.width, spec.pos, spec.neg)
        return np.asarray(tr.apply(np.asarray(values, dtype=np.float64)), dtype=np.float64) / BIEX_CHANNELS
    data = _col(values)
    if spec.kind == "logicle":
        out = _fu.logicle(data, [0], t=spec.t, m=spec.m, w=spec.w, a=spec.a)
    elif spec.kind == "asinh":
        out = _fu.asinh(data, [0], t=spec.t, m=spec.m, a=spec.a)
    elif spec.kind == "log":
        with np.errstate(divide="ignore", invalid="ignore"):
            out = _fu.log(data, [0], t=spec.t, m=spec.m)
    else:  # pragma: no cover
        raise ValueError(spec.kind)
    return out.ravel()


def from_display(spec: TransformSpec, values: np.ndarray) -> np.ndarray:
    """Display coordinate -> raw values (float64, 1-D)."""
    if spec.kind == "linear":
        return np.asarray(values, dtype=np.float64) * (spec.t - spec.lo) + spec.lo
    if spec.kind == "biex":
        tr = _biex(spec.t, spec.width, spec.pos, spec.neg)
        return np.asarray(tr.inverse(np.asarray(values, dtype=np.float64) * BIEX_CHANNELS), dtype=np.float64)
    data = _col(values)
    if spec.kind == "logicle":
        out = _fu.logicle_inverse(data, [0], t=spec.t, m=spec.m, w=spec.w, a=spec.a)
    elif spec.kind == "asinh":
        out = _fu.asinh_inverse(data, [0], t=spec.t, m=spec.m, a=spec.a)
    elif spec.kind == "log":
        out = _fu.log_inverse(data, [0], t=spec.t, m=spec.m)
    else:  # pragma: no cover
        raise ValueError(spec.kind)
    return out.ravel()


@lru_cache(maxsize=512)
def _shown(key: str) -> tuple[float, float]:
    lo, hi = from_display(TransformSpec.model_validate_json(key), np.array([0.0, 1.0]))
    return float(lo), float(hi)


def shown_range(spec: TransformSpec) -> tuple[float, float]:
    """Raw values at the two ends of the axis (FlowJo's Min and Max of the scale)."""
    return _shown(spec.model_dump_json())


def ticks(spec: TransformSpec) -> list[dict]:
    """Tick marks inside the [0, 1] display range.

    Returns dicts with pos (display coordinate), value (raw) and major flag.
    """
    values: list[tuple[float, bool]] = []
    if spec.kind == "linear":
        target = (spec.t - spec.lo) / 5.0
        mag = 10 ** np.floor(np.log10(target))
        step = min((c * mag for c in (1, 2, 5, 10)), key=lambda s: abs(s - target))
        minor = step / (4 if round(step / mag) == 2 else 5)  # 2 -> 0.5, 1 / 5 / 10 -> a fifth
        k = int(np.ceil(spec.lo / minor - 1e-9))
        per = int(round(step / minor))
        while k * minor <= spec.t + 1e-9 * (spec.t - spec.lo):
            values.append((0.0 if k == 0 else k * minor, k % per == 0))
            k += 1
    else:
        top = int(np.ceil(np.log10(spec.t)))
        if spec.kind in ("logicle", "asinh", "biex"):
            values.append((0.0, True))
        for exp in range(0, top + 1):
            for mult in range(1, 10):
                values.append((mult * 10.0**exp, mult == 1))
                if spec.kind in ("logicle", "asinh", "biex"):
                    values.append((-mult * 10.0**exp, mult == 1))
    raw = np.array([v for v, _ in values], dtype=np.float64)
    pos = to_display(spec, raw)
    if spec.kind == "biex":  # the lookup table clamps out-of-range values onto the axis ends; drop those
        back = from_display(spec, pos)
        pos = np.where(np.abs(back - raw) <= 0.01 * np.abs(raw) + 1e-6, pos, np.nan)
    out = []
    for (value, major), p in zip(values, pos):
        if np.isfinite(p) and -1e-9 <= p <= 1 + 1e-9:
            out.append({"pos": float(p), "value": float(value), "major": bool(major)})
    out.sort(key=lambda d: d["pos"])
    return out
