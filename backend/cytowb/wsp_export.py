"""Export to FlowJo's formats: a workspace (.wsp), a template (.wspt) and an ACS container (.acs).

The XML of the gates, the compensation matrix, the keywords and the groups is written by FlowKit
(flowkit._utils.wsp_utils, the writer behind Session.export_wsp). FlowKit writes one gating strategy for a
whole group; here every sample has a tree of its own, so the writer is run once per sample and the <Sample>
elements are put together under one <Workspace>.

What a .wsp can hold of an IrisFlow analysis:
  rectangle, range     -> RectangleGate (an open side stays open)
  polygon              -> PolygonGate (vertices in raw values, as FlowJo stores them)
  ellipse              -> EllipsoidGate: two foci, four edge points and the distance (= major axis), in FlowJo's
                          display space of 256 steps per axis, as in FlowJo's own files
  boolean gates        -> AndNode / OrNode / NotNode next to their operands, with the operands as <Dependent>
                          paths; a NotNode also carries a copy of its operand's <Gate>, as FlowJo writes it
  quadrants            -> four RectangleGates with open sides
  curly quadrants      -> four CurlyQuad elements: the two parameters, each with the crossing point as its "min"
                          (the population lies above it) or "max" (below), in raw values, as FlowJo 10.10 writes
                          them (seen in a public workspace, Benchling allotropy flowjo_example_2.wsp). FlowJo keeps
                          nothing else of a Curly Quad: the curve is its own
  tilted quadrants     -> four PolygonGates, as FlowJo writes its own (_sector_raw). A region reaches as far as
                          this sample's events go, and at least to the ends of the axes
FlowKit writes rectangles and polygons only: an ellipse or a boolean gate goes through its writer as a stand-in
(so that the node, its ids and the gates below it are in place) and is then replaced by the element FlowJo uses.
Axis transforms are written for linear, logicle, Biex, log and arcsinh axes. The arcsinh axis is FlowJo's ArcSinh
(<transforms:fasinh> with T, M and A: the function of flowWorkspace::flowjo_fasinh, which the asinh axis here is,
times the constant length), written with the other attributes as FlowJo writes them (length 256, maxRange, W).

Statistics added to a population (Add Statistic) are written as <Statistic> elements at the top of its
<Subpopulations>, with the attributes FlowJo 10 writes (seen in public workspaces: "Median" with the parameter as
`id`, "Count"). The other names are the ones two independent readers of FlowJo workspaces expect (Benchling
allotropy `parsers/flowjo/constants.py`, LabKey `FlowJoWorkspace.java`): Mean, Geometric Mean, SD, CV, Robust CV,
Median Abs Dev, fj.stat.freqofparent / freqofgrandparent / freqoftotal, and fj.stat.freqof with the ancestor's
name. The value IrisFlow computed is written with it; FlowJo computes its own when it opens the file. Left out and
reported: Mode (the name FlowJo uses for it is not known here) and statistics on a parameter FlowJo does not
have (values unmixed in the app).

The files open in FlowKit and give the same counts there (tests). They were not opened in FlowJo itself.

ACS: a ZIP with a table of contents (ISAC "Archival Cytometry Standard" 1.0, section 5: toc:TOC / toc:file with
toc:URI and toc:mimeType), the workspace and the data files, laid out as FlowJo 10.9 writes it (seen in a public
ACS, Zenodo 12826667): the table is named ToC.xml, the workspace comes first with the type
application/flowJo-wsp+xml, the FCS files follow at the top level with the type text/csv (FlowJo's own choice),
and the workspace points at them as "file:<name>".

Template: a FlowJo .wspt has no <SampleList> at all; the gates sit in the group nodes (seen in public templates
written by FlowJo 10.1 and 10.8, Zenodo 14865366 and 11068085).
"""

from __future__ import annotations

import io
import warnings
import zipfile
from pathlib import Path
from urllib.parse import quote

import numpy as np

from .engine import ALL_SAMPLES, CHANNEL_FREE_STATS, RAW_SUFFIX, Engine, Gate, Sample, base_channel, quad_sectors
from .lang import tr
from .transforms import from_display, load_flowkit

BIG = 1e12  # an open side of a rectangle (the same mark as in wsp.py)
TOC_NS = "http://www.isac-net.org/std/ACS/1.0/toc/"


