"""Import of a BD FACSDiva experiment (the XML that "Export > Experiments" writes): gates, compensation and
axis scales of the tubes whose FCS files are open.

BD does not publish the format. What is done here follows CytoML's parser (RGLab, R/diva2GatingSet.R), whose
choices were checked against FACSDiva's own event counts (<num_events>, kept in the XML next to every gate):

* A tube is /bdfacs/experiment/specimen/tube; its gates are tube/gates/gate, parents before children.
* Compensation: every fluorescence parameter holds one column of the *compensation* matrix (the inverse of the
  spillover matrix); the spillover matrix is its inverse. Used when the tube says compensation_enabled.
* Axis of a parameter with is_log: Logicle(T = 262144, M = 4.5, W = (4.5 - log10(262144 / r)) / 2, not below 0),
  r = |comp_biexp_scale| (manual_biexp_scale when use_auto_biexp_scale is false); r = 0 is a plain log axis.
  CytoML: "the equation suggested by BD engineer". FACSDiva's own formula is not published.
* Gate coordinates, per axis: is_*_parameter_scaled -> 0..4096 display units of a Logicle with the gate's own
  *_parameter_scale_value (linear parameters: 0..4096 = 0..262144); otherwise log10 of the value on a log
  parameter, the value itself on a linear one.
* In some experiments FACSDiva names the height and the width of FSC and SSC the other way round in the XML
  (CytoML's swap_cols: FSC-H <-> FSC-W, SSC-H <-> SSC-W; its default, but its own test of the example file of
  flowWorkspaceData turns it off). Which one holds is decided per tube from FACSDiva's saved event counts: the
  first gate on such a parameter directly under "All Events" is counted both ways and the closer one is taken;
  without such a gate, or in a tube that was not recorded, the names are taken as written.
* A gate stored as log10 that reaches the bottom (26 for 4 decades, 2.6 for 5) or the top (262143) of the log
  axis takes in the events beyond it, which FACSDiva piles up on the axis (CytoML extends such gates too).

* Global worksheets are /bdfacs/experiment/acquisition_worksheets/worksheet_template, with the same gates/gate
  elements. As in CytoML (worksheet = "global") the first one is taken, and its gates are applied with the axes
  and the compensation of each tube; here it is used for the tubes that have no gates of their own. The counts
  saved in a worksheet are not those of a tube and are not compared.
* "Rest of" (RestOf_Classifier, which CytoML does not read): the events of the parent that are in none of the gates
  listed as <input>, i.e. NOT of the gate, or of the OR of the gates when there are several. The example file of
  flowWorkspaceData has only the hidden "Rest of All Events" (<visible>false) that FACSDiva adds to tubes by
  itself, in tubes that were not recorded: hidden ones are left out, and no count of FACSDiva's was available to
  check the reading against.

Polygons are straight on the axis they were drawn on. The app has one axis setting per parameter for all
samples: it is set to the first tube's; a polygon of a tube with another scale keeps its shape by getting
extra points along its edges.
"""

from __future__ import annotations

import uuid
from pathlib import Path

import numpy as np

from .engine import PALETTE, Engine, Gate
from .lang import tr
from .transforms import TransformSpec, from_display, to_display
from .transforms import diva_biex as biex_spec

T, M = 262144.0, 4.5
SWAP = {"FSC-H": "FSC-W", "FSC-W": "FSC-H", "SSC-H": "SSC-W", "SSC-W": "SSC-H"}
BIG = 1e12
EDGE_POINTS = 16  # points per edge of a polygon that is re-drawn for another axis scale


def is_diva(path: str) -> bool:
    try:
        with open(path, "rb") as fh:
            return b"<bdfacs" in fh.read(2000)
    except OSError:
        return False


def _text(node, tag: str, default: str = "") -> str:
    v = node.findtext(tag)
    return default if v is None else v.strip()


