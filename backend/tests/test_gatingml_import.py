"""Gating-ML 2.0 import: the compliance tests of the standard (gate definitions, data file and the expected
membership of every event, as FlowKit distributes them), documents written by this app, and gates on transformed
scales compared with FlowKit."""

import warnings
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cytowb.api import create_app
from cytowb.gatingml_import import import_gatingml, is_gatingml
from cytowb.transforms import TransformSpec

REF = Path(__file__).parents[2] / "testdata/public/flowkit_gate_ref"  # FlowKit: data/gate_ref
DATA = Path(__file__).parents[2] / "testdata/public/flowkit_8color"
needs_ref = pytest.mark.skipif(not (REF / "data1.fcs").is_file(), reason="the Gating-ML compliance test files are not downloaded")
needs_8color = pytest.mark.skipif(not (DATA / "8_color_ICS.wsp").is_file(), reason="FlowKit's public example workspace is not downloaded")
FX, FY = "TNFa FITC FLR-A", "CD107a PE FLR-A"
FILES = sorted(p.name for p in (REF / "gml").glob("*.xml")) if (REF / "gml").is_dir() else []


def _truth(name):
    path = REF / f"truth/Results_{name}.txt"
    return np.loadtxt(path, dtype=int).astype(bool) if path.is_file() else None


@needs_ref
@pytest.mark.parametrize("name", FILES)
def test_compliance_file(engine, name):
    """Every gate that is imported selects the events the standard says, except an ellipse written in raw values on
    a parameter that is shown on a log axis here (taken as a fine polygon, and the difference is reported)."""
    s = engine.add_sample(str(REF / "data1.fcs"))
    path = str(REF / "gml" / name)
    assert is_gatingml(path)
    if name == "gml_range_gate_attr_testing.xml":  # not valid Gating-ML: FlowKit refuses it
        with pytest.raises(ValueError):
            import_gatingml(engine, path, s.id)
        assert not s.gates
        return
    info = import_gatingml(engine, path, s.id)
    assert info["gates"] == len(s.gates)
    checked = 0
    for g in s.gates.values():
        truth = _truth(g.name)
        if truth is None:
            continue
        checked += 1
        diff = int(np.count_nonzero(engine.mask(s, g.id) != truth))
        if g.name in ("Ellipse1", "Not1"):
            assert diff <= 2 and (diff == 0 or any(line.startswith("Ellipse1:") for line in info["differing"])), (g.name, diff)
        elif g.name == "FSCD-FL1P":
            # 15 events have the value 6.4356699 in single precision, which is what the divider 6.43567 rounds to: they are
            # counted as at the divider here (events are held in single precision), below it by the standard
            assert diff == 15 and np.all(engine.values(s, "FL1-H")[engine.mask(s, g.id) != truth] == np.float32(6.43567))
        else:
            assert diff == 0, (g.name, g.kind, diff)
    assert checked or not s.gates or name in ("gml_ellipse2_gate.xml",)
    # what is left out is said, with the reason
    assert info["gates"] + len(info["skipped"]) >= 1


@needs_ref
def test_compliance_all_gates_counts(engine):
    """The document with every gate: what is taken, what is left out."""
    s = engine.add_sample(str(REF / "data1.fcs"))
    info = import_gatingml(engine, str(REF / "gml/gml_all_gates.xml"), s.id)
    kinds = [g.kind for g in s.gates.values()]
    assert info["gates"] == 25 and kinds.count("quad") == 4 and kinds.count("bool") >= 4
    assert info["compensation"] is None and not s.comp_enabled  # "FCS" is the first reference, and the file has no matrix: uncompensated
    left = " / ".join(info["skipped"])
    for word in ("RatRange1", "MySpill", "ParAnd2", "And3", "FSCD-SSCN-FL1N"):
        assert word in left
    assert next(g for g in s.gates.values() if g.name == "Rectangle1").y_channel == "FL1-H"


@needs_ref
def test_ellipse_on_linear_axes_is_an_ellipse(engine):
    s = engine.add_sample(str(REF / "data1.fcs"))
    for ch in ("FL3-H", "FL4-H"):
        engine.set_transform(ch, TransformSpec(kind="linear", t=10000.0))
    info = import_gatingml(engine, str(REF / "gml/gml_ellipse1_gate.xml"), s.id)
    g = next(iter(s.gates.values()))
    assert g.kind == "ellipse" and info["approximated"] == 0 and info["axes"] == []
    assert np.array_equal(engine.mask(s, g.id), _truth("Ellipse1"))


