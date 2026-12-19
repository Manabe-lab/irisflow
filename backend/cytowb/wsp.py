"""Import of a FlowJo workspace (.wsp): gates, axis transforms and compensation of the samples already open.

Parsing is FlowKit's (flowkit.Workspace). A sample of the workspace is matched to an open sample by file name.
Gate coordinates in a .wsp are on the transformed scale; they are converted to raw values with the inverse of
the workspace's own transform and the app's axis transforms are set to the workspace's, so the straight edges
of polygons fall where FlowJo drew them. Polygons and ellipses (FlowKit turns an ellipse into its outline)
become polygon gates, rectangles become rectangle gates, 1-D rectangles range gates, boolean gates boolean,
the four populations of a Curly Quad a curly quadrant gate (_curly_prepass), FlowJo's four polygons of a
quadrant with tilted arms a tilted quadrant gate (_tilted_prepass; in a template they stay polygons).
"""

from __future__ import annotations

import uuid
import warnings
from pathlib import Path

import numpy as np

from .engine import PALETTE, Engine, Gate
from .lang import tr
from .transforms import TransformSpec, load_flowkit

BIG = 1e12  # an open side of a FlowJo rectangle


def _spec(tr) -> TransformSpec | None:
    name = type(tr).__name__
    if name == "LinearTransform":
        # param_a is minus FlowJo's minRange (_linear_offsets), the bottom of the axis (FlowJo's "Min"); a gate other
        # than an ellipse counts the same events on any linear axis, so the range decides what the plot shows.
        t, lo = float(tr.param_t), 0.0 - float(tr.param_a)
        return TransformSpec(kind="linear", t=t, lo=lo if lo < t else 0.0)
    if name == "LogicleTransform":
        return TransformSpec(kind="logicle", t=float(tr.param_t), m=float(tr.param_m), w=float(tr.param_w), a=float(tr.param_a))
    if name == "AsinhTransform":
        # FlowJo's ArcSinh axis (<transforms:fasinh>): length * (asinh(x sinh(M ln10) / T) + A ln10) / ((M + A) ln10),
        # as flowWorkspace::flowjo_fasinh and cytolib's fasinhTrans have it. That is Gating-ML's fasinh times the
        # constant "length" (256), which changes no gate; FlowKit reads T, M and A, and the asinh axis here is the same function.
        return TransformSpec(kind="asinh", t=float(tr.param_t), m=float(tr.param_m), a=float(tr.param_a))
    if name == "WSPBiexTransform":
        return TransformSpec(kind="biex", t=float(tr.max_value), width=float(tr.width), pos=float(tr.positive), neg=float(tr.negative))
    if name == "WSPLogTransform":
        return TransformSpec(kind="log", t=float(tr.offset) * 10.0 ** float(tr.decades), m=float(tr.decades))
    return None


def _channel(dim_id: str) -> str:
    return dim_id[5:] if dim_id.startswith("Comp-") else dim_id


def _curly_prepass(path: str):
    """FlowJo's Curly Quad, which FlowKit's parser does not know (it stops with a KeyError on the whole file).

    A <gating:CurlyQuad> holds two dimensions, each with the crossing point as "min" or "max" - the form of a
    rectangle with two open sides. They are renamed to RectangleGate for FlowKit and listed here, so that the
    gates can be made curly again: {(name of the sample or group node, (path..., name)): True}. Tilted
    quadrants are listed in the same dict (_tilted_prepass).
    Returns (what to hand to FlowKit: the path itself when nothing had to be changed, the root element, the list,
    the parameters that only exist through a spectral matrix: _spectral_matrices)."""
    import io

    from lxml import etree

    root = etree.parse(str(path)).getroot()
    found, changed = {}, False
    # a group that lists a sample the file does not hold (seen in a workspace cut down by hand) stops FlowKit too
    samples = root.find("SampleList")
    held = {el.find("SampleNode").get("sampleID") for el in samples if el.find("SampleNode") is not None} if samples is not None else None
    for ref in (root.iter("SampleRef") if held is not None else []):
        if ref.get("sampleID") not in held:
            ref.getparent().remove(ref)
            changed = True
    changed |= _impossible_biex(root)
    changed |= _linear_offsets(root)
    spectral = _spectral_matrices(root)
    changed |= bool(spectral)
    for el in root.iter("{*}CurlyQuad"):
        names, node = [], el.getparent()
        while node is not None and node.tag not in ("SampleNode", "GroupNode"):
            if node.tag in ("Population", "AndNode", "OrNode", "NotNode"):
                names.append(node.get("name"))
            node = node.getparent()
        if node is None or not names:
            continue
        el.tag = el.tag.replace("CurlyQuad", "RectangleGate")
        found[(node.get("name"), ("root", *reversed(names)))] = True
    _tilted_prepass(root, found)
    if not any(v is True for v in found.values()) and not changed:
        return str(path), root, found, spectral
    return io.BytesIO(etree.tostring(root)), root, found, spectral