class _Stub:
    """What FlowKit's writer reads of a sample: its name, the FCS version and the keywords (written here instead)."""

    def __init__(self, name: str):
        self.id, self.version, self.metadata = name, "3.1", {}


def _dim_id(sample: Sample, channel: str) -> str:
    """FlowJo's name of a parameter: compensated detectors carry the prefix of the matrix."""
    if channel.endswith(RAW_SUFFIX):
        return base_channel(channel)
    if sample.comp_enabled and sample.comp and channel in sample.comp["detectors"]:
        return "Comp-" + channel
    return channel


def _open(v: float):
    return None if abs(v) >= BIG else float(v)


def _fk_gate(engine: Engine, sample: Sample, gate: Gate, name: str):
    """The FlowKit gate for one of ours, in raw values. Raises ValueError with the reason when there is none."""
    load_flowkit()
    import flowkit as fk

    if gate.kind == "bool":
        # stand-in: replaced by an AndNode / OrNode / NotNode once FlowKit has written the tree
        return fk.gates.RectangleGate(name, [fk.Dimension(sample.data.channels[0].name)])
    x = _dim_id(sample, gate.x_channel)
    y = _dim_id(sample, gate.y_channel) if gate.y_channel else None
    v = gate.vertices
    if gate.kind == "range":
        lo, hi = sorted((v[0][0], v[1][0]))
        return fk.gates.RectangleGate(name, [fk.Dimension(x, range_min=_open(lo), range_max=_open(hi))])
    if gate.kind == "rect":
        (x0, x1), (y0, y1) = sorted((v[0][0], v[1][0])), sorted((v[0][1], v[1][1]))
        return fk.gates.RectangleGate(name, [fk.Dimension(x, range_min=_open(x0), range_max=_open(x1)),
                                            fk.Dimension(y, range_min=_open(y0), range_max=_open(y1))])
    if gate.kind == "quad" and len(v) == 5:
        return fk.gates.PolygonGate(name, [fk.Dimension(x), fk.Dimension(y)], _sector_raw(engine, sample, gate)[0])
    if gate.kind == "quad":  # a curly quadrant too: its rectangle is the stand-in for the CurlyQuad element
        cx, cy = float(v[0][0]), float(v[0][1])
        right, upper = gate.quadrant in (2, 3), gate.quadrant in (1, 2)
        return fk.gates.RectangleGate(name, [
            fk.Dimension(x, range_min=cx if right else None, range_max=None if right else cx),
            fk.Dimension(y, range_min=cy if upper else None, range_max=None if upper else cy)])
    if gate.kind == "ellipse":
        _ellipse_256(engine, gate)  # raises when FlowJo's ellipse cannot hold it; the stand-in is the three points
    return fk.gates.PolygonGate(name, [fk.Dimension(x), fk.Dimension(y)], [[float(p[0]), float(p[1])] for p in v])


def _clip(poly: np.ndarray, lo: np.ndarray, hi: np.ndarray) -> np.ndarray:
    """A convex polygon cut to the box lo - hi (Sutherland-Hodgman, one side of the box after the other)."""
    pts = [np.asarray(p, dtype=np.float64) for p in poly]
    for axis in (0, 1):
        for bound, keep in ((lo[axis], lambda p, b, a=axis: p[a] >= b), (hi[axis], lambda p, b, a=axis: p[a] <= b)):
            out = []
            for i, cur in enumerate(pts):
                prev = pts[i - 1]
                if keep(cur, bound) != keep(prev, bound):
                    t = (bound - prev[axis]) / (cur[axis] - prev[axis])
                    cut = prev + t * (cur - prev)
                    cut[axis] = bound
                    out.append(cut)
                if keep(cur, bound):
                    out.append(cur)
            pts = out
            if not pts:
                return np.empty((0, 2))
    return np.array(pts)


def _sector_raw(engine: Engine, sample: Sample, gate: Gate) -> tuple[list[list[float]], bool]:
    """_sector_display in raw values."""
    cut, flowjo = _sector_display(engine, sample, gate)
    raw = np.asarray(engine.vertices_raw(gate.x_channel, gate.y_channel, cut.tolist()), dtype=np.float64) if len(cut) >= 3 else np.empty((0, 2))
    if len(raw) < 3 or not np.all(np.isfinite(raw)):
        raise ValueError(tr("傾いた四分割の範囲を、軸の値に直せませんでした", "the extent of the tilted quadrant could not be converted to axis values"))
    return raw.tolist(), flowjo


