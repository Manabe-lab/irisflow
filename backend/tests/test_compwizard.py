"""Compensation wizard: controls recognised by name, proposed and moved thresholds, matrix from medians."""

import flowio
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cytowb import compwizard, workspace
from cytowb.api import create_app
from cytowb.engine import Engine, Gate

DET = ["FITC-A", "PE-A", "APC-A"]
TRUE = np.array([[1.0, 0.22, 0.01], [0.04, 1.0, 0.08], [0.0, 0.03, 1.0]])


def write(path, n, seed, stained):
    rng = np.random.default_rng(seed)
    ab = np.zeros((n, 3))
    for k in stained:
        ab[:, k] = np.where(rng.random(n) < 0.4, rng.lognormal(np.log(25_000), 0.4, n), 0.0)
    raw = ab @ TRUE + rng.normal(120, 60, (n, 3))  # autofluorescence + noise
    ev = np.column_stack([rng.normal(90_000, 9_000, n), rng.normal(45_000, 6_000, n), raw])
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.astype(np.float32).flatten(), ["FSC-A", "SSC-A", *DET])


@pytest.fixture()
def controls(tmp_path):
    d = tmp_path / "comp"
    d.mkdir()
    for k, name in enumerate(["Comp_FITC", "Comp_PE", "APC single"]):
        write(d / f"{name}.fcs", 20_000, 10 + k, (k,))
    write(d / "Unstained.fcs", 20_000, 20, ())
    write(d / "Tube_001.fcs", 30_000, 30, (0, 1, 2))
    engine = Engine(cache_dir=tmp_path)
    ids = {p.stem: engine.add_sample(str(p)).id for p in sorted(d.glob("*.fcs"))}
    return engine, ids


def picked(engine, ids):
    s = {e["sample_id"]: e for e in compwizard.suggest(engine)["samples"]}
    assert s[ids["Unstained"]]["role"] == "unstained" and s[ids["Tube_001"]]["role"] == "none"
    assert [(s[ids[n]]["role"], s[ids[n]]["detector"], s[ids[n]]["by"]) for n in ("Comp_FITC", "Comp_PE", "APC single")] == [
        ("single", "FITC-A", "name"), ("single", "PE-A", "name"), ("single", "APC-A", "name")]
    return [{"sample_id": ids[n], "detector": s[ids[n]]["detector"], "threshold": None} for n in ("Comp_FITC", "Comp_PE", "APC single")]


def test_matrix_from_controls(controls):
    engine, ids = controls
    ctl = picked(engine, ids)
    for negative, unstained in (("unstained", ids["Unstained"]), ("internal", ids["Unstained"]), ("internal", None)):
        r = compwizard.compute(engine, ctl, unstained, None, negative)
        assert r["detectors"] == DET and r["complete"] and not r["singular"] and r["missing"] == []
        np.testing.assert_allclose(np.asarray(r["matrix"]), TRUE, atol=0.01)
        for c in r["controls"]:
            assert c["method"] == ("unstained99" if unstained else "otsu")
            assert c["ok"] and 38 < c["pct_positive"] < 42 and sum(c["hist"]) == c["n_parent"] == 20_000
            assert 0 < c["threshold_display"] < 1
    # the proposed line with an unstained control is numpy's 99th percentile of that control
    r = compwizard.compute(engine, ctl, ids["Unstained"], None, "unstained")
    u = engine.samples[ids["Unstained"]]
    assert r["controls"][0]["threshold"] == pytest.approx(np.percentile(np.asarray(u.data.events[u.data.channel_index("FITC-A")], dtype=np.float64), 99))


