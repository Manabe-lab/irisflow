"""FlowJo .wsp import, checked gate by gate against FlowKit's own analysis of the same workspace."""

import warnings
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from cytowb.api import create_app
from cytowb.engine import Engine

DATA = Path(__file__).parents[2] / "testdata/public/flowkit_8color"
pytestmark = pytest.mark.skipif(not (DATA / "8_color_ICS_with_ellipse.wsp").is_file(), reason="FlowKit's public example workspace is not downloaded")


def paths(sample):
    out = {}
    for g in sample.gates.values():
        p, cur = [], g
        while cur is not None:
            p.append(cur.name)
            cur = sample.gates.get(cur.parent_id)
        out[tuple(reversed(p))] = g
    return out


@pytest.mark.parametrize("name,gates", [("8_color_ICS_with_ellipse.wsp", 15), ("8_color_ICS_boolean_gate_testing.wsp", 20)])
def test_import_matches_flowkit(tmp_path, name, gates):
    import flowkit as fk

    files = sorted(str(p) for p in (DATA / "fcs_files").glob("*.fcs"))[:2]
    engine = Engine(cache_dir=tmp_path)
    for f in files:
        engine.add_sample(f)
    client = TestClient(create_app(engine))
    r = client.post("/api/wsp/import", json={"path": str(DATA / name)})
    assert r.status_code == 200, r.text
    j = r.json()
    # the third file of the workspace lies below its folder: it is opened as well
    assert len(j["opened"]) == 1 and [s["gates"] for s in j["imported"]] == [gates] * 3 and j["skipped"] == [] and j["unmatched"] == []
    files = [s.data.path for s in engine.samples.values()]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ws = fk.Workspace(str(DATA / name), fcs_samples=files)
        for s in engine.samples.values():
            assert s.comp_enabled and len(s.comp["detectors"]) == 8
            ws.analyze_samples(sample_id=s.name)
            ours = paths(s)
            report = ws.get_gating_results(s.name).report
            assert len(report) == gates
            for _, row in report.iterrows():
                g = ours[(*row["gate_path"][1:], row["gate_name"])]
                assert engine.count(s, g.id) == row["count"], row["gate_name"]
    kinds = {g.kind for s in engine.samples.values() for g in s.gates.values()}
    assert {"rect", "polygon"} <= kinds and ("bool" in kinds) == ("boolean" in name)
    assert engine.transforms["CD3 APC-H7 FLR-A"].kind == "logicle" and engine.transforms["FSC-A"].kind == "linear"
    client.post("/api/undo")
    assert all(not s.gates for s in engine.samples.values())


def test_import_needs_open_samples(tmp_path):
    import shutil

    client = TestClient(create_app(Engine(cache_dir=tmp_path)))
    alone = shutil.copy(DATA / "8_color_ICS.wsp", tmp_path / "alone.wsp")  # none of its data files is near it
    r = client.post("/api/wsp/import", json={"path": str(alone)})
    assert r.status_code == 400
    # the message says what is missing and what to do about it
    assert "3 個が見つかりません" in r.json()["detail"] and "ep11_101_files" in r.json()["detail"] and "開く / 追加" in r.json()["detail"]
    assert all(f.name in r.json()["detail"] for f in (DATA / "fcs_files").glob("*.fcs"))  # every missing file by name
    one = sorted((DATA / "fcs_files").glob("*.fcs"))[0]
    client.post("/api/samples", json={"path": str(one)})
    part = client.post("/api/wsp/import", json={"path": str(alone)}).json()
    assert len(part["imported"]) == 1 and len(part["absent"]) == 2 and "2 個が見つかりません" in part["hint"]
    assert one.name not in part["hint"].split("(.wsp に書かれた場所の例")[0]
    assert client.post("/api/wsp/import", json={"path": str(DATA / "nope.wsp")}).status_code == 404


COVID = Path(__file__).parents[2] / "testdata/public/covid_p8_frdr"


@pytest.mark.skipif(not (COVID / "wsp_covid_19/p8").is_dir(), reason="the public COVID-19 panel (FRDR doi 10.20383/103.01678) is not downloaded")
def test_sides_on_a_biex_axis_end_are_open(tmp_path):
    """FlowJo pins off-scale events to the axis end: a rectangle side on the end takes them in (counts as FlowJo
    stored them), and polygon vertices stay finite so that a later change of the axis does not move them."""
    import xml.etree.ElementTree as ET

    from cytowb.wsp import BIG, import_wsp

    engine = Engine(cache_dir=tmp_path)
    fcs = next((COVID / "fcs").glob("20200420p8_p070n01*.fcs"))  # its Non_PMN polygon has a vertex on the axis end
    s = engine.add_sample(str(fcs))
    stored = {}
    for w in sorted((COVID / "wsp_covid_19/p8").glob("*.wsp")):
        if import_wsp(engine, str(w))["imported"]:
            for node in ET.parse(w).iter("SampleNode"):
                if node.get("name") == s.name:
                    stored = {p.get("name"): int(p.get("count")) for p in node.iter("Population")}
            break
    gates = {g.name: g for g in s.gates.values()}
    live = next(g for n, g in gates.items() if n.startswith("Live"))
    assert any(abs(c) >= BIG for v in live.vertices for c in v)  # drawn to the axis end
    assert abs(engine.count(s, live.id) - stored[live.name]) <= 0.005 * stored[live.name]
    polygons = [g for g in gates.values() if g.kind == "polygon"]
    assert all(abs(c) < 1e9 for g in polygons for v in g.vertices for c in v)
    assert min(v[0] for v in engine.vertices_display(gates["Non_PMN_08"])) == 0.0
    close = [abs(engine.count(s, g.id) - stored[n]) <= max(0.02 * stored[n], 5) for n, g in gates.items() if n in stored]
    assert sum(close) >= 0.9 * len(close)