def _gates(node) -> list[dict]:
    """The gates of a tube or of a global worksheet (the same elements in both)."""
    gates = []
    for g in node.findall("gates/gate"):
        region = g.find("region")
        item = {"fullname": g.get("fullname") or "", "type": g.get("type") or "", "name": _text(g, "name"),
                "parent": g.findtext("parent"), "inputs": [i.text or "" for i in g.findall("input")],
                "count": int(_text(g, "num_events", "0") or 0), "color": _text(g, "color"),
                "visible": _text(g, "visible", "true").lower() != "false",
                "bins": [b.text or "" for b in g.findall("bin")]}
        if region is not None:
            item.update(region=region.get("type"), x=region.get("xparm"), y=region.get("yparm"),
                        points=[[float(q.get("x")), float(q.get("y"))] for q in region.findall("points/point")],
                        scaled=[_text(g, f"is_{a}_parameter_scaled").lower() == "true" for a in "xy"],
                        scale=[float(_text(g, f"{a}_parameter_scale_value", "0") or 0) for a in "xy"])
        gates.append(item)
    return gates


def _drawn(gates: list[dict]) -> bool:
    """Is there a population besides "All Events" and the hidden "Rest of" that FACSDiva adds by itself?"""
    return any(g["parent"] is not None and g["type"] != "EventSource_Classifier" and not (g["type"] == "RestOf_Classifier" and not g["visible"])
               for g in gates)


def parse(path: str) -> dict:
    """{"version", "log_decades", "tubes": [{"specimen", "name", "file", "comp_enabled", "params", "gates"}],
    "templates": [{"name", "gates"}]} - the templates are the global worksheets."""
    from lxml import etree

    root = etree.parse(str(path)).getroot()
    if root.tag != "bdfacs" or root.find("experiment") is None:
        raise ValueError(tr("FACSDiva の実験の XML ではありません", "This is not the XML of a FACSDiva experiment"))
    exp = root.find("experiment")
    tubes = []
    for spec in exp.findall("specimen"):
        for tube in spec.findall("tube"):
            ins = tube.find("instrument_settings")
            if ins is None:
                ins = spec.find("instrument_settings")
            if ins is None:
                ins = exp.find("instrument_settings")
            auto = _text(ins, "use_auto_biexp_scale", "true").lower() == "true" if ins is not None else True
            params = []
            for p in (ins.findall("parameter") if ins is not None else []):
                scale = _text(p, "comp_biexp_scale" if auto else "manual_biexp_scale", "0") or "0"
                params.append({"name": p.get("name"), "log": _text(p, "is_log").lower() == "true", "scale": float(scale),
                               "coef": [float(c.text) for c in p.findall("compensation/compensation_coefficient")]})
            gates = _gates(tube)
            tubes.append({"specimen": spec.get("name") or "", "name": tube.get("name") or "", "file": _text(tube, "data_filename"),
                          "comp_enabled": _text(ins, "compensation_enabled", "false").lower() == "true" if ins is not None else False,
                          "params": params, "gates": gates})
    templates = [{"name": t.get("name") or "", "gates": _gates(t)} for t in exp.findall("acquisition_worksheets/worksheet_template")]
    return {"version": root.get("version") or "", "log_decades": _text(exp, "log_decades", "5"), "tubes": tubes, "templates": templates}


def data_files(path: str) -> list[str]:
    return [t["file"] for t in parse(path)["tubes"] if t["file"]]


def spillover(params: list[dict]) -> tuple[list[str], np.ndarray] | None:
    """Spillover matrix (rows = fluorochromes, as $SPILL) from the compensation coefficients of a tube."""
    comp = [p for p in params if p["coef"]]
    if not comp or any(len(p["coef"]) != len(comp) for p in comp):
        return None
    inverse = np.column_stack([p["coef"] for p in comp])  # column j: how parameter j is made from the measured values
    return [p["name"] for p in comp], np.linalg.inv(inverse)


def _match(engine: Engine, tube: dict):
    """The open sample of a tube: by file name; else by the FCS keywords FACSDiva writes ($FIL; TUBE NAME with
    $SRC = specimen), since exported files are usually named after specimen and tube, not as in the XML."""
    name = tube["file"]
    for s in engine.samples.values():
        if s.name == name or (name and Path(s.name).stem == Path(name).stem):
            return s
    hits = [s for s in engine.samples.values()
            if str(s.keywords.get("TUBE NAME", "")).strip() == tube["name"] and str(s.keywords.get("$SRC", s.keywords.get("SRC", ""))).strip() == tube["specimen"]]
    if len(hits) == 1:
        return hits[0]
    hits = [s for s in engine.samples.values() if name and str(s.keywords.get("$FIL", s.keywords.get("FIL", ""))).strip() == name]
    return hits[0] if len(hits) == 1 else None


