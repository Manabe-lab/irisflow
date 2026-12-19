"""Import of a FACSDiva experiment (XML) and FACSDiva's biexponential scale as the default axis.

The real file is the example of the R package flowWorkspaceData (extdata/diva: PE_2.xml and 124500.fcs, FACSDiva
6.1.3, FACSCanto II), copied to testdata/public/diva_flowworkspacedata; the test is skipped without it.
"""

from pathlib import Path

import flowio
import numpy as np
import pytest
from fastapi.testclient import TestClient

from cytowb import diva
from cytowb.api import create_app
from cytowb.engine import Engine
from cytowb.transforms import TransformSpec, default_transform, diva_biex, to_display

REAL = Path(__file__).parents[2] / "testdata/public/diva_flowworkspacedata"


def test_diva_biex_formula():
    # CytoML's generate_trans: w = (4.5 - log10(262144 / r)) / 2, not below 0; r = 0 is a log axis
    s = diva_biex(440)
    assert s.kind == "logicle" and s.t == 262144 and s.m == 4.5 and s.w == pytest.approx((4.5 - np.log10(262144 / 440)) / 2)
    assert diva_biex(-440) == s and diva_biex(1).w == 0 and diva_biex(0).kind == "log" and diva_biex(0, force_logicle=True).w == 0
    # the default axis of a parameter FACSDiva saved a scale for, and of the others
    assert default_transform("fluoro", 262144.0, display="log", diva_scale=440) == s
    assert default_transform("fluoro", 262144.0, display="log", diva_scale=0).kind == "biex"
    assert default_transform("fluoro", 82897.0, display="log", diva_scale=440).kind == "biex"  # not FACSDiva's 18-bit range


@pytest.mark.skipif(not (REAL / "PE_2.xml").exists(), reason="the FACSDiva example of flowWorkspaceData is not here")
def test_real_experiment(tmp_path):
    engine = Engine(cache_dir=tmp_path)
    client = TestClient(create_app(engine))
    r = client.post("/api/wsp/import", json={"path": str(REAL / "PE_2.xml")})  # the FCS next to it is opened
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["source"] == "diva" and j["opened"] == ["124500.fcs"] and j["hint"] is None and j["skipped"] == []
    assert j["imported"] == [{"name": "124500.fcs", "gates": 5, "checked": 5, "differing": 5, "swapped": False, "worksheet": None}] and len(j["unmatched"]) == 12
    s = next(iter(engine.samples.values()))
    by = {g.name: g for g in s.gates.values()}
    assert [by[n].kind for n in ("P1", "P2", "P3", "P4", "P5")] == ["rect", "rect", "polygon", "polygon", "range"]
    assert by["P5"].parent_id == by["P4"].id and by["P2"].parent_id == by["P1"].id and by["P1"].color == "#ff0000"
    # FACSDiva's own counts: CytoML's test of this file accepts a relative difference of 0.0018, the same holds here
    saved = {"P1": 17902, "P2": 17543, "P3": 12334, "P4": 1160, "P5": 1100}
    here = {n: engine.count(s, by[n].id) for n in saved}
    print("FACSDiva counts", saved, "here", here)
    assert all(abs(here[n] - saved[n]) <= 0.0018 * 19090 for n in saved)
    assert j["counts"]["checked"] == 5 and j["counts"]["differ"][0]["gate"] in ("P1", "P2")
    # every population after P1 follows FACSDiva exactly once P1's 32 events are set aside (same share of the parent)
    assert here["P2"] - here["P1"] == saved["P2"] - saved["P1"]
    # compensation: the inverse of the XML's coefficients is the $SPILL of the file
    spill = [float(x) for x in flowio.FlowData(str(REAL / "124500.fcs"), only_text=True).text["spill"].split(",")[9:]]
    np.testing.assert_allclose(np.asarray(s.comp["matrix"]).ravel(), spill, atol=5e-5)  # the XML rounds its coefficients
    assert s.comp["detectors"][0] == "FITC-A" and s.comp_enabled
    # axes: the tube's comp_biexp_scale
    assert engine.spec("APC-Cy7-A") == diva_biex(440) and engine.spec("FSC-A").kind == "linear"
    assert client.post("/api/undo").status_code == 200 and not s.gates