def _fk_counts(wsp_path, files):
    """{(sample, path, name): count} as FlowKit gates the samples with a workspace file."""
    import warnings

    import flowkit as fk

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ws = fk.Workspace(str(wsp_path), fcs_samples=[str(f) for f in files])
        ws.analyze_samples(use_mp=False)
        out = {}
        for sid in ws.get_sample_ids():
            for _, r in ws.get_gating_results(sid).report.reset_index().iterrows():
                out[(sid, tuple(r["gate_path"]), r["gate_name"])] = int(r["count"])
    return out


def test_wsp_export_gives_the_same_counts_in_flowkit(engine, tmp_path):
    """Written workspace, read by FlowKit: every gate that can be written counts the same events there."""
    import numpy as np

    from cytowb.engine import Gate
    from cytowb.transforms import from_display
    from cytowb.wsp import import_wsp
    from cytowb.wsp_export import save_wsp

    files = sorted((DATA / "fcs_files").glob("*.fcs"))
    for f in files:
        engine.add_sample(str(f))
    assert len(import_wsp(engine, str(DATA / "8_color_ICS.wsp"))["imported"]) == 3
    s0 = next(iter(engine.samples.values()))
    root = s0.children(None)[0]
    fx, fy = "TNFa FITC FLR-A", "CD107a PE FLR-A"
    raw = lambda d: [[float(from_display(engine.spec(fx), np.array([p[0]]))[0]), float(from_display(engine.spec(fy), np.array([p[1]]))[0])] for p in d]  # noqa: E731
    ell = engine.add_gate(s0.id, Gate(parent_id=root.id, name="Ell", kind="ellipse", x_channel=fx, y_channel=fy, vertices=raw([[0.4, 0.4], [0.6, 0.45], [0.38, 0.5]])))
    engine.add_gate(s0.id, Gate(parent_id=root.id, name="Rng", kind="range", x_channel=fx, vertices=[[raw([[0.3, 0]])[0][0], 0], [raw([[0.6, 0]])[0][0], 0]]))
    quads = [engine.add_gate(s0.id, Gate(parent_id=root.id, name=f"Q{q}", kind="quad", x_channel=fx, y_channel=fy, vertices=raw([[0.45, 0.4]]), quadrant=q, link_id="L")) for q in (1, 2, 3, 4)]
    a, b = quads[0], quads[1]
    either = engine.add_gate(s0.id, Gate(parent_id=root.id, name="Q1 or Q2", kind="bool", op="or", operands=[a.id, b.id]))
    engine.add_gate(s0.id, Gate(parent_id=root.id, name="Ell and Q2", kind="bool", op="and", operands=[ell.id, b.id]))
    engine.add_gate(s0.id, Gate(parent_id=root.id, name="not Ell", kind="bool", op="not", operands=[ell.id]))
    engine.add_gate(s0.id, Gate(parent_id=root.id, name="not Q1", kind="bool", op="not", operands=[a.id]))
    # a gate below a boolean gate
    engine.add_gate(s0.id, Gate(parent_id=either.id, name="Rng2", kind="range", x_channel=fy, vertices=[[raw([[0, 0.3]])[0][1], 0], [raw([[0, 0.7]])[0][1], 0]]))

    info = save_wsp(engine, tmp_path / "out.wsp")
    assert info["samples"] == 3 and info["axes"] == []
    assert info["skipped"] == []
    text = (tmp_path / "out.wsp").read_text()
    assert text.count("<OrNode") == 1 and text.count("<AndNode") == 1 and text.count("<NotNode") == 2 and text.count("<gating:EllipsoidGate") == 2
    counts = _fk_counts(tmp_path / "out.wsp", files)
    compared = 0
    for s in engine.samples.values():
        def walk(pid, path):
            nonlocal compared
            for g in s.children(pid):
                mine, theirs = engine.count(s, g.id), counts[(s.name, path, g.name)]
                if "Ell" in g.name:  # FlowKit reads a FlowJo ellipse as a polygon of 128 points inside it
                    assert abs(mine - theirs) <= 0.003 * max(mine, 1000), (g.name, mine, theirs)
                else:
                    assert mine == theirs, (s.name, g.name, g.kind)
                compared += 1
                walk(g.id, (*path, g.name))
        walk(None, ("root",))
    assert compared == 14 * 3 + 6 + 5
    assert sum(engine.count(s0, q.id) for q in quads) == engine.count(s0, root.id)


