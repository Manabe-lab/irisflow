"""Import of a FlowJo 11 workbench (.flowjo): gates, axis transforms and compensation of the samples already open.

FlowJo 11 no longer writes the XML workspace of version 10 (.wsp). A .flowjo file is a ZIP that holds
workbench.json (the list of analyses) and analyses/analysis-<uuid>/analysis-<uuid>.json. BD publishes no
description of that JSON. What is read here rests on two things:
- files saved by FlowJo 11.2.0 (schemaVersion "3.0.0"), whose stored event counts were reproduced gate by gate;
- the reader CyFj11 (Jagla et al. 2026, Cytometry A, doi:10.1002/cyto.a.70075; MIT licence), for the parts
  those files do not show: the Biex axis, the start of a log axis, boolean populations, `gateResolution`.
Every imported gate is compared with the count FlowJo stored for it, and the result is returned (`counts`),
so a file that this reading does not fit shows itself.

The parts of the JSON that are used:
- dataSources[id]: one FCS file. definition.uri (the place on the computer that saved it),
  definition.customKeywords["File Name"], children.populations (the sample's "Ungated" population),
  parents.platforms (its spillover matrix).
- populations[id]: one population of one sample. parents.populationDefinitions[0] names its definition,
  children.populations its sub-populations, parents.populations its parent (for a boolean population: its
  operands), definition.populationNumber which of the four a quadrant population is, results.count the number
  of events FlowJo found.
- populationDefinitions[id].definition: type "root" (Ungated), "gate", "quad" / "spiderQuad" / "curlyQuad"
  (name = four names) or "and" / "or" / "not"; gateDefinition, and desyncTable[data source id] where a sample
  has its own copy of the gate.
- a gate: type, xVertices / yVertices, xAxis / yAxis each with parameterSpec.name and the transform the gate was
  drawn on, gateResolution (the length of an axis in the units of the vertices; 256 when absent).
  "range": the two ends. "rectangle": two opposite corners. "polygon": the vertices. "ellipse": two opposite
  corners of the box around the ellipse before it is turned, and rotationAngle (degrees). "quad" and
  "curlyQuad": the crossing point first. "spiderQuad": crossing point, then the ends of the arms down, right,
  up, left. In a "quad" the x of the third vertex is the divider between the two lower quadrants (it can differ
  from the crossing point, which then divides the upper two only).
- platforms.spilloverMatrix[id].definition: detectors, fluorToPrimaryDetector, spillover {rows = fluorochromes,
  columns = detectors, values = fractions}; children.dataSources = the samples it is applied to.
- cytometers[id].definition.transforms: the axis of every parameter.

How FlowJo 11 decides which events are in a gate (found by reproducing its stored counts; PLAN 11.80 - 11.81):
- A plot is res x res cells (gateResolution; 256 when absent) and an event is placed in a cell (the integer
  part of its axis position). The gate keeps the resolution it was drawn at: showing the plot at another
  resolution later does not change its counts.
- polygon: the event is in the gate when the corner of its cell (the integer point) is inside the polygon or on
  a side of it.
- tilted quadrant (spiderQuad): the corner of the cell, as for a polygon. The end of an arm that leaves the plot
  is written far outside it (y = -483, x = 739 on 256 cells), but the arm points to the place on the edge of the
  plot (the same end, pulled back to 0 / res on each axis).
- ellipse: the centre of the cell is tested.
- Testing cells this way reproduced every stored count of these three shapes on 256 cells (two workbenches,
  14 samples) and one ellipse on 1024 cells; the polygons and ellipses of CyFj11's larger example file
  (1024 cells) are reproduced by nothing tried, nor by CyFj11 itself (one ellipse 3 % apart).
- The app does NOT test cells (decided by the user, 2026-12-08: one rule for every gate, wherever it comes
  from). It tests the exact position of the event. A polygon is moved by half a cell (the centre of a cell
  stands for its events), which brings its counts within a few events per thousand of FlowJo's; ellipses are
  as close; a tilted quadrant with many events along an arm can be 3 % apart. The comparison of counts that
  the import returns names every gate that differs.
- range, rectangle, quadrants: the exact axis position is compared with the two ends. Events below the lower end of an axis lie on
  that end, so a gate that starts there takes them in: such a side is open here. Rectangles on Biex axes come
  out a few events apart (up to 16 in 48 000). The cause (PLAN 11.85): on a Biex axis FlowJo 11 puts the event
  on the next step of the 4096-step Biex table (its position on the table, rounded up) and compares that step
  with the sides; read so, all 16 Biex rectangles of the user's workbench give FlowJo's stored counts (1 of 16
  with the interpolated position used here). FlowJo 10 does not do this (137 rectangles of public .wsp files
  agree better with the interpolated position). Not adopted, for the same reason as the cells above.
"""