def _sector_display(engine: Engine, sample: Sample, gate: Gate) -> tuple[np.ndarray, bool]:
    """One quadrant of a tilted quadrant gate as a polygon (display scale), and whether all four are in the form
    of FlowJo's own tilted quadrants.

    Here a region runs on without end; a polygon in a file needs corners. It is cut to a box (display scale)
    that holds the ends of both axes, the gate's own points and every event of this sample, so the polygon
    takes in the same events as the region does.
    FlowJo writes such a gate as four PolygonGates of four points each - the end of the arm that runs left or
    right, the corner of the plot, the end of the arm that runs up or down, the crossing point - marked with
    quadId 0 - 3 (seen in a workspace of FlowJo 10.10, Benchling allotropy flowjo_example_2.wsp). The cut gives
    exactly these four points unless an arm is tilted so far that it ends on another side of the box; the
    points are put in FlowJo's order then."""
    d = np.asarray(engine.vertices_display(gate), dtype=np.float64)
    lo, hi = np.minimum(d.min(axis=0), 0.0), np.maximum(d.max(axis=0), 1.0)
    for k, ch in enumerate((gate.x_channel, gate.y_channel)):
        ev = engine.display(sample, ch)
        ev = ev[np.isfinite(ev)]
        if len(ev):
            lo[k], hi[k] = min(lo[k], float(ev.min())), max(hi[k], float(ev.max()))
    pad = 0.05 * (hi - lo)
    cuts = {q: _clip(sec, lo - pad, hi + pad) for q, sec in quad_sectors(d).items()}
    eps = 1e-9 * float(np.max(hi - lo))
    at_centre = {q: [i for i, p in enumerate(c) if np.hypot(*(p - d[0])) <= eps] for q, c in cuts.items()}
    flowjo = all(len(c) == 4 and len(at_centre[q]) == 1 for q, c in cuts.items())
    cut = cuts[gate.quadrant]
    if flowjo:
        i = at_centre[gate.quadrant][0]
        first, corner, last = cut[(i + 1) % 4], cut[(i + 2) % 4], cut[(i + 3) % 4]
        side_arm = d[1 if gate.quadrant in (2, 3) else 3] - d[0]  # the arm to the right, or the one to the left
        cross = lambda p: abs(float(side_arm[0] * (p - d[0])[1] - side_arm[1] * (p - d[0])[0]))  # noqa: E731
        if cross(first) > cross(last):  # `first` lies on the other arm
            first, last = last, first
        cut = np.array([first, corner, last, d[0]])
    return cut, flowjo


def _to_256(engine: Engine, channel: str):
    """Display value (0 - 1 here) -> FlowJo's display space of 256 steps, for one axis: (scale, offset).
    FlowJo bins the axis after its transform; FlowKit's transforms give that scale (0 - 1, Biex 0 - 4096)."""
    spec = engine.spec(channel)
    if spec.kind == "linear":  # the axis from its bottom to its top; _fk_transform is for writing the element only
        return 256.0, 0.0
    fkt = _fk_transform(spec)
    if fkt is None and spec.kind == "log":
        load_flowkit()
        import flowkit as fk

        fkt = fk.transforms.WSPLogTransform(offset=spec.t / 10.0 ** spec.m, decades=spec.m)
    if fkt is None and spec.kind == "asinh":
        load_flowkit()
        import flowkit as fk

        fkt = fk.transforms.AsinhTransform(param_t=spec.t, param_m=spec.m, param_a=spec.a)  # as FlowKit reads fasinh
    if fkt is None:
        raise ValueError(tr(f"{channel} の軸は FlowJo の形式に書けないので、その上の楕円は書き出せません",
                            f"the axis of {channel} cannot be written in FlowJo's format, so the ellipses on it cannot be exported"))
    top = 4096.0 if type(fkt).__name__ == "WSPBiexTransform" else 1.0
    d = np.array([0.25, 0.5, 0.75])
    v = np.ravel(fkt.apply(from_display(spec, d).astype(np.float64))) / top * 256.0
    scale = (v[2] - v[0]) / 0.5
    if not np.all(np.isfinite(v)) or abs(v[1] - (v[0] + v[2]) / 2.0) > 1e-3 * abs(v[2] - v[0]):
        raise ValueError(tr(f"{channel} の軸は FlowJo の軸と形が合わないので、楕円を書き出せません",
                            f"the axis of {channel} does not match the form of FlowJo's axes, so the ellipse cannot be exported"))
    return float(scale), float(v[0] - scale * 0.25)