def test_flowjo_template_and_acs_round_trip(engine, tmp_path):
    """.wspt: the gates of one sample come back on another. .acs: data and workspace in one file, opened again."""
    import zipfile

    from cytowb.wsp import import_wsp

    files = sorted((DATA / "fcs_files").glob("*.fcs"))
    client = TestClient(create_app(engine))
    ids = [client.post("/api/samples", json={"path": str(f)}).json()["added"][0]["id"] for f in files]
    import_wsp(engine, str(DATA / "8_color_ICS.wsp"))
    want = {s.id: sorted(engine.count(s, g.id) for g in s.gates.values()) for s in engine.samples.values()}

    assert client.post("/api/flowjo/save", json={"path": str(tmp_path / "x.txt")}).status_code == 400
    t = client.post("/api/flowjo/save", json={"path": str(tmp_path / "t.wspt"), "sample_id": ids[0]}).json()
    assert t["gates"] == 14 and t["skipped"] == []
    assert "<SampleList" not in open(t["path"]).read()  # a FlowJo template has no sample list
    for g in list(engine.samples[ids[1]].gates.values()):
        if g.parent_id is None:
            client.delete(f"/api/samples/{ids[1]}/gates/{g.id}")
    assert engine.samples[ids[1]].gates == {}
    back = client.post("/api/wsp/template", json={"path": t["path"], "sample_id": ids[1]}).json()
    assert back["gates"] == 14 and back["skipped"] == []
    # the template holds sample 1's gates: on sample 2 they are sample 1's shapes, so compare with those applied by hand
    s1, s2 = engine.samples[ids[0]], engine.samples[ids[1]]
    assert sorted(g.name for g in s2.gates.values()) == sorted(g.name for g in s1.gates.values())
    # a group of a real FlowJo workspace works as a template too
    for g in list(s2.gates.values()):
        if g.parent_id is None:
            client.delete(f"/api/samples/{ids[1]}/gates/{g.id}")
    real = client.post("/api/wsp/template", json={"path": str(DATA / "8_color_ICS.wsp"), "sample_id": ids[1]}).json()
    assert real["gates"] >= 11 and real["group"] in ("DEN", "GEN", "G69")

    for s in engine.samples.values():
        s.gates.clear()
        s._masks.clear()
    import_wsp(engine, str(DATA / "8_color_ICS.wsp"))
    acs = client.post("/api/flowjo/save", json={"path": str(tmp_path / "all.acs")}).json()
    assert acs["samples"] == 3 and acs["gates"] == 42
    with zipfile.ZipFile(acs["path"]) as z:
        names = z.namelist()
        toc = z.read("ToC.xml").decode()
    assert names[:2] == ["all.wsp", "ToC.xml"] and sum(n.endswith(".fcs") for n in names) == 3  # as FlowJo lays it out
    assert toc.count("toc:file") == 4 and "application/flowJo-wsp+xml" in toc and "http://www.isac-net.org/std/ACS/1.0/toc/" in toc
    client.post("/api/workspace/close", json={})
    opened = client.post("/api/workspace/bundle/open", json={"path": acs["path"]}).json()
    assert len(opened["samples"]) == 3 and opened["flowjo"]["gates"] == 42 and opened["flowjo"]["skipped"] == []
    got = sorted(sorted(g["count"] for g in s["gates"]) for s in opened["samples"])
    assert got == sorted(want.values())


REAL = Path(__file__).parents[2] / "testdata/public/flowjo_formats"


@pytest.mark.skipif(not (REAL / "fig-5b_sfig-33a.acs").is_file(), reason="the public FlowJo files (Zenodo 12826667, 14865366, 11068085; CC BY 4.0) are not downloaded")
def test_files_written_by_flowjo_itself(engine, tmp_path):
    """An ACS and two templates that FlowJo wrote (public data): opened, and gated as FlowKit gates them."""
    import shutil
    import zipfile

    acs = shutil.copy(REAL / "fig-5b_sfig-33a.acs", tmp_path / "real.acs")
    client = TestClient(create_app(engine))
    opened = client.post("/api/workspace/bundle/open", json={"path": str(acs)}).json()
    assert len(opened["samples"]) == 8 and opened["flowjo"]["samples"] == 8 and opened["flowjo"]["gates"] > 0
    with zipfile.ZipFile(acs) as z:
        z.extractall(tmp_path / "x")
    wsp = next((tmp_path / "x").glob("*.wsp"))
    counts = _fk_counts(wsp, sorted((tmp_path / "x").glob("*.fcs")))
    left = {s.split(":")[1].strip().split("(")[0] for s in opened["flowjo"]["skipped"]}
    compared = 0
    for s in engine.samples.values():
        for path, g in paths(s).items():
            assert engine.count(s, g.id) == counts[(s.name, ("root", *path[:-1]), path[-1])], (s.name, path)
            compared += 1
    assert compared == opened["flowjo"]["gates"] and compared + len(left) > 0

    sid = opened["samples"][0]["id"]
    for name in ("16-May-2022temp.wspt", "template different cal+ cells gating.wspt"):
        r = client.post("/api/wsp/template", json={"path": str(REAL / name), "sample_id": sid})
        assert r.status_code == 200, r.text
        assert r.json()["gates"] + len(r.json()["skipped"]) > 0