def test_moved_line_rule_and_errors(controls):
    engine, ids = controls
    ctl = picked(engine, ids)
    # a line far to the right leaves too few positive events: FlowJo's rule (> 100 events and >= 2 %) warns
    ctl[0]["threshold"] = 90_000.0
    r = compwizard.compute(engine, ctl, ids["Unstained"], None, "unstained")
    c = r["controls"][0]
    assert c["method"] == "manual" and c["threshold"] == 90_000.0 and not c["ok"] and c["pct_positive"] < 2
    ctl[0]["threshold"] = 1e7
    r = compwizard.compute(engine, ctl, ids["Unstained"], None, "unstained")
    assert r["controls"][0]["error"] and not r["complete"]
    with pytest.raises(ValueError):
        compwizard.apply(engine, ctl, ids["Unstained"], None, "unstained")
    ctl[0]["threshold"] = None
    with pytest.raises(ValueError):  # the same detector twice
        compwizard.compute(engine, [ctl[0], {**ctl[1], "detector": "FITC-A"}], ids["Unstained"], None, "unstained")
    with pytest.raises(ValueError):  # no unstained control chosen
        compwizard.compute(engine, ctl, None, None, "unstained")
    with pytest.raises(ValueError):  # parent population missing
        compwizard.compute(engine, ctl, ids["Unstained"], "Cells", "unstained")
    # a control without its own row leaves that detector uncorrected and is reported
    r = compwizard.compute(engine, ctl[:2], ids["Unstained"], None, "unstained")
    assert r["missing"] == ["APC-A"] and r["matrix"][2] == [0.0, 0.0, 1.0]


def test_parent_population_and_brightness_guess(controls, tmp_path):
    engine, ids = controls
    for sid in ids.values():
        engine.add_gate(sid, Gate(name="Cells", kind="rect", x_channel="FSC-A", y_channel="SSC-A", vertices=[[80_000, 30_000], [200_000, 200_000]]))
    ctl = picked(engine, ids)
    r = compwizard.compute(engine, ctl, ids["Unstained"], "Cells", "unstained")
    assert all(c["n_parent"] < 20_000 for c in r["controls"])
    np.testing.assert_allclose(np.asarray(r["matrix"]), TRUE, atol=0.015)
    # a name that says nothing about the detector: the brightest detector relative to the unstained control
    write(tmp_path / "comp" / "single_x.fcs", 20_000, 40, (1,))
    sid = engine.add_sample(str(tmp_path / "comp" / "single_x.fcs")).id
    e = next(x for x in compwizard.suggest(engine)["samples"] if x["sample_id"] == sid)
    assert (e["role"], e["detector"], e["by"]) == ("single", "PE-A", "brightness")


def test_wizard_api_apply_undo_and_workspace(controls, tmp_path):
    engine, ids = controls
    client = TestClient(create_app(engine))
    ctl = picked(engine, ids)
    body = {"controls": ctl, "unstained_id": ids["Unstained"], "negative": "unstained"}
    assert client.get("/api/compwizard").json()["saved"] is None
    p = client.post("/api/compwizard/preview", json=body).json()
    assert p["complete"] and engine.samples[ids["Tube_001"]].comp is None
    r = client.post("/api/compwizard/apply", json=body)
    assert r.status_code == 200 and len(r.json()["applied"]) == 5
    tube = engine.samples[ids["Tube_001"]]
    assert tube.comp_enabled and tube.comp["detectors"] == DET
    np.testing.assert_allclose(np.asarray(tube.comp["matrix"]), TRUE, atol=0.01)
    # compensated: the FITC-only events of the control no longer show in PE
    c = engine.samples[ids["Comp_FITC"]]
    bright = np.asarray(engine.values(c, "FITC-A")) > 5_000
    assert abs(np.median(np.asarray(engine.values(c, "PE-A"))[bright]) - 120) < 150
    assert np.median(np.asarray(engine.values(c, "PE-A@raw"))[bright]) > 3_000
    saved = client.get("/api/compwizard").json()["saved"]
    assert saved["controls"][0]["threshold"] == p["controls"][0]["threshold"] and saved["controls"][0]["auto"]
    path = tmp_path / "w.cwb"
    workspace.save(engine, path)
    client.post("/api/undo")
    assert engine.samples[ids["Tube_001"]].comp is None and engine.comp_wizard is None
    assert client.post("/api/compwizard/apply", json={**body, "controls": [{**ctl[0], "threshold": 1e7}]}).status_code == 400
    other = Engine(cache_dir=tmp_path)
    workspace.load(other, path)
    assert other.comp_wizard == saved