def _ellipse_256(engine: Engine, gate: Gate) -> dict:
    """An ellipse gate as FlowJo stores it: {"foci": 2 points, "edge": 4 points, "distance": major axis}."""
    d = np.asarray(engine.vertices_display(gate), dtype=np.float64)
    a = d[1] - d[0]
    la, lb = float(np.hypot(*a)), float(np.hypot(*(d[2] - d[0])))
    u = a / la
    (sx, ox), (sy, oy) = _to_256(engine, gate.x_channel), _to_256(engine, gate.y_channel)
    scale = np.array([sx, sy])
    centre = d[0] * scale + np.array([ox, oy])
    # the two semi-axes, stretched differently along x and y, are conjugate half-diameters of the new ellipse:
    # its own semi-axes are the singular vectors of the matrix that holds them
    m = np.column_stack([u * la, np.array([-u[1], u[0]]) * lb]) * scale[:, None]
    uu, s, _ = np.linalg.svd(m)
    major, minor = uu[:, 0] * s[0], uu[:, 1] * s[1]
    c = max(float(np.sqrt(max(s[0] ** 2 - s[1] ** 2, 0.0))), 1e-6 * float(s[0]))  # never both foci on one point
    f = uu[:, 0] * c
    return {"foci": [centre - f, centre + f], "edge": [centre + major, centre - major, centre + minor, centre - minor], "distance": 2.0 * float(s[0])}


def _strategy(engine: Engine, sample: Sample):
    """FlowKit GatingStrategy of one sample's tree. Returns (strategy, [reasons for gates left out])."""
    load_flowkit()
    import flowkit as fk

    gs, skipped = fk.GatingStrategy(), []
    paths: dict[str, tuple] = {}  # our gate id -> FlowKit path of the gate itself

    def walk(parent_id, path):
        used: set[str] = set()
        for g in sample.children(parent_id):
            name, n = g.name, 1
            while name in used:  # FlowJo allows equal names side by side, a FlowKit path does not
                n += 1
                name = f"{g.name} ({n})"
            used.add(name)
            try:
                gs.add_gate(_fk_gate(engine, sample, g, name), gate_path=path)
            except ValueError as e:
                below = len(_descendants(sample, g.id))
                skipped.append(tr(f"{sample.name}: {g.name}({e}{f'。その下の {below} 個も' if below else ''})",
                                  f"{sample.name}: {g.name} ({e}{f'; also the {below} under it' if below else ''})"))
                continue
            paths[g.id] = (*path, name)
            walk(g.id, (*path, name))

    walk(None, ("root",))
    return gs, skipped, paths


def _descendants(sample: Sample, gate_id: str) -> list[Gate]:
    out, stack = [], list(sample.children(gate_id))
    while stack:
        g = stack.pop()
        out.append(g)
        stack.extend(sample.children(g.id))
    return out


def _fk_transform(spec):
    load_flowkit()
    import flowkit as fk

    if spec.kind == "linear":
        # FlowKit writes param_a as FlowJo's minRange: for the element in the file, not for computing (wsp._linear_offsets)
        return fk.transforms.LinearTransform(param_t=spec.t, param_a=spec.lo)
    if spec.kind == "logicle":
        return fk.transforms.LogicleTransform(param_t=spec.t, param_w=spec.w, param_m=spec.m, param_a=spec.a)
    if spec.kind == "biex":
        return fk.transforms.WSPBiexTransform(negative=spec.neg, width=spec.width, positive=spec.pos, max_value=spec.t)
    return None