def test_wsp_opened_first_brings_its_data_files(engine, tmp_path):
    """A .wsp opened before any FCS: the files it points at are opened, here found next to the workspace."""
    import shutil

    for f in sorted((DATA / "fcs_files").glob("*.fcs"))[:2]:
        shutil.copy(f, tmp_path / f.name)
    wsp = shutil.copy(DATA / "8_color_ICS.wsp", tmp_path / "w.wsp")  # its own paths (V:/flowkit/...) do not exist here
    client = TestClient(create_app(engine))
    r = client.post("/api/wsp/import", json={"path": str(wsp)}).json()
    assert len(r["opened"]) == 2 and len(r["samples"]) == 2 and [s["gates"] for s in r["imported"]] == [14, 14]
    again = client.post("/api/wsp/import", json={"path": str(wsp)}).json()
    assert again["opened"] == [] and len(again["samples"]) == 2
    client.post("/api/workspace/close", json={})
    lonely = shutil.copy(DATA / "8_color_ICS.wsp", tmp_path / "sub.wsp")
    (tmp_path / "elsewhere").mkdir()
    lonely = shutil.move(lonely, tmp_path / "elsewhere" / "sub.wsp")
    assert client.post("/api/wsp/import", json={"path": str(lonely)}).status_code == 400


def test_wsp_copied_with_its_data_folders(engine, tmp_path):
    """A workspace made on a shared drive and copied with its data folder: the files are found under the end
    of the path the workspace names; files of the same name in another folder are not mixed up."""
    import shutil

    files = sorted((DATA / "fcs_files").glob("*.fcs"))[:2]
    (tmp_path / "ep11_101_files").mkdir()  # the workspace says file:/V:/flowkit/ep11_101_files/<name>
    (tmp_path / "other").mkdir()
    for f in files:
        shutil.copy(f, tmp_path / "ep11_101_files" / f.name)
        shutil.copy(f, tmp_path / "other" / f.name)
    wsp = shutil.copy(DATA / "8_color_ICS.wsp", tmp_path / "w.wsp")
    client = TestClient(create_app(engine))
    r = client.post("/api/wsp/import", json={"path": str(wsp)}).json()
    assert len(r["opened"]) == 2 and all("ep11_101_files" in s["path"] for s in r["samples"])
    client.post("/api/workspace/close", json={})
    (tmp_path / "empty.wsp").write_text("")
    assert client.post("/api/wsp/import", json={"path": str(tmp_path / "empty.wsp")}).status_code == 400
    (tmp_path / "none.wsp").write_text("<Workspace><Groups/><SampleList/></Workspace>")
    assert "サンプルが 1 つも" in client.post("/api/wsp/import", json={"path": str(tmp_path / "none.wsp")}).json()["detail"]


def test_tilted_and_curly_quadrants_are_written(engine, tmp_path):
    """Tilted quadrants go out as four polygons (same counts in FlowKit), curly ones as FlowJo's CurlyQuad
    (FlowKit does not read that element: the file is read back here and gives the same counts)."""
    import warnings

    import flowkit as fk
    import numpy as np

    from cytowb.engine import Engine, Gate
    from cytowb.transforms import from_display
    from cytowb.wsp import _curly_prepass, import_wsp
    from cytowb.wsp_export import save_wsp

    files = sorted((DATA / "fcs_files").glob("*.fcs"))
    for f in files:
        engine.add_sample(str(f))
    assert len(import_wsp(engine, str(DATA / "8_color_ICS.wsp"))["imported"]) == 3
    s0 = next(iter(engine.samples.values()))
    root = s0.children(None)[0]
    fx, fy = "TNFa FITC FLR-A", "CD107a PE FLR-A"
    raw = lambda d: [[float(from_display(engine.spec(fx), np.array([p[0]]))[0]), float(from_display(engine.spec(fy), np.array([p[1]]))[0])] for p in d]  # noqa: E731
    centre, arms = raw([[0.45, 0.4]])[0], raw([[0.8, 0.47], [0.52, 0.9], [0.1, 0.33], [0.41, 0.05]])
    tilted = engine.add_quadrants(s0.id, fx, fy, centre, root.id, ["T1", "T2", "T3", "T4"], arms=arms)
    curly = engine.add_quadrants(s0.id, fx, fy, raw([[0.4, 0.42]])[0], root.id, ["C1", "C2", "C3", "C4"], curly=True)
    engine.add_gate(s0.id, Gate(parent_id=curly[1].id, name="below C2", kind="range", x_channel=fy, vertices=[[raw([[0, 0.5]])[0][1], 0], [raw([[0, 0.9]])[0][1], 0]]))
    engine.add_gate(s0.id, Gate(parent_id=root.id, name="T1 or C3", kind="bool", op="or", operands=[tilted[0].id, curly[2].id]))
    for quads in (tilted, curly):
        assert sum(engine.count(s0, q.id) for q in quads) == engine.count(s0, root.id)
        assert min(engine.count(s0, q.id) for q in quads) > 0

    out = tmp_path / "out.wsp"
    info = save_wsp(engine, out)
    assert info["skipped"] == []
    text = out.read_text()
    assert text.count("<gating:CurlyQuad") == 4
    # the form FlowJo writes: one "max" or "min" for each of the two parameters, nothing else
    from lxml import etree

    for el in etree.fromstring(out.read_bytes()).iter("{*}CurlyQuad"):
        dims = el.findall("{*}dimension")
        assert len(dims) == 2 and all(len([k for k in d.attrib if k.endswith("}min") or k.endswith("}max")]) == 1 for d in dims)

    # FlowKit, on the file with the CurlyQuad elements renamed to rectangles: everything but the curly quadrants
    source, _, found, _ = _curly_prepass(str(out))
    assert sum(v is True for v in found.values()) == 4
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ws = fk.Workspace(source, fcs_samples=[str(f) for f in files])
        ws.analyze_samples(use_mp=False)
        rep = ws.get_gating_results(s0.name).report.reset_index()
    theirs = {(tuple(r["gate_path"]), r["gate_name"]): int(r["count"]) for _, r in rep.iterrows()}
    for q in tilted:
        assert engine.count(s0, q.id) == theirs[(("root", root.name), q.name)], q.name

    # read back here
    again = Engine()
    for f in files:
        again.add_sample(str(f))
    res = import_wsp(again, str(out))
    assert res["skipped"] == []
    t0 = next(s for s in again.samples.values() if s.name == s0.name)
    mine = {g.name: engine.count(s0, g.id) for g in s0.gates.values()}
    back = {g.name: again.count(t0, g.id) for g in t0.gates.values()}
    assert back == mine
    cq = [g for g in t0.gates.values() if g.name in ("C1", "C2", "C3", "C4")]
    assert all(g.kind == "quad" and g.curly for g in cq) and len({g.link_id for g in cq}) == 1
    assert sorted(g.quadrant for g in cq) == [1, 2, 3, 4] and all(g.name == f"C{g.quadrant}" for g in cq)
    tq = [g for g in t0.gates.values() if g.name in ("T1", "T2", "T3", "T4")]
    assert text.count('quadId="0"') == text.count('quadId="3"') == 1
    assert all(g.kind == "quad" and len(g.vertices) == 5 and g.name == f"T{g.quadrant}" for g in tq) and len({g.link_id for g in tq}) == 1


