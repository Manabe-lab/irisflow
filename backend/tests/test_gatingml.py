"""Gating-ML 2.0 export: valid against the schema, and FlowKit counts the same events with the written file."""

import warnings
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cytowb.api import create_app
from cytowb.engine import Gate
from cytowb.transforms import TransformSpec, from_display

DATA = Path(__file__).parents[2] / "testdata/public/flowkit_8color"
pytestmark = pytest.mark.skipif(not (DATA / "8_color_ICS.wsp").is_file(), reason="FlowKit's public example workspace is not downloaded")
FX, FY = "TNFa FITC FLR-A", "CD107a PE FLR-A"


def _read(path, fcs):
    """({id: (name, count the app wrote)}, {id: count in FlowKit}, the element names in the document)."""
    import flowkit as fk
    from lxml import etree

    doc = etree.parse(str(path))
    schema = etree.XMLSchema(etree.parse(str(Path(fk.__file__).parent / "_resources/Gating-ML.v2.0.xsd")))
    assert schema.validate(doc), [str(e) for e in schema.error_log][:5]
    root = doc.getroot()
    gid = "{%s}id" % root.nsmap["gating"]
    ours = {el.get(gid): (el[0].findtext("name"), int(el[0].findtext("count"))) for el in root if el.get(gid)}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        report = fk.parse_gating_xml(str(path)).gate_sample(fk.Sample(str(fcs))).report.reset_index()
    theirs = {r["gate_name"]: int(r["count"]) for _, r in report.iterrows()}
    return ours, theirs, [etree.QName(el).localname for el in root]


def _setup(engine):
    from cytowb.wsp import import_wsp

    engine.add_sample(str(sorted((DATA / "fcs_files").glob("*.fcs"))[0]))
    import_wsp(engine, str(DATA / "8_color_ICS.wsp"))
    s = next(iter(engine.samples.values()))
    root = s.children(None)[0]
    raw = lambda d: [[float(from_display(engine.spec(FX), np.array([p[0]]))[0]), float(from_display(engine.spec(FY), np.array([p[1]]))[0])] for p in d]  # noqa: E731
    add = lambda **kw: engine.add_gate(s.id, Gate(parent_id=kw.pop("parent", root.id), **kw))  # noqa: E731
    ell = add(name="Ell +", kind="ellipse", x_channel=FX, y_channel=FY, vertices=raw([[0.4, 0.4], [0.6, 0.45], [0.38, 0.5]]))
    add(name="範囲 1", kind="range", x_channel=FX, vertices=[[raw([[0.3, 0]])[0][0], 0], [raw([[0.6, 0]])[0][0], 0]])
    quads = [add(name=f"Q{q}", kind="quad", x_channel=FX, y_channel=FY, vertices=raw([[0.45, 0.4]]), quadrant=q, link_id="L") for q in (1, 2, 3, 4)]
    for q in (1, 2, 3, 4):
        add(name=f"T{q}", kind="quad", x_channel=FX, y_channel=FY, vertices=raw([[0.45, 0.4], [0.9, 0.45], [0.5, 0.9], [0.05, 0.38], [0.42, 0.05]]), quadrant=q, link_id="M")
    either = add(name="Q1 or Q2", kind="bool", op="or", operands=[quads[0].id, quads[1].id])
    add(name="Ell and Q2", kind="bool", op="and", operands=[ell.id, quads[1].id])
    add(name="not Ell", kind="bool", op="not", operands=[ell.id])
    add(name="Q1", parent=either.id, kind="range", x_channel=FY, vertices=[[raw([[0, 0.3]])[0][1], 0], [raw([[0, 0.7]])[0][1], 0]])  # a name used twice
    add(name="off the axis", kind="polygon", x_channel=FX, y_channel=FY, vertices=[[-1e5, -1e5], [5e5, -50], [6e5, 7e5], [300, 400]])
    curly = add(name="curly", kind="quad", curly=True, x_channel=FX, y_channel=FY, vertices=raw([[0.45, 0.4]]), quadrant=2, link_id="C")
    add(name="below curly", parent=curly.id, kind="range", x_channel=FX, vertices=[[0, 0], [1000, 0]])
    return s


