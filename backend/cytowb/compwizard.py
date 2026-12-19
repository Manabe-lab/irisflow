"""Compensation from single-stain controls (FlowJo: compensation wizard).

For every control the user confirms a primary detector and a threshold on the uncompensated values of that
detector: events at or above the line are the positive population. The app proposes the line, the user can
move it. FlowJo's rule for a usable positive population is applied as a warning: more than 100 events and at
least 2 % of the parent population.

Spillover of control i into detector j = (median_pos[j] - median_neg[j]) / (median_pos[p] - median_neg[p]),
p being the primary detector of the control (uncompensated values, numpy.median). The negative population
is either the unstained control (the same parent population) or the events below the line in the control.

Where the line is first drawn is this app's own choice (FlowJo does not publish its rule):
  * with an unstained control: the 99th percentile of the unstained control in that detector;
  * without one: Otsu's threshold (skimage.filters.threshold_otsu) on the display-transformed values.

The positive population can also be a band (a lower and an upper line), as FlowJo 11's wizard draws it around the
peak of the stained events. FlowJo does not publish how it places the band; proposed here (positive = "band"):
median +- 2 robust SD of the events above the first line, on the axis scale (robust SD = 1.4826 x MAD,
scipy.stats.median_abs_deviation with scale "normal"). On six FACSVerse controls gated like FlowJo's this gave
the matrix closest to FlowJo 11's among the rules tried; the scatter gate matters far more.

The spillover spreading matrix (engine.spreading, Nguyen et al. 2013) is computed from the same populations,
compensated with the matrix found here.
"""

from __future__ import annotations

import re

import numpy as np
from scipy.stats import median_abs_deviation
from skimage.filters import threshold_otsu

from .engine import Engine, Sample, spreading
from .lang import tr
from .transforms import from_display, to_display

BINS = 256
MIN_POSITIVE_EVENTS = 100  # FlowJo: "> 100 events"
MIN_POSITIVE_PCT = 2.0  # FlowJo: "2 % or greater of the parent"
UNSTAINED_PERCENTILE = 99.0
UNSTAINED_SHIFT = 1.0  # warn when the unstained control lies this many robust SD above a control's own negative events
# Short names used for dyes in file names: pattern on the detector name (letters and digits only) -> short forms
_ALIASES = (
    (r"^pacificblue$", ("pb", "pacblue", "pacblu")), (r"^pacificorange$", ("po", "pacorange")),
    (r"^alexafluor(\d+)$", ("af{0}", "ax{0}", "a{0}", "alexa{0}")), (r"^brilliantviolet(\d+)$", ("bv{0}",)),
    (r"^brilliantultraviolet(\d+)$", ("buv{0}",)), (r"^brilliantblue(\d+)$", ("bb{0}",)),
    (r"^percpcy55$", ("percp55", "percpcy5", "pc55")), (r"^pecy(\d+)$", ("pc{0}",)), (r"^apccy7$", ("apc7", "apch7")),
    (r"^petexasred$", ("petr", "pecf594", "ecd")), (r"^fitc$", ("fl1",)),
)
BAND_SD = 2.0  # half-width of the proposed positive band, in robust SD on the axis scale
_UNSTAINED = re.compile(r"unstain|no[ _-]?stain|未染色|無染色|blank", re.I)
_SINGLE = re.compile(r"comp|single|単染色|ss[ _-]", re.I)


def _texts(sample: Sample) -> list[str]:
    kw = sample.keywords
    return [sample.name, kw.get("$FIL", ""), kw.get("TUBE NAME", "")]


def _short_names(detector_key: str) -> list[str]:
    """Short forms of a dye name as they appear in file names ("PB" for Pacific Blue, "AF488" for Alexa Fluor 488)."""
    out = []
    for pattern, forms in _ALIASES:
        m = re.match(pattern, detector_key)
        if m:
            out += [f.format(*m.groups()) for f in forms]
    return out


def _role(sample: Sample) -> str:
    text = " ".join(_texts(sample))
    if _UNSTAINED.search(text):
        return "unstained"
    if _SINGLE.search(text):
        return "single"
    return "none"