def test_a_flowjo_workspace_with_curly_quadrants_is_read(engine):
    """A workspace written by FlowJo 10.10 that holds Curly Quads (FlowKit alone stops on it)."""
    import warnings

    from flowkit._utils import wsp_utils

    from cytowb.wsp import _curly_prepass

    path = DATA.parent / "flowjo_formats" / "allotropy" / "flowjo_example_2.wsp"
    if not path.exists():
        pytest.skip("public FlowJo file not downloaded")
    source, _, found, _ = _curly_prepass(str(path))
    curly = [k for k, v in found.items() if v is True]
    tilted = {k: v for k, v in found.items() if v is not True}
    assert len(curly) >= 4 and len(curly) % 4 == 0 and len(tilted) >= 4 and len(tilted) % 4 == 0
    # FlowJo's own names of the populations say which quadrant each is
    for (_, gpath), v in tilted.items():
        assert gpath[-1].startswith(f"Q{v['quadrant']}:")
        (cx, cy), px, py, mx, my = v["vertices"]
        assert px[0] > cx > mx[0] and py[1] > cy > my[1]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        parsed = wsp_utils.parse_wsp(source)["samples"]
    # every Curly Quad population is in the tree FlowKit built, as a rectangle with two open sides
    for owner, gpath in curly:
        if owner not in parsed:
            continue  # the copy in the group node
        g = parsed[owner]["gating_strategy"].get_gate(gpath[-1], gate_path=gpath[:-1])
        assert [(d.min is None) != (d.max is None) for d in g.dimensions] == [True, True]


def test_statistics_are_written_to_the_workspace(engine, tmp_path):
    """Statistic nodes of a population become <Statistic> elements FlowJo-style; FlowKit still reads the file."""
    from lxml import etree

    from cytowb.engine import StatNode
    from cytowb.wsp import import_wsp
    from cytowb.wsp_export import save_wsp

    files = sorted((DATA / "fcs_files").glob("*.fcs"))
    for f in files:
        engine.add_sample(str(f))
    import_wsp(engine, str(DATA / "8_color_ICS.wsp"))
    s0 = next(iter(engine.samples.values()))
    top = s0.children(None)[0]
    child = s0.children(top.id)[0]
    ch = "TNFa FITC FLR-A"
    engine.update_gate(s0.id, child.id, stat_nodes=[StatNode(**n) for n in (
        {"stat": "median", "channel": ch}, {"stat": "geomean", "channel": ch}, {"stat": "robust_cv", "channel": ch},
        {"stat": "mode", "channel": ch}, {"stat": "count"}, {"stat": "freq_parent"}, {"stat": "freq_total"},
        {"stat": "freq_of", "of": top.lineage_id})])
    child = s0.gates[child.id]
    info = save_wsp(engine, tmp_path / "stats.wsp")
    assert len(info["skipped"]) == 1 and "Mode" in info["skipped"][0]  # the only one left out, and said so
    root = etree.parse(str(tmp_path / "stats.wsp")).getroot()
    pop = next(p for p in root.iter("Population") if p.get("name") == child.name and p.find("Subpopulations") is not None and p.find("Subpopulations").find("Statistic") is not None)
    sub = list(pop.find("Subpopulations"))
    stats = [e for e in sub if e.tag == "Statistic"]
    assert [e.tag for e in sub[:len(stats)]] == ["Statistic"] * 7  # before the populations below, as FlowJo writes them
    assert [e.get("name") for e in stats] == ["Median", "Geometric Mean", "Robust CV", "Count", "fj.stat.freqofparent", "fj.stat.freqoftotal", "fj.stat.freqof"]
    dim = ("Comp-" if s0.comp_enabled and ch in s0.comp["detectors"] else "") + ch
    assert [e.get("id") for e in stats] == [dim, dim, dim, None, None, None, None]
    assert stats[6].get("ancestor") == top.name and all(e.get("ancestor") == "" for e in stats[:6])
    for e, node in zip(stats, [n for n in child.stat_nodes if n.stat != "mode"]):
        assert float(e.get("value")) == pytest.approx(engine.stat_node_value(s0, child, node), rel=1e-9)
    assert float(stats[3].get("value")) == engine.count(s0, child.id)
    # FlowKit reads the file as before, with the same counts
    counts = _fk_counts(tmp_path / "stats.wsp", files)
    assert counts[(s0.name, ("root", top.name), child.name)] == engine.count(s0, child.id)


