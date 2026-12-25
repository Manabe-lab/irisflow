"""Import of a Gating-ML 2.0 document: its gates are added to one open sample (a Gating-ML document names no data
file, so it is taken like a template).

Parsing is FlowKit's (flowkit.parse_gating_xml). The coordinates of a gate are on the scale of the transformation
its dimensions refer to; they are converted to raw values with the inverse of that transformation (FlowKit /
FlowUtils), nothing is re-derived here.

How a gate is read:
  RectangleGate (1 or 2          -> range / rectangle gate in raw values. The test is min <= value < max in both,
  dimensions)                       and every transformation keeps the order of the values, so this is exact
                                    up to the single precision the events are held in (see _Reader.bound).
  QuadrantGate                   -> one range / rectangle gate for each quadrant, named by the id of the quadrant.
                                    Two dividers with one value each and four quadrants become the four linked
                                    gates of a quadrant gate here (the same test: value >= divider).
  PolygonGate, EllipsoidGate     -> membership is decided on the display scale here, so the axis has to be the
  (2 dimensions)                    scale the gate was written on. Where the axis here already is (the same
                                    logicle / arcsinh / log, or linear for flin and for no transformation), the
                                    gate is taken as it is. Where it is not and this app has the transformation
                                    (flin, flog, fasinh, logicle), the axis of the parameter is set to it, as the
                                    import of a workspace does; the first gate of the document that needs an axis
                                    decides it. An ellipse is given by its centre and the two semi-axes on the
                                    display scale (the eigenvectors of its covariance matrix times distanceSquare).
  ... on an axis that cannot     -> hyperlog (not in this app), a raw-value gate on a parameter shown on a
  be matched                        non-linear axis (the axis is left as it is: a fluorescence axis is not made
                                    linear), or a second transformation for one parameter. The outline is taken
                                    as a polygon whose edges are cut until no piece is longer than 1/512 of the
                                    axis here (an ellipse is first made a polygon of 256 points). This is an
                                    approximation: the events of the sample are tested against the gate as it is
                                    written, and a gate whose events differ is reported. (A Biex axis shows every
                                    event beyond its ends at the end; where the outline reaches past the top of
                                    the axis those events lie on its edge and are not counted in it.)
  BooleanGate (and / or / not)   -> boolean gate, when its operands are gates of the same parent as itself and
                                    none is used as a complement (what a boolean gate is here); others are left
                                    out and reported
  left out and reported          -> gates on a ratio of two parameters, rectangles and ellipsoids of 3 or more
                                    dimensions, gates on a parameter the sample does not have, and everything
                                    under a gate that was left out

Compensation: a dimension refers to "uncompensated", to "FCS" (the matrix of the data file) or to a matrix of the
document. A sample has one matrix here, so the first reference of the document that is not "uncompensated" is the
one that is used: the sample's matrix is set to it and switched on (when it is not that already), and gates that
refer to another matrix are left out. "FCS" for a file without a matrix means uncompensated (Gating-ML 2.0).
An uncompensated dimension of a detector that is compensated here is read from the uncompensated values.

Names: the id of a gate is its name. A document written by this app keeps the names in <data-type:custom_info>
(gatingml.py); a <name> element anywhere inside the custom_info of a gate is used when present. Cytobank writes
one too (CytoML's parse.gateInfo reads it the same way), but its other conventions (gates tailored to one file,
populations as boolean gates) are not read here, and no Cytobank file has been tried.

A gate of the sample with the same name under the same parent is replaced, not doubled: the new definition takes
its place and its id, so its children, the boolean gates that use it, its statistics and its colour stay. Like a
gate edited on one sample it becomes this sample's own (detached from its copies in the other samples).
"""

from __future__ import annotations

import math
import uuid
import warnings

import numpy as np
from flowutils import gating as _fg

from .engine import PALETTE, RAW_SUFFIX, Engine, Gate, Sample
from .lang import tr
from .transforms import TransformSpec, load_flowkit, to_display

