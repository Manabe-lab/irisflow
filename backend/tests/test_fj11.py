"""FlowJo 11 workbench (.flowjo) import.

A workbench written here in the form FlowJo 11.2.0 saves (the format is undocumented; see cytowb/fj11.py), and,
when the files are present, two real ones whose gates are compared with the event counts FlowJo stored:
- testdata/public/cyfj11/: the example of the R package CyFj11 (MIT; inst/extdata of its repository)
- testdata/private/flowjo11_verse/: a BD FACSVerse compensation experiment saved by FlowJo 11.2.0 (not public)
"""

import json
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from synth import write_fcs

from cytowb import fj11
from cytowb.api import create_app
from cytowb.engine import RAW_SUFFIX, Engine, Gate
from cytowb.transforms import TransformSpec

ROOT = Path(__file__).parents[2] / "testdata"
LIN = {"transformType": "Linear", "minRange": 0.0, "maxRange": 262144.0}
LOG = {"transformType": "Log", "decadesOffset": 1.0, "numberDecades": 5.4, "shift": 0.0, "negate": False}
DS, MATRIX = "ds-1", "matrix-1"


def axis(name, transform):
    return {"parameterSpec": {"name": name}, "transform": transform}


def workbench(path: Path, fcs_name: str, gates: list[dict]) -> None:
    """gates: {"id", "parent" (id or None), "name", "type", "gate" (gateDefinition) | "operands", "count", "number"}."""
    defs = {"def-root": {"definition": {"name": ["Ungated"], "type": "root", "kind": "ungated"}}}
    pops = {"root": {"definition": {"populationNumber": 0}, "parents": {"populationDefinitions": ["def-root"], "populations": [], "_dataSource": [DS]},
                     "children": {"populations": []}, "results": {"status": "valid", "count": 0}}}
    for g in gates:
        ref = g.get("def", "def-" + g["id"])
        if ref not in defs:
            d = {"name": g["names"] if "names" in g else [g["name"]], "type": g["type"], "kind": "general"}
            if "gate" in g:
                d["gateDefinition"] = g["gate"]
                d["desyncTable"] = {}
            defs[ref] = {"definition": d}
        parents = g.get("operands") or [g["parent"] or "root"]
        pops[g["id"]] = {"definition": {"populationNumber": g.get("number", 0)}, "children": {"populations": []},
                         "parents": {"populationDefinitions": [ref], "populations": parents, "_dataSource": [DS]},
                         "results": {"status": "valid", "count": g["count"]} if "count" in g else {}}
        for p in parents:
            pops[p]["children"]["populations"].append(g["id"])
    doc = {
        "schemaVersion": "3.0.0",
        "dataSources": {DS: {"definition": {"uri": "D:\\data\\" + fcs_name, "customKeywords": {"File Name": fcs_name}},
                             "parents": {"platforms": [MATRIX]}, "children": {"populations": ["root"]}}},
        "populationDefinitions": defs, "populations": pops,
        "cytometers": {"c": {"definition": {"transforms": [{"parameterSpec": {"name": "Comp-APC-A", "type": "unmixed"}, "transform": LOG}]}}},
        # rows in another order than the detectors: the app's matrix is in the order of the detectors
        "platforms": {"spilloverMatrix": {MATRIX: {"definition": {
            "name": "Matrix-1", "isSpectral": False, "detectors": ["BV421-A", "APC-A"],
            "fluorToPrimaryDetector": {"Comp-BV421-A": "BV421-A", "Comp-APC-A": "APC-A"},
            "spillover": {"rows": ["Comp-APC-A", "Comp-BV421-A"], "columns": ["BV421-A", "APC-A"], "values": [[0.1, 1.0], [1.0, 0.2]]}},
            "children": {"dataSources": [DS]}}}},
    }
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("workbench.json", json.dumps({"id": "w", "name": "w", "analyses": ["a1"]}))
        z.writestr("analyses/analysis-a1/analysis-a1.json", json.dumps(doc))