def test_populations_of_a_flowjo_workspace_are_matched_across_samples(engine, tmp_path):
    """The same path of names in every sample is one population (lineage): the graph gallery and the tables find it
    in every sample. Counts do not change, and a workspace saved before this is repaired when it is opened."""
    from cytowb import workspace
    from cytowb.engine import Engine
    from cytowb.wsp import import_wsp

    for f in sorted((DATA / "fcs_files").glob("*.fcs")):
        engine.add_sample(str(f))
    assert len(import_wsp(engine, str(DATA / "8_color_ICS.wsp"))["imported"]) == 3
    samples = list(engine.samples.values())
    path = lambda s, g: (g.name, *(a.name for a in engine._ancestors(s, g)))  # noqa: E731
    by_path = [{path(s, g): g for g in s.gates.values()} for s in samples]
    shared = set(by_path[0]) & set(by_path[1]) & set(by_path[2])
    assert shared
    for key in shared:
        assert len({d[key].lineage_id for d in by_path}) == 1, key
    for s, d in zip(samples, by_path):  # one lineage per population inside a sample
        assert len({g.lineage_id for g in s.gates.values()}) == len(s.gates)
    counts = {(s.name, g.id): int(engine.count(s, g.id)) for s in samples for g in s.gates.values()}

    # an old workspace: every gate with a lineage of its own
    for s in samples:
        for g in list(s.gates.values()):
            s.gates[g.id] = g.model_copy(update={"lineage_id": g.id, "detached": False})
    workspace.save(engine, tmp_path / "old.cwb")
    again = Engine()
    assert workspace.load(again, tmp_path / "old.cwb") == []
    for s in again.samples.values():
        mine = {path(s, g): g for g in s.gates.values()}
        for key in shared:
            assert mine[key].lineage_id == next(iter(again.samples.values())).gates[by_path[0][key].id].lineage_id
        for g in s.gates.values():
            assert int(again.count(s, g.id)) == counts[(s.name, g.id)]
    assert again.unify_lineages() == 0  # nothing left to do


LINE = Path(__file__).parents[2] / "testdata/public/flowkit_simple_line"


@pytest.mark.skipif(not (LINE / "simple_poly_and_rect_v2_poly50.wsp").is_file(), reason="FlowKit's line example is not downloaded")
def test_linear_axis_that_does_not_start_at_zero(tmp_path):
    """A linear FlowJo axis from 50,000 to 150,000 comes over as linear with that range. It used to be left out,
    the channel kept the default Biex, and the slanted side of the polygon took 38 events instead of 50."""
    import flowkit as fk

    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(LINE / "data_set_simple_line_100.fcs"))
    client = TestClient(create_app(engine))
    for name in ("simple_poly_and_rect_v2_poly50.wsp", "simple_poly_and_rect.wsp", "single_ellipse_51_events.wsp"):
        r = client.post("/api/wsp/import", json={"path": str(LINE / name)})
        assert r.status_code == 200, r.text
        spec = engine.transforms["channel_A"]
        assert (spec.kind, spec.lo, spec.t) == (("linear", 0.0, 262144.0) if "ellipse" in name else ("linear", 50000.0, 150000.0))
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            ws = fk.Workspace(str(LINE / name), fcs_samples=[s.data.path])
            ws.analyze_samples(use_mp=False)
        report = ws.get_gating_results(s.name).report
        ours = paths(s)
        for _, row in report.iterrows():
            assert engine.count(s, ours[(*row["gate_path"][1:], row["gate_name"])].id) == row["count"], (name, row["gate_name"])
        if "poly50" in name:
            assert engine.count(s, ours[("poly1",)].id) == 50
        client.post("/api/undo")