def _named_after_detector(sample: Sample, detectors: list[str]) -> bool:
    """The file is named after one detector and nothing else ("APC.fcs", "PE_Cy7.fcs" for APC-A, PE-Cy7-A, or after
    the stain label of a detector): a single-stain control in the common way of naming them by the dye."""
    norm = lambda t: "".join(re.findall(r"[a-z0-9]+", t.lower()))
    stem = norm(re.sub(r"\.fcs$", "", sample.name, flags=re.I))
    labels = {c.name: c.label for c in sample.data.channels}
    return len(stem) >= 2 and any(stem in (norm(re.sub(r"-[AHW]$", "", d)), norm(labels.get(d) or ""), *_short_names(norm(re.sub(r"-[AHW]$", "", d))))
                                  for d in detectors)


def detectors_of(engine: Engine, sample: Sample) -> list[str]:
    return list(sample.comp["detectors"]) if sample.comp else engine.default_detectors(sample)


def _parent_mask(engine: Engine, sample: Sample, parent: str | None) -> np.ndarray | None:
    if not parent:
        return None
    gate = next((g for g in sample.gates.values() if g.name == parent), None)
    if gate is None:
        raise ValueError(tr(f"{sample.name}: 集団「{parent}」がありません(先にゲートをグループへ適用してください)",
                            f"{sample.name}: there is no population \"{parent}\" (apply the gates to the group first)"))
    return engine.mask(sample, gate.id)


def _raw(sample: Sample, detector: str, mask: np.ndarray | None) -> np.ndarray:
    v = np.asarray(sample.data.events[sample.data.channel_index(detector)], dtype=np.float64)
    return v if mask is None else v[mask]


def _guess_detector(engine: Engine, sample: Sample, detectors: list[str], unstained: Sample | None,
                    parent: str | None) -> tuple[str, str]:
    """(detector, how). By name when the file / tube name contains the detector or its stain label,
    otherwise the detector that is brightest relative to the unstained control (display scale)."""
    text = " ".join(_texts(sample)).lower()
    labels = {c.name: c.label for c in sample.data.channels}
    best = ("", "")
    for d in detectors:
        for name in (re.sub(r"-[AHW]$", "", d), labels.get(d) or ""):
            parts = re.findall(r"[a-z0-9]+", name.lower())
            key = "".join(parts)
            # whole words only ("PI" must not match "pIC"); separators inside the name may differ ("APC-Cy7" / "APC Cy7")
            if len(key) >= 2 and len(key) > len(best[1]) and re.search(
                    r"(?<![a-z0-9])" + r"[^a-z0-9]*".join(map(re.escape, parts)) + r"(?![a-z0-9])", text):
                best = (d, key)
    if best[0]:
        return best[0], "name"
    # a short form of the dye as a whole word ("PB", "AF488")
    for d in detectors:
        for short in _short_names("".join(re.findall(r"[a-z0-9]+", re.sub(r"-[AHW]$", "", d).lower()))):
            if re.search(r"(?<![a-z0-9])" + re.escape(short) + r"(?![a-z0-9])", text):
                return d, "name"
    try:
        m = _parent_mask(engine, sample, parent)
        mu = _parent_mask(engine, unstained, parent) if unstained is not None else None
    except ValueError:
        m = mu = None
    score = []
    for d in detectors:
        spec = engine.spec(d)
        top = np.percentile(to_display(spec, _raw(sample, d, m)), 99.0)
        if unstained is not None and any(c.name == d for c in unstained.data.channels):
            ref = np.percentile(to_display(spec, _raw(unstained, d, mu)), 99.0)
        else:
            ref = np.percentile(to_display(spec, _raw(sample, d, m)), 50.0)
        score.append(float(top - ref))
    return detectors[int(np.argmax(score))], "brightness"