def test_written_workbench(tmp_path):
    fcs = tmp_path / "data" / "tube.fcs"
    fcs.parent.mkdir()
    write_fcs(fcs, 20_000, seed=3)
    quad = {"type": "spiderQuad", "xAxis": axis("Comp-BV421-A", LOG), "yAxis": axis("Comp-APC-A", LOG),
            "xVertices": [150.0, 150.0, 300.0, 150.0, 0.0], "yVertices": [160.0, -50.0, 160.0, 256.0, 160.0]}
    names = ["Q4: a-, b-", "Q3: a+, b-", "Q1: a-, b+", "Q2: a+, b+"]
    gates = [
        {"id": "cells", "parent": None, "name": "Cells", "type": "gate", "count": -1,
         "gate": {"type": "rectangle", "xAxis": axis("FSC-A", LIN), "yAxis": axis("SSC-A", LIN), "xVertices": [40.0, 160.0], "yVertices": [200.0, 20.0]}},
        {"id": "cd4", "parent": "cells", "name": "CD4", "type": "gate", "count": -1,
         "gate": {"type": "range", "xAxis": axis("Comp-BV421-A", LOG), "xVertices": [150.0, 256.0], "yVertices": [80.0, 80.0]}},
        {"id": "dim", "parent": "cells", "name": "dim before compensation", "type": "gate", "count": 5,  # a count that is not right
         "gate": {"type": "range", "xAxis": axis("BV421-A", LOG), "xVertices": [-0.3, 100.0], "yVertices": [80.0, 80.0]}},
        {"id": "not", "parent": None, "name": "Not CD4", "type": "not", "operands": ["cd4"], "count": -1},
        {"id": "both", "parent": None, "name": "CD4 or dim", "type": "or", "operands": ["cd4", "dim"]},
        {"id": "poly", "parent": None, "name": "Triangle", "type": "gate",
         "gate": {"type": "polygon", "gateResolution": 1024, "xAxis": axis("FSC-A", LIN), "yAxis": axis("SSC-A", LIN),
                  "xVertices": [100.0, 800.0, 100.0, 100.0], "yVertices": [100.0, 100.0, 900.0, 100.0]}},
        {"id": "ell", "parent": "poly", "name": "Ellipse", "type": "gate",
         "gate": {"type": "ellipse", "gateResolution": 1024, "xAxis": axis("FSC-A", LIN), "yAxis": axis("SSC-A", LIN),
                  "xVertices": [200.0, 600.0], "yVertices": [500.0, 300.0], "rotationAngle": 30.0}},
        *({"id": f"s{i}", "def": "def-spider", "parent": "cells", "names": names, "type": "spiderQuad", "number": i, "gate": quad} for i in range(4)),
        *({"id": f"c{i}", "def": "def-curly", "parent": "cells", "names": names, "type": "curlyQuad", "number": i,
           "gate": {**quad, "type": "curlyQuad", "xVertices": [150.0], "yVertices": [160.0]}} for i in range(4)),
        {"id": "odd", "parent": None, "name": "Unknown", "type": "gate",
         "gate": {"type": "range", "xAxis": axis("APC-A", {"transformType": "Hyperlog"}), "xVertices": [1.0, 2.0], "yVertices": [0.0, 0.0]}},
        {"id": "under", "parent": "odd", "name": "Below unknown", "type": "gate",
         "gate": {"type": "range", "xAxis": axis("FSC-A", LIN), "xVertices": [1.0, 2.0], "yVertices": [0.0, 0.0]}},
    ]
    # the counts FlowJo would store, from the values themselves
    (tmp_path / "probe").mkdir()
    (tmp_path / "cache").mkdir()
    probe = Engine(cache_dir=tmp_path / "probe")
    ps = probe.add_sample(str(fcs))
    probe.set_compensation(ps.id, enabled=True, matrix=[[1.0, 0.2], [0.1, 1.0]])
    fsc, ssc, bv = (probe.values(ps, c) for c in ("FSC-A", "SSC-A", "BV421-A"))
    cells = (fsc >= 40 * 1024) & (fsc < 160 * 1024) & (ssc >= 20 * 1024) & (ssc < 200 * 1024)
    cd4 = cells & (bv >= 10 ** (150 / 256 * 5.4))
    for g in gates:
        if g.get("count") == -1:
            g["count"] = int({"cells": cells, "cd4": cd4, "not": cells & ~cd4}[g["id"]].sum())
    wb = tmp_path / "data" / "exp.flowjo"
    workbench(wb, "tube.fcs", gates)
    assert fj11.is_workbench(str(wb)) and not fj11.is_workbench(str(fcs)) and fj11.data_uris(str(wb)) == ["D:\\data\\tube.fcs"]

    engine = Engine(cache_dir=tmp_path / "cache")
    client = TestClient(create_app(engine))
    r = client.post("/api/wsp/import", json={"path": str(wb)})  # the FCS next to the workbench is opened with it
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["opened"] == ["tube.fcs"] and j["unmatched"] == [] and j["imported"] == [{"name": "tube.fcs", "gates": 15}]
    assert len(j["skipped"]) == 2 and "Hyperlog" in j["skipped"][0] and "親のゲート" in j["skipped"][1]
    s = next(iter(engine.samples.values()))
    by = {g.name: g for g in s.gates.values()}
    # the matrix, rows put in the order of the detectors
    assert s.comp == {"detectors": ["BV421-A", "APC-A"], "matrix": [[1.0, 0.2], [0.1, 1.0]]} and s.comp_enabled
    assert engine.transforms["APC-A"] == TransformSpec(kind="log", t=10.0 ** 5.4, m=5.4) == engine.transforms["BV421-A"]
    # rectangle and ranges: sides in raw values; a side on the end of the axis is open
    assert by["Cells"].kind == "rect" and by["Cells"].vertices == [[40 * 1024.0, 20 * 1024.0], [160 * 1024.0, 200 * 1024.0]]
    assert by["CD4"].x_channel == "BV421-A" and by["CD4"].vertices[0][0] == pytest.approx(10 ** (150 / 256 * 5.4)) and by["CD4"].vertices[1][0] == fj11.BIG
    dim = by["dim before compensation"]
    assert dim.x_channel == "BV421-A" + RAW_SUFFIX and dim.vertices[0][0] == -fj11.BIG and dim.vertices[1][0] == pytest.approx(10 ** (100 / 256 * 5.4))
    # boolean populations: operands = the populations they hang under, parent = the operands' parent
    assert by["Not CD4"].op == "not" and by["Not CD4"].operands == [by["CD4"].id] and by["Not CD4"].parent_id == by["Cells"].id
    assert by["CD4 or dim"].op == "or" and set(by["CD4 or dim"].operands) == {by["CD4"].id, dim.id}
    # polygon: vertices in units of gateResolution, moved by half a bin, the repeated last vertex dropped
    assert by["Triangle"].vertices == [[100.5 * 256, 100.5 * 256], [800.5 * 256, 100.5 * 256], [100.5 * 256, 900.5 * 256]]
    ell = by["Ellipse"]
    assert ell.kind == "ellipse" and ell.parent_id == by["Triangle"].id and ell.vertices[0] == [400 * 256.0, 400 * 256.0]
    assert np.allclose(ell.vertices[1], [(400 + 200 * np.cos(np.pi / 6)) * 256, (400 + 200 * np.sin(np.pi / 6)) * 256])
    assert np.allclose(ell.vertices[2], [(400 - 100 * np.sin(np.pi / 6)) * 256, (400 + 100 * np.cos(np.pi / 6)) * 256])
    # quadrants: four gates per crosshair that add up to the parent; the number of the quadrant from the name
    for curly in (False, True):
        four = [g for g in s.gates.values() if g.kind == "quad" and g.curly == curly]
        assert sorted(g.quadrant for g in four) == [1, 2, 3, 4] and len({g.link_id for g in four}) == 1
        assert sum(engine.count(s, g.id) for g in four) == engine.count(s, by["Cells"].id)
        assert {g.quadrant: g.name for g in four} == {4: names[0], 3: names[1], 1: names[2], 2: names[3]}
        assert len(four[0].vertices) == (1 if curly else 5)
    # the comparison with the stored counts: three agree, the one that was written wrong is named
    c = j["counts"]
    assert c["checked"] == 4 and c["equal"] == 3 and [d["gate"] for d in c["differ"]] == ["dim before compensation"] and c["differ"][0]["flowjo"] == 5
    # undo takes the gates back
    assert client.post("/api/undo").status_code == 200 and not next(iter(engine.samples.values())).gates