from __future__ import annotations

import json
import re
import uuid
import zipfile
from pathlib import Path

import numpy as np

from .engine import PALETTE, RAW_SUFFIX, Engine, Gate
from .lang import tr
from .transforms import TransformSpec, from_display

BIG = 1e12  # an open side
QUAD_TYPES = ("quad", "spiderQuad", "curlyQuad")
BOOL_TYPES = ("and", "or", "not")
QUADRANT_OF = {0: 4, 1: 3, 2: 1, 3: 2}  # populationNumber (bit 0 = right, bit 1 = upper) -> FlowJo's Q number


def is_workbench(path: str) -> bool:
    try:
        with zipfile.ZipFile(path) as z:
            return any(n.replace("\\", "/").startswith("analyses/") and n.endswith(".json") for n in z.namelist())
    except (zipfile.BadZipFile, OSError):
        return False


def _analysis(path: str) -> dict:
    """The JSON of the workbench's (first) analysis."""
    with zipfile.ZipFile(path) as z:
        files = {n.replace("\\", "/"): n for n in z.namelist()}
        wanted = []
        if "workbench.json" in files:
            wanted = [str(a) for a in json.loads(z.read(files["workbench.json"])).get("analyses", [])]
        cands = [n for n in files if n.startswith("analyses/") and n.endswith(".json")]
        if not cands:
            raise ValueError(tr("FlowJo 11 の解析(analyses/…json)が入っていません", "The file contains no FlowJo 11 analysis (analyses/…json)"))
        pick = next((n for a in wanted for n in cands if n.endswith(f"analysis-{a}.json")), sorted(cands)[0])
        doc = json.loads(z.read(files[pick]))
    if not isinstance(doc.get("dataSources"), dict):
        raise ValueError(tr("FlowJo 11 の解析として読めません(dataSources がありません)", "Cannot be read as a FlowJo 11 analysis (no dataSources)"))
    return doc


def _file_name(ds: dict) -> str:
    d = ds.get("definition", {})
    name = (d.get("customKeywords") or {}).get("File Name")
    return name or str(d.get("uri", "")).replace("\\", "/").rsplit("/", 1)[-1]


def data_uris(path: str) -> list[str]:
    """Where the workbench says its data files are (paths of the computer that saved it)."""
    return [str(ds.get("definition", {}).get("uri", "")) for ds in _analysis(path)["dataSources"].values()]