def suggest(engine: Engine, parent: str | None = None) -> dict:
    """Roles guessed from the names, and a primary detector for every single-stain control."""
    samples = list(engine.samples.values())
    roles = {s.id: _role(s) for s in samples}
    for s in samples:
        if roles[s.id] == "none" and _named_after_detector(s, detectors_of(engine, s)):
            roles[s.id] = "single"
    unstained = next((s for s in samples if roles[s.id] == "unstained"), None)
    out = []
    for s in samples:
        entry = {"sample_id": s.id, "role": roles[s.id], "detector": None, "by": None}
        if roles[s.id] == "single":
            entry["detector"], entry["by"] = _guess_detector(engine, s, detectors_of(engine, s), unstained, parent)
        out.append(entry)
    return {"samples": out, "saved": engine.comp_wizard}


def _hist(display: np.ndarray) -> list[int]:
    # values a log axis cannot place lie below its lower end: the first bin
    ix = np.clip((np.nan_to_num(display, nan=0.0, neginf=0.0, posinf=1.0) * BINS).astype(np.int64), 0, BINS - 1)
    return np.bincount(ix, minlength=BINS).tolist()


def compute(engine: Engine, controls: list[dict], unstained_id: str | None = None, parent: str | None = None,
            negative: str = "unstained", positive: str = "above", spread: bool = False,
            spread_matrix: tuple[list[str], list[list[float]]] | None = None) -> dict:
    """Thresholds, populations and the spillover matrix for a set of controls.

    controls: [{"sample_id", "detector", "threshold" (uncompensated value) or None for the proposed line,
                "upper" (uncompensated value) or None}].
    negative: "unstained" (the unstained control) or "internal" (events below the line in each control).
    positive: "above" (everything at or above the line) or "band" (between the line and an upper line; where no
              upper line is given, both ends are proposed as described at the top of this module).
    spread:   also return the spillover spreading matrix of the controls ("spread").
    spread_matrix: (detectors, matrix) to compensate with for the spreading matrix instead of the matrix found here
              (a matrix computed another way, e.g. by AutoSpill; the populations are still those of the lines).
    """
    if not controls:
        raise ValueError(tr("単染色コントロールがありません", "There are no single-stain controls"))
    if negative == "unstained" and unstained_id is None:
        raise ValueError(tr("未染色コントロールが選ばれていません", "No unstained control is selected"))
    first = engine.samples[controls[0]["sample_id"]]
    detectors = detectors_of(engine, first)
    used = [c["detector"] for c in controls]
    if len(set(used)) != len(used):
        dup = sorted({d for d in used if used.count(d) > 1})
        raise ValueError(tr("同じ検出器が複数のコントロールに割り当てられています: ", "The same detector is assigned to more than one control: ") + ", ".join(dup))
    unstained = engine.samples[unstained_id] if unstained_id else None
    if unstained is not None:
        have = {c.name for c in unstained.data.channels}
        if not set(detectors) <= have:
            raise ValueError(tr(f"{unstained.name}: 検出器がそろっていません", f"{unstained.name}: not all detectors are present"))
        mu = _parent_mask(engine, unstained, parent)
        neg_rows = np.flatnonzero(mu) if mu is not None else slice(None)
        if mu is not None and not mu.any():
            raise ValueError(tr(f"{unstained.name}: 親の集団が空です", f"{unstained.name}: the parent population is empty"))

    def medians(sample: Sample, rows) -> np.ndarray:
        return np.asarray([np.median(np.asarray(sample.data.events[sample.data.channel_index(d)])[rows])
                           for d in detectors], dtype=np.float64)

    neg_unstained = medians(unstained, neg_rows) if unstained is not None and negative == "unstained" else None
    matrix = np.eye(len(detectors))
    results = []
    populations = []  # (entry, sample, row of the matrix, rows of the positive events, rows of its own negative events or None)
    for c in controls:
        sample, det = engine.samples[c["sample_id"]], c["detector"]
        if det not in detectors:
            raise ValueError(tr(f"{sample.name}: 検出器 {det} は行列に含まれません", f"{sample.name}: detector {det} is not in the matrix"))
        if not set(detectors) <= {ch.name for ch in sample.data.channels}:
            raise ValueError(tr(f"{sample.name}: 検出器がそろっていません", f"{sample.name}: not all detectors are present"))
        m = _parent_mask(engine, sample, parent)
        raw = _raw(sample, det, m)
        if raw.size == 0:
            raise ValueError(tr(f"{sample.name}: 親の集団が空です", f"{sample.name}: the parent population is empty"))
        spec = engine.spec(det)
        disp = to_display(spec, raw)
        unst_disp = to_display(spec, _raw(unstained, det, mu)) if unstained is not None else None
        thr, method = c.get("threshold"), "manual"
        if thr is None:
            if unstained is not None:
                thr, method = float(np.percentile(_raw(unstained, det, mu), UNSTAINED_PERCENTILE)), "unstained99"
            else:
                # on a log axis values at or below zero have no place (NaN / -inf): the line is found among the rest
                placed = disp[np.isfinite(disp)]
                if placed.size < 2 or float(placed.max()) <= float(placed.min()):
                    raise ValueError(tr(f"{sample.name}: {det} の値から陽性の線を決められません(軸の変換を確かめてください)",
                                        f"{sample.name}: the positive line cannot be determined from the values of {det} (check the axis transform)"))
                thr, method = float(from_display(spec, np.array([threshold_otsu(placed)]))[0]), "otsu"
        upper = c.get("upper") if positive == "band" else None
        if positive == "band" and (upper is None or c.get("threshold") is None):
            above = disp[raw >= thr]
            if above.size >= 2:
                mid, sd = float(np.median(above)), float(median_abs_deviation(above, scale="normal"))
                if sd > 0:
                    lo, hi = (float(v) for v in from_display(spec, np.array([mid - BAND_SD * sd, mid + BAND_SD * sd])))
                    if upper is None:  # a line the user placed stays where it is
                        upper = hi
                    if c.get("threshold") is None and lo > thr:
                        thr, method = lo, "band"
        if upper is not None and not upper > thr:
            raise ValueError(tr(f"{sample.name}: 陽性の上の線が下の線より下にあります", f"{sample.name}: the upper line of the positive population is below the lower line"))
        # Is the unstained control a fair negative for this control? Its median is compared with the control's own
        # negative events (below Otsu's threshold of the control alone), in robust SD of those events on the axis
        # scale. Far above: the unstained cells are brighter (more autofluorescent) than the control's negatives,
        # the line (their 99th percentile) is too high and the medians subtract too much. The limit is this app's.
        shift = None
        if unst_disp is not None:
            own, ref = disp[np.isfinite(disp)], unst_disp[np.isfinite(unst_disp)]
            if own.size >= 20 and ref.size >= 20 and float(own.max()) > float(own.min()):
                low = own[own < threshold_otsu(own)]
                sd = float(median_abs_deviation(low, scale="normal")) if low.size >= 20 else 0.0
                if sd > 0:
                    shift = float((np.median(ref) - np.median(low)) / sd)
        pos = (raw >= thr) if upper is None else ((raw >= thr) & (raw < upper))
        below = raw < thr
        n_pos = int(np.count_nonzero(pos))
        pct = 100.0 * n_pos / raw.size
        entry = {
            "sample_id": sample.id, "detector": det, "threshold": float(thr), "method": method,
            "threshold_display": float(to_display(spec, np.array([thr]))[0]),
            "upper": None if upper is None else float(upper),
            "upper_display": None if upper is None else float(to_display(spec, np.array([upper]))[0]),
            "hist": _hist(disp), "unstained_hist": _hist(unst_disp) if unst_disp is not None else None,
            "n_parent": int(raw.size), "n_positive": n_pos, "pct_positive": pct,
            "ok": n_pos > MIN_POSITIVE_EVENTS and pct >= MIN_POSITIVE_PCT, "error": None, "spill": None,
            "unstained_shift": shift, "unstained_brighter": shift is not None and shift > UNSTAINED_SHIFT,
        }
        results.append(entry)
        rows = np.flatnonzero(m) if m is not None else np.arange(sample.data.n_events)
        if n_pos == 0:
            entry["error"] = tr("陽性のイベントがありません", "No positive events")
            continue
        if neg_unstained is not None:
            neg = neg_unstained
        elif not below.any():
            entry["error"] = tr("線より下(陰性)のイベントがありません", "No events below the line (negative)")
            continue
        else:
            neg = medians(sample, rows[below])
        diff = medians(sample, rows[pos]) - neg
        k = detectors.index(det)
        if not np.isfinite(diff[k]) or diff[k] <= 0:
            entry["error"] = tr("陽性が陰性より明るくありません", "The positive population is not brighter than the negative")
            continue
        row = diff / diff[k]
        matrix[k] = row
        entry["spill"] = row.tolist()
        populations.append((entry, sample, k, rows[pos], None if neg_unstained is not None else rows[below]))
    out = {
        "detectors": detectors, "matrix": matrix.tolist(), "controls": results,
        "missing": [d for d in detectors if d not in used],
        "complete": all(r["error"] is None for r in results),
        "singular": bool(np.linalg.matrix_rank(matrix) < len(detectors)),
    }
    if spread:
        used_matrix, singular = matrix, out["singular"]
        if spread_matrix is not None:
            names, given = spread_matrix
            given = np.asarray(given, dtype=np.float64)
            if sorted(names) != sorted(detectors) or given.shape != (len(detectors), len(detectors)) or not np.all(np.isfinite(given)):
                raise ValueError(tr("広がりの行列に使う補正行列の検出器が、コントロールと合いません", "The detectors of the compensation matrix used for the spreading matrix do not match the controls"))
            order = [names.index(d) for d in detectors]
            used_matrix = given[np.ix_(order, order)]
            singular = bool(np.linalg.matrix_rank(used_matrix) < len(detectors))
        out["spread"] = _spread(detectors, used_matrix, populations, unstained, neg_rows if unstained is not None else None, singular)
    return out