def _spectral_matrices(root) -> dict[str, set[str]]:
    """Take the spectral matrices out of the samples. A workspace on FACSDiscover files holds the instrument's own
    unmixing matrix ("Acquisition-defined", one row per fluorochrome over all detectors). FlowKit stops on it: the
    attribute weightOptAlgorithmType is missing (FlowJo 10.8), or the rows are named after the peak detector of
    each fluorochrome, not after the first detectors (FlowJo 10.10). The instrument's unmixed parameters are in the
    data file and need no matrix. A gate on a parameter FlowJo computes from the matrix ("Comp-<detector>") cannot
    be reproduced here: those names are returned per sample, {sample name: {name, ...}}, so that such a gate is
    left out instead of being put on the raw detector of the same name."""
    found: dict[str, set[str]] = {}
    for sample in root.iter("Sample"):
        node = sample.find("SampleNode")
        for m in sample.findall("{*}spilloverMatrix"):
            if m.get("spectral") != "1":
                continue
            names = found.setdefault(node.get("name") if node is not None else "", set())
            for p in m.iterfind("{*}parameters/{*}parameter"):
                name = next((v for k, v in p.attrib.items() if k.endswith("}name")), None)
                if name:
                    names.add((m.get("prefix") or "") + name + (m.get("suffix") or ""))
            sample.remove(m)
    return found


def _linear_offsets(root) -> bool:
    """FlowKit hands the minRange of a linear axis to Gating-ML's flin(x) = (x + A) / (T + A) as A, where A is
    minus the bottom of the axis. Rectangles and polygons do not notice (they are transformed and taken back by the
    same function), but an ellipse, kept by FlowJo in steps of the display, lands in the wrong place unless the axis
    starts at 0 (FACSDiscover A8, "SSC (Imaging)-A" from -1715284: 5 % of the events). The sign is turned for
    FlowKit, and _spec turns it back. Returns whether anything was changed."""
    changed = False
    for el in root.iter("{*}linear"):
        key = el.tag.split("}")[0] + "}minRange"
        low = float(el.get(key) or 0.0)
        if low != 0.0:
            el.set(key, repr(-low))
            changed = True
    return changed


def _impossible_biex(root) -> bool:
    """FlowJo derives the Biex of a parameter from its range, down to ranges where no Biex exists: the 0 / 1 flag
    "WaveformPresent" of a FACSDiscover file (range 2) gets pos = log10(2) - 1 = -0.7 decades (seen in workspaces
    of FlowJo 10.8 and 10.10). FlowKit fails on it, and with it on the whole workspace. Every Biex that FlowKit
    cannot compute becomes a linear axis over the same range. Returns whether anything was changed."""
    load_flowkit()
    from flowkit import transforms as fkt

    works: dict[tuple, bool] = {}
    changed = False
    for el in list(root.iter("{*}biex")):
        ns = el.tag.split("}")[0] + "}"
        key = tuple(el.get(ns + k) for k in ("neg", "width", "pos", "maxRange"))
        if key not in works:
            try:
                neg, width, pos, top = (float(v) for v in key)
                with np.errstate(all="ignore"):
                    ends = np.ravel(fkt.WSPBiexTransform(negative=neg, width=width, positive=pos, max_value=top).inverse(np.array([0.0, 4096.0])))
                works[key] = bool(np.all(np.isfinite(ends)) and ends[1] > ends[0])
            except (IndexError, ValueError, TypeError):
                works[key] = False
        if works[key]:
            continue
        top = el.get(ns + "maxRange")
        el.tag = ns + "linear"
        for k in list(el.attrib):
            del el.attrib[k]
        el.set(ns + "minRange", "0")
        el.set(ns + "maxRange", top or "1")
        el.set("gain", "1")
        changed = True
    return changed