def _axis_raw(values: np.ndarray, scaled: bool, gate_scale: float, is_log: bool) -> np.ndarray:
    v = np.asarray(values, dtype=np.float64)
    if scaled:
        d = v / 4096.0
        return from_display(biex_spec(gate_scale, force_logicle=True), d) if is_log else d * T
    return 10.0**v if is_log else v


def _densify(pts: np.ndarray, n: int = EDGE_POINTS) -> np.ndarray:
    out = []
    for a, b in zip(pts, np.roll(pts, -1, axis=0)):
        out.extend(a + (b - a) * k / n for k in range(n))
    return np.asarray(out)


def _extend(raw: np.ndarray, axis: int, lo: float, hi: float) -> np.ndarray:
    """An edge of the polygon lying on an end of the log axis is pushed out, so that the events FACSDiva piles
    up on that end stay inside."""
    out = []
    n = len(raw)
    for i in range(n):
        a, b = raw[i], raw[(i + 1) % n]
        out.append(a)
        for limit, far in ((lo, -BIG), (hi, BIG)):
            on = (lambda p: p[axis] <= limit * (1 + 1e-9)) if far < 0 else (lambda p: p[axis] >= limit * (1 - 1e-9))
            if on(a) and on(b):
                a2, b2 = a.copy(), b.copy()
                a2[axis] = b2[axis] = far
                out.extend([a2, b2])
    return np.asarray(out)


def _region_gate(engine: Engine, sample, g: dict, chan, own: dict, min_val: float, common: dict) -> Gate:
    one_d = g["region"] == "INTERVAL_REGION"
    axes = [chan(g["x"])] if one_d else [chan(g["x"]), chan(g["y"])]
    if any(not a or not engine.has_channel(sample, a) for a in axes):
        raise ValueError(tr(f"パラメータ {', '.join(str(a) for a in axes)} がありません", f"parameter {', '.join(str(a) for a in axes)} not found"))
    pts = np.asarray(g["points"], dtype=np.float64)
    logs = [own.get(a) is not None for a in axes]
    raw = np.column_stack([_axis_raw(pts[:, i], g["scaled"][i], g["scale"][i], logs[i]) for i in range(len(axes))])
    piled = [logs[i] and not g["scaled"][i] for i in range(len(axes))]  # stored as log10: ends take in the pile-up

    def side(v: float, i: int, upper: bool) -> float:
        if piled[i] and not upper and v <= min_val * (1 + 1e-9):
            return -BIG
        if piled[i] and upper and v >= 262143.0 * (1 - 1e-9):
            return BIG
        return float(v)

    if one_d:
        lo, hi = float(raw[:, 0].min()), float(raw[:, 0].max())
        return Gate(kind="range", x_channel=axes[0], vertices=[[side(lo, 0, False), 0.0], [side(hi, 0, True), 0.0]], **common)
    if g["region"] == "RECTANGLE_REGION":
        lim = [[side(float(raw[:, i].min()), i, False), side(float(raw[:, i].max()), i, True)] for i in (0, 1)]
        return Gate(kind="rect", x_channel=axes[0], y_channel=axes[1], vertices=[[lim[0][0], lim[1][0]], [lim[0][1], lim[1][1]]], **common)
    # the axes the polygon was drawn on: the gate's own scale where it is stored in display units, the tube's
    # where it is stored as values
    drawn = [(biex_spec(g["scale"][i], force_logicle=True) if g["scaled"][i] else own[axes[i]]) if logs[i] else None for i in (0, 1)]
    shown = [engine.spec(a) for a in axes]
    if any(d is not None and d != s for d, s in zip(drawn, shown)):
        disp = np.column_stack([to_display(d, raw[:, i]) if d is not None else raw[:, i] for i, d in enumerate(drawn)])
        disp = _densify(disp)
        raw = np.column_stack([from_display(d, disp[:, i]) if d is not None else disp[:, i] for i, d in enumerate(drawn)])
    for i in (0, 1):
        if piled[i]:
            raw = _extend(raw, i, min_val, 262143.0)
    return Gate(kind="polygon", x_channel=axes[0], y_channel=axes[1], vertices=raw.tolist(), **common)