def _spread(detectors: list[str], matrix: np.ndarray, populations: list, unstained: Sample | None, unstained_rows, singular: bool) -> dict:
    """Spillover spreading matrix of the controls: one row per control, from its positive population and its
    negative one (the unstained control, or the control's own events below the line), compensated with `matrix`
    (values x inverse of the spillover matrix)."""
    rows = []
    inverse = None if singular else np.linalg.inv(matrix)

    def compensated(sample: Sample, idx) -> np.ndarray:
        raw = np.asarray([np.asarray(sample.data.events[sample.data.channel_index(d)])[idx] for d in detectors], dtype=np.float64)
        return (raw.T @ inverse).T

    for entry, sample, k, pos_rows, neg_rows in populations:
        row: dict = {"name": detectors[k], "sample_id": sample.id, "values": None, "reason": None}
        try:
            if inverse is None:
                raise ValueError(tr("行列が特異です", "The matrix is singular"))
            neg = compensated(sample, neg_rows) if neg_rows is not None else compensated(unstained, unstained_rows)
            pos = compensated(sample, pos_rows)
            ss, delta = spreading(pos, neg, k)
            # total = before the division by sqrt(dF): FlowJo's Total Spreading Matrix
            row.update(values=[None if j == k else float(v) for j, v in enumerate(ss)], delta=delta, n_pos=int(pos.shape[1]), n_neg=int(neg.shape[1]),
                       total=[None if j == k else float(v * np.sqrt(delta)) for j, v in enumerate(ss)])
        except ValueError as e:
            row["reason"] = str(e)
        rows.append(row)
    return {"names": detectors, "rows": rows}