def _tilted_prepass(root, found: dict) -> None:
    """FlowJo's quadrants with tilted arms: four PolygonGates side by side, marked quadId 0 - 3 (bit 0 = right,
    bit 1 = upper), each [end of the arm to the side, corner of the plot, end of the arm up or down, crossing
    point] in raw values. Where all four are there, `found` gets for each of them
    {"quadrant", "vertices": [crossing point, +x, +y, -x, -y arm ends]}; FlowKit reads them as plain polygons."""
    sets: dict[tuple, dict] = {}
    for el in root.iter("{*}PolygonGate"):
        qid = el.get("quadId")
        if qid not in ("0", "1", "2", "3"):
            continue
        pts = [[float(next(v for k, v in c.attrib.items() if k.endswith("}value"))) for c in vx.findall("{*}coordinate")] for vx in el.findall("{*}vertex")]
        pop = el.getparent().getparent()
        names, node = [], pop
        while node is not None and node.tag not in ("SampleNode", "GroupNode"):
            if node.tag in ("Population", "AndNode", "OrNode", "NotNode"):
                names.append(node.get("name"))
            node = node.getparent()
        if node is None or len(pts) != 4 or any(len(p) != 2 for p in pts):
            continue
        dims = tuple(next(v for k, v in f.attrib.items() if k.endswith("}name")) for f in el.iter("{*}fcs-dimension"))
        key = (node.tag, node.get("name"), tuple(names[1:]), dims, round(pts[3][0], 6), round(pts[3][1], 6))
        sets.setdefault(key, {})[int(qid)] = ((node.get("name"), ("root", *reversed(names))), pts)
    for group in sets.values():
        if sorted(group) != [0, 1, 2, 3]:
            continue
        centre = group[0][1][3]
        vertices = [centre, group[3][1][0], group[3][1][2], group[0][1][0], group[0][1][2]]
        for qid, (where, _) in group.items():
            found[where] = {"quadrant": {0: 4, 1: 3, 2: 1, 3: 2}[qid], "vertices": vertices}


def _curly_gate(g, chans, centre, links: dict, where, common) -> Gate:
    """The quadrant of a Curly Quad from its two dimensions: "max" on x = left, "min" on y = upper (CytoML)."""
    dx, dy = g.dimensions
    if (dx.min is None) == (dx.max is None) or (dy.min is None) == (dy.max is None):
        raise ValueError(tr("カーリー四分割の形が想定と違います", "the Curly Quad does not have the expected form"))
    right, upper = dx.min is not None, dy.min is not None
    q = {(False, True): 1, (True, True): 2, (True, False): 3, (False, False): 4}[(right, upper)]
    link = links.setdefault((where, tuple(chans), round(centre[0], 6), round(centre[1], 6)), uuid.uuid4().hex[:12])
    return Gate(kind="quad", curly=True, quadrant=q, link_id=link, x_channel=chans[0], y_channel=chans[1], vertices=[centre], **common)