def _xml(tubes: str) -> str:
    return f'<bdfacs version="Version 9.0"><experiment name="E"><log_decades>5</log_decades><specimen name="Spec">{tubes}</specimen></experiment></bdfacs>'


def _gate(full, kind, parent, n, region="", extra=""):
    name = full.rsplit("\\", 1)[-1]
    par = f"<parent>{parent}</parent><input>{parent}</input>" if parent else ""
    return f'<gate fullname="{full}" type="{kind}"><name>{name}</name><color>0x00ff00</color><num_events>{n}</num_events>{par}{region}{extra}</gate>'


def _region(kind, x, y, pts, scaled=(False, False), scale=(0, 0)):
    yp = f' yparm="{y}"' if y else ""
    points = "".join(f'<point x="{a}" y="{b}" />' for a, b in pts)
    flags = "".join(f"<is_{a}_parameter_scaled>{str(s).lower()}</is_{a}_parameter_scaled><{a}_parameter_scale_value>{v}</{a}_parameter_scale_value>" for a, s, v in zip("xy", scaled, scale))
    return f'<region xparm="{x}"{yp} type="{kind}"><points>{points}</points></region>{flags}'


def test_synthetic_experiment(tmp_path):
    """Every kind of gate and coordinate, on values where the right count is known; the tube is found by the
    keywords FACSDiva writes (the exported file is not named as in the XML)."""
    rng = np.random.default_rng(1)
    n = 20_000
    fsc_w = rng.uniform(0, 262143, n)
    fsc_h = rng.uniform(0, 262143, n)
    a = np.where(rng.random(n) < 0.5, rng.lognormal(np.log(5_000), 0.5, n), rng.normal(0, 60, n))
    b = np.where(rng.random(n) < 0.5, rng.lognormal(np.log(8_000), 0.5, n), rng.normal(0, 60, n))
    ev = np.column_stack([fsc_w, fsc_h, a, b]).astype(np.float32)
    fsc_w, fsc_h, a, b = (ev[:, i].astype(np.float64) for i in range(4))
    with open(tmp_path / "Spec_Tube_001.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), ["FSC-W", "FSC-H", "FITC-A", "PE-A"], metadata_dict={"TUBE NAME": "Tube_001", "$SRC": "Spec"})
    spec = diva_biex(300)
    u = lambda v: 4096 * float(to_display(diva_biex(300, force_logicle=True), np.array([v]))[0])  # noqa: E731
    in_rect = (fsc_w >= 50_000) & (fsc_w < 200_000) & (fsc_h >= 20_000) & (fsc_h < 150_000)
    in_swapped = (fsc_h >= 50_000) & (fsc_h < 200_000) & (fsc_w >= 20_000) & (fsc_w < 150_000)
    pos = in_rect & (a >= 1_000)                      # interval stored as log10, reaching the top of the axis: open above
    q = [in_rect & (a < 500) & (b >= 700), in_rect & (a >= 500) & (b >= 700), in_rect & (a < 500) & (b < 700), in_rect & (a >= 500) & (b < 700)]
    box = in_rect & (a >= 100) & (a < 20_000) & (b >= 100) & (b < 20_000)
    params = "".join(f'<parameter name="{p}"><is_log>{str(lg).lower()}</is_log><comp_biexp_scale>{sc}</comp_biexp_scale><manual_biexp_scale>0</manual_biexp_scale></parameter>'
                     for p, lg, sc in (("FSC-W", False, 0), ("FSC-H", False, 0), ("FITC-A", True, 300), ("PE-A", True, 300)))
    ins = f"<instrument_settings><use_auto_biexp_scale>true</use_auto_biexp_scale><compensation_enabled>false</compensation_enabled>{params}</instrument_settings>"

    def tube(rect_x, rect_y, n_rect):
        gates = [
            _gate("All Events", "EventSource_Classifier", None, n),
            # a linear rectangle stored in 0..4096 display units
            _gate("All Events\\P1", "Region_Classifier", "All Events", n_rect,
                  _region("RECTANGLE_REGION", rect_x, rect_y, [(50_000 / 64, 20_000 / 64), (200_000 / 64, 20_000 / 64), (200_000 / 64, 150_000 / 64), (50_000 / 64, 150_000 / 64)], (True, True))),
            _gate("All Events\\P1\\Pos", "Region_Classifier", "All Events\\P1", int(pos.sum()), _region("INTERVAL_REGION", "FITC-A", None, [(3.0, 1), (np.log10(262143), 1)])),
            _gate("All Events\\P1\\Neg", "NOT_Classifier", "All Events\\P1", int((in_rect & ~pos).sum())).replace("<input>All Events\\P1</input>", "<input>All Events\\P1\\Pos</input>"),
            _gate("All Events\\P1\\$1", "Composite_Classifier", "All Events\\P1", 0, _region("BINNER_REGION", "FITC-A", "PE-A", [(u(500), u(700))] * 3, (True, True), (300, 300)),
                  "".join(f"<bin>All Events\\P1\\Q{k}</bin>" for k in (1, 2, 3, 4))),
            *[_gate(f"All Events\\P1\\Q{k + 1}", "Region_Classifier", "All Events\\P1", int(q[k].sum())) for k in range(4)],
            # a polygon in display units of another scale than the tube's: a box from 100 to 20000 on both axes
            _gate("All Events\\P1\\Box", "Region_Classifier", "All Events\\P1", 0,
                  _region("POLYGON_REGION", "FITC-A", "PE-A", [(4096 * float(to_display(diva_biex(900), np.array([x]))[0]), 4096 * float(to_display(diva_biex(900), np.array([y]))[0]))
                                                              for x, y in ((100, 100), (20_000, 100), (20_000, 20_000), (100, 20_000))], (True, True), (900, 900))),
            # Rest of: what is in none of the listed gates (two here: joined by OR first); FACSDiva's own hidden one is left out
            _gate("All Events\\P1\\Rest", "RestOf_Classifier", "All Events\\P1", int((in_rect & ~pos & ~box).sum()))
            .replace("<input>All Events\\P1</input>", "<input>All Events\\P1\\Pos</input><input>All Events\\P1\\Box</input>"),
            _gate("All Events\\Rest of All Events", "RestOf_Classifier", "All Events", 0).replace("<input>All Events</input>", "<input>All Events\\P1</input>")
            .replace("<color>", "<visible>false</visible><color>"),
        ]
        return f'<tube name="Tube_001"><data_filename>90001.fcs</data_filename>{ins}<gates>{"".join(gates)}</gates></tube>'

    for swapped, (rx, ry, count) in {False: ("FSC-W", "FSC-H", int(in_rect.sum())), True: ("FSC-H", "FSC-W", int(in_rect.sum()))}.items():
        # swapped: FACSDiva wrote height for width; its count is the one of the real columns
        (tmp_path / "exp.xml").write_text(_xml(tube(rx, ry, count)))
        engine = Engine(cache_dir=tmp_path)
        s = engine.add_sample(str(tmp_path / "Spec_Tube_001.fcs"))
        r = diva.import_diva(engine, str(tmp_path / "exp.xml"))
        assert r["imported"][0]["swapped"] is swapped and r["imported"][0]["gates"] == 10 and r["imported"][0]["worksheet"] is None, r
        assert r["skipped"] == [] and r["unmatched"] == []
        by = {g.name: g for g in s.gates.values()}
        assert "Rest of All Events" not in by and by["Rest"].op == "not" and by["Pos or Box"].op == "or"
        assert abs(engine.count(s, by["Rest"].id) - int((in_rect & ~pos & ~box).sum())) <= 2  # the box is a polygon of many points
        assert engine.count(s, by["P1"].id) == int(in_rect.sum()) != int(in_swapped.sum())
        assert engine.count(s, by["Pos"].id) == int(pos.sum()) and by["Pos"].vertices[1][0] > 1e11  # open above
        assert by["Neg"].kind == "bool" and engine.count(s, by["Neg"].id) == int((in_rect & ~pos).sum())
        assert [by[f"Q{k}"].quadrant for k in (1, 2, 3, 4)] == [1, 2, 4, 3] and len({by[f"Q{k}"].link_id for k in (1, 2, 3, 4)}) == 1
        assert [engine.count(s, by[f"Q{k + 1}"].id) for k in range(4)] == [int(m.sum()) for m in q]
        assert by["Q1"].vertices[0] == pytest.approx([500, 700], rel=1e-6)
        # the box keeps its shape on the tube's axis (scale 300) although it was drawn on scale 900
        assert len(by["Box"].vertices) == 4 * diva.EDGE_POINTS and abs(engine.count(s, by["Box"].id) - int(box.sum())) <= 2
        assert engine.spec("FITC-A") == spec and by["P1"].color == "#00ff00"
        # every gate FACSDiva has a count for agrees (the box and the crosshair have none)
        assert not [d for d in r["counts"]["differ"] if d["flowjo"]]
    assert diva.is_diva(str(tmp_path / "exp.xml")) and not diva.is_diva(str(tmp_path / "Spec_Tube_001.fcs"))

    # global worksheet: a tube without gates of its own gets the gates of the first worksheet that has any
    sheet = "".join([_gate("All Events", "EventSource_Classifier", None, 0),
                     _gate("All Events\\G1", "Region_Classifier", "All Events", 999,
                           _region("RECTANGLE_REGION", "FSC-W", "FSC-H", [(50_000 / 64, 20_000 / 64), (200_000 / 64, 20_000 / 64), (200_000 / 64, 150_000 / 64), (50_000 / 64, 150_000 / 64)], (True, True))),
                     _gate("All Events\\G1\\Pos", "Region_Classifier", "All Events\\G1", 0, _region("INTERVAL_REGION", "FITC-A", None, [(3.0, 1), (np.log10(262143), 1)]))])
    bare = f'<tube name="Tube_001"><data_filename>90001.fcs</data_filename>{ins}<gates>{_gate("All Events", "EventSource_Classifier", None, n)}</gates></tube>'
    own = tube("FSC-W", "FSC-H", int(in_rect.sum())).replace('name="Tube_001"', 'name="Tube_002"').replace("90001", "90002")
    doc = _xml(bare + own).replace("<specimen", f'<acquisition_worksheets><worksheet_template name="Empty"><gates></gates></worksheet_template>'
                                                f'<worksheet_template name="Global Sheet1"><gates>{sheet}</gates></worksheet_template></acquisition_worksheets><specimen', 1)
    (tmp_path / "glob.xml").write_text(doc)
    with open(tmp_path / "Spec_Tube_002.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), ["FSC-W", "FSC-H", "FITC-A", "PE-A"], metadata_dict={"TUBE NAME": "Tube_002", "$SRC": "Spec"})
    engine = Engine(cache_dir=tmp_path)
    s1, s2 = engine.add_sample(str(tmp_path / "Spec_Tube_001.fcs")), engine.add_sample(str(tmp_path / "Spec_Tube_002.fcs"))
    r = diva.import_diva(engine, str(tmp_path / "glob.xml"))
    assert [(d["name"], d["worksheet"], d["gates"], d["checked"]) for d in r["imported"]] == [("Spec_Tube_001.fcs", "Global Sheet1", 2, 0), ("Spec_Tube_002.fcs", None, 10, 9)], r
    g1 = {g.name: g for g in s1.gates.values()}
    assert engine.count(s1, g1["G1"].id) == int(in_rect.sum()) and engine.count(s1, g1["Pos"].id) == int(pos.sum())
    assert "G1" not in {g.name for g in s2.gates.values()} and not [d for d in r["counts"]["differ"] if d["flowjo"]]  # the worksheet's 999 is not compared


def test_default_axis_from_facsdiva_keywords(tmp_path):
    ev = np.random.default_rng(0).normal(1_000, 300, (500, 2)).astype(np.float32)
    meta = {"CREATOR": "BD FACSDiva Software Version 9.0.1", "AUTOBS": "TRUE", "P1DISPLAY": "LOG", "P1BS": "358", "P1MS": "0",
            "P2DISPLAY": "LOG", "P2BS": "-1", "P2MS": "0"}
    with open(tmp_path / "a.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), ["PE-A", "APC-A"], metadata_dict=meta)
    engine = Engine(cache_dir=tmp_path)
    engine.add_sample(str(tmp_path / "a.fcs"))
    assert engine.spec("PE-A") == diva_biex(358)        # as FACSDiva showed it
    assert engine.spec("APC-A") == TransformSpec(kind="biex")  # no scale saved: the usual default