def apply(engine: Engine, controls: list[dict], unstained_id: str | None, parent: str | None, negative: str,
          positive: str = "above", scope: str = "all") -> dict:
    """Compute the matrix and use it for the samples of the scope that have these detectors."""
    result = compute(engine, controls, unstained_id, parent, negative, positive)
    bad = [engine.samples[r["sample_id"]].name + ": " + r["error"] for r in result["controls"] if r["error"]]
    if bad:
        raise ValueError(" / ".join(bad))
    if result["singular"]:
        raise ValueError(tr("行列が特異です(同じ色素を 2 つの検出器に割り当てていないか確認してください)", "The matrix is singular (check that the same dye is not assigned to 2 detectors)"))
    done = use_matrix(engine, result["detectors"], result["matrix"], {g for c in controls for g in engine.samples[c["sample_id"]].groups}, scope)
    engine.comp_wizard = {
        "controls": [{"sample_id": r["sample_id"], "detector": r["detector"], "threshold": r["threshold"], "upper": r["upper"],
                      "auto": r["method"] != "manual"}
                     for r in result["controls"]],
        "unstained_id": unstained_id, "parent": parent, "negative": negative, "positive": positive,
    }
    return {**result, "applied": done}


def use_matrix(engine: Engine, detectors: list[str], matrix: list[list[float]], groups: set[str], scope: str = "all") -> list[str]:
    """Make a computed matrix the compensation of every sample of the scope that has these detectors."""
    if np.linalg.matrix_rank(np.asarray(matrix, dtype=np.float64)) < len(detectors):
        raise ValueError(tr("行列が特異です", "The matrix is singular"))
    done = []
    for sample in engine.samples.values():
        if scope == "group" and groups and not (set(sample.groups) & groups):  # controls in no group: every sample
            continue
        if not set(detectors) <= {c.name for c in sample.data.channels}:
            continue
        sample.comp = {"detectors": list(detectors), "matrix": [list(r) for r in matrix]}
        sample._display.clear()  # the set of compensated detectors may have changed
        engine.set_compensation(sample.id, enabled=True, matrix=matrix)
        done.append(sample.name)
    return done