def _add_transforms(engine: Engine, sample: Sample, sample_el, ns_map) -> list[str]:
    """<Transformations> of a sample: every parameter, and the compensated name of every detector."""
    load_flowkit()
    from flowkit._utils import wsp_utils as w
    from lxml import etree

    el = sample_el.find("Transformations")
    for child in list(el):
        el.remove(child)
    left = []
    detectors = set(sample.comp["detectors"]) if sample.comp_enabled and sample.comp else set()
    for ch in sample.data.channels:
        if ch.name not in engine.transforms:
            continue
        spec = engine.transforms[ch.name]
        labels = [ch.name] + (["Comp-" + ch.name] if ch.name in detectors else [])
        tr = _fk_transform(spec)
        for label in labels:
            if tr is not None:
                w._add_transform_to_wsp(el, label, tr, ns_map)
            elif spec.kind == "log":
                # FlowKit reads this element (transforms:log with offset and decades) but does not write it
                x = etree.SubElement(el, "{%s}log" % ns_map["transforms"])
                x.set("{%s}offset" % ns_map["transforms"], str(spec.t / 10.0 ** spec.m))
                x.set("{%s}decades" % ns_map["transforms"], str(spec.m))
                p = etree.SubElement(x, "{%s}parameter" % ns_map["data-type"])
                p.set("{%s}name" % ns_map["data-type"], label)
            elif spec.kind == "asinh":
                # FlowJo's ArcSinh axis, which FlowKit reads but does not write. The attributes and their order are
                # those of a workspace FlowJo wrote (FlowKit's test_data_diamond_asinh_rect.wsp): readers use T, A
                # and M; length is the 256 steps of the display, W is written as FlowJo writes it and read by no one
                x = etree.SubElement(el, "{%s}fasinh" % ns_map["transforms"])
                for key, value in (("length", "256"), ("maxRange", str(spec.t)), ("T", str(spec.t)), ("A", str(spec.a)), ("M", str(spec.m)), ("W", "-10")):
                    x.set("{%s}%s" % (ns_map["transforms"], key), value)
                p = etree.SubElement(x, "{%s}parameter" % ns_map["data-type"])
                p.set("{%s}name" % ns_map["data-type"], label)
        if tr is None and spec.kind not in ("log", "asinh"):
            left.append(ch.name)
    return left