def test_offset_quadrant_becomes_rectangles(tmp_path):
    """A "quad" whose lower divider stands apart from the upper one (third vertex): four rectangles."""
    fcs = tmp_path / "tube.fcs"
    write_fcs(fcs, 5_000, seed=4, spill=False)
    names = ["Q4: a-, b-", "Q3: a+, b-", "Q1: a-, b+", "Q2: a+, b+"]
    for third, kinds in ((120.0, {"quad"}), (180.0, {"rect"})):
        quad = {"type": "quad", "xAxis": axis("FSC-A", LIN), "yAxis": axis("SSC-A", LIN),
                "xVertices": [120.0, 120.0, third, 120.0, 0.0], "yVertices": [60.0, 200.0, 60.0, 256.0, 60.0]}
        wb = tmp_path / f"q{int(third)}.flowjo"
        workbench(wb, "tube.fcs", [{"id": f"q{i}", "def": "def-q", "parent": None, "names": names, "type": "quad", "number": i, "gate": quad} for i in range(4)])
        engine = Engine(cache_dir=tmp_path)
        s = engine.add_sample(str(fcs))
        assert fj11.import_flowjo(engine, str(wb))["imported"] == [{"name": "tube.fcs", "gates": 4}]
        assert {g.kind for g in s.gates.values()} == kinds and sum(engine.count(s, g.id) for g in s.gates.values()) == s.data.n_events
        fsc, ssc = engine.values(s, "FSC-A"), engine.values(s, "SSC-A")
        by = {g.name: engine.count(s, g.id) for g in s.gates.values()}
        assert by[names[0]] == int(((fsc < third * 1024) & (ssc < 60 * 1024)).sum()) and by[names[2]] == int(((fsc < 120 * 1024) & (ssc >= 60 * 1024)).sum())