@needs_ref
def test_matrix_of_the_document_is_set(engine):
    s = engine.add_sample(str(REF / "data1.fcs"))
    info = import_gatingml(engine, str(REF / "gml/gml_matrix_poly4_gate.xml"), s.id)
    assert info["compensation"] == "MySpill" and s.comp_enabled and s.comp["detectors"] == ["FL1-H", "FL2-H", "FL3-H"]
    g = next(iter(s.gates.values()))
    assert (g.x_channel, g.y_channel) == ("FL2-H", "FL3-H")  # the dimensions name the fluorochromes PE and PerCP
    assert np.array_equal(engine.mask(s, g.id), _truth("Polygon4"))
    # an uncompensated dimension of a detector that is compensated now reads the uncompensated values
    info = import_gatingml(engine, str(REF / "gml/gml_rect1_gate.xml"), s.id)
    r = next(g for g in s.gates.values() if g.name == "Rectangle1")
    assert info["compensation"] is None and (r.x_channel, r.y_channel) == ("SSC-H", "FL1-H@raw")
    assert np.array_equal(engine.mask(s, r.id), _truth("Rectangle1"))


@needs_8color
def test_shapes_on_transformed_scales_match_flowkit(engine, tmp_path):
    """Polygons and ellipses written on logicle / arcsinh / log / flin scales: the axes are set to them and every
    event is where FlowKit has it. On hyperlog (not in this app) the gate is a fine polygon and close."""
    import flowkit as fk

    fcs = sorted((DATA / "fcs_files").glob("*.fcs"))[0]
    s = engine.add_sample(str(fcs))
    T = fk.transforms
    gs = fk.GatingStrategy()
    gs.add_transform("lgcl", T.LogicleTransform(param_t=262144, param_w=0.5, param_m=4.5, param_a=0))
    gs.add_transform("asnh", T.AsinhTransform(param_t=262144, param_m=4.0, param_a=1.0))
    gs.add_transform("lin", T.LinearTransform(param_t=262144, param_a=1000))
    gs.add_transform("hyp", T.HyperlogTransform(param_t=262144, param_w=1.0, param_m=4.5, param_a=0))
    dim = lambda ch, t: fk.Dimension(ch, compensation_ref="uncompensated", transformation_ref=t)  # noqa: E731
    gs.add_gate(fk.gates.PolygonGate("Poly", [dim(FX, "lgcl"), dim(FY, "asnh")], [[0.2, 0.3], [0.7, 0.25], [0.8, 0.8], [0.3, 0.6]]), ("root",))
    gs.add_gate(fk.gates.EllipsoidGate("Ell", [dim(FX, "lgcl"), dim(FY, "asnh")], [0.45, 0.5], [[0.02, 0.008], [0.008, 0.01]], 2.0), ("root",))
    gs.add_gate(fk.gates.EllipsoidGate("EllLin", [dim("FSC-A", "lin"), dim("SSC-A", None)], [0.4, 60000.0], [[0.01, 300.0], [300.0, 4e8]], 1.0), ("root",))
    gs.add_gate(fk.gates.PolygonGate("Hyper", [dim(FX, "hyp"), dim("FSC-A", None)], [[0.2, 2e4], [0.7, 3e4], [0.8, 2e5], [0.3, 1.5e5]]), ("root",))
    gs.add_gate(fk.gates.RectangleGate("Inner", [fk.Dimension(FY, "uncompensated", "hyp", range_min=0.3, range_max=0.6)]), ("root", "Poly"))
    out = tmp_path / "scales.xml"
    with open(out, "wb") as fh:
        fk.export_gatingml(gs, fh)
    info = import_gatingml(engine, str(out), s.id)
    assert info["gates"] == 5 and info["skipped"] == [] and info["axes"] == sorted([FX, FY])
    assert engine.spec(FX).kind == "logicle" and engine.spec(FY).kind == "asinh" and engine.spec("FSC-A").kind == "linear"
    by_name = {g.name: g for g in s.gates.values()}
    assert [by_name[n].kind for n in ("Poly", "Ell", "EllLin", "Hyper", "Inner")] == ["polygon", "ellipse", "ellipse", "polygon", "range"]
    assert not s.comp_enabled or all(g.x_channel.endswith("@raw") for g in (by_name["Poly"], by_name["Ell"]))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        res = gs.gate_sample(fk.Sample(str(fcs)))
    for name, path in (("Poly", ("root",)), ("Ell", ("root",)), ("EllLin", ("root",)), ("Inner", ("root", "Poly"))):
        theirs = np.asarray(res.get_gate_membership(name, path), dtype=bool)
        if name == "Inner":
            theirs &= np.asarray(res.get_gate_membership("Poly", ("root",)), dtype=bool)
        diff = int(np.count_nonzero(engine.mask(s, by_name[name].id) != theirs))
        # an ellipse goes through its semi-axes here: an event exactly on the outline may fall on the other side
        assert diff <= (2 if name.startswith("Ell") else 0), (name, diff)
    theirs = np.asarray(res.get_gate_membership("Hyper", ("root",)), dtype=bool)
    diff = int(np.count_nonzero(engine.mask(s, by_name["Hyper"].id) != theirs))
    assert info["approximated"] == 1 and diff <= max(5, 0.0005 * theirs.sum())
    assert (diff > 0) <= any(line.startswith("Hyper:") for line in info["differing"])


