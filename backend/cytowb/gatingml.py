"""Export the gates of one sample as a Gating-ML 2.0 document (the ISAC standard for gate descriptions).

The XML is written by FlowKit (flowkit.export_gatingml) from a FlowKit GatingStrategy built here; the document
is valid against the Gating-ML 2.0 schema (tests) and FlowKit reads it back with the same counts (tests).

A Gating-ML document describes one set of gates and names no data file, so one file holds the tree of one
sample (like a template).

How a gate is written:
  rectangle, range, quadrants -> RectangleGate in raw values (compensated where the plot was), no transformation:
                                 the comparison is min <= value < max in the app as well, so this is exact
  polygon, ellipse, tilted    -> membership is decided on the display scale here. On an axis whose transform
  quadrants                      Gating-ML has (flog = log, logicle, fasinh = arcsinh) the dimension refers to that
                                 transformation and the coordinates are the transformed values (the same 0 - 1
                                 scale as the display). A linear axis needs none: the raw values are written.
                                 An ellipse becomes an EllipsoidGate (mean, covariance matrix, distanceSquare 1).
                                 A tilted quadrant is a PolygonGate cut to a box that holds every event of the
                                 sample (wsp_export._sector_display).
  ... on a Biex axis          -> Gating-ML 2.0 has no such transformation (Biex is FlowJo's own). The outline is
                                 written as a PolygonGate in raw values on that axis: every edge is cut into
                                 pieces of at most 1/512 of the axis, so the straight pieces between the points
                                 follow the edge as it is on the Biex scale; an ellipse is first made a polygon of
                                 256 points. The Biex axis shows every value beyond its ends at the end, so the
                                 outline is cut at the ends of the axis and carried on to +-1e12 there.
                                 This is an approximation. The events of the exported sample are tested against
                                 the written polygon here, and a gate whose count differs is reported.
  boolean gates               -> BooleanGate (and / or / not) referring to its operands
  curly quadrants             -> left out and reported: Gating-ML has no such shape
  gates on a parameter the    -> left out and reported (values unmixed in the app): a reader of the file has only
  FCS file does not hold         the FCS parameters

Compensation: the matrix in use is written as a spectrumMatrix and the dimensions of its detectors refer to it;
the others are "uncompensated".

Names: a Gating-ML id is an XML ID (no spaces, no "+", unique in the whole document), and readers show the id as
the name of the population. The id is the name with every other character replaced by "_", numbered when two
gates would get the same one. The name itself is kept in <data-type:custom_info> of the gate.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from flowutils import gating as _fg

from . import __version__
from .engine import OLS_SUFFIX, RAW_SUFFIX, Engine, Gate, Sample, base_channel, ellipse_covariance, unmixed_base
from .lang import tr
from .transforms import from_display, load_flowkit, to_display

BIG = 1e12  # where an outline that runs off the end of a Biex axis is carried to
STEP = 1.0 / 512.0  # longest piece of an edge along a Biex axis (display scale, the axis = 0 - 1)
MAX_PIECES = 2000
ELLIPSE_POINTS = 256
MATRIX_ID = "Irisflow_compensation"


@dataclass
class _Axis:
    """How one parameter is written: written coordinate = scale * display + offset, unless `curved`."""
    name: str  # $PnN
    comp_ref: str
    tr_id: str | None  # id of the Gating-ML transformation, None = raw values
    transform: object | None  # FlowKit transform behind tr_id
    scale: float = 1.0
    offset: float = 0.0
    curved: bool = False  # Biex: raw values, and the display scale is not a straight line of them
    lo: float = 0.0  # curved only: raw value shown at the two ends of the axis (the display is clamped there)
    hi: float = 0.0


def _ncname(text: str) -> str:
    out = re.sub(r"[^\w.\-]", "_", text.strip(), flags=re.UNICODE) or "gate"
    if not (out[0].isalpha() or out[0] == "_"):
        out = "_" + out
    return out


def _num(v: float) -> str:
    return f"{v:.6g}".replace("+", "")


def _axis(engine: Engine, sample: Sample, channel: str) -> _Axis:
    load_flowkit()
    import flowkit as fk

    name = base_channel(channel)
    if unmixed_base(channel) is not None or channel.endswith(OLS_SUFFIX) or not any(c.name == name for c in sample.data.channels):
        raise ValueError(tr(f"{channel} は FCS ファイルに無いパラメータのため", f"{channel} is not a parameter of the FCS file"))
    comp = MATRIX_ID if (not channel.endswith(RAW_SUFFIX) and sample.comp_enabled and sample.comp and channel in sample.comp["detectors"]) else "uncompensated"
    spec = engine.spec(channel)
    if spec.kind == "linear":
        return _Axis(name, comp, None, None, scale=spec.t - spec.lo, offset=spec.lo)
    if spec.kind == "biex":
        lo, hi = (float(v) for v in from_display(spec, np.array([0.0, 1.0])))
        return _Axis(name, comp, None, None, curved=True, lo=lo, hi=hi)
    if spec.kind == "log":
        fkt, tid = fk.transforms.LogTransform(param_t=spec.t, param_m=spec.m), f"flog_T{_num(spec.t)}_M{_num(spec.m)}"
    elif spec.kind == "logicle":
        fkt = fk.transforms.LogicleTransform(param_t=spec.t, param_w=spec.w, param_m=spec.m, param_a=spec.a)
        tid = f"logicle_T{_num(spec.t)}_W{_num(spec.w)}_M{_num(spec.m)}_A{_num(spec.a)}"
    else:
        fkt = fk.transforms.AsinhTransform(param_t=spec.t, param_m=spec.m, param_a=spec.a)
        tid = f"fasinh_T{_num(spec.t)}_M{_num(spec.m)}_A{_num(spec.a)}"
    # the display scale must be the scale of the Gating-ML transformation itself (both are FlowUtils' functions)
    d = np.array([0.3, 0.5, 0.8])
    back = np.ravel(fkt.apply(from_display(spec, d).astype(np.float64)))
    if not np.allclose(back, d, rtol=0, atol=1e-9):
        raise ValueError(tr(f"{channel} の軸が GatingML の変換と合わないため", f"the axis of {channel} does not match the Gating-ML transformation"))
    return _Axis(name, comp, tid, fkt)


def _dim(axis: _Axis, lo: float | None = None, hi: float | None = None, raw: bool = False):
    load_flowkit()
    import flowkit as fk

    return fk.Dimension(axis.name, compensation_ref=axis.comp_ref, transformation_ref=None if raw else axis.tr_id, range_min=lo, range_max=hi)


def _open(v: float) -> float | None:
    return None if abs(v) >= BIG else float(v)


def _clip(poly: np.ndarray, axis: int, bound: float, upper: bool) -> np.ndarray:
    """A polygon cut along one line of the display scale (Sutherland-Hodgman, one side)."""
    inside = (lambda p: p[axis] <= bound) if upper else (lambda p: p[axis] >= bound)
    out = []
    for i, cur in enumerate(poly):
        prev = poly[i - 1]
        if inside(cur) != inside(prev):
            t = (bound - prev[axis]) / (cur[axis] - prev[axis])
            cut = prev + t * (cur - prev)
            cut[axis] = bound
            out.append(cut)
        if inside(cur):
            out.append(cur)
    return np.array(out) if out else np.empty((0, 2))


def _outline(engine: Engine, gate: Gate, axes: tuple[_Axis, _Axis], d: np.ndarray) -> np.ndarray:
    """A polygon of the display scale in written coordinates, with a Biex axis among the two (module docstring)."""
    specs = (engine.spec(gate.x_channel), engine.spec(gate.y_channel))
    for k, ax in enumerate(axes):
        if ax.curved:
            d = _clip(d, k, 0.0, upper=False)
            d = _clip(d, k, 1.0, upper=True) if len(d) else d
    if len(d) < 3:
        raise ValueError(tr("軸の範囲の中に形が残らないため", "nothing of the shape lies within the axes"))

    def written(p: np.ndarray) -> np.ndarray:
        out = np.empty_like(p)
        for k, ax in enumerate(axes):
            out[:, k] = from_display(specs[k], p[:, k]) if ax.curved else p[:, k] * ax.scale + ax.offset
        return out

    pts: list[np.ndarray] = []
    eps = 1e-12
    for i in range(len(d)):
        a, b = d[i], d[(i + 1) % len(d)]
        end = next(((k, side) for k, ax in enumerate(axes) if ax.curved for side in (0.0, 1.0)
                    if abs(a[k] - side) <= eps and abs(b[k] - side) <= eps), None)
        if end is not None:
            # an edge along the end of a Biex axis: every value beyond the end is shown there, so the outline
            # goes out to the far value and comes back
            k, side = end
            wa, wb = written(np.array([a, b]))
            far_a, far_b = wa.copy(), wb.copy()
            far_a[k] = far_b[k] = BIG if side == 1.0 else -BIG
            pts += [wa, far_a, far_b]
            continue
        span = max((abs(b[k] - a[k]) for k, ax in enumerate(axes) if ax.curved), default=0.0)
        n = max(1, min(MAX_PIECES, math.ceil(span / STEP)))
        pts += list(written(a + np.linspace(0.0, 1.0, n, endpoint=False)[:, None] * (b - a)))
    out = np.array(pts)
    if not np.all(np.isfinite(out)):
        raise ValueError(tr("形を軸の値に直せなかったため", "the shape could not be converted to axis values"))
    return out


def _fk_gate(engine: Engine, sample: Sample, gate: Gate, gid: str, ids: dict, paths: dict):
    """(FlowKit gate, polygon to check or None, written as an approximation). Raises ValueError with the reason when the gate cannot be written."""
    load_flowkit()
    import flowkit as fk

    from .wsp_export import _sector_display

    if gate.kind == "bool":
        if any(o not in ids for o in gate.operands):
            raise ValueError(tr("組み合わせる相手のゲートを書き出せないため", "the gates it combines cannot be exported"))
        return fk.gates.BooleanGate(gid, gate.op, [{"ref": ids[o], "path": paths[o][:-1], "complement": False} for o in gate.operands]), None, False
    if gate.kind == "quad" and gate.curly:
        raise ValueError(tr("カーブした四分割は GatingML に無い形のため", "Gating-ML has no curly quadrant"))
    x = _axis(engine, sample, gate.x_channel)
    y = _axis(engine, sample, gate.y_channel) if gate.y_channel else None
    v = gate.vertices
    if gate.kind == "range":
        lo, hi = sorted((v[0][0], v[1][0]))
        return fk.gates.RectangleGate(gid, [_dim(x, _open(lo), _open(hi), raw=True)]), None, False
    if gate.kind == "rect":
        (x0, x1), (y0, y1) = sorted((v[0][0], v[1][0])), sorted((v[0][1], v[1][1]))
        return fk.gates.RectangleGate(gid, [_dim(x, _open(x0), _open(x1), raw=True), _dim(y, _open(y0), _open(y1), raw=True)]), None, False
    if gate.kind == "quad" and len(v) == 1:
        cx, cy = float(v[0][0]), float(v[0][1])
        right, upper = gate.quadrant in (2, 3), gate.quadrant in (1, 2)
        return fk.gates.RectangleGate(gid, [_dim(x, cx if right else None, None if right else cx, raw=True),
                                            _dim(y, cy if upper else None, None if upper else cy, raw=True)]), None, False
    curved = x.curved or y.curved
    scale, offset = np.array([x.scale, y.scale]), np.array([x.offset, y.offset])
    if gate.kind == "ellipse":
        centre, cov = ellipse_covariance(np.asarray(engine.vertices_display(gate), dtype=np.float64))
        if not curved:
            return fk.gates.EllipsoidGate(gid, [_dim(x), _dim(y)], (centre * scale + offset).tolist(),
                                          (cov * np.outer(scale, scale)).tolist(), 1.0), None, False
        # the points of the ellipse: centre + L (cos t, sin t) with L L' = the covariance matrix
        t = np.linspace(0.0, 2.0 * np.pi, ELLIPSE_POINTS, endpoint=False)
        d = centre + np.column_stack([np.cos(t), np.sin(t)]) @ np.linalg.cholesky(cov).T
    elif gate.kind == "quad":
        d = _sector_display(engine, sample, gate)[0]
        if len(d) < 3:
            raise ValueError(tr("傾いた四分割の範囲を決められなかったため", "the extent of the tilted quadrant could not be found"))
    else:
        d = np.asarray(engine.vertices_display(gate), dtype=np.float64)
    if not curved:
        poly = d * scale + offset
        # a tilted quadrant is checked as well: an event with no place on a log axis is in none of the polygons
        return fk.gates.PolygonGate(gid, [_dim(x), _dim(y)], poly.tolist()), poly if gate.kind == "quad" else None, False
    poly = _outline(engine, gate, (x, y), d)
    return fk.gates.PolygonGate(gid, [_dim(x), _dim(y)], poly.tolist()), poly, True


def _differs(engine: Engine, sample: Sample, gate: Gate, poly: np.ndarray) -> tuple[int, int]:
    """Events a reader of the written polygon puts on the other side than the app does: (differing, in the gate).
    Tilted quadrants share the events that lie exactly on an arm between them by a rule of their own; here each
    is compared as the plain polygon it is written as."""
    cols = []
    for ch in (gate.x_channel, gate.y_channel):
        spec = engine.spec(ch)
        if spec.kind in ("biex", "linear"):
            cols.append(np.asarray(engine.values(sample, ch), dtype=np.float64))
        else:
            cols.append(np.asarray(to_display(spec, engine.values(sample, ch)), dtype=np.float64))
    theirs = np.asarray(_fg.points_in_polygon(poly, np.column_stack(cols)), dtype=bool)
    parent = engine.mask(sample, gate.parent_id)
    if parent is not None:
        theirs &= parent
    mine = engine.mask(sample, gate.id)
    return int(np.count_nonzero(theirs != mine)), int(np.count_nonzero(mine))


def document(engine: Engine, sample_id: str) -> tuple[bytes, dict]:
    load_flowkit()
    import flowkit as fk
    from lxml import etree

    sample = engine.samples[sample_id]
    gs = fk.GatingStrategy()
    ids: dict[str, str] = {}  # our gate id -> Gating-ML id
    paths: dict[str, tuple] = {}
    used = {MATRIX_ID, "uncompensated", "FCS"}
    skipped, differing, approximated, renamed = [], [], 0, 0
    transforms: dict[str, object] = {}
    uses_matrix = False

    for c in sample.data.channels:  # the ids the transformations may take are not given to a gate
        try:
            used.add(_axis(engine, sample, c.name).tr_id or MATRIX_ID)
        except (ValueError, KeyError):
            pass

    def below(g: Gate) -> int:
        n, stack = 0, list(sample.children(g.id))
        while stack:
            c = stack.pop()
            n += 1
            stack.extend(sample.children(c.id))
        return n

    def walk(parent_id, path):
        nonlocal approximated, renamed, uses_matrix
        todo = sample.children(parent_id)
        todo = [g for g in todo if g.kind != "bool"] + [g for g in todo if g.kind == "bool"]  # operands first
        for g in todo:
            base = _ncname(g.name)
            gid, n = base, 1
            while gid in used:
                n += 1
                gid = f"{base}_{n}"
            try:
                fkg, poly, approx = _fk_gate(engine, sample, g, gid, ids, paths)
            except ValueError as e:
                n_below = below(g)
                skipped.append(tr(f"{g.name}({e}{f'。その下の {n_below} 個も' if n_below else ''})",
                                  f"{g.name} ({e}{f'; also the {n_below} under it' if n_below else ''})"))
                continue
            for dim in getattr(fkg, "dimensions", []):
                if dim.transformation_ref is not None and dim.transformation_ref not in transforms:
                    ax = _axis(engine, sample, next(c for c in (g.x_channel, g.y_channel) if c and base_channel(c) == dim.id))
                    transforms[ax.tr_id] = ax.transform
                    gs.add_transform(ax.tr_id, ax.transform)
                if dim.compensation_ref == MATRIX_ID and not uses_matrix:
                    uses_matrix = True
                    gs.add_comp_matrix(MATRIX_ID, fk.Matrix(np.asarray(sample.comp["matrix"], dtype=np.float64), list(sample.comp["detectors"]),
                                                           fluorochromes=list(sample.comp["detectors"])))
            gs.add_gate(fkg, gate_path=path)
            used.add(gid)
            ids[g.id], paths[g.id] = gid, (*path, gid)
            renamed += gid != g.name
            approximated += approx
            if poly is not None:
                diff, inside = _differs(engine, sample, g, poly)
                if diff:
                    differing.append(tr(f"{g.name}: 多角形として書いたため {diff} 個のイベントの内外が変わります(ゲート内 {inside} 個)",
                                        f"{g.name}: written as a polygon, {diff} events change sides ({inside} in the gate)"))
            walk(g.id, (*path, gid))

    walk(None, ("root",))
    if not ids:
        raise ValueError(tr("書き出せるゲートがありません", "There are no gates that can be exported") + ("" if not skipped else ": " + " / ".join(skipped[:3])))
    buf = io.BytesIO()
    fk.export_gatingml(gs, buf)
    root = etree.fromstring(buf.getvalue())
    ns = root.nsmap
    g_id, info_tag = "{%s}id" % ns["gating"], "{%s}custom_info" % ns["data-type"]
    by_gid = {v: k for k, v in ids.items()}
    for el in root:
        ours = by_gid.get(el.get(g_id))
        if ours is None or etree.QName(el).namespace != ns["gating"]:
            continue
        info = etree.Element(info_tag)
        etree.SubElement(info, "name").text = sample.gates[ours].name
        etree.SubElement(info, "count").text = str(engine.count(sample, ours))
        el.insert(0, info)
    head = etree.Element(info_tag)
    etree.SubElement(head, "software").text = f"IrisFlow {__version__}"
    etree.SubElement(head, "sample").text = sample.name
    etree.SubElement(head, "events").text = str(sample.data.n_events)
    root.insert(0, head)
    etree.indent(root, space="  ")
    data = etree.tostring(root, encoding="utf-8", xml_declaration=True, pretty_print=True)
    return data, {"samples": 0, "gates": len(ids), "skipped": skipped, "axes": [], "approximated": approximated,
                  "differing": differing, "renamed": renamed}


def save_gatingml(engine: Engine, sample_id: str, path: str | Path) -> dict:
    data, info = document(engine, sample_id)
    Path(path).write_bytes(data)
    return info