def test_curly_quadrant_takes_negative_values_as_below_a_log_axis(tmp_path):
    fcs = tmp_path / "tube.fcs"
    write_fcs(fcs, 5_000, seed=5, spill=False)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs))
    for ch in ("BV421-A", "APC-A"):
        engine.set_transform(ch, TransformSpec(kind="log", t=10.0 ** 5.4, m=5.4))
    link = "abc"
    four = {q: engine.add_gate(s.id, Gate(name=f"Q{q}", kind="quad", curly=True, quadrant=q, link_id=link, x_channel="BV421-A", y_channel="APC-A", vertices=[[3000.0, 3000.0]])) for q in (1, 2, 3, 4)}
    x, y = engine.values(s, "BV421-A"), engine.values(s, "APC-A")
    assert (x < 0).any() and (y < 0).any()
    assert sum(engine.count(s, g.id) for g in four.values()) == s.data.n_events
    # negative on both axes: lower left, not "the rest" (upper right)
    assert engine.mask(s, four[4].id)[(x < 0) & (y < 0)].all() and not engine.mask(s, four[2].id)[(x < 0) | (y < 0)].any()


def run(tmp_path, folder: Path, name: str):
    tmp_path.mkdir(exist_ok=True)
    engine = Engine(cache_dir=tmp_path)
    client = TestClient(create_app(engine))
    r = client.post("/api/wsp/import", json={"path": str(folder / name)})
    assert r.status_code == 200, r.text
    return engine, r.json()


CYFJ11 = ROOT / "public" / "cyfj11"


@pytest.mark.skipif(not (CYFJ11 / "test.data.flowjo").is_file(), reason="CyFj11's example workbench is not downloaded")
def test_cyfj11_example(tmp_path):
    """Polygons, ellipses, a rectangle, an offset quadrant, ranges on a Biex axis, NOT / AND / OR; vertices in 1024 units."""
    engine, j = run(tmp_path, CYFJ11, "test.data.flowjo")
    assert j["opened"] == ["sample04.fcs"] and j["skipped"] == [] and j["imported"] == [{"name": "sample04.fcs", "gates": 15}]
    c = j["counts"]
    assert c["checked"] == 15
    # one ellipse is 3 % off (CyFj11 itself gets the same 4671 for FlowJo's 4523); everything else within 0.5 %
    assert c["differ"][0] == {"sample": "sample04.fcs", "gate": "Lymphocytes-test", "flowjo": 4523, "here": 4671}
    assert all(abs(d["here"] - d["flowjo"]) <= max(2, 0.005 * d["flowjo"]) for d in c["differ"][1:])
    s = next(iter(engine.samples.values()))
    assert engine.transforms["APC-A"].kind == "biex" and {g.op for g in s.gates.values() if g.kind == "bool"} == {"and", "or", "not"}
    _, j2 = run(tmp_path / "b", CYFJ11, "min_test.flowjo")
    assert j2["imported"] == [{"name": "sample04.fcs", "gates": 2}] and all(abs(d["here"] - d["flowjo"]) <= 1 for d in j2["counts"]["differ"])