def test_drag_solves_a_coefficient(controls):
    """NeoFlow-style manual adjustment: levelling the bright population recovers the true spillover."""
    engine, ids = controls
    ctl = picked(engine, ids)
    compwizard.apply(engine, ctl, ids["Unstained"], None, "unstained")
    client = TestClient(create_app(engine))
    sid = ids["Comp_FITC"]
    wrong = [list(r) for r in engine.samples[sid].comp["matrix"]]
    wrong[0][1] = 0.05  # FITC -> PE is really 0.22
    r = client.post(f"/api/samples/{sid}/compensation/solve", json={"matrix": wrong, "row": 0, "col": 1})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["coefficient"] == pytest.approx(TRUE[0, 1], abs=0.01) and abs(j["bright_median"] - j["negative_median"]) < 1
    # dropped at a chosen height: the bright population's median lands there
    spec = engine.spec("PE-A")
    from cytowb.transforms import to_display
    target = float(to_display(spec, np.array([2_000.0]))[0])
    j = client.post(f"/api/samples/{sid}/compensation/solve", json={"matrix": wrong, "row": 0, "col": 1, "target_display": target}).json()
    assert j["bright_median"] == pytest.approx(2_000, rel=0.02) and j["coefficient"] < TRUE[0, 1]
    assert client.post(f"/api/samples/{sid}/compensation/solve", json={"matrix": wrong, "row": 0, "col": 0}).status_code == 400


def test_instrument_presets(tmp_path, monkeypatch):
    from synth import write_fcs

    from cytowb import presets

    for n in ("a", "b", "c"):
        write_fcs(tmp_path / f"{n}.fcs", 3_000, seed=1)
    engine = Engine(cache_dir=tmp_path)
    client = TestClient(create_app(engine))
    a = client.post("/api/samples", json={"path": str(tmp_path / "a.fcs")}).json()["added"][0]
    assert client.get(f"/api/samples/{a['id']}/comp-presets").json()["presets"] == []
    edited = [[1.0, 0.2], [0.07, 1.0]]
    engine.set_compensation(a["id"], matrix=edited)
    r = client.post(f"/api/samples/{a['id']}/comp-presets", json={"name": "panel", "auto": False}).json()
    assert [p["name"] for p in r["presets"]] == ["panel"] and r["fingerprint"]["detectors"] == ["BV421-A", "APC-A"]
    assert presets._file().parent == Path(__import__("os").environ["CYTOWB_CONFIG"])  # never the user's real file
    # not automatic: a new file keeps its own matrix; applying on request works and can be undone
    res = client.post("/api/samples", json={"path": str(tmp_path / "b.fcs")}).json()
    b = res["added"][0]
    assert res["presets"] == {} and b["compensation"]["matrix"][0][1] == 0.12
    pid = r["presets"][0]["id"]
    assert client.post(f"/api/comp-presets/{pid}/apply", json={"sample_id": b["id"], "scope": "sample"}).json()["compensation"]["matrix"] == edited
    client.post("/api/undo")
    assert engine.samples[b["id"]].comp["matrix"][0][1] == 0.12
    # automatic: applied as the next file of the instrument is opened, and reported
    client.post(f"/api/samples/{a['id']}/comp-presets", json={"name": "panel", "auto": True})
    res = client.post("/api/samples", json={"path": str(tmp_path / "c.fcs")}).json()
    assert res["presets"] == {"panel": 1} and res["added"][0]["compensation"]["matrix"] == edited
    assert res["added"][0]["compensation"]["acquisition"][0][1] == 0.12  # the file's own matrix is still known
    assert len(client.get(f"/api/samples/{a['id']}/comp-presets").json()["presets"]) == 1  # same name replaced
    pid = client.get(f"/api/samples/{a['id']}/comp-presets").json()["presets"][0]["id"]
    assert client.delete(f"/api/comp-presets/{pid}").status_code == 200 and client.delete(f"/api/comp-presets/{pid}").status_code == 404