def test_gatingml_on_gatingml_axes_is_exact(engine, tmp_path):
    """Axes Gating-ML has (logicle, arcsinh, log) and linear ones: every gate counts the same events in FlowKit."""
    from cytowb.gatingml import save_gatingml

    s = _setup(engine)
    for tag, sx, sy in (("imported", None, None),
                        ("logicle_asinh", TransformSpec(kind="logicle", t=262144, m=4.5, w=0.5, a=0), TransformSpec(kind="asinh", t=262144, m=4.5, a=0)),
                        ("linear_logicle", TransformSpec(kind="linear", t=262144), TransformSpec(kind="logicle", t=262144, m=4.5, w=0.5, a=0))):
        if sx is not None:
            engine.set_transform(FX, sx)
            engine.set_transform(FY, sy)
        out = tmp_path / f"{tag}.xml"
        info = save_gatingml(engine, s.id, out)
        assert info["gates"] == 29 and info["approximated"] == 0 and info["differing"] == [], (tag, info)
        assert len(info["skipped"]) == 1 and "curly" in info["skipped"][0] and "1" in info["skipped"][0]  # with the gate under it
        ours, theirs, tags = _read(out, s.data.path)
        assert len(ours) == 29 and set(ours) == set(theirs)
        assert {gid: c for gid, (_, c) in ours.items()} == theirs, tag
        assert all(engine.count(s, g.id) == dict(ours.values())[g.name] for g in s.gates.values() if g.name in ("Ell +", "範囲 1", "not Ell"))
        assert tags.count("EllipsoidGate") == 1 and tags.count("BooleanGate") == 3 and tags.count("spectrumMatrix") == 1
        # ids are XML names, unique in the document; the names themselves are kept
        assert ours["Ell__"][0] == "Ell +" and ours["範囲_1"][0] == "範囲 1" and ours["Q1"][0] == ours["Q1_2"][0] == "Q1"
        assert info["renamed"] == sum(gid != name for gid, (name, _) in ours.items())


def test_gatingml_on_a_log_axis_reports_events_with_no_place(engine, tmp_path):
    """Tilted quadrants on a log axis: an event at or below zero is in none of the written polygons, and that is said."""
    from cytowb.gatingml import save_gatingml

    s = _setup(engine)
    engine.set_transform(FX, TransformSpec(kind="log", t=262144, m=4.5))
    engine.set_transform(FY, TransformSpec(kind="linear", t=262144))
    info = save_gatingml(engine, s.id, tmp_path / "log.xml")
    ours, theirs, _ = _read(tmp_path / "log.xml", s.data.path)
    off = {gid: abs(c - theirs[gid]) for gid, (_, c) in ours.items() if c != theirs[gid]}
    assert list(off) == ["T4"] and len(info["differing"]) == 1 and str(off["T4"]) in info["differing"][0]


def test_gatingml_on_biex_axes_is_a_close_polygon(engine, tmp_path):
    """Biex is not in Gating-ML: polygons, ellipses and tilted quadrants are written as raw-value polygons. The
    counts in FlowKit differ by a few events at most, and by exactly as many as the export itself reports."""
    from cytowb.gatingml import save_gatingml

    s = _setup(engine)
    for tag, sy in (("biex", TransformSpec(kind="biex")), ("biex_logicle", TransformSpec(kind="logicle", t=262144, m=4.5, w=0.5, a=0))):
        engine.set_transform(FX, TransformSpec(kind="biex"))
        engine.set_transform(FY, sy)
        info = save_gatingml(engine, s.id, tmp_path / f"{tag}.xml")
        assert info["approximated"] == 6  # the ellipse, the four tilted quadrants, the polygon
        ours, theirs, tags = _read(tmp_path / f"{tag}.xml", s.data.path)
        assert "EllipsoidGate" not in tags
        names = {name: gid for gid, (name, _) in ours.items() if gid != "Q1_2"}
        reported = {line.split(":")[0]: line for line in info["differing"]}
        for name in ("Ell +", "T1", "T2", "T3", "T4", "off the axis"):
            mine, other = ours[names[name]][1], theirs[names[name]]
            assert abs(mine - other) <= max(5, 0.0005 * mine), (tag, name, mine, other)
            assert (mine != other) <= (name in reported), (tag, name)
        exact = [gid for gid, (name, _) in ours.items() if name not in ("Ell +", "T1", "T2", "T3", "T4", "off the axis", "not Ell", "Ell and Q2")]
        assert all(ours[g][1] == theirs[g] for g in exact)


def test_gatingml_through_the_api(engine, tmp_path):
    s = _setup(engine)
    client = TestClient(create_app(engine))
    assert client.post("/api/flowjo/save", json={"path": str(tmp_path / "g.xml")}).status_code == 400  # no sample named
    r = client.post("/api/flowjo/save", json={"path": str(tmp_path / "g.xml"), "sample_id": s.id})
    assert r.status_code == 200, r.text
    assert r.json()["gates"] == 29 and (tmp_path / "g.xml").read_bytes().startswith(b"<?xml")
    d = client.get("/api/workspace/download", params={"format": "xml", "sample_id": s.id})
    assert d.status_code == 200 and b"Gating-ML" in d.content and "_gatingml_" in d.headers["Content-Disposition"]
    assert "approximated" in d.headers["X-Irisflow-Info"]
    # a sample whose only gates cannot be written
    for g in [g for g in s.gates.values() if g.parent_id is None]:
        engine.delete_gate(s.id, g.id)
    engine.add_gate(s.id, Gate(name="curly", kind="quad", curly=True, x_channel=FX, y_channel=FY, vertices=[[100.0, 100.0]], quadrant=2, link_id="C"))
    assert client.post("/api/flowjo/save", json={"path": str(tmp_path / "none.xml"), "sample_id": s.id}).status_code == 400