def _flowjo_nodes(engine: Engine, sample: Sample, sample_el, paths: dict, ns_map: dict, number: int) -> list[str]:
    """Replace the stand-ins FlowKit wrote: ellipses become EllipsoidGate, boolean gates And / Or / NotNode."""
    import copy

    from lxml import etree

    g, dt = "{%s}" % ns_map["gating"], "{%s}" % ns_map["data-type"]
    nodes: dict[tuple, object] = {}

    def index(sub, path):
        for pop in sub.findall("Population"):
            here = (*path, pop.get("name"))
            nodes[here] = pop
            below = pop.find("Subpopulations")
            if below is not None:
                index(below, here)

    index(sample_el.find("SampleNode").find("Subpopulations"), ("root",))
    by_path = {v: k for k, v in paths.items()}  # FlowKit path -> our gate id

    for path, pop in nodes.items():
        gate = sample.gates[by_path[path]]
        if gate.kind != "ellipse":
            continue
        e = _ellipse_256(engine, gate)
        old = pop.find("Gate")[0]
        new = etree.SubElement(pop.find("Gate"), g + "EllipsoidGate")
        new.set(g + "distance", repr(e["distance"]))
        for key in (g + "id", g + "parent_id"):
            if old.get(key) is not None:
                new.set(key, old.get(key))
        for ch in (gate.x_channel, gate.y_channel):
            d = etree.SubElement(new, g + "dimension")
            etree.SubElement(d, dt + "fcs-dimension").set(dt + "name", _dim_id(sample, ch))
        for tag in ("foci", "edge"):
            part = etree.SubElement(new, g + tag)
            for pt in e[tag]:
                v = etree.SubElement(part, g + "vertex")
                for c in pt:
                    etree.SubElement(v, g + "coordinate").set(dt + "value", repr(float(c)))
        pop.find("Gate").remove(old)

    for path, pop in nodes.items():
        gate = sample.gates[by_path[path]]
        if gate.kind == "quad" and gate.curly:
            # FlowKit wrote the rectangle with its open sides: the same two dimensions under FlowJo's own name
            el = pop.find("Gate")[0]
            el.tag = g + "CurlyQuad"
            for key, val in (("eventsInside", "1"), ("annoOffsetX", "0"), ("annoOffsetY", "0"), ("tint", "#000000"), ("isTinted", "0"),
                             ("lineWeight", "Normal"), ("userDefined", "1")):
                el.set(key, val)

        if gate.kind == "quad" and len(gate.vertices) == 5 and _sector_raw(engine, sample, gate)[1]:
            # FlowJo's mark of a tilted quadrant: bit 0 = right, bit 1 = upper
            el = pop.find("Gate")[0]
            el.attrib.pop("quadID", None)  # FlowKit's spelling; FlowJo writes quadId
            el.set("quadId", str((1 if gate.quadrant in (2, 3) else 0) + (2 if gate.quadrant in (1, 2) else 0)))

    extra, skipped = 0, []
    for path, pop in nodes.items():
        gate = sample.gates[by_path[path]]
        if gate.kind != "bool":
            continue
        if any(o not in paths for o in gate.operands):  # an operand that could not be written (e.g. a gate on an arcsinh axis)
            below = len(_descendants(sample, gate.id))
            skipped.append(tr(f"{sample.name}: {gate.name}(組み合わせる相手のゲートを書き出せないため{f'。その下の {below} 個も' if below else ''})",
                              f"{sample.name}: {gate.name} (the gates it combines cannot be exported{f'; also the {below} under it' if below else ''})"))
            pop.getparent().remove(pop)
            continue
        pop.tag = {"and": "AndNode", "or": "OrNode", "not": "NotNode"}[gate.op]
        pop.remove(pop.find("Gate"))
        if gate.op == "not":
            # FlowJo keeps a copy of the gate that is negated, under an id of its own
            src = nodes[paths[gate.operands[0]]].find("Gate")
            if src is not None:
                own = copy.deepcopy(src)
                extra += 1
                own.set(g + "id", f"ID{number}9{extra:04d}")
                for child in own:
                    if child.get(g + "id") is not None:
                        child.set(g + "id", own.get(g + "id"))
                pop.insert(0, own)
        deps = etree.SubElement(pop, "Dependents")
        for o in gate.operands:
            etree.SubElement(deps, "Dependent").set("name", "/".join(paths[o][1:]))
    return skipped


STAT_NAMES = {"median": "Median", "mean": "Mean", "geomean": "Geometric Mean", "sd": "SD", "cv": "CV", "robust_cv": "Robust CV",
              "mad": "Median Abs Dev", "count": "Count", "freq_parent": "fj.stat.freqofparent",
              "freq_grandparent": "fj.stat.freqofgrandparent", "freq_total": "fj.stat.freqoftotal", "freq_of": "fj.stat.freqof"}
STAT_LABELS = {"mode": "Mode", "rsd": "rSD (FACSDiva)", "rcv": "rCV (FACSDiva)", "stain_index": "Stain Index", "abs_count": "Absolute count", "percentile": "Percentile"}


