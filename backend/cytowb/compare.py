"""Tables for comparing groups of samples after clustering a merged sample.

Nothing is tested here. The tables are laid out for the lab's metis apps, where the statistics live:
  counts   clusters x samples, event counts -> "Ratio/composition comparison" (beta-binomial, Dirichlet,
           propeller ...): every column is one sample and its total is the denominator
  medians  (cluster, marker) x samples, median of the linear values -> "DE (proportion / non-count)"
  samples  one row per sample: column name used in the tables, original name, events, Batch, Condition, other
           keywords typed in for it
A column is named <Condition><running number> when the sample has a Condition (metis reads the group from the
name without its trailing number), otherwise by the sample name.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

import numpy as np

from . import derive
from .engine import Engine
from .lang import tr

MIN_EVENTS_FOR_MEDIAN = 10  # medians of fewer events are left empty


def build(engine: Engine, sample_id: str, cluster: str, channels: list[str], condition_key: str = "Condition",
          batch_key: str = "Batch") -> dict:
    sample = engine.samples[sample_id]
    srcs = derive.sources(sample)
    if not srcs or not engine.has_channel(sample, derive.SAMPLE_ID):
        raise ValueError(tr("比較には、複数のサンプルをまとめたサンプル(SampleID を持つもの)が必要です", "Comparison needs a sample merged from several samples (one that has SampleID)"))
    for c in (cluster, *channels):
        if not engine.has_channel(sample, c):
            raise ValueError(tr(f"パラメータ {c} がありません", f"Parameter {c} does not exist"))
    if cluster == derive.SAMPLE_ID:
        raise ValueError(tr("クラスタ番号のパラメータを選んでください", "Choose the parameter that holds the cluster numbers"))
    sid = np.rint(np.asarray(engine.values(sample, derive.SAMPLE_ID), dtype=np.float64)).astype(np.int64)
    cl = np.rint(np.asarray(engine.values(sample, cluster), dtype=np.float64)).astype(np.int64)
    clusters = [int(k) for k in np.unique(cl)]
    if len(clusters) > 200:
        raise ValueError(tr(f"{cluster} は値の種類が多すぎます", f"{cluster} has too many distinct values"))
    by_name = {s.name: s for s in engine.samples.values()}
    samples, used = [], {}
    for src in srcs:
        own = by_name.get(src["name"])
        kw = dict(own.user_keywords) if own is not None else {}
        cond, batch = kw.get(condition_key, "").strip(), kw.get(batch_key, "").strip()
        samples.append({"id": src["id"], "name": src["name"], "condition": cond, "batch": batch, "keywords": kw,
                        "n": int((sid == src["id"]).sum())})
    for s in samples:  # column names: <Condition><number>, numbered within the condition
        if s["condition"]:
            base = re.sub(r"[^\w.-]+", "_", s["condition"])
            used[base] = used.get(base, 0) + 1
            s["column"] = f"{base}{used[base]}"
        else:
            s["column"] = re.sub(r"[^\w.-]+", "_", re.sub(r"^export_", "", Path(s["name"]).stem))
    counts = np.asarray([[int(((cl == k) & (sid == s["id"])).sum()) for s in samples] for k in clusters], dtype=np.int64)
    totals = counts.sum(axis=0)
    pct = 100.0 * counts / np.where(totals > 0, totals, 1)
    medians = {}
    for ch in channels:
        v = np.asarray(engine.values(sample, ch), dtype=np.float64)
        medians[ch] = [[float(np.median(v[(cl == k) & (sid == s["id"])])) if counts[i, j] >= MIN_EVENTS_FOR_MEDIAN else None
                        for j, s in enumerate(samples)] for i, k in enumerate(clusters)]
    return {"cluster": cluster, "clusters": clusters, "samples": samples, "counts": counts.tolist(), "percent": pct.tolist(),
            "channels": channels, "medians": medians, "min_events": MIN_EVENTS_FOR_MEDIAN,
            "conditions": sorted({s["condition"] for s in samples if s["condition"]})}


def table(result: dict, kind: str) -> str:
    """One of the tables as CSV text: "counts" | "percent" | "medians" | "samples"."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    cols = [s["column"] for s in result["samples"]]
    name = lambda k: f"{result['cluster']}_{k}"  # noqa: E731
    if kind in ("counts", "percent"):
        w.writerow(["population", *cols])
        for k, row in zip(result["clusters"], result[kind]):
            w.writerow([name(k), *(row if kind == "counts" else [f"{v:.6g}" for v in row])])
    elif kind == "medians":
        w.writerow(["feature", *cols])
        for ch in result["channels"]:
            for k, row in zip(result["clusters"], result["medians"][ch]):
                w.writerow([f"{name(k)}_{ch}", *("" if v is None else f"{v:.6g}" for v in row)])
    elif kind == "samples":
        extra = sorted({k for s in result["samples"] for k in s["keywords"]} - {"Batch", "Condition"})
        w.writerow(["column", "sample", "events", "Condition", "Batch", *extra])
        for s in result["samples"]:
            w.writerow([s["column"], s["name"], s["n"], s["condition"], s["batch"], *(s["keywords"].get(k, "") for k in extra)])
    else:
        raise ValueError(f"unknown table: {kind}")
    return out.getvalue()