GATING_NS = "http://www.isac-net.org/std/Gating-ML/v2.0/gating"
BIG = 1e12  # an open side of a rectangle
STEP = 1.0 / 512.0  # longest piece of an edge on an axis that could not be matched (display scale, the axis = 0 - 1)
MAX_POINTS = 20000
MAX_DEPTH = 40
ELLIPSE_POINTS = 256


def is_gatingml(path: str) -> bool:
    """A Gating-ML document of any version (the root element is <Gating-ML>)."""
    try:
        from lxml import etree

        for _, el in etree.iterparse(path, events=("start",)):
            return etree.QName(el).localname == "Gating-ML"
    except Exception:  # not XML at all
        return False
    return False


def _names(path: str) -> dict[str, str]:
    """{gate id: the name another program kept for it}."""
    from lxml import etree

    root = etree.parse(path).getroot()
    if etree.QName(root).namespace != GATING_NS:
        raise ValueError(tr("Gating-ML 2.0 の文書ではありません(読めるのは 2.0 だけです)", "This is not a Gating-ML 2.0 document (only version 2.0 is read)"))
    out = {}
    for el in root:
        gid = el.get("{%s}id" % GATING_NS)
        if not gid or not isinstance(el.tag, str):
            continue
        for info in el:
            if isinstance(info.tag, str) and etree.QName(info).localname == "custom_info":
                name = next((e.text for e in info.iter() if isinstance(e.tag, str) and etree.QName(e).localname == "name"), None)
                if name and name.strip():
                    out[gid] = name.strip()
    return out


def _spec(t) -> TransformSpec | None:
    """The axis of this app that is the Gating-ML transformation, None when there is none."""
    kind = type(t).__name__
    try:
        if kind == "LinearTransform":  # flin: (x + A) / (T + A)
            return TransformSpec(kind="linear", t=float(t.param_t), lo=0.0 - float(t.param_a))
        if kind == "LogTransform":
            return TransformSpec(kind="log", t=float(t.param_t), m=float(t.param_m))
        if kind == "LogicleTransform":
            return TransformSpec(kind="logicle", t=float(t.param_t), m=float(t.param_m), w=float(t.param_w), a=float(t.param_a))
        if kind == "AsinhTransform":
            return TransformSpec(kind="asinh", t=float(t.param_t), m=float(t.param_m), a=float(t.param_a))
    except ValueError:
        return None
    return None


def _same_scale(t, spec: TransformSpec) -> bool:
    """The scale of the transformation `t` (None = raw values) is the display scale of `spec`, up to a straight line."""
    if t is None or type(t).__name__ == "LinearTransform":
        return spec.kind == "linear"
    want = _spec(t)
    if want is None or want.kind != spec.kind:
        return False
    keys = {"log": ("t", "m"), "logicle": ("t", "m", "w", "a"), "asinh": ("t", "m", "a")}[want.kind]
    return all(math.isclose(getattr(want, k), getattr(spec, k), rel_tol=1e-9, abs_tol=1e-12) for k in keys)


def _raw(t, values) -> np.ndarray:
    """Values on the scale of the transformation -> raw values."""
    v = np.asarray(values, dtype=np.float64).ravel()
    return v if t is None else np.asarray(t.inverse(v), dtype=np.float64).ravel()


def _scaled(t, values) -> np.ndarray:
    v = np.asarray(values, dtype=np.float64).ravel()
    if t is None:
        return v
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.asarray(t.apply(v), dtype=np.float64).ravel()