def import_wsp(engine: Engine, path: str) -> dict:
    """Returns {"imported": [{"name", "gates"}], "skipped": [...], "unmatched": [...], "transforms": n}."""
    load_flowkit()
    import flowkit as fk

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        # FlowKit lists only the workspace samples whose FCS it is given: hand it the files that are open here
        source, _, curly, spectral = _curly_prepass(path)
        ws = fk.Workspace(source, fcs_samples=[s.data.path for s in engine.samples.values()])
    links: dict = {}
    by_name = {s.name: s for s in engine.samples.values()}
    by_stem = {Path(s.name).stem: s for s in engine.samples.values()}
    done, skipped, unmatched, specs = [], [], [], {}
    for wid in ws.get_sample_ids():
        sample = by_name.get(wid) or by_stem.get(Path(wid).stem)
        if sample is None:
            unmatched.append(wid)
            continue
        transforms = ws.get_transforms(wid)  # {dimension id: transform}

        def raw(dim, value):
            tr = transforms.get(dim.id) if dim.transformation_ref else None
            if tr is None:
                return float(value)
            if type(tr).__name__ == "WSPLogTransform":
                # FlowKit's log scale has no inverse method: y = (log10(x) - log10(offset)) / decades, solved for x
                return float(tr.offset) * 10.0 ** (float(value) * float(tr.decades))
            return float(np.asarray(tr.inverse(np.array([float(value)]))).ravel()[0])

        def side(dim, value, upper: bool):
            """Raw value of one side of a rectangle. FlowJo pins the events beyond an end of the axis to that end,
            so a side lying on the end also takes in every event beyond it (FlowKit gets the same counts by
            clamping the transformed data): such a side is open here. The ends are known for FlowKit's Biex
            (0 and 4096) and for the bottom of its log scale (0); a side on any other axis is taken as drawn.
            Polygons need none of this: the Biex display coordinate pins the events the same way."""
            tr = transforms.get(dim.id) if dim.transformation_ref else None
            kind = type(tr).__name__
            if kind in ("WSPBiexTransform", "WSPLogTransform"):
                lo = float(np.ravel(tr.apply(np.array([-1e15])))[0])
                hi = float(np.ravel(tr.apply(np.array([1e15])))[0]) if kind == "WSPBiexTransform" else None
                eps = 1e-6 * ((hi - lo) if hi is not None else 1.0)
                if not upper and float(value) <= lo + eps:
                    return -BIG
                if upper and hi is not None and float(value) >= hi - eps:
                    return BIG
            return raw(dim, value)

        for dim_id, trf in transforms.items():
            ch, spec = _channel(dim_id), _spec(trf)
            if spec is not None and engine.has_channel(sample, ch) and (dim_id.startswith("Comp-") or ch not in specs):
                specs[ch] = spec
        comp = ws.get_comp_matrix(wid)
        if comp is not None and all(engine.has_channel(sample, d) for d in comp.detectors):
            sample.comp = {"detectors": list(comp.detectors), "matrix": np.asarray(comp.matrix, dtype=np.float64).tolist()}
            sample._display.clear()
            engine.set_compensation(sample.id, enabled=True, matrix=sample.comp["matrix"])
        ids: dict[tuple, str] = {}  # (path..., name) -> our gate id
        n = 0
        for name, gpath in ws.get_gate_ids(wid):  # parents come before their children
            g = ws.get_gate(wid, name, gpath)
            parent = ids.get(tuple(gpath)) if len(gpath) > 1 else None
            if len(gpath) > 1 and parent is None:
                skipped.append(tr(f"{wid}: {name}(親のゲートを取り込めなかったため)", f"{wid}: {name} (the parent gate could not be imported)"))
                continue
            kind = type(g).__name__
            chans = [_channel(d.id) for d in getattr(g, "dimensions", [])]
            if any(not engine.has_channel(sample, c) for c in chans):
                skipped.append(tr(f"{wid}: {name}(パラメータ {', '.join(chans)} がありません)", f"{wid}: {name} (parameter {', '.join(chans)} not found)"))
                continue
            unmixed = [d.id for d in getattr(g, "dimensions", []) if d.id in spectral.get(wid, ())]
            if unmixed:
                skipped.append(tr(f"{wid}: {name}(FlowJo がスペクトル行列で計算した {', '.join(unmixed)} の上のゲートのため)",
                                  f"{wid}: {name} (a gate on {', '.join(unmixed)}, which FlowJo computes from a spectral matrix)"))
                continue
            common = {"name": name, "parent_id": parent, "color": PALETTE[len(sample.gates) % len(PALETTE)]}
            try:
                mark = curly.get((wid, (*tuple(gpath), name)))
                tilted = None
                if isinstance(mark, dict) and len(chans) == 2:
                    # arms are straight on the display scale: the workspace's own axes have to be set first
                    for ch in chans:
                        if ch in specs and engine.transforms.get(ch) != specs[ch]:
                            engine.set_transform(ch, specs[ch])
                    try:
                        tilted = Gate(kind="quad", quadrant=mark["quadrant"], x_channel=chans[0], y_channel=chans[1], vertices=mark["vertices"],
                                      link_id=links.setdefault((wid, tuple(gpath), str(mark["vertices"])), uuid.uuid4().hex[:12]), **common)
                        engine._check_quad(tilted)
                    except ValueError:
                        tilted = None  # arms that this app cannot hold: the polygon FlowKit read stands in
                if tilted is not None:
                    gate = tilted
                elif mark is True and kind == "RectangleGate" and len(chans) == 2:
                    centre = [raw(d, d.max if d.min is None else d.min) for d in g.dimensions]
                    gate = _curly_gate(g, chans, centre, links, (wid, tuple(gpath)), common)
                elif getattr(g, "vertices", None) is not None and len(chans) == 2:
                    verts = [[raw(g.dimensions[0], v[0]), raw(g.dimensions[1], v[1])] for v in np.asarray(g.vertices, dtype=np.float64)]
                    gate = Gate(kind="polygon", x_channel=chans[0], y_channel=chans[1], vertices=verts, **common)
                elif kind == "RectangleGate" and len(chans) in (1, 2):
                    lim = [[-BIG if d.min is None else side(d, d.min, False), BIG if d.max is None else side(d, d.max, True)] for d in g.dimensions]
                    lim = [[max(a, -BIG), min(b, BIG)] for a, b in lim]
                    if len(chans) == 1:
                        gate = Gate(kind="range", x_channel=chans[0], vertices=[[lim[0][0], 0.0], [lim[0][1], 0.0]], **common)
                    else:
                        gate = Gate(kind="rect", x_channel=chans[0], y_channel=chans[1], vertices=[[lim[0][0], lim[1][0]], [lim[0][1], lim[1][1]]], **common)
                elif kind == "BooleanGate":
                    refs = [ids.get((*tuple(r["path"]), r["ref"])) for r in g.gate_refs]
                    if any(r is None for r in refs) or any(r.get("complement") for r in g.gate_refs) or g.type not in ("and", "or", "not"):
                        raise ValueError(tr("この形のブールゲートには未対応", "Boolean gates of this form are not supported"))
                    gate = Gate(kind="bool", op=g.type, operands=refs, **common)
                else:
                    raise ValueError(tr(f"{kind} には未対応", f"{kind} is not supported"))
                engine.add_gate(sample.id, gate)
            except (ValueError, KeyError) as e:
                skipped.append(tr(f"{wid}: {name}({e})", f"{wid}: {name} ({e})"))
                continue
            ids[(*tuple(gpath), name)] = gate.id
            n += 1
        done.append({"name": sample.name, "gates": n})
    for ch, spec in specs.items():
        if ch in engine.transforms and engine.transforms[ch] != spec:
            engine.set_transform(ch, spec)
    engine.unify_lineages()  # the same population of every sample is one population for the gallery and the tables
    return {"imported": done, "skipped": skipped, "unmatched": unmatched, "transforms": len(specs)}


