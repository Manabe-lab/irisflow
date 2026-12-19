"""Import of the gates BD FACSChorus recorded in its FCS files (FACSDiscover S8 / A8, FACSMelody).

Every FCS file FACSChorus writes carries the gates of the recording in its BDCHORUSDATARECORD keyword, as JSON
(RecordingConfiguration.AnalysisModel.Gates). Each gate has a GateKind (Polygon and Rectangle are drawn by the
user; Saturated and Unsaturated are automatic), two Parameters named as in the file, each with the Scale of the
axis it was drawn on (Linear, Log or Biexponential), its Vertices in data values, the population it defines
(Children[0].PopulationId) and its parent (ParentPopulationId, "0-1" = all events). The layout of the record was
taken from the description in CytoWeave (web/lib/chorus.js) and checked against a FACSChorus 6.1.0 file.

What is exact and what is not:
  * Rectangles: exact on any axis.
  * Polygons: the edges are straight on the axes FACSChorus drew them on, and here on the axes shown here.
    When a Linear or Log axis of FACSChorus is shown on another scale here, points are added along the edges
    so that the outline stays where FACSChorus drew it. A Biexponential axis cannot be reproduced: FACSChorus
    chooses its width itself and does not record it, so the edges follow this app's Biex axis instead and events
    near them may be classified differently ("approximate").
  * The automatic Saturated / Unsaturated gates are not imported; gates below them are attached to their parent.
  * Populations combined from others (InputPopulationIds) are not imported.
FACSChorus does not store event counts in the file, so there is nothing to compare the counts with.
"""

from __future__ import annotations

import json

import numpy as np

from .engine import Engine, Gate, Sample
from .lang import tr

AUTOMATIC = {"Saturated", "Unsaturated"}
ROOT = "0-1"
EDGE_POINTS = 16  # segments per edge when an outline has to be re-drawn for another axis scale


def _get(o: dict, key: str):
    return o.get(key, o.get(key[0].lower() + key[1:])) if isinstance(o, dict) else None


def read_record(path: str) -> list[dict] | None:
    """The gates in a file, or None when it carries no FACSChorus record."""
    import flowio

    try:
        text = flowio.FlowData(path, only_text=True).text
    except Exception:
        return None
    raw = next((v for k, v in text.items() if str(k).lower() == "bdchorusdatarecord"), None)
    if not raw:
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    model = _get(_get(record, "RecordingConfiguration") or {}, "AnalysisModel") or {}
    gates = _get(model, "Gates")
    if not isinstance(gates, list):
        return None
    out = []
    for g in gates:
        child = (_get(g, "Children") or [{}])[0] or {}
        out.append({
            "id": str(_get(g, "GateId") or ""), "kind": str(_get(g, "GateKind") or ""),
            "name": str(_get(child, "Name") or _get(g, "Name") or ""),
            "population": str(_get(child, "PopulationId") or f"{_get(g, 'GateId')}-1"),
            "parent": str(_get(g, "ParentPopulationId") or ROOT),
            "inputs": _get(g, "InputPopulationIds"), "color": _get(child, "Color"),
            "parameters": [(str(_get(p, "Name") or ""), str(_get(p, "Scale") or "Linear")) for p in _get(g, "Parameters") or []],
            "vertices": [[float(_get(v, "X")), float(_get(v, "Y"))] for v in _get(g, "Vertices") or []],
        })
    return out


def _color(value) -> str | None:
    try:
        r, g, b = (int(v) for v in str(value).split(",")[:3])
    except ValueError:
        return None
    return f"#{r:02X}{g:02X}{b:02X}"


def _outline(vertices: list[list[float]], scales: list[str], shown: list[str]) -> tuple[list[list[float]], bool]:
    """Polygon vertices for this app's axes, and whether the outline is exactly FACSChorus's.
    `scales`: FACSChorus's scale of the two axes; `shown`: this app's transform kind of the two channels."""
    kind = ["biex" if s.lower().startswith("biex") else "log" if s.lower().startswith("log") else "linear" for s in scales]
    exact = "biex" not in kind
    same = all(k == "biex" or k == sh for k, sh in zip(kind, shown))
    v = np.asarray(vertices, dtype=np.float64)
    if same or (kind[0] == "log" and (v[:, 0] <= 0).any()) or (kind[1] == "log" and (v[:, 1] <= 0).any()):
        return v.tolist(), exact and same
    # straight edges on FACSChorus's Linear / Log axes, sampled so they stay in place on any axis shown here
    # (a Biexponential axis is left to this app's own Biex: its value is interpolated in data units)
    f = [np.log10 if k == "log" else (lambda a: a) for k in kind]
    b = [(lambda a: 10.0**a) if k == "log" else (lambda a: a) for k in kind]
    t = np.linspace(0.0, 1.0, EDGE_POINTS, endpoint=False)[:, None]
    pts = []
    for p, q in zip(v, np.roll(v, -1, axis=0)):
        x = f[0](p[0]) + t[:, 0] * (f[0](q[0]) - f[0](p[0]))
        y = f[1](p[1]) + t[:, 0] * (f[1](q[1]) - f[1](p[1]))
        pts.append(np.column_stack([b[0](x), b[1](y)]))
    return np.vstack(pts).tolist(), exact