def _add_statistics(engine: Engine, sample: Sample, sample_el, paths: dict) -> tuple[int, list[str]]:
    """<Statistic> elements for the statistic nodes of every exported population. Returns (number written, left out)."""
    from lxml import etree

    from .engine import unmixed_base

    nodes: dict[tuple, object] = {}

    def index(sub, path):
        for pop in sub.findall("Population"):
            here = (*path, pop.get("name"))
            nodes[here] = pop
            below = pop.find("Subpopulations")
            if below is not None:
                index(below, here)

    index(sample_el.find("SampleNode").find("Subpopulations"), ("root",))
    written, left = 0, []
    for gid, path in paths.items():
        gate, pop = sample.gates[gid], nodes.get(path)
        if pop is None or not gate.stat_nodes:
            continue
        sub = pop.find("Subpopulations")
        if sub is None:
            sub = etree.SubElement(pop, "Subpopulations")
        at = 0
        for node in gate.stat_nodes:
            name = STAT_NAMES.get(node.stat)
            if name is None:
                label = STAT_LABELS.get(node.stat, node.stat)
                left.append(tr(f"{sample.name}: {gate.name} の統計量 {label}(FlowJo での名前が分からないため)",
                               f"{sample.name}: statistic {label} of {gate.name} (its name in FlowJo is not known)"))
                continue
            ancestor = ""
            if node.stat == "freq_of":
                up = next((a for a in engine._ancestors(sample, gate) if a.lineage_id == node.of), None)
                if up is None or up.id not in paths:
                    left.append(tr(f"{sample.name}: {gate.name} の統計量 Freq. of(相手の集団がこのサンプルに無いため)",
                                   f"{sample.name}: statistic Freq. of of {gate.name} (the reference population is not in this sample)"))
                    continue
                ancestor = paths[up.id][-1]
            channel = node.channel if node.stat not in CHANNEL_FREE_STATS else ""
            if channel and (unmixed_base(channel) is not None or not engine.has_channel(sample, channel)):
                left.append(tr(f"{sample.name}: {gate.name} の統計量 {name} {channel}(FlowJo に無いパラメータのため)",
                               f"{sample.name}: statistic {name} {channel} of {gate.name} (the parameter does not exist in FlowJo)"))
                continue
            el = etree.Element("Statistic")
            el.set("name", name)
            el.set("annotation", "")
            el.set("owningGroup", "")
            el.set("expanded", "0")
            el.set("sortPriority", "5")
            if channel:
                el.set("id", _dim_id(sample, channel))
            el.set("ancestor", ancestor)
            el.set("correlate", "")
            value = engine.stat_node_value(sample, gate, node)
            el.set("value", repr(float(value)) if value is not None and np.isfinite(value) else "NaN")
            sub.insert(at, el)  # FlowJo: the statistics come before the populations below
            at += 1
            written += 1
    return written, left


def _sample_element(engine: Engine, sample: Sample, number: int, uri: str):
    """One <Sample> as FlowKit writes it, renumbered to `number`. Returns (element, ns_map, skipped, axes left out)."""
    load_flowkit()
    from flowkit._utils import wsp_utils as w
    from lxml import etree

    gs, skipped, paths = _strategy(engine, sample)
    buf = io.BytesIO()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        w.export_flowjo_wsp(gs, ALL_SAMPLES, [_Stub(sample.name)], buf)
    root = etree.fromstring(buf.getvalue())
    ns_map = {k: v for k, v in root.nsmap.items() if k}
    el = root.find("SampleList").find("Sample")
    # FlowKit numbers the only sample 1 and its gates "ID1<k>": give them numbers that differ between samples
    g = "{%s}" % ns_map["gating"]
    for node in el.iter():
        if node.get("sampleID") is not None:
            node.set("sampleID", str(number))
        for key in (g + "id", g + "parent_id"):
            val = node.get(key)
            if val is not None and val.startswith("ID1"):
                node.set(key, f"ID{number}{int(val[3:]):05d}")
    skipped += _flowjo_nodes(engine, sample, el, paths, ns_map, number)
    skipped += _add_statistics(engine, sample, el, paths)[1]
    el.find("DataSet").set("uri", uri)
    if sample.comp_enabled and sample.comp:
        load_flowkit()
        import flowkit as fk

        m = fk.Matrix(np.asarray(sample.comp["matrix"], dtype=np.float64), list(sample.comp["detectors"]))
        w._add_matrix_to_wsp(el, "Comp-", "IrisFlow", m, ns_map)
        el.insert(1, el[-1])  # FlowJo keeps the matrix right after <DataSet>
    left = _add_transforms(engine, sample, el, ns_map)
    kw = el.find("Keywords")
    for child in list(kw):
        kw.remove(child)
    for name, value in sample.keywords.items():
        k = etree.SubElement(kw, "Keyword")
        k.set("name", str(name))
        k.set("value", str(value))
    return el, root, skipped, left