def test_controls_named_after_the_dye(tmp_path):
    """"PE.fcs", "FITC.fcs": files named after one detector are single-stain controls; other names are not."""
    for k, name in enumerate(["FITC", "PE", "apc", "sham", "PE sample"]):
        write(tmp_path / f"{name}.fcs", 2_000, 40 + k, (k % 3,))
    engine = Engine(cache_dir=tmp_path)
    ids = {p.stem: engine.add_sample(str(p)).id for p in sorted(tmp_path.glob("*.fcs"))}
    s = {e["sample_id"]: e for e in compwizard.suggest(engine)["samples"]}
    assert [(s[ids[n]]["role"], s[ids[n]]["detector"]) for n in ("FITC", "PE", "apc")] == [("single", "FITC-A"), ("single", "PE-A"), ("single", "APC-A")]
    assert s[ids["sham"]]["role"] == "none" and s[ids["PE sample"]]["role"] == "none"


def test_positive_band_and_spreading_matrix(controls):
    """The positive population as a band (FlowJo 11's form), and the spillover spreading matrix of the controls."""
    from cytowb.engine import spreading

    engine, ids = controls
    singles = [{"sample_id": ids["Comp_FITC"], "detector": "FITC-A"}, {"sample_id": ids["Comp_PE"], "detector": "PE-A"},
               {"sample_id": ids["APC single"], "detector": "APC-A"}]
    un = ids["Unstained"]
    above = compwizard.compute(engine, singles, un)
    assert all(c["upper"] is None and c["upper_display"] is None for c in above["controls"]) and "spread" not in above
    band = compwizard.compute(engine, singles, un, positive="band", spread=True)
    for a, b in zip(above["controls"], band["controls"]):
        # proposed: median +- 2 robust SD of the events above the first line, on the axis scale
        s = engine.samples[b["sample_id"]]
        raw = np.asarray(s.data.events[s.data.channel_index(b["detector"])], dtype=np.float64)
        d = compwizard.to_display(engine.spec(b["detector"]), raw[raw >= a["threshold"]])
        mid, sd = np.median(d), 1.4826 * np.median(np.abs(d - np.median(d)))
        assert b["method"] == "band" and b["threshold_display"] == pytest.approx(mid - 2 * sd, abs=1e-6) and b["upper_display"] == pytest.approx(mid + 2 * sd, abs=1e-6)
        assert b["n_positive"] == int(((raw >= b["threshold"]) & (raw < b["upper"])).sum()) < a["n_positive"]
    assert np.allclose(np.array(band["matrix"]), TRUE, atol=0.01)
    # a line the user placed stays; an upper line the user placed is used; one below the lower line is refused
    fixed = compwizard.compute(engine, [{**singles[0], "threshold": 3000.0, "upper": 40_000.0}, *singles[1:]], un, positive="band")
    assert (fixed["controls"][0]["method"], fixed["controls"][0]["threshold"], fixed["controls"][0]["upper"]) == ("manual", 3000.0, 40_000.0)
    with pytest.raises(ValueError):
        compwizard.compute(engine, [{**singles[0], "threshold": 3000.0, "upper": 2000.0}, *singles[1:]], un, positive="band")
    assert compwizard.compute(engine, [{**singles[0], "upper": 40_000.0}, *singles[1:]], un)["controls"][0]["upper"] is None  # not a band: ignored
    # spreading matrix: Nguyen's formula on the compensated values of the same populations
    sp = band["spread"]
    assert sp["names"] == DET and [r["name"] for r in sp["rows"]] == DET and all(r["reason"] is None for r in sp["rows"])
    inv = np.linalg.inv(np.array(band["matrix"]))

    def comp(sid, keep):
        s = engine.samples[sid]
        raw = np.asarray([np.asarray(s.data.events[s.data.channel_index(d)])[keep] for d in DET], dtype=np.float64)
        return (raw.T @ inv).T

    c = band["controls"][1]
    s = engine.samples[c["sample_id"]]
    v = np.asarray(s.data.events[s.data.channel_index("PE-A")], dtype=np.float64)
    pos, neg = comp(c["sample_id"], (v >= c["threshold"]) & (v < c["upper"])), comp(un, slice(None))
    ss, delta = spreading(pos, neg, 1)
    row = sp["rows"][1]
    assert row["values"][1] is None and row["values"][0] == pytest.approx(ss[0]) and row["values"][2] == pytest.approx(ss[2]) and row["delta"] == pytest.approx(delta)
    sigma = lambda x: np.percentile(x, 84, axis=1) - np.median(x, axis=1)  # noqa: E731
    assert ss[2] == pytest.approx(np.sqrt(max(sigma(pos)[2] ** 2 - sigma(neg)[2] ** 2, 0.0)) / np.sqrt(delta))
    assert row["total"][2] == pytest.approx(ss[2] * np.sqrt(delta)) and row["n_pos"] == pos.shape[1]
    # with a matrix computed another way (AutoSpill's): the same populations, compensated with that matrix
    other = np.array(band["matrix"])
    other[1, 2] += 0.05
    given = compwizard.compute(engine, singles, un, positive="band", spread=True, spread_matrix=(DET[::-1], other[::-1, ::-1].tolist()))["spread"]
    inv2 = np.linalg.inv(other)
    raw_pos = np.asarray([np.asarray(s.data.events[s.data.channel_index(d)])[(v >= c["threshold"]) & (v < c["upper"])] for d in DET], dtype=np.float64)
    u = engine.samples[un]
    raw_neg = np.asarray([np.asarray(u.data.events[u.data.channel_index(d)]) for d in DET], dtype=np.float64)
    ss2, _ = spreading((raw_pos.T @ inv2).T, (raw_neg.T @ inv2).T, 1)
    assert given["rows"][1]["values"][2] == pytest.approx(ss2[2]) and given["rows"][1]["values"][2] != pytest.approx(row["values"][2])
    with pytest.raises(ValueError):
        compwizard.compute(engine, singles, un, spread=True, spread_matrix=(["FITC-A", "PE-A"], [[1, 0], [0, 1]]))
    # through the API, and kept with the workspace
    client = TestClient(create_app(engine))
    body = {"controls": singles, "unstained_id": un, "positive": "band"}
    assert client.post("/api/compwizard/spread", json=body).json()["rows"][1]["values"][0] == pytest.approx(ss[0])
    line = band["controls"][0]["upper_display"] - 0.02
    moved = client.post("/api/compwizard/preview", json={**body, "controls": [{**singles[0], "upper_display": line}, *singles[1:]]}).json()
    assert moved["controls"][0]["upper_display"] == pytest.approx(line, abs=1e-6)
    assert client.post("/api/compwizard/apply", json=body).status_code == 200
    assert engine.comp_wizard["positive"] == "band" and engine.comp_wizard["controls"][0]["upper"] == pytest.approx(band["controls"][0]["upper"])