GATE_MEASURES = ("freq_parent", "freq_total", "count", "median", "mean", "geomean")


def gates(engine: Engine, group: str | None = None, condition_key: str = "Condition", measure: str = "freq_parent",
          channel: str = "") -> dict:
    """Populations x samples for the gated populations of a group: one value per population and sample
    (percentage of the parent or of all events, event count, or a statistic of one parameter), for looking at
    samples side by side by condition. The values are the ones of the statistics table (engine.stat_node_value);
    nothing is tested here. Populations are matched across samples by gate lineage."""
    from . import table as table_mod
    from .engine import StatNode

    if measure not in GATE_MEASURES:
        raise ValueError(f"unknown measure: {measure}")
    needs_channel = measure in ("median", "mean", "geomean")
    if needs_channel and not channel:
        raise ValueError(tr("パラメータを選んでください", "Choose a parameter"))
    members = engine.members(group)
    node = StatNode(stat=measure, channel=channel if needs_channel else "")
    pops: dict[str, str] = {}
    for s in members:
        for g in table_mod._ordered(s):
            pops.setdefault(g.lineage_id, table_mod._path(s, g))
    samples, used = [], {}
    for s in members:
        cond = str(s.keywords.get(condition_key, "") or "").strip()
        if cond:
            base = re.sub(r"[^\w.-]+", "_", cond)
            used[base] = used.get(base, 0) + 1
            column = f"{base}{used[base]}"
        else:
            column = re.sub(r"[^\w.-]+", "_", re.sub(r"^export_", "", Path(s.name).stem))
        samples.append({"id": s.id, "name": s.name, "condition": cond, "column": column, "n": int(s.data.n_events)})
    rows = []
    for lineage, path in pops.items():
        values = []
        for s in members:
            g = next((o for o in s.gates.values() if o.lineage_id == lineage), None)
            ok = g is not None and (not needs_channel or engine.has_channel(s, channel))
            v = engine.stat_node_value(s, g, node) if ok else None
            values.append(None if v is None or not np.isfinite(v) else float(v))
        rows.append({"lineage": lineage, "path": path, "name": path.rsplit("/", 1)[-1], "depth": path.count("/"), "values": values})
    return {"measure": measure, "channel": channel if needs_channel else "", "condition_key": condition_key, "samples": samples, "rows": rows,
            "conditions": sorted({s["condition"] for s in samples if s["condition"]})}


def gates_table(result: dict, kind: str = "values") -> str:
    """CSV text: "values" (rows = populations, columns = samples, as the metis apps read them) or "samples"."""
    out = io.StringIO()
    w = csv.writer(out, lineterminator="\n")
    if kind == "values":
        w.writerow(["population", *(s["column"] for s in result["samples"])])
        for r in result["rows"]:
            w.writerow([r["path"], *("" if v is None else (int(v) if result["measure"] == "count" else f"{v:.6g}") for v in r["values"])])
    elif kind == "samples":
        w.writerow(["column", "sample", "events", result["condition_key"]])
        for s in result["samples"]:
            w.writerow([s["column"], s["name"], s["n"], s["condition"]])
    else:
        raise ValueError(f"unknown table: {kind}")
    return out.getvalue()