def _document(engine: Engine, samples: list[Sample], uri_of) -> tuple[bytes, dict]:
    load_flowkit()
    from flowkit._utils import wsp_utils as w
    from lxml import etree

    if not samples:
        raise ValueError(tr("書き出すサンプルがありません", "There are no samples to export"))
    root, skipped, left = None, [], set()
    numbers: dict[str, str] = {}
    for i, s in enumerate(samples, start=1):
        el, doc, sk, lf = _sample_element(engine, s, i, uri_of(s))
        numbers[s.id] = str(i)
        skipped += sk
        left |= set(lf)
        if root is None:
            root = doc
            for child in list(root.find("SampleList")):
                root.find("SampleList").remove(child)
        root.find("SampleList").append(el)
    groups = root.find("Groups")
    for child in list(groups):
        groups.remove(child)
    w._add_group_node_to_wsp(groups, ALL_SAMPLES, list(numbers.values()))
    for name in engine.groups:
        members = [numbers[s.id] for s in engine.members(name) if s.id in numbers]
        if members:
            w._add_group_node_to_wsp(groups, name, members)
    data = etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)
    n_gates = sum(1 for _ in root.iter("Population"))
    return data, {"samples": len(samples), "gates": n_gates, "skipped": skipped, "axes": sorted(left)}


def save_wsp(engine: Engine, path: str | Path) -> dict:
    """FlowJo workspace of every open sample, pointing at the data files where they are."""
    data, info = _document(engine, list(engine.samples.values()), lambda s: Path(s.data.path).resolve().as_uri())
    Path(path).write_bytes(data)
    return info


def save_wspt(engine: Engine, sample_id: str, path: str | Path) -> dict:
    """FlowJo template: the tree of one sample as the gates of the group "All Samples", and no sample.
    The <Population> elements are the ones FlowKit writes for a sample; a group node of a FlowJo workspace
    holds its gates in the same form (seen in FlowJo's own files)."""
    from lxml import etree

    sample = engine.samples[sample_id]
    el, root, skipped, left = _sample_element(engine, sample, 1, "")
    pops = el.find("SampleNode").find("Subpopulations")
    for node in pops.iter("Population"):
        node.set("owningGroup", ALL_SAMPLES)
    root.remove(root.find("SampleList"))  # a FlowJo template has none
    groups = root.find("Groups")
    for child in list(groups):
        groups.remove(child)
    load_flowkit()
    from flowkit._utils import wsp_utils as w

    w._add_group_node_to_wsp(groups, ALL_SAMPLES, [])
    groups[0].insert(0, pops)  # FlowJo: <Subpopulations> before <Group>
    Path(path).write_bytes(etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True))
    return {"samples": 0, "gates": sum(1 for _ in pops.iter("Population")), "skipped": skipped, "axes": left}


def save_acs(engine: Engine, path: str | Path) -> dict:
    """ACS container: the workspace, ToC.xml and a copy of every FCS file, in one ZIP."""
    from lxml import etree

    path = Path(path)
    samples, names, left_out = [], {}, []
    for s in engine.samples.values():
        src = Path(s.data.path)
        if src.suffix.lower() != ".fcs" or not src.is_file():
            left_out.append(tr(f"{s.name}(FCS ファイルではないので、ACS に入れられません)", f"{s.name} (not an FCS file, so it cannot be put in the ACS)"))
            continue
        name, n = src.name, 1
        while name in names.values():
            n += 1
            name = f"{src.stem}_{n}{src.suffix}"
        names[s.id] = name
        samples.append(s)
    data, info = _document(engine, samples, lambda s: "file:" + quote(names[s.id]))
    wsp_name = path.stem + ".wsp"
    xsi = "http://www.w3.org/2001/XMLSchema-instance"
    toc = etree.Element("{%s}TOC" % TOC_NS, nsmap={"toc": TOC_NS, "xsi": xsi, "sig": "http://www.w3.org/2000/09/xmldsig#"})
    toc.set("{%s}schemaLocation" % xsi, TOC_NS + " http://flowcyt.sf.net/acs/toc/TOC.v1.0.xsd")
    for name, mime in [(wsp_name, "application/flowJo-wsp+xml")] + [(names[s.id], "text/csv") for s in samples]:
        f = etree.SubElement(toc, "{%s}file" % TOC_NS)
        f.set("{%s}URI" % TOC_NS, "file:///" + quote(name))
        f.set("{%s}mimeType" % TOC_NS, mime)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1, allowZip64=True) as z:
        z.writestr(wsp_name, data)
        z.writestr("ToC.xml", etree.tostring(toc, encoding="utf-8", xml_declaration=True, pretty_print=True))
        for s in samples:
            z.write(s.data.path, names[s.id])
    tmp.replace(path)
    info["skipped"] = left_out + info["skipped"]
    info["bytes"] = path.stat().st_size
    return info