def test_short_dye_names_and_bright_unstained(tmp_path):
    """Controls named by a short form of the dye ("PB", "AF488"), and the note for an unstained control that is
    brighter than a control's own negative events."""
    det = ["Pacific Blue-A", "Alexa Fluor 488-A", "PE-A"]
    rng = np.random.default_rng(0)

    def write_one(name, stained, background):
        n = 6_000
        raw = rng.normal(background, 60, (n, 3))
        if stained is not None:
            raw[:, stained] += np.where(rng.random(n) < 0.4, rng.lognormal(np.log(20_000), 0.4, n), 0.0)
        ev = np.column_stack([rng.normal(90_000, 9_000, n), rng.normal(45_000, 6_000, n), raw])
        with open(tmp_path / name, "wb") as fh:
            flowio.create_fcs(fh, ev.astype(np.float32).flatten(), ["FSC-A", "SSC-A", *det])

    write_one("PB.fcs", 0, 120)
    write_one("comp AF488 beads.fcs", 1, 120)
    write_one("PE.fcs", 2, 120)
    write_one("Unstained.fcs", None, 900)  # far brighter than the negatives of the controls
    write_one("Tube_PB_day3.fcs", None, 120)  # a sample: "PB" is only part of its name
    engine = Engine(cache_dir=tmp_path)
    ids = {p.name: engine.add_sample(str(p)).id for p in sorted(tmp_path.glob("*.fcs"))}
    found = {e["sample_id"]: e for e in compwizard.suggest(engine)["samples"]}
    assert (found[ids["PB.fcs"]]["role"], found[ids["PB.fcs"]]["detector"], found[ids["PB.fcs"]]["by"]) == ("single", "Pacific Blue-A", "name")
    assert (found[ids["comp AF488 beads.fcs"]]["detector"], found[ids["comp AF488 beads.fcs"]]["by"]) == ("Alexa Fluor 488-A", "name")
    assert found[ids["PE.fcs"]]["detector"] == "PE-A" and found[ids["Tube_PB_day3.fcs"]]["role"] == "none"
    assert compwizard._short_names("alexafluor647") == ["af647", "ax647", "a647", "alexa647"] and compwizard._short_names("pe") == []
    controls = [{"sample_id": ids["PB.fcs"], "detector": det[0]}, {"sample_id": ids["comp AF488 beads.fcs"], "detector": det[1]}, {"sample_id": ids["PE.fcs"], "detector": det[2]}]
    r = compwizard.compute(engine, controls, ids["Unstained.fcs"])
    assert all(c["unstained_brighter"] and c["unstained_shift"] > 3 for c in r["controls"])
    # an unstained control like the controls' negatives, and no unstained control: no note
    write_one("Unstained2.fcs", None, 120)
    fair = engine.add_sample(str(tmp_path / "Unstained2.fcs")).id
    assert all(not c["unstained_brighter"] and abs(c["unstained_shift"]) < 0.5 for c in compwizard.compute(engine, controls, fair)["controls"])
    assert all(c["unstained_shift"] is None and not c["unstained_brighter"] for c in compwizard.compute(engine, controls, None, None, "internal")["controls"])


def test_log_axis_with_values_below_zero(controls):
    """A log axis (as a FlowJo 11 workbench sets it) cannot place values at or below zero: the proposed line and the
    histograms are made from the rest, and the events below zero count as negative."""
    from cytowb.transforms import TransformSpec

    engine, ids = controls
    for d in DET:
        engine.set_transform(d, TransformSpec(kind="log", t=10.0 ** 5.4, m=5.4))
    singles = [{"sample_id": ids["Comp_FITC"], "detector": "FITC-A"}, {"sample_id": ids["Comp_PE"], "detector": "PE-A"},
               {"sample_id": ids["APC single"], "detector": "APC-A"}]
    s = engine.samples[ids["Comp_FITC"]]
    assert (np.asarray(s.data.events[s.data.channel_index("FITC-A")]) <= 0).any()
    for un, negative in ((None, "internal"), (ids["Unstained"], "unstained")):
        r = compwizard.compute(engine, singles, un, None, negative)
        assert r["complete"] and np.allclose(np.array(r["matrix"]), TRUE, atol=0.02)
        assert all(sum(c["hist"]) == c["n_parent"] and 0 < c["threshold_display"] < 1 and 38 < c["pct_positive"] < 42 for c in r["controls"])
