"""How the scatter gate of the single-stain controls changes the compensation matrix: an evaluation, not app code.

For every gate condition (none, FlowJo 11's own Size gate where a workbench is given, AutoSpill's gate over a range
of density thresholds, on the linear and on the log scale, and with other settings changed):
- events in the gate, and for FlowJo's gate the agreement event by event (Jaccard index = both / either);
- the spillover matrix as the wizard computes it (medians; positive = at or above the line, the line = the 99th
  percentile of the unstained control in the gate, or Otsu's threshold on the axis scale without one);
- against the matrix FlowJo 11 stored: largest absolute difference, mean absolute error, RMSE (percentage points);
- hold-out check, independent of FlowJo: the events of every control are split in two at random; the matrix is
  computed from one half and applied to the other; what spillover is left there is measured as the slope of every
  other compensated detector on the primary one (robust regression, statsmodels RLM with Huber's T) over the gated
  events. Repeated; reported: the largest and the root-mean-square residual slope, and how much each coefficient
  varies between the halves (SD), the noise floor of this data.

Usage:  python tools/eval_size_gate.py verse | beads   [repeats]
Data (not in the repository): testdata/private/flowjo11_verse (BD FACSVerse, cells, with 2026_11_28.flowjo) and
testdata/public/omiq_autospill/example_data (LSR II, beads; no unstained control, no FlowJo matrix).
Writes testdata/eval/size_gate_<set>.csv and prints the table.
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import zipfile
from pathlib import Path

import numpy as np
import statsmodels.api as sm
from matplotlib.path import Path as MplPath
from skimage.filters import threshold_otsu

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cytowb import rbridge  # noqa: E402
from cytowb.engine import Engine  # noqa: E402
from cytowb.transforms import from_display, to_display  # noqa: E402

ROOT = Path(__file__).resolve().parents[2] / "testdata"
SETS = {
    "verse": {"dir": ROOT / "private" / "flowjo11_verse", "unstained": "isotype.fcs", "flowjo": "2026_11_28.flowjo", "matrix": "Matrix-5",
              "controls": {"FITC.fcs": "FITC-A", "PE_Cy7.fcs": "PE-Cy7-A", "APC.fcs": "APC-A", "PE.fcs": "PE-A", "BV421.fcs": "BV421-A"}},
    "beads": {"dir": ROOT / "public" / "omiq_autospill" / "example_data", "unstained": None, "flowjo": None, "matrix": None,
              "controls": {"beads-ax488.fcs": "Ax488-A", "beads-ax647.fcs": "Ax647-A", "beads-pacblu.fcs": "PacBlu-A", "beads-pe.fcs": "PE-A",
                           "beads-pecy7.fcs": "PE-Cy7-A", "beads-percpcy55.fcs": "PerCP-Cy55-A"}},
}
THRESHOLDS = (0.05, 0.1, 0.2, 0.33, 0.5, 0.7)
OTHER = ({"gate.bound.density.max.mad.factor": 2}, {"gate.bound.density.max.mad.factor": 5}, {"gate.region.max.density.bw.factor": 0.5},
         {"gate.region.max.density.bw.factor": 2}, {"gate.bound.density.bw.factor": 1.5}, {"gate.bound.density.max.target": 2})


def flowjo_reference(path: Path, name: str, detectors: list[str], samples: dict):
    """(FlowJo's matrix for these detectors in %, {sample name: events in FlowJo's Size gate}). FlowJo 11 puts an
    event in the bin of its axis position (256 bins) and tests that integer point against the polygon."""
    with zipfile.ZipFile(path) as z:
        doc = json.loads(z.read(next(n for n in z.namelist() if n.endswith(".json") and "analyses" in n and "manifest" not in n)))
    m = next(p["definition"] for p in doc["platforms"]["spilloverMatrix"].values() if p["definition"]["name"] == name)
    sp = m["spillover"]
    f = np.array(sp["values"])[np.ix_([sp["rows"].index("Comp-" + d) for d in detectors], [sp["columns"].index(d) for d in detectors])] * 100
    size = next(v["definition"] for v in doc["populationDefinitions"].values() if v["definition"].get("kind") == "size")
    masks = {}
    for dsid, ds in doc["dataSources"].items():
        s = samples.get(ds["definition"]["customKeywords"]["File Name"])
        if s is None:
            continue
        g = (size.get("desyncTable") or {}).get(dsid) or size["gateDefinition"]
        xy = np.column_stack([np.floor(values(s, a["parameterSpec"]["name"]) / a["transform"]["maxRange"] * 256) for a in (g["xAxis"], g["yAxis"])])
        masks[s.name] = MplPath(np.column_stack([g["xVertices"], g["yVertices"]])).contains_points(xy, radius=1e-9)
    return f, masks


def values(sample, channel: str) -> np.ndarray:
    return np.asarray(sample.data.events[sample.data.channel_index(channel)], dtype=np.float64)


def matrix(engine, controls: list, unstained, detectors: list[str], masks: dict, pick: dict | None = None) -> np.ndarray:
    """The wizard's matrix (compwizard.compute: medians, positive at or above the line) for the detectors that have
    a control. masks: {sample name: events in the gate}; pick: {sample name: events to use} (a random half)."""
    def rows(s):
        keep = masks[s.name] if pick is None else masks[s.name] & pick[s.name]
        return np.flatnonzero(keep)

    out = np.eye(len(detectors))
    neg_rows = rows(unstained) if unstained is not None else None
    for sample, det in controls:
        r = rows(sample)
        raw = values(sample, det)[r]
        if unstained is not None:
            thr = np.percentile(values(unstained, det)[neg_rows], 99)
            neg = np.array([np.median(values(unstained, d)[neg_rows]) for d in detectors])
        else:
            spec = engine.spec(det)
            thr = float(from_display(spec, np.array([threshold_otsu(to_display(spec, raw))]))[0])
            neg = np.array([np.median(values(sample, d)[r[raw < thr]]) for d in detectors])
        pos = np.array([np.median(values(sample, d)[r[raw >= thr]]) for d in detectors])
        k = detectors.index(det)
        out[k] = (pos - neg) / (pos[k] - neg[k])
    return out


def residual(controls: list, detectors: list[str], m: np.ndarray, masks: dict, pick: dict) -> np.ndarray:
    """Spillover left after compensation with m, on the events of `pick` in the gate: for the control of detector p,
    the robust slope of every other compensated detector on compensated p (rows = controls, as the matrix)."""
    inv = np.linalg.inv(m)
    out = np.zeros_like(m)
    for sample, det in controls:
        r = np.flatnonzero(masks[sample.name] & pick[sample.name])
        comp = np.column_stack([values(sample, d)[r] for d in detectors]) @ inv
        k = detectors.index(det)
        x = sm.add_constant(comp[:, k])
        for j in range(len(detectors)):
            if j != k:
                out[k, j] = sm.RLM(comp[:, j], x, M=sm.robust.norms.HuberT()).fit().params[1]
    return out


def main(which: str, repeats: int) -> None:
    cfg = SETS[which]
    engine = Engine(cache_dir=Path(tempfile.mkdtemp()))
    by = {name: engine.add_sample(str(cfg["dir"] / name)) for name in [*cfg["controls"], *([cfg["unstained"]] if cfg["unstained"] else [])]}
    controls = [(by[n], d) for n, d in cfg["controls"].items()]
    detectors = list(cfg["controls"].values())
    unstained = by[cfg["unstained"]] if cfg["unstained"] else None
    spec = [{"sample_id": s.id, "detector": d} for s, d in controls]
    everything = {s.name: np.ones(s.data.n_events, dtype=bool) for s in by.values()}
    conditions: list[tuple[str, dict]] = [("ゲートなし", everything)]
    flowjo, fj_masks = None, None
    if cfg["flowjo"]:
        flowjo, fj_masks = flowjo_reference(cfg["dir"] / cfg["flowjo"], cfg["matrix"], detectors, by)
        conditions.append(("FlowJo 11 の Size ゲート", fj_masks))

    def autospill(label: str, settings: dict, scale: str) -> None:
        try:
            found = rbridge.autospill_gate_events(engine, spec, unstained.id if unstained else None, settings, scale)
        except RuntimeError as e:
            print(f"  {label}: {e}")
            return
        masks = {}
        for item in found["samples"]:
            keep = np.zeros(item["sample"].data.n_events, dtype=bool)
            keep[item["events"]] = True
            masks[item["sample"].name] = keep
        conditions.append((label, masks))

    for scale in ("linear", "log"):
        for t in THRESHOLDS:
            autospill(f"AutoSpill {scale} 閾値 {t}", {"density.threshold": t}, scale)
    for extra in OTHER:
        autospill("AutoSpill linear 0.33 + " + ", ".join(f"{k.replace('gate.', '')}={v}" for k, v in extra.items()), extra, "linear")

    off = ~np.eye(len(detectors), dtype=bool)
    rows, full = [], {}
    for label, masks in conditions:
        m = matrix(engine, controls, unstained, detectors, masks)
        full[label] = m * 100
        rng = np.random.default_rng(0)
        halves, left = [], []
        for _ in range(repeats):
            pick = {s.name: rng.random(s.data.n_events) < 0.5 for s in by.values()}
            other = {k: ~v for k, v in pick.items()}
            try:
                a = matrix(engine, controls, unstained, detectors, masks, pick)
                halves.append(a * 100)
                left.append(residual(controls, detectors, a, masks, other) * 100)
            except (ValueError, np.linalg.LinAlgError):
                continue
        halves, left = np.array(halves), np.array(left)
        row = {"条件": label,
               "ゲート内 (最小〜最大 %)": "{:.0f}〜{:.0f}".format(*(lambda p: (min(p), max(p)))([100 * masks[s.name].mean() for s in by.values()])),
               "ゲート内イベント (最小)": int(min(masks[s.name].sum() for s in by.values()))}
        if flowjo is not None:
            d = (m * 100 - flowjo)[off]
            jac = [float((masks[n] & fj_masks[n]).sum() / max((masks[n] | fj_masks[n]).sum(), 1)) for n in fj_masks]
            row.update({"FlowJo との一致 Jaccard (平均)": round(float(np.mean(jac)), 3), "FlowJo 差 最大": round(float(np.abs(d).max()), 3),
                        "FlowJo 差 MAE": round(float(np.abs(d).mean()), 3), "FlowJo 差 RMSE": round(float(np.sqrt((d**2).mean())), 3)})
        if len(halves):
            row.update({"残存の傾き 最大": round(float(np.abs(left).mean(axis=0)[off].max()), 3), "残存の傾き RMS": round(float(np.sqrt((left**2).mean(axis=0)[off].mean())), 3),
                        "係数の SD 最大": round(float(halves.std(axis=0)[off].max()), 3), "係数の SD 平均": round(float(halves.std(axis=0)[off].mean()), 3),
                        "有効な反復": len(halves)})
        rows.append(row)
    # how much every coefficient moves over the range of thresholds (linear scale)
    sweep = np.array([full[k] for k in full if k.startswith("AutoSpill linear 閾値")])
    out = ROOT / "eval"
    out.mkdir(exist_ok=True)
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(out / f"size_gate_{which}.csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
    with open(out / f"size_gate_{which}_matrices.csv", "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["条件", "色素", *detectors])
        for label, m in ({"FlowJo 11": flowjo, **full} if flowjo is not None else full).items():
            for k, d in enumerate(detectors):
                w.writerow([label, d, *(f"{v:.4f}" for v in m[k])])
    for r in rows:
        print(" | ".join(f"{k}={v}" for k, v in r.items()))
    if len(sweep) > 1:
        sd = sweep.std(axis=0)
        k, j = np.unravel_index(np.argmax(np.where(off, sd, 0)), sd.shape)
        print(f"閾値 {THRESHOLDS[0]}〜{THRESHOLDS[-1]} での各係数の変動 (SD, 線形スケール): 最大 {sd[off].max():.3f}({detectors[k]} → {detectors[j]}: "
              f"{sweep[:, k, j].min():.2f}〜{sweep[:, k, j].max():.2f})、平均 {sd[off].mean():.3f}")
        print("行ごとの変動 (SD の最大):", {d: round(float(np.where(off, sd, 0)[i].max()), 3) for i, d in enumerate(detectors)})


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "verse", int(sys.argv[2]) if len(sys.argv) > 2 else 30)