class _Reader:
    def __init__(self, engine: Engine, sample: Sample, gs, names: dict[str, str]):
        self.engine, self.sample, self.gs, self.names = engine, sample, gs, names
        self.matrix_ref: str | None = None  # the compensation reference in use ("FCS" or the id of a matrix)
        self.compensated: list[str] = []  # detectors of the matrix in use
        self.fluor: dict[str, str] = {}  # name of a dimension in the matrix in use -> detector
        self.claimed: dict[str, TransformSpec] = {}  # axes set by this import
        self.approximated: list[str] = []
        self.differing: list[str] = []

    # --- compensation ------------------------------------------------------
    def refs(self, gate) -> list[str]:
        return [d.compensation_ref for d in getattr(gate, "dimensions", []) if getattr(d, "compensation_ref", None)]

    def choose_matrix(self, gates: list) -> str | None:
        """Decide the one matrix of the import and put it on the sample. Returns what was done, for the notice."""
        s = self.sample
        ref = next((r for g in gates for r in self.refs(g) if r != "uncompensated"), None)
        if ref == "FCS":
            if not s.data.spill:
                ref = None  # Gating-ML 2.0: "FCS" without a matrix in the file is uncompensated
            else:
                detectors, matrix, fluors = list(s.data.spill["detectors"]), np.asarray(s.data.spill["matrix"], dtype=np.float64), None
        elif ref is not None:
            m = self.gs.comp_matrices[ref]
            detectors, matrix, fluors = list(m.detectors), np.asarray(m.matrix, dtype=np.float64), list(m.fluorochromes or [])
            if matrix.shape != (len(detectors), len(detectors)):
                raise ValueError(tr(f"補正行列 {ref} が正方行列ではありません(検出器の数と蛍光色素の数が違う行列には未対応です)",
                                    f"The compensation matrix {ref} is not square (matrices with more detectors than fluorochromes are not supported)"))
            if any(not self.engine.has_channel(s, d) for d in detectors):
                missing = [d for d in detectors if not self.engine.has_channel(s, d)]
                raise ValueError(tr(f"補正行列 {ref} の検出器 {', '.join(missing[:5])} が、このサンプルにありません",
                                    f"The detectors {', '.join(missing[:5])} of the compensation matrix {ref} are not in this sample"))
        if ref is None:
            if s.comp_enabled and s.comp:
                self.compensated = list(s.comp["detectors"])
            return None
        self.matrix_ref, self.compensated = ref, detectors
        if fluors and len(fluors) == len(detectors):
            self.fluor = dict(zip(fluors, detectors))
        same = (s.comp_enabled and s.comp and list(s.comp["detectors"]) == detectors
                and np.allclose(np.asarray(s.comp["matrix"], dtype=np.float64), matrix, rtol=1e-9, atol=1e-12))
        if same:
            return None
        s.comp = {"detectors": detectors, "matrix": matrix.tolist()}
        s._display.clear()
        self.engine.set_compensation(s.id, enabled=True, matrix=s.comp["matrix"])
        return tr("データファイルの補正行列", "the matrix of the data file") if ref == "FCS" else ref

    def channel(self, name: str | None, comp_ref: str) -> str:
        """The parameter of this app a dimension stands for. Raises ValueError with the reason when there is none."""
        if name is None:
            raise ValueError(tr("2 つのパラメータの比の上のゲートには未対応", "gates on a ratio of two parameters are not supported"))
        if comp_ref not in ("uncompensated", "FCS", self.matrix_ref):
            raise ValueError(tr(f"別の補正行列 {comp_ref} を使うゲートのため", f"it uses another compensation matrix, {comp_ref}"))
        compensated = comp_ref != "uncompensated" and comp_ref == self.matrix_ref
        if compensated:
            name = self.fluor.get(name, name)
        if not any(c.name == name for c in self.sample.data.channels):
            raise ValueError(tr(f"パラメータ {name} がありません", f"parameter {name} not found"))
        if not compensated and name in self.compensated:
            return name + RAW_SUFFIX
        return name

    # --- gates -------------------------------------------------------------
    def transform(self, ref: str | None):
        return self.gs.transformations[ref] if ref else None

    def bound(self, t, value, upper: bool) -> float:
        if value is None:
            return BIG if upper else -BIG
        raw = float(_raw(t, [float(value)])[0])
        if not math.isfinite(raw):
            raise ValueError(tr("辺を軸の値に直せなかったため", "a side could not be converted to an axis value"))
        # Events are held in single precision here and a side is compared with them in single precision, like every
        # gate of this app. A side that is not the same number as an event but rounds to it (the compliance test
        # "FSCD-FL1P" of the standard has 15 such events) is therefore counted as equal to it.
        return min(max(raw, -BIG), BIG)

    def box(self, common: dict, sides: list[tuple[str, float, float]]) -> Gate:
        """A range (1 side pair) or rectangle (2) gate in raw values."""
        if len(sides) == 1:
            ch, lo, hi = sides[0]
            return Gate(kind="range", x_channel=ch, vertices=[[lo, 0.0], [hi, 0.0]], **common)
        if len(sides) == 2:
            (cx, x0, x1), (cy, y0, y1) = sides
            return Gate(kind="rect", x_channel=cx, y_channel=cy, vertices=[[x0, y0], [x1, y1]], **common)
        raise ValueError(tr(f"{len(sides)} 次元の矩形には未対応(2 次元まで)", f"rectangles of {len(sides)} dimensions are not supported (up to 2)"))

    def axes(self, gate, chans: list[str]) -> list[bool]:
        """For the two dimensions of a polygon / ellipse: is the axis here the scale the gate is written on?
        Sets the axis to the transformation of the gate where this app has it and no gate has claimed the axis."""
        from .engine import base_channel

        out = []
        for dim, ch in zip(gate.dimensions, chans):
            t = self.transform(dim.transformation_ref)
            base = base_channel(ch)
            if not _same_scale(t, self.engine.spec(ch)) and t is not None and base not in self.claimed:
                want = _spec(t)
                if want is not None:
                    self.engine.set_transform(base, want)
                    self.claimed[base] = want
            out.append(_same_scale(t, self.engine.spec(ch)))
        return out

    def display(self, ts, chans, pts: np.ndarray) -> np.ndarray:
        """Points on the scales of the gate -> display scale here (events beyond a log axis lie far outside)."""
        cols = []
        for k in (0, 1):
            with np.errstate(divide="ignore", invalid="ignore"):
                d = to_display(self.engine.spec(chans[k]), _raw(ts[k], pts[:, k]))
            cols.append(np.clip(np.nan_to_num(d, nan=-1.0, neginf=-1.0, posinf=2.0), -1.0, 2.0))
        return np.column_stack(cols)

    def outline(self, ts, chans, matched: list[bool], pts: np.ndarray) -> list[list[float]]:
        """A polygon on the scales of the gate as raw vertices: its edges are cut (on the scales of the gate, where
        they are straight) until no piece is longer than STEP on an axis here that is not the scale of the gate."""
        curved = [k for k in (0, 1) if not matched[k]]
        out: list[np.ndarray] = []

        def cut(a, da, b, db, depth):
            if len(out) > MAX_POINTS:
                raise ValueError(tr("形が細かくなりすぎるため", "the outline would need too many points"))
            if depth >= MAX_DEPTH or max(abs(db[k] - da[k]) for k in curved) <= STEP:
                out.append(a)
                return
            mid = (a + b) / 2.0
            dm = self.display(ts, chans, mid[None, :])[0]
            cut(a, da, mid, dm, depth + 1)
            cut(mid, dm, b, db, depth + 1)

        d = self.display(ts, chans, pts)
        for i in range(len(pts)):
            j = (i + 1) % len(pts)
            cut(pts[i], d[i], pts[j], d[j], 0)
        g = np.array(out)
        raw = np.column_stack([_raw(ts[0], g[:, 0]), _raw(ts[1], g[:, 1])])
        if not np.all(np.isfinite(raw)):
            raise ValueError(tr("形を軸の値に直せなかったため", "the shape could not be converted to axis values"))
        return np.clip(raw, -BIG, BIG).tolist()

    def shape(self, gate, common: dict) -> tuple[Gate, object]:
        """Polygon or ellipse. Returns (gate, check): `check` tests the events as the document has the gate, for a
        gate taken as an approximation (None when it is exact)."""
        kind = type(gate).__name__
        if len(gate.dimensions) != 2:
            raise ValueError(tr(f"{len(gate.dimensions)} 次元の{'楕円体' if kind == 'EllipsoidGate' else '多角形'}には未対応(2 次元だけ)",
                                f"{'ellipsoids' if kind == 'EllipsoidGate' else 'polygons'} of {len(gate.dimensions)} dimensions are not supported (2 only)"))
        chans = [self.channel(d.id, d.compensation_ref) for d in gate.dimensions]
        ts = [self.transform(d.transformation_ref) for d in gate.dimensions]
        matched = self.axes(gate, chans)
        xy = {"x_channel": chans[0], "y_channel": chans[1]}
        if kind == "PolygonGate":
            pts = np.asarray(gate.vertices, dtype=np.float64)
            if all(matched):
                raw = np.column_stack([_raw(ts[0], pts[:, 0]), _raw(ts[1], pts[:, 1])])
                if not np.all(np.isfinite(raw)):
                    raise ValueError(tr("頂点を軸の値に直せなかったため", "a vertex could not be converted to an axis value"))
                return Gate(kind="polygon", vertices=raw.tolist(), **xy, **common), None
            check = lambda g: np.asarray(_fg.points_in_polygon(pts, g), dtype=bool)  # noqa: E731
            return Gate(kind="polygon", vertices=self.outline(ts, chans, matched, pts), **xy, **common), check
        centre = np.asarray(gate.coordinates, dtype=np.float64)
        cov = np.asarray(gate.covariance_matrix, dtype=np.float64)
        dsq = float(gate.distance_square)
        if all(matched):
            # the display scale is a straight line of the scale of the gate on both axes: d = a * g + b
            spread = np.sqrt(np.diag(cov) * dsq)
            two = np.column_stack([centre, centre + spread])
            d = np.column_stack([to_display(self.engine.spec(chans[k]), _raw(ts[k], two[k])) for k in (0, 1)])  # rows: centre, centre + spread
            a = (d[1] - d[0]) / spread
            values, vectors = np.linalg.eigh(cov * dsq * np.outer(a, a))
            if not np.all(np.isfinite(d)) or values.min() <= 0:
                raise ValueError(tr("楕円を軸の上に置けなかったため", "the ellipse could not be placed on the axes"))
            u = vectors[:, 1]  # the longer semi-axis; the other is at right angles to it
            disp = [d[0], d[0] + math.sqrt(values[1]) * u, d[0] + math.sqrt(values[0]) * np.array([-u[1], u[0]])]
            raw = self.engine.vertices_raw(chans[0], chans[1], [list(map(float, p)) for p in disp])
            return Gate(kind="ellipse", vertices=raw, **xy, **common), None
        # the points of the ellipse: centre + sqrt(distanceSquare) L (cos t, sin t) with L L' = the covariance matrix
        t = np.linspace(0.0, 2.0 * np.pi, ELLIPSE_POINTS, endpoint=False)
        pts = centre + math.sqrt(dsq) * np.column_stack([np.cos(t), np.sin(t)]) @ np.linalg.cholesky(cov).T
        check = lambda g: np.asarray(_fg.points_in_ellipsoid(cov, centre, dsq, g), dtype=bool)  # noqa: E731
        return Gate(kind="polygon", vertices=self.outline(ts, chans, matched, pts), **xy, **common), check

    def compare(self, gml_gate, gate: Gate, check) -> None:
        """An approximated gate against the gate as the document has it: the events that change sides are reported."""
        e, s = self.engine, self.sample
        ts = [self.transform(d.transformation_ref) for d in gml_gate.dimensions]
        g = np.column_stack([_scaled(ts[k], e.values(s, ch)) for k, ch in enumerate((gate.x_channel, gate.y_channel))])
        ok = np.all(np.isfinite(g), axis=1)
        theirs = np.zeros(len(g), dtype=bool)
        theirs[ok] = check(np.ascontiguousarray(g[ok]))
        parent = e.mask(s, gate.parent_id)
        if parent is not None:
            theirs &= parent
        mine = e.mask(s, gate.id)
        diff = int(np.count_nonzero(theirs != mine))
        self.approximated.append(gate.name)
        if diff:
            self.differing.append(tr(f"{gate.name}: 細かい多角形として取り込んだため {diff} 個のイベントの内外が変わります(ゲート内 {int(np.count_nonzero(mine))} 個)",
                                     f"{gate.name}: taken as a fine polygon, {diff} events change sides ({int(np.count_nonzero(mine))} in the gate)"))