def _axis(t: dict | None):
    """(position on the axis as a fraction 0 - 1 -> raw value, the same axis as a TransformSpec)."""
    kind = (t or {}).get("transformType")
    if kind == "Linear":
        lo, hi = float(t["minRange"]), float(t["maxRange"])
        if not hi > lo:
            raise ValueError(tr("線形軸の範囲が読めません", "The range of the linear axis cannot be read"))
        return (lambda f: float(lo + f * (hi - lo))), TransformSpec(kind="linear", t=hi, lo=lo)
    if kind == "Log":
        # the axis starts at 10^(decadesOffset - 1) (CyFj11; seen here with decadesOffset 1 only)
        if float(t.get("shift", 0.0)) != 0.0 or t.get("negate"):
            raise ValueError(tr("ずらした対数軸・反転した対数軸には未対応", "Shifted or inverted log axes are not supported"))
        dec, start = float(t["numberDecades"]), float(t.get("decadesOffset", 1.0)) - 1.0
        return (lambda f: float(10.0 ** (f * dec + start))), TransformSpec(kind="log", t=10.0 ** (dec + start), m=dec)
    if kind == "Biex":
        # FlowJo's biexponential with the parameters as CyFj11 reads them: T = top, M = positive decades,
        # A = extra negative decades, W = width basis
        spec = TransformSpec(kind="biex", t=float(t["T"]), width=float(t["W"]), pos=float(t["M"]), neg=float(t["A"]))
        return (lambda f: float(from_display(spec, np.array([f], dtype=np.float64))[0])), spec
    raise ValueError(tr(f"軸の変換 {kind} には未対応", f"Axis transform {kind} is not supported"))


def _channel(sample, spec: dict) -> str:
    """The app's channel for a parameter of the file. "Comp-X" is the compensated X; a plain detector name is the
    value before compensation, which the app calls "X@raw" while a matrix is in use."""
    name = str(spec.get("name", ""))
    if name.startswith("Comp-"):
        return name[5:]
    if sample.comp is not None and sample.comp_enabled and name in sample.comp["detectors"]:
        return name + RAW_SUFFIX
    return name


def _matrix(doc: dict, dsid: str, ds: dict) -> tuple[dict | None, str | None]:
    """The spillover matrix FlowJo applies to a sample, as the app holds one: (comp, why not)."""
    plats = (doc.get("platforms") or {}).get("spilloverMatrix") or {}
    hit = next((p for p in plats.values() if dsid in (p.get("children") or {}).get("dataSources", [])), None)
    if hit is None:
        hit = next((plats[p] for p in (ds.get("parents") or {}).get("platforms", []) if p in plats), None)
    if hit is None:
        named = (ds.get("definition", {}).get("customKeywords") or {}).get("Compensation Matrix")
        same = [p for p in plats.values() if named and p.get("definition", {}).get("name") == named]
        hit = same[0] if len(same) == 1 else None
    if hit is None:
        return None, None
    d = hit.get("definition") or {}
    try:
        det = [str(x) for x in d["detectors"]]
        sp = d["spillover"]
        rows, cols = [str(x) for x in sp["rows"]], [str(x) for x in sp["columns"]]
        values = np.asarray(sp["values"], dtype=np.float64)
        primary = {str(k): str(v) for k, v in d["fluorToPrimaryDetector"].items()}
        if d.get("isSpectral") or values.shape != (len(det), len(det)) or sorted(cols) != sorted(det) or sorted(primary.get(r, "") for r in rows) != sorted(det):
            return None, tr(f"補正行列「{d.get('name')}」は正方の行列ではないため取り込みません(スペクトル方式など)",
                            f"compensation matrix \"{d.get('name')}\" is not imported because it is not a square matrix (spectral, for example)")
        by_detector = {primary[r]: i for i, r in enumerate(rows)}
        m = values[np.ix_([by_detector[x] for x in det], [cols.index(x) for x in det])]
    except (KeyError, TypeError, ValueError):
        return None, tr(f"補正行列「{d.get('name')}」の形が想定と違うため取り込みません",
                        f"compensation matrix \"{d.get('name')}\" is not imported because it does not have the expected form")
    return {"detectors": det, "matrix": m.tolist()}, None