def test_flowjo_arcsinh_axis(engine, tmp_path):
    """FlowJo's ArcSinh axis (<transforms:fasinh>) comes over as the asinh axis with its T, M and A, and the
    polygons on it count as FlowKit counts them. The public workspace has logicle axes: they are renamed here."""
    import shutil

    import flowkit as fk

    wsp = tmp_path / "w.wsp"
    text = (DATA / "8_color_ICS.wsp").read_text()
    assert "<transforms:logicle" in text
    wsp.write_text(text.replace("<transforms:logicle", "<transforms:fasinh").replace("</transforms:logicle", "</transforms:fasinh"))
    f = sorted((DATA / "fcs_files").glob("*.fcs"))[0]
    s = engine.add_sample(str(shutil.copy(f, tmp_path / f.name)))
    r = TestClient(create_app(engine)).post("/api/wsp/import", json={"path": str(wsp)})
    assert r.status_code == 200, r.text
    spec = engine.transforms["CD3 APC-H7 FLR-A"]
    assert (spec.kind, spec.t, spec.m, spec.a) == ("asinh", 262144.0, 4.418539922, 0.0)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ws = fk.Workspace(str(wsp), fcs_samples=[s.data.path])
        ws.analyze_samples(use_mp=False)
    ours, kinds = paths(s), set()
    for _, row in ws.get_gating_results(s.name).report.iterrows():
        g = ours[(*row["gate_path"][1:], row["gate_name"])]
        assert engine.count(s, g.id) == row["count"], row["gate_name"]
        if g.kind == "polygon" and engine.transforms[g.x_channel.removeprefix("Comp-")].kind == "asinh":
            kinds.add(g.name)
    assert kinds  # at least one polygon lies on an ArcSinh axis


def test_wsp_export_writes_the_arcsinh_axis(engine, tmp_path):
    """An arcsinh axis goes out as FlowJo's ArcSinh (<transforms:fasinh>): a polygon, an ellipse and a range on it
    count the same in FlowKit, and the file read back here gives the axis and the counts again."""
    import numpy as np

    from cytowb.engine import Gate
    from cytowb.transforms import TransformSpec, from_display
    from cytowb.wsp import import_wsp
    from cytowb.wsp_export import save_wsp

    files = sorted((DATA / "fcs_files").glob("*.fcs"))[:1]
    s = engine.add_sample(str(files[0]))
    import_wsp(engine, str(DATA / "8_color_ICS.wsp"))
    root = s.children(None)[0]
    fx, fy = "TNFa FITC FLR-A", "CD107a PE FLR-A"
    engine.set_transform(fx, TransformSpec(kind="asinh", t=262144.0, m=4.0, a=0.5))
    engine.set_transform(fy, TransformSpec(kind="asinh", t=262144.0, m=3.5, a=0.0))
    raw = lambda d: [[float(from_display(engine.spec(fx), np.array([p[0]]))[0]), float(from_display(engine.spec(fy), np.array([p[1]]))[0])] for p in d]  # noqa: E731
    mine = {
        "Poly": engine.add_gate(s.id, Gate(parent_id=root.id, name="Poly", kind="polygon", x_channel=fx, y_channel=fy, vertices=raw([[0.2, 0.15], [0.7, 0.3], [0.6, 0.8], [0.25, 0.6]]))),
        "Ell": engine.add_gate(s.id, Gate(parent_id=root.id, name="Ell", kind="ellipse", x_channel=fx, y_channel=fy, vertices=raw([[0.4, 0.4], [0.6, 0.45], [0.38, 0.5]]))),
        "Rng": engine.add_gate(s.id, Gate(parent_id=root.id, name="Rng", kind="range", x_channel=fx, vertices=[[raw([[0.3, 0]])[0][0], 0], [raw([[0.6, 0]])[0][0], 0]])),
    }
    before = {k: engine.count(s, g.id) for k, g in mine.items()}
    assert min(before.values()) > 100
    info = save_wsp(engine, tmp_path / "out.wsp")
    assert info["axes"] == [] and info["skipped"] == []
    text = (tmp_path / "out.wsp").read_text()
    assert text.count("<transforms:fasinh") == 4  # two detectors, each also under its compensated name
    counts = _fk_counts(tmp_path / "out.wsp", files)
    for k, n in before.items():
        theirs = counts[(s.name, ("root", root.name), k)]
        assert (abs(theirs - n) <= max(2, 0.002 * n)) if k == "Ell" else theirs == n, (k, n, theirs)  # FlowKit: ellipse = 128-gon inside it
    (tmp_path / "c").mkdir()
    fresh = Engine(cache_dir=tmp_path / "c")
    s2 = fresh.add_sample(str(files[0]))
    import_wsp(fresh, str(tmp_path / "out.wsp"))
    assert (fresh.transforms[fx].kind, fresh.transforms[fx].m, fresh.transforms[fx].a) == ("asinh", 4.0, 0.5)
    again = {g.name: fresh.count(s2, g.id) for g in s2.gates.values() if g.name in before}
    assert again["Poly"] == before["Poly"] and again["Rng"] == before["Rng"] and abs(again["Ell"] - before["Ell"]) <= max(2, 0.002 * before["Ell"])


def _workspace_with(engine, tmp_path, edit):
    """One sample's gates written as a .wsp, then changed as XML by `edit(root, ns)`."""
    from lxml import etree

    from cytowb.wsp_export import save_wsp

    save_wsp(engine, tmp_path / "plain.wsp")
    root = etree.parse(str(tmp_path / "plain.wsp")).getroot()
    edit(root, {k: "{%s}" % v for k, v in root.nsmap.items() if k})
    (tmp_path / "edited.wsp").write_bytes(etree.tostring(root))
    return str(tmp_path / "edited.wsp")