def _swapped(engine: Engine, sample, tube: dict, min_val: float) -> bool:
    """Are height and width of FSC / SSC named the other way round in this tube? (see the top of the file)"""
    for g in tube["gates"]:
        if g["parent"] is None or "\\" in g["parent"] or g["count"] <= 0 or g.get("region") not in ("RECTANGLE_REGION", "POLYGON_REGION", "INTERVAL_REGION"):
            continue
        if not {g["x"], g["y"]} & set(SWAP):
            continue
        own_for = lambda chan: {chan(p["name"]): (biex_spec(p["scale"]) if p["log"] else None) for p in tube["params"]}  # noqa: E731
        diff = []
        for chan in (lambda p: p, lambda p: SWAP.get(p, p) if p else p):
            try:
                gate = _region_gate(engine, sample, g, chan, own_for(chan), min_val, {"name": "?"})
                diff.append(abs(int(engine._own_mask(sample, gate).sum()) - g["count"]))
            except (ValueError, KeyError, IndexError):
                diff.append(None)
        if diff[0] is None or diff[1] is None:
            return diff[0] is None and diff[1] is not None
        return diff[1] < diff[0]
    return False


def import_diva(engine: Engine, path: str) -> dict:
    """Returns {"imported": [{"name", "gates", "checked", "differing", "swapped", "worksheet"}], "skipped", "unmatched",
    "transforms", "source": "diva", "counts": {"checked", "equal", "differ": [{"sample", "gate", "flowjo", "here"}]}}.

    "counts" compares the event count of every gate here with the one FACSDiva saved ("flowjo": the key the
    FlowJo import uses for the saved count); a tube that was not recorded has 0 everywhere and is not compared."""
    doc = parse(path)
    min_val = 26.0 if doc["log_decades"] == "4" else 2.6
    done, skipped, unmatched, counts = [], [], [], []
    specs: dict[str, TransformSpec] = {}
    template = next((t for t in doc["templates"] if _drawn(t["gates"])), None)  # CytoML takes the first global worksheet
    for tube in doc["tubes"]:
        if not tube["file"] and not tube["gates"]:
            continue
        # a tube analysed on a global worksheet has no gates of its own: it gets the worksheet's, on its own axes
        # and compensation (CytoML: worksheet = "global")
        worksheet = None
        if template is not None and not _drawn(tube["gates"]):
            tube = {**tube, "gates": template["gates"]}
            worksheet = template["name"]
        sample = _match(engine, tube)
        if sample is None:
            unmatched.append(tube["file"] or f"{tube['specimen']} / {tube['name']}")
            continue
        label = sample.name
        swapped = _swapped(engine, sample, tube, min_val)
        chan = (lambda p: SWAP.get(p, p) if p else p) if swapped else (lambda p: p)  # noqa: E731
        own = {chan(p["name"]): (biex_spec(p["scale"]) if p["log"] else None) for p in tube["params"]}
        for ch, spec in own.items():
            if spec is not None and ch not in specs and engine.has_channel(sample, ch):
                specs[ch] = spec
                if engine.transforms.get(ch) != spec:
                    engine.set_transform(ch, spec)
        sp = spillover(tube["params"]) if tube["comp_enabled"] else None
        if sp is not None and all(engine.has_channel(sample, d) for d in sp[0]):
            sample.comp = {"detectors": sp[0], "matrix": sp[1].tolist()}
            sample._display.clear()
            engine.set_compensation(sample.id, enabled=True, matrix=sample.comp["matrix"])
        ids: dict[str, str] = {}  # fullname -> our gate id
        n, checked, differing = 0, 0, 0
        recorded = worksheet is None and any(g["count"] for g in tube["gates"])  # a worksheet's counts are not this tube's
        binned = {b: (g, k) for g in tube["gates"] if g["type"] == "Composite_Classifier" for k, b in enumerate(g["bins"])}
        links: dict[str, str] = {}
        for g in tube["gates"]:
            name, kind = g["name"] or g["fullname"].rsplit("\\", 1)[-1], g["type"]
            if g["parent"] is None or kind == "EventSource_Classifier":
                continue  # "All Events"
            if kind == "Composite_Classifier":
                continue  # the crosshair of a quadrant gate: its four populations follow
            if kind == "RestOf_Classifier" and not g["visible"]:
                continue  # FACSDiva's own hidden "Rest of All Events"
            is_root = "\\" not in g["parent"]
            parent = None if is_root else ids.get(g["parent"])
            if not is_root and parent is None:
                skipped.append(tr(f"{label}: {name}(親のゲートを取り込めなかったため)", f"{label}: {name} (the parent gate could not be imported)"))
                continue
            common = {"name": name, "parent_id": parent, "color": PALETTE[len(sample.gates) % len(PALETTE)]}
            col = g["color"].lower()
            if col.startswith("0x") and len(col) == 8 and col != "0x000000":
                common["color"] = "#" + col[2:]
            try:
                if g["fullname"] in binned:
                    quad, k = binned[g["fullname"]]
                    x, y = chan(quad["x"]), chan(quad["y"])
                    if not (engine.has_channel(sample, x) and engine.has_channel(sample, y)) or len(quad["bins"]) != 4:
                        raise ValueError(tr("四分割のパラメータがありません", "the parameters of the quadrant gate are missing"))
                    c = [float(_axis_raw(np.array([quad["points"][0][i]]), quad["scaled"][i], quad["scale"][i], own.get(a) is not None)[0]) for i, a in enumerate((x, y))]
                    # FACSDiva: Q1 upper left, Q2 upper right, Q3 lower left, Q4 lower right
                    gate = Gate(kind="quad", quadrant={0: 1, 1: 2, 2: 4, 3: 3}[k], x_channel=x, y_channel=y, vertices=[c],
                                link_id=links.setdefault(quad["fullname"], uuid.uuid4().hex[:12]), **common)
                elif kind in ("AND_Classifier", "OR_Classifier", "NOT_Classifier"):
                    refs = [ids.get(r) for r in g["inputs"]]
                    op = kind[:-11].lower()
                    if any(r is None for r in refs) or any(sample.gates[r].parent_id != parent for r in refs):
                        raise ValueError(tr("親が別のゲートを組み合わせたブールゲートには未対応", "Boolean gates that combine gates with different parents are not supported"))
                    if (op == "not") != (len(refs) == 1) or not refs:
                        raise ValueError(tr("ブールゲートの形が想定と違います", "the Boolean gate does not have the expected form"))
                    gate = Gate(kind="bool", op=op, operands=refs, **common)
                elif kind == "RestOf_Classifier":
                    # the events of the parent that are in none of the listed gates
                    refs = [ids.get(r) for r in g["inputs"]]
                    if not refs or any(r is None for r in refs) or any(sample.gates[r].parent_id != parent for r in refs):
                        raise ValueError(tr("Rest of の元のゲートを取り込めなかったか、親が違います", "the gates that Rest of refers to could not be imported, or have another parent"))
                    if len(refs) > 1:  # NOT takes one gate: the listed gates are joined first
                        joined = Gate(kind="bool", op="or", operands=refs, name=" or ".join(sample.gates[r].name for r in refs), parent_id=parent, color=common["color"])
                        engine.add_gate(sample.id, joined)
                        n += 1
                        refs = [joined.id]
                    gate = Gate(kind="bool", op="not", operands=refs, **common)
                elif g.get("region") in ("RECTANGLE_REGION", "POLYGON_REGION", "INTERVAL_REGION"):
                    gate = _region_gate(engine, sample, g, chan, own, min_val, common)
                else:
                    raise ValueError(tr(f"{kind} には未対応", f"{kind} is not supported"))
                engine.add_gate(sample.id, gate)
            except (ValueError, KeyError, IndexError) as e:
                skipped.append(tr(f"{label}: {name}({e})", f"{label}: {name} ({e})"))
                continue
            ids[g["fullname"]] = gate.id
            n += 1
            if recorded:
                ours = int(engine.count(sample, gate.id))
                checked += 1
                if ours != g["count"]:
                    differing += 1
                    counts.append({"sample": label, "gate": name, "flowjo": g["count"], "here": ours})
        done.append({"name": label, "gates": n, "checked": checked, "differing": differing, "swapped": swapped, "worksheet": worksheet})
    counts.sort(key=lambda r: (-abs(r["here"] - r["flowjo"]), r["flowjo"]))
    checked = sum(d["checked"] for d in done)
    engine.unify_lineages()  # the same population of every tube is one population for the gallery and the tables
    return {"imported": done, "skipped": skipped, "unmatched": unmatched, "transforms": len(specs), "source": "diva",
            "counts": {"checked": checked, "equal": checked - len(counts), "differ": counts}}