def import_chorus(engine: Engine, sample_ids: list[str] | None = None) -> dict:
    """Add the recorded gates to the open samples that carry them.
    Returns {"imported": [{"name", "gates"}], "approximate": [...], "skipped": [...], "none": [sample names]}."""
    done, approximate, skipped, none = [], [], [], []
    for sample in [engine.samples[i] for i in (sample_ids or list(engine.samples))]:
        gates = read_record(sample.data.path)
        if not gates:
            none.append(sample.name)
            continue
        n = _import_sample(engine, sample, gates, approximate, skipped)
        done.append({"name": sample.name, "gates": n})
    return {"imported": done, "approximate": approximate, "skipped": skipped, "none": none}


def _import_sample(engine: Engine, sample: Sample, gates: list[dict], approximate: list[str], skipped: list[str]) -> int:
    by_parent: dict[str, list[dict]] = {}
    for g in gates:
        by_parent.setdefault(g["parent"], []).append(g)
    n = 0

    def visit(g: dict, parent_id: str | None, lost: bool, auto: str | None, seen: frozenset) -> None:
        nonlocal n
        if g["population"] in seen:  # a record that refers to itself
            return
        seen = seen | {g["population"]}
        if g["kind"] in AUTOMATIC:
            for child in by_parent.get(g["population"], []):
                visit(child, parent_id, lost, g["kind"], seen)
            return
        name = g["name"] or f"Gate {g['id']}"
        label = f"{sample.name}: {name}"
        gate = None
        try:
            if lost:
                raise ValueError(tr("親のゲートを取り込めなかったため", "the parent gate could not be imported"))
            if g["inputs"]:
                raise ValueError(tr("ほかの集団を組み合わせた集団には未対応", "populations that combine other populations are not supported"))
            if g["kind"] not in ("Polygon", "Rectangle"):
                raise ValueError(tr(f"ゲートの種類 {g['kind']} には未対応", f"gate type {g['kind']} is not supported"))
            if len(g["parameters"]) != 2:
                raise ValueError(tr("パラメータが 2 つではありません", "the number of parameters is not 2"))
            chans = [p[0] for p in g["parameters"]]
            missing = [c for c in chans if not engine.has_channel(sample, c)]
            if missing:
                raise ValueError(tr(f"パラメータ {', '.join(missing)} がありません", f"parameter {', '.join(missing)} not found"))
            verts = [v for v in g["vertices"] if np.all(np.isfinite(v))]
            common = {"name": name, "parent_id": parent_id, "x_channel": chans[0], "y_channel": chans[1],
                      "color": _color(g["color"]) or engine.next_color(sample.id)}
            exact = True
            if g["kind"] == "Rectangle":
                if len(verts) < 2:
                    raise ValueError(tr("長方形の頂点が足りません", "the rectangle has too few vertices"))
                xs, ys = [v[0] for v in verts], [v[1] for v in verts]
                gate = Gate(kind="rect", vertices=[[min(xs), min(ys)], [max(xs), max(ys)]], **common)
            else:
                if len(verts) < 3:
                    raise ValueError(tr("多角形の頂点が足りません", "the polygon has too few vertices"))
                outline, exact = _outline(verts, [p[1] for p in g["parameters"]], [engine.spec(c).kind for c in chans])
                gate = Gate(kind="polygon", vertices=outline, **common)
            engine.add_gate(sample.id, gate)
            n += 1
            notes = []
            if not exact:
                notes.append(tr("Biex の軸に描かれた多角形: FACSChorus が軸の幅を記録していないため、辺の近くのイベントは判定が変わることがあります",
                                 "polygon drawn on a Biex axis: FACSChorus does not record the width of the axis, so events near the edges may be classified differently"))
            if auto:
                notes.append(tr(f"FACSChorus の自動ゲート {auto} の下にありましたが、{auto} は適用していません",
                                 f"was under the FACSChorus automatic gate {auto}, but {auto} is not applied"))
            if notes:
                approximate.append(tr(f"{label}({'。'.join(notes)})", f"{label} ({'; '.join(notes)})"))
        except (ValueError, KeyError) as e:
            gate = None
            skipped.append(tr(f"{label}({e})", f"{label} ({e})"))
        for child in by_parent.get(g["population"], []):
            visit(child, gate.id if gate else None, gate is None, auto, seen)

    for g in by_parent.get(ROOT, []):
        visit(g, None, False, None, frozenset())
    return n
