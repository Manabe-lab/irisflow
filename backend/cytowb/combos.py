"""Figures for combination gates (FlowJo: Combination Gates; the display follows SPICE, Roederer et al. 2011,
Cytometry A 79:167): how the events of a population divide over every combination of positive / negative markers.

Nothing is tested here and nothing is modelled: the values are event counts of the boolean gates that
Engine.add_combinations made, as percentages of their parent population. Means over samples are pandas means.
"""

from __future__ import annotations

import csv
import io

import pandas as pd

from .engine import Engine, Sample
from .lang import tr


def find(sample: Sample) -> list[dict]:
    """The complete sets of combination gates of a sample. A set: under one parent, 2 - 6 populations (the markers)
    and, for every combination of inside / outside, the AND gate of the populations and their NOT gates.
    [{"key", "parent" (gate id or None), "markers": [{"id", "name"}], "combos": [{"id", "lineage", "name", "on"}]}]"""
    nots = {g.id: g.operands[0] for g in sample.gates.values() if g.kind == "bool" and g.op == "not" and len(g.operands) == 1}
    sets: dict[tuple, dict[tuple, object]] = {}
    for g in sample.gates.values():
        if g.kind != "bool" or g.op != "and" or not 2 <= len(g.operands) <= 6:
            continue
        base = {nots.get(o, o): o not in nots for o in g.operands}  # marker gate id -> positive?
        if len(base) != len(g.operands) or any(b not in sample.gates or sample.gates[b].parent_id != g.parent_id for b in base):
            continue
        markers = tuple(sorted(base))
        sets.setdefault((g.parent_id, markers), {})[tuple(base[m] for m in markers)] = g
    out = []
    for (parent, markers), combos in sets.items():
        if len(combos) != 2 ** len(markers):
            continue  # some combinations were deleted: the shares would not add up
        # markers in the order of the tree, combinations with the most positive markers first
        order = sorted(range(len(markers)), key=lambda i: list(sample.gates).index(markers[i]))
        names = [sample.gates[markers[i]].name for i in order]
        names = [n[:-1].rstrip() if n.endswith("+") and len(n) > 1 else n for n in names]
        lin = [sample.gates[m].lineage_id for m in markers]
        # "sig": which marker (by lineage) is positive - the same in every sample, whatever the order of its tree
        rows = [{"id": g.id, "lineage": g.lineage_id, "name": g.name, "on": [on[i] for i in order],
                 "sig": tuple(sorted(zip(lin, on)))} for on, g in combos.items()]
        rows.sort(key=lambda r: (-sum(r["on"]), [not o for o in r["on"]]))
        out.append({"key": "|".join(sorted(lin)), "parent": parent,
                    "parent_name": sample.gates[parent].name if parent else tr("すべてのイベント", "All events"),
                    "markers": [{"id": markers[i], "name": n} for i, n in zip(order, names)], "combos": rows})
    return out


def run(engine: Engine, sample_id: str, key: str | None = None, group: str | None = None, keyword: str | None = None) -> dict:
    """The chosen set of the sample (`key`; the first one without) over the samples of the group that have every
    one of its gates. Per sample: events of the parent, percentage of the parent in each combination, and the
    percentage of the parent having exactly k positive markers. `keyword`: the samples are put together by its
    value and the mean of the percentages is given per value."""
    sample = engine.samples[sample_id]
    found = find(sample)
    if not found:
        raise ValueError(tr("このサンプルには組み合わせゲートの一式がありません。同じ親の集団を 2〜6 個選び、右クリックから「組み合わせゲート」で作ってください",
                            "This sample has no complete set of combination gates. Select 2 to 6 populations with the same parent and choose \"Combination gates\" from the right-click menu"))
    chosen = next((f for f in found if f["key"] == key), found[0])
    n = len(chosen["markers"])
    parent_lineage = sample.gates[chosen["parent"]].lineage_id if chosen["parent"] else None
    rows = []
    for s in engine.members(group):
        # the same markers under the same population; the combination gates are matched by their pattern, since
        # gates made sample by sample do not share a lineage
        mine = chosen if s is sample else next((f for f in find(s) if f["key"] == chosen["key"]
                                                and (s.gates[f["parent"]].lineage_id if f["parent"] else None) == parent_lineage), None)
        if mine is None:
            continue
        by = {g.lineage_id: g for g in s.gates.values()}
        ids = {c["sig"]: c["id"] for c in mine["combos"]}
        total = engine.count(s, by[parent_lineage].id) if parent_lineage else s.data.n_events
        counts = [engine.count(s, ids[c["sig"]]) for c in chosen["combos"]]
        pct = [100.0 * c / total if total else None for c in counts]
        degree = [None if not total else 100.0 * sum(c for c, combo in zip(counts, chosen["combos"]) if sum(combo["on"]) == k) / total for k in range(n + 1)]
        rows.append({"id": s.id, "name": s.name, "value": (s.keywords.get(keyword) or "") if keyword else "", "parent": total, "counts": counts, "pct": pct, "degree": degree})
    groups = []
    if rows:
        df = pd.DataFrame({"value": [r["value"] for r in rows],
                           **{f"c{i}": [r["pct"][i] for r in rows] for i in range(len(chosen["combos"]))},
                           **{f"d{k}": [r["degree"][k] for r in rows] for k in range(n + 1)}})
        for value, part in df.groupby("value", sort=True):
            mean = part.drop(columns="value").astype(float).mean()  # empty parents are left out of the mean
            groups.append({"value": value, "n": int(len(part)),
                           "pct": [None if pd.isna(mean[f"c{i}"]) else float(mean[f"c{i}"]) for i in range(len(chosen["combos"]))],
                           "degree": [None if pd.isna(mean[f"d{k}"]) else float(mean[f"d{k}"]) for k in range(n + 1)]})
    return {"sets": [{"key": f["key"], "label": f'{f["parent_name"]}: ' + " / ".join(m["name"] for m in f["markers"])} for f in found],
            "key": chosen["key"], "parent_name": chosen["parent_name"], "markers": [m["name"] for m in chosen["markers"]],
            "combos": [{"name": c["name"], "on": c["on"]} for c in chosen["combos"]], "keyword": keyword or "",
            "samples": rows, "groups": groups}


def to_csv(result: dict) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    head = ["Sample"] + ([result["keyword"]] if result["keyword"] else []) + [f'{result["parent_name"]} (events)']
    w.writerow(head + [f'{c["name"]} (%)' for c in result["combos"]] + [f"{k} positive (%)" for k in range(len(result["markers"]) + 1)]
               + [f'{c["name"]} (events)' for c in result["combos"]])
    for r in result["samples"]:
        w.writerow([r["name"]] + ([r["value"]] if result["keyword"] else []) + [r["parent"]] + r["pct"] + r["degree"] + r["counts"])
    return out.getvalue()