VERSE = ROOT / "private" / "flowjo11_verse"


@pytest.mark.skipif(not (VERSE / "2026_11_28.flowjo").is_file(), reason="the FACSVerse workbench is not on this computer")
def test_facsverse_workbench(tmp_path):
    """Six samples, 14 populations each: auto-gated polygons and ranges of the compensation wizard, an ellipse,
    rectangles (one on compensated log axes), a curly and a tilted quadrant."""
    engine, j = run(tmp_path, VERSE, "2026_11_28.flowjo")
    assert len(j["opened"]) == 6 and j["skipped"] == [] and j["unmatched"] == [] and [s["gates"] for s in j["imported"]] == [14] * 6
    c = j["counts"]
    assert c["checked"] == 84 and c["equal"] >= 60
    assert all(abs(d["here"] - d["flowjo"]) <= max(3, 0.005 * d["flowjo"]) for d in c["differ"])  # polygons and ellipses: FlowJo counts on bins
    for s in engine.samples.values():  # the acquisition matrix, as FlowJo applies it
        assert s.comp_enabled and s.comp["detectors"] == ["FITC-A", "PE-Cy7-A", "APC-A", "PerCP-Cy5.5-A", "PE-A", "BV421-A"]
        assert s.comp["matrix"][0][4] == pytest.approx(0.995906825256113)
    # gates of the compensation wizard are on the values before compensation
    apc = next(s for s in engine.samples.values() if s.name == "APC.fcs")
    assert next(g for g in apc.gates.values() if g.name == "Positive").x_channel == "APC-A" + RAW_SUFFIX


TUTORIAL = ROOT / "private" / "flowjo11_tutorial"


@pytest.mark.skipif(not (TUTORIAL / "2026_12_01.flowjo").is_file(), reason="the tutorial workbench is not on this computer")
def test_tutorial_workbench(tmp_path):
    """Eight samples, 10 populations each, drawn by hand in FlowJo 11.2 on 256 cells: a rectangle on linear axes, an
    ellipse, two polygons (one on Biex axes), a tilted quadrant whose arms end outside the plot, two rectangles on Biex axes."""
    engine, j = run(tmp_path, TUTORIAL, "2026_12_01.flowjo")
    assert len(j["opened"]) == 8 and j["skipped"] == [] and j["unmatched"] == [] and [s["gates"] for s in j["imported"]] == [10] * 8
    c = j["counts"]
    assert c["checked"] == 80 and c["equal"] >= 10  # the rectangles on linear axes; FlowJo tests cells, the app the exact position
    # the list the screen shows (CountDiffDialog): every gate that differs, with both counts
    assert c["equal"] + len(c["differ"]) == 80 and len({(d["sample"], d["gate"]) for d in c["differ"]}) == len(c["differ"])
    assert all(set(d) == {"sample", "gate", "flowjo", "here"} and d["flowjo"] != d["here"] and d["flowjo"] > 0 for d in c["differ"])
    by = {}
    for d in c["differ"]:
        by.setdefault(d["gate"][:2] if d["gate"].startswith("Q") else d["gate"], []).append(abs(d["here"] - d["flowjo"]) / d["flowjo"])
    assert max(by["oval"]) < 0.001 and max(by["polygon"]) < 0.001 and max(by["Live"]) < 0.001 and max(by["Perf+"]) < 0.001
    assert max(by["Q1"]) < 0.003 and max(by["Q3"] + by["Q4"]) < 0.04  # many events lie along the lower arm