def import_flowjo(engine: Engine, path: str) -> dict:
    """Returns {"imported": [{"name", "gates"}], "skipped": [...], "unmatched": [...], "transforms": n,
    "counts": {"checked", "equal", "differ": [{"sample", "gate", "flowjo", "here"}]}}: `counts` compares every
    imported gate with the number of events FlowJo stored for it (`differ`: largest difference in events first)."""
    doc = _analysis(path)
    pops, defs = doc.get("populations") or {}, doc.get("populationDefinitions") or {}
    by_name = {s.name: s for s in engine.samples.values()}
    by_stem = {Path(s.name).stem: s for s in engine.samples.values()}
    done, skipped, unmatched = [], [], []
    specs: dict[str, tuple[int, TransformSpec]] = {}  # app channel -> (rank, axis); a compensated axis outranks a raw one
    lineage: dict[tuple, str] = {}
    made: list[tuple] = []  # (sample, gate id, name, FlowJo's count)

    def keep_axis(axis: dict) -> None:
        try:
            _, spec = _axis(axis.get("transform"))
        except (ValueError, KeyError, TypeError):
            return
        name = str((axis.get("parameterSpec") or {}).get("name", ""))
        comp = name.startswith("Comp-")
        ch = name[5:] if comp else name
        if ch in engine.transforms and (ch not in specs or comp >= specs[ch][0]):
            specs[ch] = (int(comp), spec)

    for cyt in (doc.get("cytometers") or {}).values():
        for t in cyt.get("definition", {}).get("transforms", []):
            keep_axis(t)

    def definition(pid: str) -> tuple[str | None, dict]:
        ref = ((pops[pid].get("parents") or {}).get("populationDefinitions") or [None])[0]
        return ref, (defs.get(ref) or {}).get("definition") or {}

    def below(pid: str) -> list[str]:
        return [c for c in (pops[pid].get("children") or {}).get("populations", []) if c in pops]

    for dsid, ds in doc["dataSources"].items():
        fname = _file_name(ds)
        sample = by_name.get(fname) or by_stem.get(Path(fname).stem)
        if sample is None:
            unmatched.append(fname)
            continue
        comp, why = _matrix(doc, dsid, ds)
        if why:
            skipped.append(f"{fname}: {why}")
        if comp is not None and all(engine.has_channel(sample, d) for d in comp["detectors"]):
            sample.comp = comp
            sample._display.clear()
            engine.set_compensation(sample.id, enabled=True, matrix=comp["matrix"])

        def shape(pid: str, ref: str, d: dict, common: dict, parent: str | None) -> Gate:
            """One population of the file as a gate of the app."""
            own = (d.get("desyncTable") or {}).get(dsid)
            g = own or d["gateDefinition"]
            common = {**common, "detached": own is not None}
            kind = g.get("type")
            res = float(g.get("gateResolution") or 256.0)
            xs = [float(v) for v in g["xVertices"]]
            to_x, _ = _axis(g["xAxis"].get("transform"))
            cx = _channel(sample, g["xAxis"]["parameterSpec"])
            if not engine.has_channel(sample, cx):
                raise ValueError(tr(f"パラメータ {cx} がありません", f"parameter {cx} not found"))

            def side(to_raw, v: float, upper: bool) -> float:
                """An end that lies on the end of the axis also takes in what is beyond it (FlowJo pins those events)."""
                if (upper and v >= res) or (not upper and v <= 0.0):
                    return BIG if upper else -BIG
                return to_raw(v / res)

            if kind == "range":
                if len(xs) != 2:
                    raise ValueError(tr("範囲ゲートの端が 2 つではありません", "the range gate does not have 2 ends"))
                keep_axis(g["xAxis"])
                return Gate(kind="range", x_channel=cx, vertices=[[side(to_x, min(xs), False), 0.0], [side(to_x, max(xs), True), 0.0]], **common)
            ys = [float(v) for v in g["yVertices"]]
            to_y, _ = _axis(g["yAxis"].get("transform"))
            cy = _channel(sample, g["yAxis"]["parameterSpec"])
            if not engine.has_channel(sample, cy):
                raise ValueError(tr(f"パラメータ {cy} がありません", f"parameter {cy} not found"))
            if len(ys) != len(xs):
                raise ValueError(tr("頂点の数が合いません", "the number of vertices does not match"))
            # shapes are drawn on FlowJo's axes: the app's axes are set to the same ones before the gate is made
            for axis, ch in ((g["xAxis"], cx), (g["yAxis"], cy)):
                keep_axis(axis)
                base = ch[: -len(RAW_SUFFIX)] if ch.endswith(RAW_SUFFIX) else ch
                if base in specs and engine.transforms.get(base) != specs[base][1]:
                    engine.set_transform(base, specs[base][1])
            xy = {"x_channel": cx, "y_channel": cy}

            def point(x: float, y: float) -> list[float]:
                return [to_x(x / res), to_y(y / res)]

            if kind == "polygon" and len(xs) >= 3:
                if xs[0] == xs[-1] and ys[0] == ys[-1]:  # the first vertex repeated at the end
                    xs, ys = xs[:-1], ys[:-1]
                # FlowJo tests the bin an event falls in; the centre of the bin stands for it here
                return Gate(kind="polygon", vertices=[point(x + 0.5, y + 0.5) for x, y in zip(xs, ys)], **xy, **common)
            if kind == "rectangle" and len(xs) == 2:
                return Gate(kind="rect", vertices=[[side(to_x, min(xs), False), side(to_y, min(ys), False)],
                                                   [side(to_x, max(xs), True), side(to_y, max(ys), True)]], **xy, **common)
            if kind == "ellipse" and len(xs) == 2:
                cx0, cy0 = (xs[0] + xs[1]) / 2.0, (ys[0] + ys[1]) / 2.0
                a, b = abs(xs[1] - xs[0]) / 2.0, abs(ys[1] - ys[0]) / 2.0
                t = np.deg2rad(float(g.get("rotationAngle", 0.0)))
                return Gate(kind="ellipse", vertices=[point(cx0, cy0), point(cx0 + a * np.cos(t), cy0 + a * np.sin(t)),
                                                      point(cx0 - b * np.sin(t), cy0 + b * np.cos(t))], **xy, **common)
            if kind in QUAD_TYPES and len(xs) in (1, 5):
                number = int((pops[pid].get("definition") or {}).get("populationNumber", 0))
                named = re.match(r"Q([1-4])\s*:", common["name"])
                q = int(named.group(1)) if named else QUADRANT_OF[number]
                link = lineage.setdefault(("link", dsid, ref, parent), uuid.uuid4().hex[:12])
                quad = {"kind": "quad", "quadrant": q, "link_id": link, **xy, **common}
                if kind == "spiderQuad":
                    if len(xs) != 5:
                        raise ValueError(tr("傾いた四分割の形が想定と違います", "the tilted quadrant gate does not have the expected form"))
                    # the file: crossing point, arm down, right, up, left; the app: crossing point, +x, +y, -x, -y
                    # FlowJo writes the end of an arm that leaves the plot far outside it (e.g. y = -483), but the
                    # direction of the arm is the one to the point on the edge of the plot (same x, y = 0)
                    ends = [point(min(max(xs[i], 0.0), res), min(max(ys[i], 0.0), res)) for i in (2, 3, 4, 1)]
                    gate = Gate(vertices=[point(xs[0], ys[0]), *ends], **quad)
                    engine._check_quad(gate)
                    return gate
                if kind == "quad" and len(xs) == 5 and abs(xs[2] - xs[0]) > 1e-6 * res:
                    # the divider between the two lower quadrants stands apart from the one between the upper two
                    # (third vertex): the app's quadrant gate has one crossing point, so this one becomes a rectangle
                    x_up, x_low, y0 = to_x(xs[0] / res), to_x(xs[2] / res), to_y(ys[0] / res)
                    box = {1: [[-BIG, y0], [x_up, BIG]], 2: [[x_up, y0], [BIG, BIG]], 3: [[x_low, -BIG], [BIG, y0]], 4: [[-BIG, -BIG], [x_low, y0]]}[q]
                    return Gate(kind="rect", vertices=box, **xy, **common)
                return Gate(curly=kind == "curlyQuad", vertices=[point(xs[0], ys[0])], **quad)
            raise ValueError(tr(f"ゲートの種類 {kind} には未対応", f"gate type {kind} is not supported"))

        n = 0
        ids: dict[str, str] = {}  # population of the file -> gate of the app
        roots = [p for p in (ds.get("children") or {}).get("populations", []) if p in pops and definition(p)[1].get("type") == "root"]
        todo = [(c, None) for r in roots for c in below(r)]
        waiting: list[str] = []  # boolean populations whose operands are not all made yet
        seen: set[str] = set()
        while todo or waiting:
            if todo:
                pid, parent = todo.pop(0)
            else:  # boolean populations: operands first
                ready = next((p for p in waiting if all(o in ids for o in (pops[p].get("parents") or {}).get("populations", []))), None)
                if ready is None:
                    for p in waiting:
                        gname = (definition(p)[1].get('name') or ['?'])[0]
                        skipped.append(tr(f"{fname}: {gname}(元になるゲートを取り込めなかったため)", f"{fname}: {gname} (the gates it is built from could not be imported)"))
                    break
                waiting.remove(ready)
                pid, parent = ready, None
            ref, d = definition(pid)
            kind = d.get("type")
            names = d.get("name")
            names = [str(x) for x in names] if isinstance(names, list) and names else [str(names or "gate")]
            number = int((pops[pid].get("definition") or {}).get("populationNumber", 0) or 0)
            name = names[number] if kind in QUAD_TYPES and number < len(names) else names[0]
            label = f"{fname}: {name}"
            if kind in BOOL_TYPES and pid not in ids:
                operands = (pops[pid].get("parents") or {}).get("populations", [])
                if not all(o in ids for o in operands):
                    if pid not in waiting:
                        waiting.append(pid)
                    continue
            if pid in seen:
                continue
            seen.add(pid)
            try:
                common = {"name": name, "parent_id": parent, "color": PALETTE[len(sample.gates) % len(PALETTE)]}
                if kind in BOOL_TYPES:
                    refs = [ids[o] for o in operands]
                    parents = {sample.gates[r].parent_id for r in refs}
                    if len(parents) != 1 or not refs:
                        raise ValueError(tr("親が違う集団どうしのブールゲートには未対応", "Boolean gates of populations with different parents are not supported"))
                    gate = Gate(kind="bool", op=kind, operands=refs, **{**common, "parent_id": parents.pop()})
                elif kind == "gate" or kind in QUAD_TYPES:
                    common["lineage_id"] = lineage.setdefault((ref, number if kind in QUAD_TYPES else 0), uuid.uuid4().hex[:12])
                    gate = shape(pid, ref, d, common, parent)
                else:
                    raise ValueError(tr(f"種類 {kind} の集団には未対応", f"populations of type {kind} are not supported"))
                engine.add_gate(sample.id, gate)
            except (ValueError, KeyError, TypeError, IndexError) as e:
                skipped.append(tr(f"{label}({e})", f"{label} ({e})"))
                if below(pid):
                    skipped.append(tr(f"{label} の下の {len(below(pid))} 個(親のゲートを取り込めなかったため)", f"{len(below(pid))} under {label} (the parent gate could not be imported)"))
                continue
            ids[pid] = gate.id
            n += 1
            res = pops[pid].get("results") or {}
            if res.get("status") == "valid" and isinstance(res.get("count"), (int, float)):
                made.append((sample, gate.id, name, int(res["count"])))
            todo += [(c, gate.id) for c in below(pid)]
        done.append({"name": sample.name, "gates": n})
    for ch, (_, spec) in specs.items():
        if engine.transforms.get(ch) != spec:
            engine.set_transform(ch, spec)
    differ = []
    for sample, gid, name, there in made:
        here = engine.count(sample, gid)
        if here != there:
            differ.append({"sample": sample.name, "gate": name, "flowjo": there, "here": here})
    differ.sort(key=lambda r: (-abs(r["here"] - r["flowjo"]), r["flowjo"]))
    return {"imported": done, "skipped": skipped, "unmatched": unmatched, "transforms": len(specs),
            "counts": {"checked": len(made), "equal": len(made) - len(differ), "differ": differ}}