BRIGHT_PERCENTILE = 90.0  # "bright in the dye": the top 10 % of its primary detector (uncompensated)
DIM_PERCENTILE = 50.0  # "negative for the dye": the lower half


def solve_coefficient(engine: Engine, sample_id: str, matrix: list[list[float]], row: int, col: int,
                      target_display: float | None = None) -> dict:
    """Manual adjustment by dragging (as in NeoFlow): the spillover of dye `row` into detector `col` for which
    the median of the compensated `col` values of the events bright in the dye equals a target. The target is
    where the user dropped the population (display coordinate of `col`), or, when None, the median of the
    events negative for the dye ("level the population"). Root finding: scipy.optimize.brentq; compensation:
    flowutils; on the plot subsample. Which events count as bright / negative is this app's choice."""
    from flowutils import compensate as _fc
    from scipy.optimize import brentq

    sample = engine.samples[sample_id]
    if sample.comp is None:
        raise ValueError("sample has no compensation matrix")
    det = sample.comp["detectors"]
    k = len(det)
    m = np.asarray(matrix, dtype=np.float64)
    if m.shape != (k, k) or row == col or not (0 <= row < k and 0 <= col < k):
        raise ValueError("matrix or cell does not match the detectors")
    idx = sample.sub_idx
    raw = np.column_stack([np.asarray(sample.data.events[sample.data.channel_index(d)], dtype=np.float64)[idx] for d in det])
    primary = raw[:, row]
    bright = primary >= np.percentile(primary, BRIGHT_PERCENTILE)
    dim = primary <= np.percentile(primary, DIM_PERCENTILE)

    def medians(c: float) -> tuple[float, float]:
        mm = m.copy()
        mm[row, col] = c
        out = _fc.compensate(raw, mm)[:, col]
        return float(np.median(out[bright])), float(np.median(out[dim]))

    if target_display is None:
        f = lambda c: (lambda b, d: b - d)(*medians(c))  # noqa: E731
    else:
        target = float(from_display(engine.spec(det[col]), np.array([min(max(target_display, 0.0), 1.0)]))[0])
        f = lambda c: medians(c)[0] - target  # noqa: E731
    lo, hi = -1.0, 5.0
    try:
        if f(lo) * f(hi) > 0:
            raise ValueError(tr("この位置に合う係数が見つかりません", "No coefficient fits this position"))
        c = float(brentq(f, lo, hi, xtol=1e-6))
    except np.linalg.LinAlgError:
        raise ValueError(tr("行列が特異になります", "The matrix becomes singular"))
    b, d = medians(c)
    return {"coefficient": c, "bright_median": b, "negative_median": d, "n_bright": int(bright.sum())}