def test_wsp_of_a_facsdiscover_file_is_read(engine, tmp_path):
    """What FlowJo writes for FACSDiscover S8 / A8 files and FlowKit stops on: a Biex with a negative number of decades
    for the 0 / 1 flag WaveformPresent, and the instrument's spectral matrix, with and without its algorithm."""
    from lxml import etree

    from cytowb.engine import Gate
    from cytowb.wsp import import_wsp

    f = sorted((DATA / "fcs_files").glob("*.fcs"))[0]
    s = engine.add_sample(str(f))
    fluo = [c.name for c in s.data.channels if c.kind == "fluoro"][:3]
    engine.add_gate(s.id, Gate(name="plain", kind="range", x_channel=fluo[0], vertices=[[500.0, 0], [1e5, 0]]))
    want = engine.count(s, next(iter(s.gates)))

    def edit(root, ns, algorithm=None, on_matrix=False):
        for el in root.iter(ns["transforms"] + "biex"):
            if el[0].get(ns["data-type"] + "name") in (fluo[2], "Comp-" + fluo[2]):
                el.set(ns["transforms"] + "maxRange", "2")
                el.set(ns["transforms"] + "width", "-100")
                el.set(ns["transforms"] + "pos", "-0.6989700043")
        sample = root.find("SampleList").find("Sample")
        for old in sample.findall(ns["transforms"] + "spilloverMatrix"):
            sample.remove(old)
        m = etree.SubElement(sample, ns["transforms"] + "spilloverMatrix", spectral="1", prefix="Comp-", suffix="", name="Acquisition-defined")
        if algorithm:
            m.set("weightOptAlgorithmType", algorithm)
        ps = etree.SubElement(m, ns["data-type"] + "parameters")
        etree.SubElement(ps, ns["data-type"] + "parameter").set(ns["data-type"] + "name", fluo[1])
        row = etree.SubElement(m, ns["transforms"] + "spillover")
        for name, v in ((fluo[0], "0.2"), (fluo[1], "1")):
            c = etree.SubElement(row, ns["transforms"] + "coefficient")
            c.set(ns["data-type"] + "parameter", name)
            c.set(ns["transforms"] + "value", v)
        if on_matrix:  # the gate sits on a value FlowJo computes from the matrix
            for d in root.iter(ns["data-type"] + "fcs-dimension"):
                d.set(ns["data-type"] + "name", "Comp-" + fluo[1])

    for algorithm in (None, "OLS"):
        path = _workspace_with(engine, tmp_path, lambda r, ns, a=algorithm: edit(r, ns, a))
        other = Engine(cache_dir=tmp_path)
        t = other.add_sample(str(f))
        res = import_wsp(other, path)
        assert res["skipped"] == [] and [g.name for g in t.gates.values()] == ["plain"]
        assert other.count(t, next(iter(t.gates))) == want
        assert other.spec(fluo[2]).kind == "linear" and other.spec(fluo[2]).t == 2.0
    path = _workspace_with(engine, tmp_path, lambda r, ns: edit(r, ns, "OLS", on_matrix=True))
    other = Engine(cache_dir=tmp_path)
    t = other.add_sample(str(f))
    res = import_wsp(other, path)
    assert not t.gates and len(res["skipped"]) == 1 and "Comp-" + fluo[1] in res["skipped"][0]  # not put on the raw detector


def test_ellipse_on_a_linear_axis_that_does_not_start_at_zero(engine, tmp_path):
    from cytowb.engine import Gate
    from cytowb.transforms import TransformSpec
    from cytowb.wsp import import_wsp
    from cytowb.wsp_export import save_wsp

    f = sorted((DATA / "fcs_files").glob("*.fcs"))[0]
    s = engine.add_sample(str(f))
    engine.set_transform("FSC-A", TransformSpec(kind="linear", t=250000.0, lo=-30000.0))
    engine.set_transform("SSC-A", TransformSpec(kind="linear", t=200000.0, lo=5000.0))
    g = engine.add_gate(s.id, Gate(name="ell", kind="ellipse", x_channel="FSC-A", y_channel="SSC-A", vertices=[[90000.0, 50000.0], [140000.0, 70000.0], [80000.0, 75000.0]]))
    save_wsp(engine, tmp_path / "ell.wsp")
    other = Engine(cache_dir=tmp_path)
    t = other.add_sample(str(f))
    assert import_wsp(other, str(tmp_path / "ell.wsp"))["skipped"] == []
    assert other.spec("FSC-A").lo == -30000.0 and other.spec("SSC-A").lo == 5000.0
    mine, back = engine.count(s, g.id), other.count(t, next(iter(t.gates)))
    assert mine > 10000 and abs(mine - back) <= 0.003 * mine  # read back as a polygon of 128 points


def test_flowkit_loads_while_a_request_needs_it():
    """The warm-up thread and a request that enters FlowKit by another module, at the same time, in a new process."""
    import subprocess
    import sys

    code = ("import threading\nfrom cytowb.transforms import warm_up\nfrom cytowb import wsp\nerr = []\n"
            "def run(f):\n    try: f()\n    except Exception as e: err.append(repr(e))\n"
            f"ts = [threading.Thread(target=run, args=(f,)) for f in (warm_up, lambda: wsp.referenced_files({str(DATA / '8_color_ICS.wsp')!r}))]\n"
            "[t.start() for t in ts]; [t.join() for t in ts]\nprint(err)\n")
    for _ in range(3):
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=Path(__file__).parents[1], timeout=120)
        assert out.stdout.strip() == "[]", out.stdout + out.stderr