def import_gatingml(engine: Engine, path: str, sample_id: str) -> dict:
    """Returns {"gates", "replaced", "skipped", "approximated", "differing", "axes", "compensation", "sample"}.
    Raises ValueError when the document cannot be read; nothing is changed then."""
    load_flowkit()
    import flowkit as fk

    sample = engine.samples[sample_id]
    names = _names(path)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        gs = fk.parse_gating_xml(path)
    listed = gs.get_gate_ids()  # [(id, path)], a quadrant is listed under its QuadrantGate
    items = []  # (key, parent key or None, id, FlowKit gate, quadrant or None)
    for gid, gpath in listed:
        gpath = tuple(gpath)
        try:
            g = gs.get_gate(gid, gpath)
        except fk.exceptions.QuadrantReferenceError:
            continue  # taken with its QuadrantGate
        if type(g).__name__ == "QuadrantGate":
            for q in g.quadrants.values():
                items.append(((*gpath, gid, q.id), gpath if len(gpath) > 1 else None, q.id, g, q))
        else:
            items.append(((*gpath, gid), gpath if len(gpath) > 1 else None, gid, g, None))
    if not items:
        raise ValueError(tr("この Gating-ML の文書にはゲートがありません", "This Gating-ML document has no gates"))

    r = _Reader(engine, sample, gs, names)
    compensation = r.choose_matrix([it[3] for it in items])
    ids: dict[tuple, str] = {}  # key -> our gate id
    quads: dict[tuple, dict[str, Gate]] = {}  # (path, QuadrantGate id) -> {quadrant id: gate} of a plain 2 x 2 quadrant gate
    skipped, left_out, n, replaced = [], set(), 0, 0
    used: set[str] = set()  # our gates this import made or replaced: none of them is replaced by a later gate of the document

    def place(gate: Gate) -> Gate:
        """Adds the gate, or puts it in the place of the sample's gate of the same name under the same parent. The
        replaced gate keeps its id, so its children, the boolean gates that use it, its statistics and its colour
        stay; like a gate edited on one sample, it stops following its copies in the other samples."""
        nonlocal replaced
        old = next((o for o in sample.gates.values() if o.id not in used and o.name == gate.name and o.parent_id == gate.parent_id), None)
        if old is None:
            return engine.add_gate(sample.id, gate)
        new = gate.model_copy(update={"id": old.id, "lineage_id": old.lineage_id, "color": old.color, "stat_nodes": old.stat_nodes,
                                      "detached": old.detached or bool(engine._linked(sample, old))})
        engine.add_gate(sample.id, new)  # checks it; the same id takes the old gate's place
        sample.invalidate(new.id)
        replaced += 1
        return new

    def plain_quad(g) -> dict[str, int] | None:
        """{quadrant id: FlowJo number} when the QuadrantGate is two dividers with one value each and its four quadrants."""
        if len(g.dimensions) != 2 or any(len(d.values) != 1 for d in g.dimensions) or len(g.quadrants) != 4:
            return None
        number = {(False, True): 1, (True, True): 2, (True, False): 3, (False, False): 4}  # (x at or above the divider, y at or above)
        out = {}
        for q in g.quadrants.values():
            if list(q.divider_refs) != [d.id for d in g.dimensions]:
                return None
            sides = []
            for d in g.dimensions:
                lo, hi = q.get_divider_range(d.id)
                if (lo is None) == (hi is None):
                    return None
                sides.append(lo is not None)
            out[q.id] = number[tuple(sides)]
        return out if sorted(out.values()) == [1, 2, 3, 4] else None

    def build(key, parent, gid, g, q) -> tuple[Gate, object]:
        kind = type(g).__name__
        common = {"name": names.get(gid, gid) if q is None else gid, "parent_id": ids[parent] if parent else None,
                  "color": PALETTE[len(sample.gates) % len(PALETTE)]}
        if q is not None:
            div = {d.id: d for d in g.dimensions}
            chans = {d.id: r.channel(d.dimension_ref, d.compensation_ref) for d in g.dimensions}
            qkey = key[:-1]
            if qkey not in quads:
                numbers = plain_quad(g)
                quads[qkey] = {"numbers": numbers, "link": uuid.uuid4().hex[:12]} if numbers else {}
            if quads[qkey]:
                x, y = g.dimensions
                centre = [r.bound(r.transform(d.transformation_ref), d.values[0], False) for d in (x, y)]
                return Gate(kind="quad", quadrant=quads[qkey]["numbers"][q.id], x_channel=chans[x.id], y_channel=chans[y.id],
                            vertices=[centre], link_id=quads[qkey]["link"], **common), None
            sides = []
            for ref in q.divider_refs:
                lo, hi = q.get_divider_range(ref)
                t = r.transform(div[ref].transformation_ref)
                sides.append((chans[ref], r.bound(t, lo, False), r.bound(t, hi, True)))
            return r.box(common, sides), None
        if kind == "RectangleGate":
            sides = []
            for d in g.dimensions:
                t = r.transform(d.transformation_ref)
                sides.append((r.channel(getattr(d, "id", None), d.compensation_ref), r.bound(t, d.min, False), r.bound(t, d.max, True)))
            return r.box(common, sides), None
        if kind in ("PolygonGate", "EllipsoidGate"):
            return r.shape(g, common)
        if kind == "BooleanGate":
            if g.type not in ("and", "or", "not") or any(ref.get("complement") for ref in g.gate_refs):
                raise ValueError(tr("相手を補集合として使うブールゲートには未対応", "boolean gates that use an operand as a complement are not supported"))
            if any(tuple(ref["path"]) != key[:-1] for ref in g.gate_refs):
                raise ValueError(tr("親が違うゲートを組み合わせるブールゲートには未対応", "boolean gates that combine gates of another parent are not supported"))
            return Gate(kind="bool", op=g.type, operands=[ids[(*tuple(ref["path"]), ref["ref"])] for ref in g.gate_refs], **common), None
        raise ValueError(tr(f"{kind} には未対応", f"{kind} is not supported"))

    def needs(key, parent, g, q) -> list[tuple]:
        out = [parent] if parent else []
        if q is None and type(g).__name__ == "BooleanGate":
            out += [(*tuple(ref["path"]), ref["ref"]) for ref in g.gate_refs]
        return out

    todo = items
    while todo:
        later = []
        for key, parent, gid, g, q in todo:
            name = names.get(gid, gid) if q is None else gid
            wanted = needs(key, parent, g, q)
            if any(w in left_out for w in wanted):
                which = tr("親のゲート", "the parent gate") if parent in left_out else tr("組み合わせる相手のゲート", "a gate it combines")
                skipped.append(tr(f"{name}({which}を取り込めなかったため)", f"{name} ({which} could not be imported)"))
                left_out.add(key)
                continue
            if any(w not in ids for w in wanted):
                later.append((key, parent, gid, g, q))
                continue
            try:
                gate, check = build(key, parent, gid, g, q)
                gate = place(gate)
            except (ValueError, KeyError) as e:
                skipped.append(tr(f"{name}({e})", f"{name} ({e})"))
                left_out.add(key)
                continue
            ids[key] = gate.id
            used.add(gate.id)
            n += 1
            if check is not None:
                r.compare(g, gate, check)
        if len(later) == len(todo):  # what is left refers to gates the document does not have
            for key, parent, gid, g, q in later:
                skipped.append(tr(f"{names.get(gid, gid)}(参照しているゲートが文書にありません)", f"{names.get(gid, gid)} (it refers to a gate that is not in the document)"))
            break
        todo = later
    return {"gates": n, "replaced": replaced, "skipped": skipped, "approximated": len(r.approximated), "differing": r.differing,
            "axes": sorted(r.claimed), "compensation": compensation, "sample": sample.name}