def import_template(engine: Engine, path: str, sample_id: str, group: str | None = None) -> dict:
    """Gates of a FlowJo template (.wspt), or of a group of a workspace (.wsp), copied onto one open sample.

    A FlowJo group node keeps its gates as <Population> elements with the vertices in raw values; FlowKit's
    parse_wsp returns them as {path: {"gate", "gate_path"}}. They are taken as drawn: rectangles and polygons,
    with the axis transforms that are set here (a template carries none). Ellipses, quadrants and boolean gates
    of a group are not converted by FlowKit at this level and are reported as left out.
    Returns {"group", "gates", "skipped"}.
    """
    load_flowkit()
    from flowkit._utils import wsp_utils

    sample = engine.samples[sample_id]
    import io

    from lxml import etree

    # a FlowJo template has no <SampleList>, which FlowKit's parser expects: give it an empty one
    _, root, curly, _ = _curly_prepass(path)
    if root.find("SampleList") is None:
        etree.SubElement(root, "SampleList")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        groups = wsp_utils.parse_wsp(io.BytesIO(etree.tostring(root)))["groups"]
    with_gates = {k: v["gates"] for k, v in groups.items() if isinstance(v["gates"], dict) and v["gates"]}
    if not with_gates:
        raise ValueError(tr("このファイルのグループには、ゲートがありません", "The groups of this file have no gates"))
    if group is None:
        # a sample's own groups first, then the group with the largest tree
        mine = [g for g in sample.groups if g in with_gates]
        group = mine[0] if mine else max(with_gates, key=lambda k: len(with_gates[k]))
    elif group not in with_gates:
        raise ValueError(tr(f"グループ「{group}」にはゲートがありません", f"Group \"{group}\" has no gates"))
    ids: dict[tuple, str] = {}
    links: dict = {}
    skipped, n = [], 0
    for key, item in sorted(with_gates[group].items(), key=lambda kv: len(kv[0])):  # parents before children
        g, gpath, name = item["gate"], tuple(item["gate_path"]), key[-1]
        parent = ids.get(gpath) if len(gpath) > 1 else None
        if len(gpath) > 1 and parent is None:
            skipped.append(tr(f"{name}(親のゲートを取り込めなかったため)", f"{name} (the parent gate could not be imported)"))
            continue
        kind = type(g).__name__
        chans = [_channel(d.id) for d in getattr(g, "dimensions", [])]
        if any(not engine.has_channel(sample, c) for c in chans):
            skipped.append(tr(f"{name}(パラメータ {', '.join(chans)} がありません)", f"{name} (parameter {', '.join(chans)} not found)"))
            continue
        common = {"name": name, "parent_id": parent, "color": PALETTE[len(sample.gates) % len(PALETTE)]}
        try:
            if curly.get((group, (*gpath, name))) is True and kind == "GMLRectangleGate" and len(chans) == 2:
                centre = [float(d.max if d.min is None else d.min) for d in g.dimensions]
                gate = _curly_gate(g, chans, centre, links, (group, gpath), common)
            elif kind == "GMLPolygonGate" and len(chans) == 2:
                gate = Gate(kind="polygon", x_channel=chans[0], y_channel=chans[1], vertices=[[float(v[0]), float(v[1])] for v in g.vertices], **common)
            elif kind == "GMLRectangleGate" and len(chans) in (1, 2):
                lim = [[-BIG if d.min is None else max(float(d.min), -BIG), BIG if d.max is None else min(float(d.max), BIG)] for d in g.dimensions]
                if len(chans) == 1:
                    gate = Gate(kind="range", x_channel=chans[0], vertices=[[lim[0][0], 0.0], [lim[0][1], 0.0]], **common)
                else:
                    gate = Gate(kind="rect", x_channel=chans[0], y_channel=chans[1], vertices=[[lim[0][0], lim[1][0]], [lim[0][1], lim[1][1]]], **common)
            else:
                raise ValueError(tr(f"{kind} には未対応", f"{kind} is not supported"))
            engine.add_gate(sample.id, gate)
        except (ValueError, KeyError) as e:
            skipped.append(tr(f"{name}({e})", f"{name} ({e})"))
            continue
        ids[(*gpath, name)] = gate.id
        n += 1
    return {"group": group, "gates": n, "skipped": skipped}