@needs_8color
def test_round_trip_of_an_exported_document(engine, tmp_path):
    """A document written by this app, read into the same data file in a new workspace with the same axes: the
    same names and the counts the export wrote. Gates on the two parameters that are on Gating-ML's own scales
    come back exactly and set those axes themselves; a polygon the export wrote for a Biex axis stays a polygon
    (a few events at most, and reported)."""
    from lxml import etree
    from test_gatingml import _setup

    from cytowb.engine import Engine
    from cytowb.gatingml import save_gatingml

    s = _setup(engine)
    mine = ("Ell +", "範囲 1", "Q1", "Q2", "Q3", "Q4", "T1", "T2", "T3", "T4", "Q1 or Q2", "Ell and Q2", "not Ell", "off the axis")
    for tag, sx, sy in (("logicle_asinh", TransformSpec(kind="logicle", t=262144, m=4.5, w=0.5, a=0), TransformSpec(kind="asinh", t=262144, m=4.5, a=0)),
                        ("biex", TransformSpec(kind="biex"), TransformSpec(kind="biex"))):
        engine.set_transform(FX, sx)
        engine.set_transform(FY, sy)
        out = tmp_path / f"{tag}.xml"
        exported = save_gatingml(engine, s.id, out)
        root = etree.parse(str(out)).getroot()
        wrote = sorted((el[0].findtext("name"), int(el[0].findtext("count"))) for el in root if el.get("{%s}id" % root.nsmap["gating"]))
        (tmp_path / tag).mkdir()
        other = Engine(cache_dir=tmp_path / tag)
        t = other.add_sample(s.data.path)
        for ch, spec in engine.transforms.items():
            if tag == "biex" or ch not in (FX, FY):  # logicle / arcsinh: the import sets the two axes itself
                other.set_transform(ch, spec)
        info = import_gatingml(other, str(out), t.id)
        assert info["gates"] == len(wrote) and info["skipped"] == [], (tag, info["skipped"])
        assert other.spec(FX) == sx and other.spec(FY) == sy
        got = sorted((g.name, other.count(t, g.id)) for g in t.gates.values())
        assert [a[0] for a in got] == [a[0] for a in wrote]
        for (name, a), (_, b) in zip(wrote, got):
            # Biex: the events beyond the top of the axis are shown at its end, on the edge of a polygon that reaches
            # past it, and are not counted in it; the import says how many
            assert abs(a - b) <= max(5, (0.005 if tag == "biex" else 0.0005) * a), (tag, name, a, b)
            assert a == b or info["differing"] or exported["differing"], (tag, name)  # either side says what it changed
        if tag == "logicle_asinh":
            # the gates themselves (a count also carries what a parent on a Biex axis changed)
            theirs = {g.name: g for g in t.gates.values() if g.kind != "bool" and g.name != "Q1"}  # "Q1" is the name of two gates
            for g in s.gates.values():
                if g.name in mine and g.name in theirs:
                    assert np.array_equal(engine._own_mask(s, g), other._own_mask(t, theirs[g.name])), g.name
        kinds = {g.name: g.kind for g in t.gates.values()}
        if tag == "logicle_asinh":
            assert kinds["Ell +"] == "ellipse" and kinds["T1"] == "polygon" and kinds["not Ell"] == "bool" and info["axes"] == sorted([FX, FY])
        assert t.comp_enabled and np.allclose(t.comp["matrix"], s.comp["matrix"])