def referenced_files(path: str) -> list[Path]:
    """The data files a FlowJo workspace points at, where they can be found on this computer."""
    load_flowkit()
    from flowkit._utils.wsp_utils import _uri_to_path
    from lxml import etree

    samples = etree.parse(str(path)).getroot().find("SampleList")
    uris = [el.find("DataSet").get("uri") for el in (samples if samples is not None else []) if el.find("DataSet") is not None]
    return locate_files([u for u in uris if u], path, lambda uri: Path(_uri_to_path(uri, str(path))))


def locate_files(uris: list[str], path: str, direct=None) -> list[Path]:
    """The data files a workspace names (`uris`), where they can be found on this computer.

    Tried in turn: the place the workspace names (`direct`, FlowKit's _uri_to_path for a .wsp: an absolute path,
    or one relative to the workspace); the end of that path under the folder of the workspace, longest first (a
    workspace that was made on a shared drive, or on another computer, and copied with its data folders:
    ".../FACSdata/20251106heart/a.fcs" is found as "<folder of the workspace>/20251106heart/a.fcs"); and the
    one file of that name anywhere below the folder of the workspace (not when several folders hold a file of
    that name)."""
    import os
    from urllib.parse import unquote, urlparse

    base = Path(path).resolve().parent
    below: dict[str, list[Path]] | None = None  # file name -> places below the folder of the workspace
    out, seen = [], set()
    for uri in uris:
        cands = []
        if direct is not None:
            try:
                cands.append(direct(uri))
            except ValueError:
                pass
        parts = [p for p in unquote(urlparse(uri).path or uri).replace("\\", "/").split("/") if p not in ("", ".", "..")]
        if not parts:
            continue
        cands += [base.joinpath(*parts[k:]) for k in range(max(0, len(parts) - 6), len(parts))]
        found = next((c for c in cands if c.suffix.lower() == ".fcs" and c.is_file()), None)
        if found is None:
            if below is None:
                below = {}
                for d, dirs, files in os.walk(base):
                    if len(Path(d).relative_to(base).parts) >= 4:
                        dirs[:] = []
                    for f in files:
                        if f.lower().endswith(".fcs"):
                            below.setdefault(f, []).append(Path(d) / f)
            hits = below.get(parts[-1], [])
            found = hits[0] if len(hits) == 1 else None
        if found is not None and found.resolve() not in seen:
            seen.add(found.resolve())
            out.append(found)
    return out