@needs_ref
def test_a_gate_of_the_same_name_is_replaced(engine):
    """A second import puts every gate in the place of the one of the same name under the same parent: the same ids
    and counts, nothing doubled. What hangs on a replaced gate stays, and a gate with copies in another sample
    becomes this sample's own."""
    from cytowb.engine import Gate

    s = engine.add_sample(str(REF / "data1.fcs"))
    doc = str(REF / "gml/gml_all_gates.xml")
    first = import_gatingml(engine, doc, s.id)
    assert first["replaced"] == 0
    ids = list(s.gates)
    counts = {i: engine.count(s, i) for i in ids}
    rect = next(g for g in s.gates.values() if g.name == "Rectangle1")
    other = engine.add_sample(str(REF / "data1.fcs"))
    engine.add_gate(other.id, rect.model_copy(update={"id": "copy00000001"}))  # a copy of the gate in another sample (same lineage)
    assert engine._linked(s, rect)
    engine.update_gate(s.id, rect.id, vertices=[[v[0] * 0.5, v[1] * 0.5] for v in rect.vertices], color="#123456")
    s.gates[rect.id] = s.gates[rect.id].model_copy(update={"detached": False})
    child = engine.add_gate(s.id, Gate(name="child", kind="range", x_channel="FSC-H", vertices=[[0, 0], [100, 0]], parent_id=rect.id))
    assert engine.count(s, rect.id) != counts[rect.id]
    second = import_gatingml(engine, doc, s.id)
    assert second["gates"] == first["gates"] and second["replaced"] == first["gates"] and second["skipped"] == first["skipped"]
    assert list(s.gates) == [*ids, child.id] and s.gates[child.id].parent_id == rect.id
    assert {i: engine.count(s, i) for i in ids} == counts
    now = s.gates[rect.id]
    assert now.color == "#123456" and now.detached and now.lineage_id == rect.lineage_id
    assert other.gates["copy00000001"].vertices == rect.vertices  # the copy in the other sample is not touched
    # a document with one gate replaces that gate only
    third = import_gatingml(engine, str(REF / "gml/gml_rect1_gate.xml"), s.id)
    assert third["gates"] == 1 and third["replaced"] == 1 and list(s.gates) == [*ids, child.id]


@needs_ref
def test_import_through_the_api(engine):
    client = TestClient(create_app(engine))
    assert client.post("/api/wsp/import", json={"path": str(REF / "gml/gml_poly1_gate.xml")}).status_code == 400  # no sample yet
    s = engine.add_sample(str(REF / "data1.fcs"))
    r = client.post("/api/wsp/import", json={"path": str(REF / "gml/gml_poly1_gate.xml")})
    assert r.status_code == 400  # the sample to add the gates to is not named
    r = client.post("/api/wsp/import", json={"path": str(REF / "gml/gml_all_gates.xml"), "sample_id": s.id})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"] == "gatingml" and body["imported"] == [{"name": s.name, "gates": 25}] and len(body["skipped"]) == 24
    assert len(body["samples"][0]["gates"]) == 25
    r = client.post("/api/wsp/import", json={"path": str(REF / "gml/gml_all_gates.xml"), "sample_id": s.id})
    assert r.json()["replaced"] == 25 and len(r.json()["samples"][0]["gates"]) == 25  # the same names: replaced, not doubled
    assert client.post("/api/undo").status_code == 200 and len(s.gates) == 25
    assert client.post("/api/undo").status_code == 200 and not s.gates
    # a document of which nothing can be taken changes nothing
    before = engine.snapshot()
    r = client.post("/api/wsp/import", json={"path": str(REF / "gml/gml_ratio_range1_gate.xml"), "sample_id": s.id})
    assert r.status_code == 400 and "RatRange1" in r.json()["detail"] and engine.snapshot() == before
    r = client.post("/api/wsp/import", json={"path": str(REF / "gml/gml_range_gate_attr_testing.xml"), "sample_id": s.id})
    assert r.status_code == 400 and engine.snapshot() == before
