"""R is optional: without it nothing breaks and the R features answer 501; with PeacoQC installed it runs."""

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cytowb import rbridge
from cytowb.api import create_app
from cytowb.engine import Engine


@pytest.fixture()
def no_r(monkeypatch):
    monkeypatch.setenv("CYTOWB_RSCRIPT", "none")
    monkeypatch.setattr(rbridge, "_cache", None)
    yield
    rbridge._cache = None


def test_everything_works_without_r(no_r, fcs_path, tmp_path):
    cap = rbridge.capabilities()
    assert cap == {"available": False, "rscript": None, "version": None, "packages": {p: None for p in rbridge.PACKAGES}}
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    client = TestClient(create_app(engine))
    c = client.get("/api/capabilities").json()
    assert c["r"]["available"] is False and set(c["python"]) == {"umap", "openTSNE", "flowsom", "phenograph", "pacmap", "MulticoreTSNE"}
    assert client.get("/api/state").status_code == 200
    r = client.post("/api/derive/qc/peacoqc", json={"sample_id": s.id, "channels": ["BV421-A", "APC-A"]})
    assert r.status_code == 501 and s.data.path == str(fcs_path)
    with pytest.raises(RuntimeError):
        rbridge.peacoqc(engine, s.id, ["BV421-A"])


def test_peacoqc_when_installed(fcs_path, tmp_path, monkeypatch):
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "PeacoQC"):
        rbridge._cache = None
        pytest.skip("R with PeacoQC is not installed here")
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    client = TestClient(create_app(engine))
    r = client.post("/api/derive/qc/peacoqc", json={"sample_id": s.id, "channels": ["FSC-A", "SSC-A", "BV421-A", "APC-A"]})
    assert r.status_code == 200, r.text
    j = r.json()
    v = np.asarray(engine.values(s, "PeacoQC"))
    assert set(np.unique(v).tolist()) <= {0.0, 1.0} and j["n_removed"] == int((v == 0).sum()) and j["n_events"] == 50_000
    gate = next(g for g in s.gates.values() if g.name == "PeacoQC good")
    assert engine.count(s, gate.id) == 50_000 - j["n_removed"]
    assert s.data.path != str(fcs_path)  # the original file is left alone
    rbridge._cache = None


def test_peacoqc_flags_a_disturbed_stretch(tmp_path, monkeypatch):
    import flowio
    from synth import CHANNELS, make_events

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "PeacoQC"):
        rbridge._cache = None
        pytest.skip("R with PeacoQC is not installed here")
    ev = make_events(60_000, 3)
    ev[30_000:34_000, 2:4] *= 0.3  # a stretch of the acquisition where the fluorescence signal drops
    with open(tmp_path / "x.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), CHANNELS)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(tmp_path / "x.fcs"))
    r = rbridge.peacoqc(engine, s.id, ["FSC-A", "SSC-A", "BV421-A", "APC-A"])
    v = np.asarray(engine.values(s, "PeacoQC"))
    assert (v[30_000:34_000] == 0).all() and r["n_removed"] < 12_000 and (v[:20_000] == 1).all()
    rbridge._cache = None


def test_quality_badge_runs_peacoqc_without_changing_the_sample(tmp_path, monkeypatch):
    import flowio
    from synth import CHANNELS, make_events

    from cytowb import workspace

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "PeacoQC"):
        rbridge._cache = None
        pytest.skip("R with PeacoQC is not installed here")
    ev = make_events(60_000, 3)
    ev[30_000:34_000, 2:4] *= 0.3  # a stretch of the acquisition where the fluorescence signal drops
    with open(tmp_path / "x.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), CHANNELS)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(tmp_path / "x.fcs"))
    client = TestClient(create_app(engine))
    assert client.get("/api/state").json()["samples"][0]["quality"] is None
    r = client.post(f"/api/samples/{s.id}/quality")
    assert r.status_code == 200, r.text
    q = r.json()["quality"]
    assert q["method"] == "PeacoQC" and 100 * 4_000 / 60_000 <= q["removed_pct"] < 20 and q["channels"] >= 2
    assert s.data.path == str(tmp_path / "x.fcs") and not engine.has_channel(s, "PeacoQC") and not s.gates  # nothing added
    workspace.save(engine, tmp_path / "q.cwb")
    fresh = Engine(cache_dir=tmp_path)
    workspace.load(fresh, tmp_path / "q.cwb")
    assert next(iter(fresh.samples.values())).quality == q  # kept in the workspace file
    assert client.post("/api/samples/nope/quality").status_code == 404
    rbridge._cache = None


def test_flowai_when_installed(tmp_path, monkeypatch):
    import flowio
    from synth import CHANNELS, make_events

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "flowAI"):
        rbridge._cache = None
        pytest.skip("R with flowAI is not installed here")
    ev = make_events(60_000, 3)
    # events arrive at random (about 200 / s); for events 30000-34000 the flow rate surges tenfold
    gaps = np.random.default_rng(5).exponential(1 / 200, 60_000)
    gaps[30_000:34_000] /= 10
    ev[:, 4] = np.cumsum(gaps)
    with open(tmp_path / "x.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), CHANNELS)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(tmp_path / "x.fcs"))
    client = TestClient(create_app(engine))
    r = client.post("/api/derive/qc/flowai", json={"sample_id": s.id, "channels": ["FSC-A", "SSC-A", "BV421-A", "APC-A"]})
    assert r.status_code == 200, r.text
    v = np.asarray(engine.values(s, "flowAI"))
    j = r.json()
    print("flowAI removed", j["n_removed"], "inside", int((v[30_000:34_000] == 0).sum()), "outside", int((np.r_[v[:29_000], v[35_000:]] == 0).sum()))
    assert set(np.unique(v).tolist()) <= {0.0, 1.0} and j["n_removed"] == int((v == 0).sum()) and j["package"] == "flowAI"
    outside = np.r_[v[:29_000], v[35_000:]]
    assert (v[30_000:34_000] == 0).mean() > 0.9 and (outside == 0).mean() < 0.1  # the surge is flagged, the rest kept
    assert any(g.name == "flowAI good" for g in s.gates.values())
    rbridge._cache = None


def test_autospill_when_installed(monkeypatch, tmp_path):
    from pathlib import Path

    d = Path(__file__).parents[2] / "testdata/public/aria3_zenodo18212341/FCS_raw/Apoptosis_pIC"
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("autospill") or not d.is_dir():
        rbridge._cache = None
        pytest.skip("R with autospill, or the public Aria controls, are not available here")
    engine = Engine(cache_dir=tmp_path)
    ids = {n: engine.add_sample(str(d / n)).id for n in ("WT_apotracker_single_control.fcs", "WT_zombie_single.fcs", "mCherry_single.fcs", "RLRb_mCherry_pIC_rep1.fcs")}
    client = TestClient(create_app(engine))
    controls = [{"sample_id": ids["WT_apotracker_single_control.fcs"], "detector": "Alexa Fluor 488-A"},
                {"sample_id": ids["WT_zombie_single.fcs"], "detector": "APC-Cy7-A"}, {"sample_id": ids["mCherry_single.fcs"], "detector": "PI-A"}]
    before = [list(r) for r in engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp["matrix"]]
    # shown first: the matrix comes back and nothing is changed; then it is used as given
    pre = client.post("/api/compwizard/autospill/preview", json={"controls": controls})
    assert pre.status_code == 200, pre.text
    shown = pre.json()
    assert shown["detectors"] == ["APC-Cy7-A", "Alexa Fluor 488-A", "PI-A"] and "samples" not in shown
    assert engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp["matrix"] == before
    sp = client.post("/api/compwizard/spread", json={"controls": controls, "negative": "internal", "detectors": shown["detectors"], "matrix": shown["matrix"]})
    assert sp.status_code == 200 and [r["name"] for r in sp.json()["rows"]] == [c["detector"] for c in controls]
    use = client.post("/api/compwizard/use", json={"controls": controls, "detectors": shown["detectors"], "matrix": shown["matrix"]})
    assert use.status_code == 200 and len(use.json()["applied"]) == 4
    assert engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp["matrix"] == shown["matrix"]
    assert client.post("/api/compwizard/use", json={"controls": controls, "detectors": shown["detectors"][::-1], "matrix": shown["matrix"]}).status_code == 400
    assert client.post("/api/undo").status_code == 200 and engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp["matrix"] == before
    r = client.post("/api/compwizard/autospill", json={"controls": controls})
    assert r.status_code == 200, r.text
    out = r.json()
    assert len(out["applied"]) == 4 and out["scatter"] == ["FSC-A", "SSC-A"] and out["iterations"] >= 2 and out["error_last"] < 1e-4
    assert [g["detector"] for g in out["gates"]] and all(0 < g["gated"] <= g["events"] for g in out["gates"])
    comp = engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp
    m = np.asarray(comp["matrix"])
    assert np.allclose(m, np.asarray(shown["matrix"]))  # the same matrix as the one shown
    print("autospill", comp["detectors"], np.round(m * 100, 2).tolist())
    assert comp["detectors"] == ["APC-Cy7-A", "Alexa Fluor 488-A", "PI-A"] and np.allclose(np.diag(m), 1) and m.tolist() != before
    assert np.abs(m - np.eye(3)).max() < 0.2  # small spillovers for these three dyes
    # the package returns the dyes in its own order: the same controls given in another order give the same matrix
    r2 = client.post("/api/compwizard/autospill", json={"controls": controls[::-1]})
    assert r2.status_code == 200, r2.text
    assert np.allclose(np.asarray(engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp["matrix"]), m)
    client.post("/api/undo")
    client.post("/api/undo")
    assert engine.samples[ids["RLRb_mCherry_pIC_rep1.fcs"]].comp["matrix"] == before
    rbridge._cache = None


def test_scatter_parameters_for_autospill(tmp_path):
    """FSC-A / SSC-A are the package default; other names (a scatter detector named after its laser) are passed on."""
    from types import SimpleNamespace as NS

    def sample(names):
        return NS(data=NS(channels=[NS(name=n) for n in names]))

    assert rbridge._scatter_pair(sample(["FSC-A", "FSC-H", "SSC-A", "PE-A"])) is None
    assert rbridge._scatter_pair(sample(["FSC-A", "FSC-H", "SSC (Violet)-A", "SSC (Violet)-H", "PE-A"])) == ["FSC-A", "SSC (Violet)-A"]
    assert rbridge._scatter_pair(sample(["FSC-H", "SSC-H", "FL1-H"])) == ["FSC-H", "SSC-H"]
    with pytest.raises(ValueError):
        rbridge._scatter_pair(sample(["FL1-H", "FL2-H"]))


def test_flowvs_and_mem_when_installed(monkeypatch, tmp_path):
    from synth import write_fcs

    from cytowb import derive, workspace

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "flowVS", "MEM"):
        rbridge._cache = None
        pytest.skip("R with flowVS and MEM is not installed here")
    write_fcs(tmp_path / "a.fcs", 6_000, seed=1)
    write_fcs(tmp_path / "b.fcs", 6_000, seed=2)
    engine = Engine(cache_dir=tmp_path)
    a, b = engine.add_sample(str(tmp_path / "a.fcs")), engine.add_sample(str(tmp_path / "b.fcs"))
    path = derive.concatenate(engine, [{"sample_id": a.id}, {"sample_id": b.id}], "j")
    c = engine.add_sample(str(path))
    ch = ["BV421-A", "APC-A"]
    derive.run(engine, c.id, "flowsom", ch, params={"n_clusters": 4, "xdim": 5, "ydim": 5})
    client = TestClient(create_app(engine))
    body = {"sample_id": c.id, "cluster": "FlowSOM", "channels": ch}
    assert client.post("/api/derive/mem", json=body).status_code == 400  # no cofactors yet
    r = client.post("/api/derive/cofactors/estimate", json={"sample_id": c.id, "channels": ch})
    assert r.status_code == 200, r.text
    est = r.json()["estimated"]
    print("flowVS", est)
    assert set(est) == set(ch) and all(v is None or v > 0 for v in est.values())
    r = client.put("/api/derive/cofactors", json={"cofactors": {"BV421-A": 150.0, "APC-A": 150.0}})
    assert r.json()["cofactors"]["APC-A"] == {"value": 150.0, "source": "manual"}
    assert client.put("/api/derive/cofactors", json={"cofactors": {"APC-A": 0}}).status_code == 400
    r = client.post("/api/derive/mem", json=body)
    assert r.status_code == 200, r.text
    m = r.json()
    s = np.asarray(m["scores"])
    print("MEM", m["clusters"], np.round(s, 1).tolist())
    assert m["clusters"] == [1, 2, 3, 4] and s.shape == (4, 2) and np.abs(s).max() == pytest.approx(10) and m["cofactors"] == [150.0, 150.0]
    # the cluster with the brightest CD4 (BV421) has the highest CD4 score
    med = [np.median(np.asarray(engine.values(c, "BV421-A"))[np.rint(np.asarray(engine.values(c, "FlowSOM"))) == k]) for k in m["clusters"]]
    assert int(np.argmax(s[:, 0])) == int(np.argmax(med))
    # MAGpop is the median of the transformed values (the package's definition), checked against numpy
    k = m["clusters"][0]
    x = np.arcsinh(np.asarray(engine.values(c, "BV421-A"), dtype=np.float64) / 150.0)[np.rint(np.asarray(engine.values(c, "FlowSOM"))) == k]
    assert m["detail"]["MAGpop"][0][0] == pytest.approx(float(np.median(x)), abs=2e-3)
    w = tmp_path / "w.cwb"
    workspace.save(engine, w)
    other = Engine(cache_dir=tmp_path)
    workspace.load(other, w)
    assert other.cofactors["BV421-A"]["value"] == 150.0
    rbridge._cache = None


def test_trex_when_installed(monkeypatch, tmp_path):
    import flowio
    from synth import CHANNELS, make_events

    from cytowb import derive

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("FNN", "fancycut"):
        rbridge._cache = None
        pytest.skip("R with the packages T-REX needs is not installed here")
    # condition B has an extra population that A lacks: bright in both colours
    a, b = make_events(4_000, 1), make_events(5_000, 2)
    b[:1_000, 2:4] = np.random.default_rng(0).normal(60_000, 3_000, (1_000, 2))
    for name, ev in (("a", a), ("b", b)):
        with open(tmp_path / f"{name}.fcs", "wb") as fh:
            flowio.create_fcs(fh, ev.flatten(), CHANNELS)
    engine = Engine(cache_dir=tmp_path)
    sa, sb = engine.add_sample(str(tmp_path / "a.fcs")), engine.add_sample(str(tmp_path / "b.fcs"))
    c = engine.add_sample(str(derive.concatenate(engine, [{"sample_id": sa.id}, {"sample_id": sb.id}], "j")))
    client = TestClient(create_app(engine))
    body = {"sample_id": c.id, "x": "BV421-A", "y": "APC-A", "group_a": [1], "group_b": [2]}
    assert client.post("/api/derive/trex", json={**body, "group_b": [1]}).status_code == 400
    r = client.post("/api/derive/trex", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    v = np.asarray(engine.values(c, "TREX"), dtype=np.float64)
    assert j["n_per_condition"] == 4_000 and (v >= 0).sum() == 8_000 and (v == -1).sum() == 1_000 and v.max() <= 100
    extra = np.zeros(9_000, dtype=bool)
    extra[4_000:5_000] = True
    used = v >= 0
    print("T-REX extra population median", np.median(v[extra & used]), "rest", np.median(v[~extra & used]), j["n_ge95"])
    assert np.median(v[extra & used]) >= 95 and 30 <= np.median(v[~extra & used]) <= 70
    # the value is the share of condition-B cells among the 60 nearest neighbours: a multiple of 100 / 60
    assert np.allclose((v[used] * 60 / 100), np.rint(v[used] * 60 / 100), atol=1e-3)
    rbridge._cache = None


def test_cytonorm_when_installed(monkeypatch, tmp_path):
    import flowio
    from synth import CHANNELS, make_events

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "CytoNorm"):
        rbridge._cache = None
        pytest.skip("R with CytoNorm is not installed here")
    engine = Engine(cache_dir=tmp_path)
    ids = {}
    for name, seed, gain, day in (("ref1", 1, 1.0, "d1"), ("s1", 2, 1.0, "d1"), ("ref2", 3, 1.6, "d2"), ("s2", 4, 1.6, "d2")):
        ev = make_events(20_000, seed)
        ev[:, 2:4] *= gain  # batch 2 is 1.6 times brighter in both colours
        with open(tmp_path / f"{name}.fcs", "wb") as fh:
            flowio.create_fcs(fh, ev.flatten(), CHANNELS)
        ids[name] = engine.add_sample(str(tmp_path / f"{name}.fcs")).id
        engine.set_keyword(ids[name], "Batch", day)
    client = TestClient(create_app(engine))
    ch = ["BV421-A", "APC-A"]
    body = {"references": [ids["ref1"], ids["ref2"]], "targets": [ids["s1"], ids["s2"]], "batch_key": "Batch", "channels": ch}
    # no saved cofactors: the recommended value for the kind of instrument is used (150, conventional)
    client.put("/api/derive/cofactors", json={"cofactors": {ch[0]: 150.0}})
    assert client.post("/api/derive/cytonorm", json={**body, "references": [ids["ref1"]]}).status_code == 400  # one batch only
    r = client.post("/api/derive/cytonorm", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    n1, n2 = (engine.samples[i] for i in j["added"])
    assert n1.group == "Normalized" and n1.name == "Norm_s1.fcs" and n1.comp is None and n1.keywords["Batch"] == "d1"

    def pos_median(sample):
        v = np.asarray(engine.values(sample, "BV421-A"), dtype=np.float64)
        return float(np.median(v[v > 3_000]))

    before = pos_median(engine.samples[ids["s2"]]) / pos_median(engine.samples[ids["s1"]])
    after = pos_median(n2) / pos_median(n1)
    print("CytoNorm ratio of CD4+ medians batch2 / batch1: before", round(before, 3), "after", round(after, 3))
    assert 1.5 < before < 1.7 and 0.93 < after < 1.07
    # scatter (not normalised) is untouched
    np.testing.assert_allclose(np.asarray(engine.values(n1, "FSC-A")), np.asarray(engine.values(engine.samples[ids["s1"]], "FSC-A")), rtol=1e-5)
    assert j["cofactors"] == {"BV421-A": 150.0, "APC-A": 150.0}
    # testCV (is the clustering free of batch effects?): one CV per cluster for 5, 10 and 15 clusters
    assert [t["n_clus"] for t in j["test_cv"]] == [5, 10, 15] and [len(t["cv"]) for t in j["test_cv"]] == [5, 10, 15]
    print("CytoNorm testCV, largest CV:", {t["n_clus"]: max(v for v in t["cv"] if v is not None) for t in j["test_cv"]})
    # evaluation with cyCombine's measures: the batch difference between the two samples is mostly gone
    if rbridge.has("cyCombine", "data.table", "emdist"):
        ev = j["evaluation"]
        print("CytoNorm evaluation:", ev)
        assert "error" not in ev and ev["emd_reduction"] > 0.5 and ev["batches"] == ["d1", "d2"] and ev["events"] == 40_000
    # testCV alone, before any correction: nothing is added; a chosen number of clusters is tested as well
    n = len(engine.samples)
    r = client.post("/api/derive/batch/cv", json={**body, "clusters": 7})
    assert r.status_code == 200, r.text
    assert [t["n_clus"] for t in r.json()["test_cv"]] == [5, 7, 10, 15] and r.json()["files"] == [] and len(engine.samples) == n
    assert client.post("/api/derive/batch/cv", json={**body, "method": "cycombine"}).status_code == 400
    assert client.post("/api/derive/batch", json={**body, "clusters": 2}).status_code == 400
    # 5 clusters instead of 10, and no clustering at all (QuantileNorm on all cells): both remove the batch difference here
    for k in (5, 0):
        r = client.post("/api/derive/batch", json={**body, "clusters": k, "evaluate": False})
        assert r.status_code == 200, r.text
        jk = r.json()
        m1, m2 = (engine.samples[i] for i in jk["added"])
        ratio = pos_median(m2) / pos_median(m1)
        print("CytoNorm clusters", k, "after", round(ratio, 3))
        assert jk["n_clus"] == k and 0.93 < ratio < 1.07 and (jk["test_cv"] is None) == (k == 0)
        assert ("no clustering" if k == 0 else "nClus 5") in str(m1.keywords)
    # without controls (CytoNorm 2.0): one aggregate per batch stands in for the control
    all4 = [ids[k] for k in ("ref1", "s1", "ref2", "s2")]
    one = client.post("/api/derive/batch", json={"method": "cytonorm_aggregate", "targets": all4[:2], "batch_key": "Batch", "channels": ch})
    assert one.status_code == 400  # one batch only
    r = client.post("/api/derive/batch", json={"method": "cytonorm_aggregate", "targets": all4, "batch_key": "Batch", "channels": ch})
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["aggregate"] and len(j["added"]) == 4
    a1, a2 = engine.samples[j["added"][1]], engine.samples[j["added"][3]]
    after = pos_median(a2) / pos_median(a1)
    print("CytoNorm without controls: after", round(after, 3))
    assert 0.93 < after < 1.07
    rbridge._cache = None


def _batch_samples(engine, tmp_path, n=6_000):
    """Four samples in two batches; batch 2 is 1.6 times brighter in both colours."""
    import flowio
    from synth import CHANNELS, make_events

    ids = {}
    for name, seed, gain, day, cond in (("a1", 1, 1.0, "d1", "ctrl"), ("b1", 2, 1.0, "d1", "treated"), ("a2", 3, 1.6, "d2", "ctrl"), ("b2", 4, 1.6, "d2", "treated")):
        ev = make_events(n, seed)
        ev[:, 2:4] *= gain
        with open(tmp_path / f"{name}.fcs", "wb") as fh:
            flowio.create_fcs(fh, ev.flatten(), CHANNELS)
        ids[name] = engine.add_sample(str(tmp_path / f"{name}.fcs")).id
        engine.set_keyword(ids[name], "Batch", day)
        engine.set_keyword(ids[name], "Condition", cond)
    return ids


def test_cycombine_when_installed(monkeypatch, tmp_path):
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("cyCombine", "data.table"):
        rbridge._cache = None
        pytest.skip("R with cyCombine is not installed here")
    engine = Engine(cache_dir=tmp_path)
    ids = _batch_samples(engine, tmp_path)
    client = TestClient(create_app(engine))
    ch = ["BV421-A", "APC-A"]
    body = {"method": "cycombine", "targets": list(ids.values()), "batch_key": "Batch", "channels": ch, "condition_key": "Condition"}
    assert client.post("/api/derive/batch", json={**body, "targets": [ids["a1"], ids["b1"]]}).status_code == 400  # one batch
    # every batch holds one condition only: batch and condition cannot be told apart
    r = client.post("/api/derive/batch", json={**body, "condition_key": "Batch"})
    assert r.status_code == 400 and "区別できません" in r.json()["detail"]
    r = client.post("/api/derive/batch", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["method"] == "cyCombine" and j["covar"] == "Condition" and j["cofactors"] == {"BV421-A": 150.0, "APC-A": 150.0}
    if rbridge.has("emdist"):
        ev = j["evaluation"]
        print("cyCombine evaluation:", ev)
        assert "error" not in ev and ev["emd_reduction"] > 0.5 and ev["mad_score"] < 0.2 and ev["events"] == 24_000
    off = client.post("/api/derive/batch", json={**body, "evaluate": False})
    assert off.status_code == 200 and off.json()["evaluation"] is None
    for i in off.json()["added"]:
        engine.remove_sample(i)
    new = [engine.samples[i] for i in j["added"]]
    assert new[0].name == "cyCombine_a1.fcs" and new[0].comp is None and new[0].keywords["Condition"] == "ctrl"

    def pos_median(sample):
        v = np.asarray(engine.values(sample, "BV421-A"), dtype=np.float64)
        return float(np.median(v[v > 3_000]))

    before = pos_median(engine.samples[ids["a2"]]) / pos_median(engine.samples[ids["a1"]])
    after = pos_median(new[2]) / pos_median(new[0])
    print("cyCombine ratio of CD4+ medians batch2 / batch1: before", round(before, 3), "after", round(after, 3), j["nodes"], j["single_batch_nodes"])
    assert 1.5 < before < 1.7 and 0.9 < after < 1.1
    np.testing.assert_allclose(np.asarray(engine.values(new[0], "FSC-A")), np.asarray(engine.values(engine.samples[ids["a1"]], "FSC-A")), rtol=1e-5)
    rbridge._cache = None


def test_harmony_in_the_guided_preparation(monkeypatch, tmp_path):
    from cytowb import derive, guided

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("harmony", "data.table"):
        rbridge._cache = None
        pytest.skip("R with harmony is not installed here")
    engine = Engine(cache_dir=tmp_path)
    ids = _batch_samples(engine, tmp_path, n=3_000)
    path = derive.concatenate(engine, [{"sample_id": i, "gate_id": None} for i in ids.values()], folder=str(tmp_path))
    merged = engine.add_sample(str(path))
    rows = [{"name": n, "category": "fluorescence" if n.endswith("421-A") or n.startswith("APC") else "scatter", "transform": "arcsinh", "cofactor": 150.0}
            for n in ("FSC-A", "SSC-A", "BV421-A", "APC-A")]
    prep = {"rows": rows, "scale": "robust_mad", "clip": 5, "block": False, "pca": 3}
    plain, _ = guided.prepare(engine, merged, prep)
    with pytest.raises(ValueError):
        guided.prepare(engine, merged, {**prep, "pca": 0, "harmony": "Batch"})  # needs PCA
    with pytest.raises(ValueError):
        guided.prepare(engine, merged, {**prep, "harmony": "NoSuchKey"})
    x, info = guided.prepare(engine, merged, {**prep, "harmony": "Batch"})
    assert x.shape == plain.shape and info["harmony"]["batches"] == {"d1": 6_000, "d2": 6_000}
    batch = np.repeat([0, 0, 1, 1], 3_000)

    def gap(m):  # distance between the batch means, in units of the pooled spread
        return float(np.linalg.norm(m[batch == 0].mean(0) - m[batch == 1].mean(0)) / m.std(0).mean())

    print("Harmony", info["harmony"]["version"], "batch gap before", round(gap(plain), 3), "after", round(gap(x), 3))
    assert gap(x) < 0.5 * gap(plain)
    _, info = guided.prepare(engine, merged, {**prep, "harmony": "sample"})
    assert len(info["harmony"]["batches"]) == 4
    rbridge._cache = None


def test_flowsom_auto_k(monkeypatch, tmp_path):
    """The number of metaclusters is chosen by the R FlowSOM package from the SOM built here."""
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("FlowSOM"):
        pytest.skip("R FlowSOM is not installed")
    from cytowb import derive
    engine = Engine(cache_dir=tmp_path)
    from synth import write_fcs

    write_fcs(tmp_path / "k.fcs", 20_000, seed=3)
    s = engine.add_sample(str(tmp_path / "k.fcs"))
    ch = [c.name for c in s.data.channels if c.kind == "fluoro"]
    r = derive.run(engine, s.id, "flowsom", ch, params={"xdim": 7, "ydim": 7}, auto_k=20, folder=str(tmp_path / "out"))
    assert 2 <= r["auto_k"]["k"] <= 20 and r["n_clusters"] == r["auto_k"]["k"]
    labels = np.asarray(engine.values(s, "FlowSOM"))
    assert set(np.unique(labels)) == set(range(1, r["auto_k"]["k"] + 1))
    with pytest.raises(ValueError):
        derive.run(engine, s.id, "flowsom", ch, params={"xdim": 5, "ydim": 5}, auto_k=25, folder=str(tmp_path / "out"))
    # the labels equal those of a run asked for that number directly (same SOM, same seed)
    auto = labels.copy()
    r2 = derive.run(engine, s.id, "flowsom", ch, params={"xdim": 7, "ydim": 7, "n_clusters": r["auto_k"]["k"]}, folder=str(tmp_path / "out"))
    assert r2["auto_k"] is None and np.array_equal(auto, np.asarray(engine.values(s, "FlowSOM")))


def test_gaussnorm_when_installed(monkeypatch, tmp_path):
    """flowStats::gaussNorm: the positive peak of a brighter sample moves to the common position; the files stay."""
    import flowio
    from synth import CHANNELS, make_events

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowCore", "flowStats"):
        rbridge._cache = None
        pytest.skip("R with flowStats is not installed here")
    engine = Engine(cache_dir=tmp_path)
    ids = {}
    for name, seed, gain in (("s1", 2, 1.0), ("s2", 4, 1.6), ("s3", 5, 1.0)):
        ev = make_events(20_000, seed)
        ev[:, 2:4] *= gain  # s2 is 1.6 times brighter in both colours
        with open(tmp_path / f"{name}.fcs", "wb") as fh:
            flowio.create_fcs(fh, ev.flatten(), CHANNELS)
        ids[name] = engine.add_sample(str(tmp_path / f"{name}.fcs")).id
    client = TestClient(create_app(engine))
    ch = ["BV421-A", "APC-A"]
    assert client.post("/api/derive/batch", json={"method": "gaussnorm", "targets": [ids["s1"]], "channels": ch}).status_code == 400  # one sample
    r = client.post("/api/derive/batch", json={"method": "gaussnorm", "targets": list(ids.values()), "channels": ch})
    assert r.status_code == 200, r.text
    j = r.json()
    n1, n2, _ = (engine.samples[i] for i in j["added"])
    assert j["method"] == "gaussNorm" and n1.group == "Normalized" and n1.name == "gaussNorm_s1.fcs" and n1.comp is None

    def pos_median(sample, channel="BV421-A"):
        v = np.asarray(engine.values(sample, channel), dtype=np.float64)
        return float(np.median(v[v > 3_000]))

    before = pos_median(engine.samples[ids["s2"]]) / pos_median(engine.samples[ids["s1"]])
    after = pos_median(n2) / pos_median(n1)
    print("gaussNorm ratio of positive medians s2 / s1: before", round(before, 3), "after", round(after, 3), "failed", j["failed"],
          "low", [f["low_confidence"] for f in j["files"]])
    assert 1.5 < before < 1.7 and 0.9 < after < 1.1
    # same events in the same order; parameters that were not chosen are untouched; the sources are unchanged
    assert n2.data.n_events == engine.samples[ids["s2"]].data.n_events
    np.testing.assert_allclose(np.asarray(engine.values(n2, "FSC-A")), np.asarray(engine.values(engine.samples[ids["s2"]], "FSC-A")), rtol=1e-5)
    a, b = np.asarray(engine.values(engine.samples[ids["s2"]], "BV421-A")), np.asarray(engine.values(n2, "BV421-A"))
    from scipy.stats import spearmanr
    assert spearmanr(a, b).statistic > 0.99
    # a population by name: only its events are normalised and kept
    for sid in ids.values():
        client.post(f"/api/samples/{sid}/gates", json={"name": "Cells", "kind": "rect", "x_channel": "FSC-A", "y_channel": "SSC-A",
                                                         "vertices_display": [[0.05, 0.05], [0.95, 0.95]], "parent_id": None})
    r = client.post("/api/derive/batch", json={"method": "gaussnorm", "targets": list(ids.values()), "channels": ch, "population": "Cells"})
    assert r.status_code == 200, r.text
    g1 = engine.samples[r.json()["added"][0]]
    s1 = engine.samples[ids["s1"]]
    assert g1.data.n_events == int(engine.mask(s1, next(iter(s1.gates))).sum()) < s1.data.n_events
    assert client.post("/api/derive/batch", json={"method": "gaussnorm", "targets": list(ids.values()), "channels": ch, "population": "nope"}).status_code == 400
    rbridge._cache = None


def test_flowmeans_when_installed(monkeypatch, tmp_path):
    """flowMeans (R) as a clustering method: a parameter with cluster numbers from 1; the same seed gives the same result."""
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("flowMeans"):
        pytest.skip("R flowMeans is not installed")
    from cytowb import derive
    from synth import write_fcs

    engine = Engine(cache_dir=tmp_path)
    write_fcs(tmp_path / "m.fcs", 6_000, seed=5)
    s = engine.add_sample(str(tmp_path / "m.fcs"))
    ch = [c.name for c in s.data.channels if c.kind == "fluoro"]
    client = TestClient(create_app(engine))
    r = client.post("/api/derive/run", json={"sample_id": s.id, "method": "flowmeans", "channels": ch, "params": {"n_clusters": 3}})
    assert r.status_code == 200 and r.json()["parameters"] == ["flowMeans"] and r.json()["n_clusters"] == 3
    labels = np.asarray(engine.values(s, "flowMeans")).copy()
    assert set(np.unique(labels)) == {1, 2, 3} and labels.shape[0] == 6_000
    auto = derive.run(engine, s.id, "flowmeans", ch, folder=str(tmp_path / "out"))
    assert auto["n_clusters"] >= 2
    first = np.asarray(engine.values(s, "flowMeans")).copy()
    derive.run(engine, s.id, "flowmeans", ch, folder=str(tmp_path / "out"))
    assert np.array_equal(first, np.asarray(engine.values(s, "flowMeans")))


def test_spade_when_installed(monkeypatch, tmp_path):
    """SPADE (R, built from GitHub with r/spade_r4.5.patch): a cluster number for every event and the tree of the clusters."""
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("spade", "flowCore"):
        pytest.skip("R spade is not installed")
    from cytowb import derive
    from synth import write_fcs

    engine = Engine(cache_dir=tmp_path)
    write_fcs(tmp_path / "sp.fcs", 8_000, seed=6)
    s = engine.add_sample(str(tmp_path / "sp.fcs"))
    ch = [c.name for c in s.data.channels if c.kind == "fluoro"]
    r = derive.run(engine, s.id, "spade", ch, params={"n_clusters": 15}, folder=str(tmp_path / "out"))
    labels = np.asarray(engine.values(s, "SPADE")).copy()
    k = r["n_clusters"]
    assert r["parameters"] == ["SPADE"] and labels.shape[0] == 8_000 and 2 <= k <= 15 and labels.min() >= 1
    # a spanning tree of the clusters: one edge fewer than clusters, every cluster on an edge
    assert len(r["tree"]["edges"]) == k - 1 and {v for e in r["tree"]["edges"] for v in e} == set(range(1, k + 1)) and len(r["tree"]["xy"]) == k
    view = derive.cluster_summary(engine, s.id, "SPADE", ch[:2])
    assert view["tree"] == r["tree"] and derive.cluster_summary(engine, s.id, "SPADE", ch[:2])["rows"][0]["cluster"] == 1
    # (no check that a second run gives the same clusters: the package's density estimate draws its random sample
    # with C's rand(), which R seeds from the clock, so SPADE differs from run to run whatever the seed)
    client = TestClient(create_app(engine))
    few = client.post("/api/derive/run", json={"sample_id": s.id, "method": "spade", "channels": ch, "params": {"n_clusters": 5000}})
    assert few.status_code == 400 and "クラスタ数" in few.json()["detail"]


def test_autospectral_when_installed(monkeypatch, tmp_path):
    """Per-cell autofluorescence and WLS by the R package AutoSpectral, as a second set of unmixed channels."""
    from synth import SPEC_DETECTORS, SPEC_FLUORS, spectra, write_spectral_two_af

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("AutoSpectral", "AutoSpectralRcpp", "FlowSOM"):
        rbridge._cache = None
        pytest.skip("R with AutoSpectral and AutoSpectralRcpp is not available here")
    truth = write_spectral_two_af(tmp_path / "mix.fcs", 30_000, seed=1)
    write_spectral_two_af(tmp_path / "unstained.fcs", 20_000, seed=2, stained=())
    engine = Engine(cache_dir=tmp_path / "cache")
    (tmp_path / "cache").mkdir()
    mix, un = engine.add_sample(str(tmp_path / "mix.fcs")), engine.add_sample(str(tmp_path / "unstained.fcs"))
    s_true, _ = spectra()
    engine.set_unmixing({"detectors": SPEC_DETECTORS, "enabled": True,
                         "fluors": [{"name": n, "spectrum": s_true[k].tolist(), "source": "control"} for k, n in enumerate(SPEC_FLUORS)]})
    client = TestClient(create_app(engine))

    def rmse(suffix):
        got = np.column_stack([np.asarray(engine.values(mix, n + suffix), dtype=np.float64) for n in SPEC_FLUORS])
        return float(np.sqrt(np.mean((got - truth) ** 2)))

    r = client.post("/api/unmix/extra", json={"method": "percell", "sample_id": un.id})
    assert r.status_code == 200, r.text
    x = r.json()["unmixing"]["extra"]
    assert x["method"] == "percell" and len(x["af"]) >= 2 and len(x["af"][0]) == 16 and x["af_events"] == 20_000
    names = [c["name"] for c in next(s for s in r.json()["samples"] if s["id"] == mix.id)["channels"]]
    assert [n for n in names if n.endswith(" (AutoSpectral)")] == [*(f + " (AutoSpectral)" for f in SPEC_FLUORS), "AF (AutoSpectral)", "AF Index (AutoSpectral)"]
    ols, percell = rmse(" (OLS)"), rmse(" (AutoSpectral)")
    print("rmse OLS", ols, "per-cell AF", percell)
    assert percell < 0.25 * ols  # the autofluorescence no fluorochrome explains is what OLS gets wrong
    index = np.asarray(engine.values(mix, "AF Index (AutoSpectral)"))
    assert index.min() >= 1 and index.max() <= len(x["af"]) and np.asarray(engine.values(mix, "AF (AutoSpectral)")).mean() > 100
    # a gate on a per-cell channel works like any other
    g = client.post(f"/api/samples/{mix.id}/gates", json={"name": "F1+", "kind": "range", "x_channel": "F1 (AutoSpectral)", "vertices_display": [[0.55, 0], [1.0, 1]]})
    assert g.status_code == 200, g.text
    assert 0.3 < g.json()["gates"][-1]["count"] / 30_000 < 0.6  # 45 % of the events carry F1
    # the result is kept on disk: the same definition does not call R again
    assert list((tmp_path / "cache").glob("unmix_*.npy"))
    mix._unmix_x = None
    monkeypatch.setattr(rbridge, "autospectral_unmix", lambda *a, **k: (_ for _ in ()).throw(AssertionError("called R again")))
    assert rmse(" (AutoSpectral)") == percell
    monkeypatch.undo()
    # the autofluorescence spectra belong to the fluorochromes they were extracted with: a changed set drops them
    u = engine.unmixing
    engine.set_unmixing({**u, "fluors": u["fluors"][:3]})
    assert "extra" not in engine.unmixing and not engine.extra_names(mix)
    engine.set_unmixing(u)
    assert engine.unmixing["extra"]["method"] == "percell"
    # WLS replaces it; undo brings the per-cell channels back
    r = client.post("/api/unmix/extra", json={"method": "wls"})
    assert r.status_code == 200, r.text
    assert engine.extra_names(mix) == [f + " (WLS)" for f in SPEC_FLUORS]
    wls = np.column_stack([np.asarray(engine.values(mix, n + " (WLS)"), dtype=np.float64) for n in SPEC_FLUORS])
    raw = np.asarray(mix.data.events[[mix.data.channel_index(d) for d in SPEC_DETECTORS]], dtype=np.float64).T
    w = 1 / np.maximum(np.abs(raw.mean(axis=0)), 125)  # the weights of unmix.fcs()
    expect = raw @ (np.linalg.inv((s_true * w) @ s_true.T) @ (s_true * w)).T
    assert np.allclose(wls, expect, rtol=1e-3, atol=0.5)
    assert client.post("/api/undo").status_code == 200 and engine.unmixing["extra"]["method"] == "percell"
    assert client.post("/api/unmix/extra", json={"method": "none"}).status_code == 200 and "extra" not in engine.unmixing
    rbridge._cache = None


def test_poisson_unmixing_when_installed(monkeypatch, tmp_path):
    """Poisson (IRLS) unmixing by AutoSpectral, as unmix.fcs(method = "FastPoisson") runs it."""
    from synth import SPEC_DETECTORS, SPEC_FLUORS, spectra, write_spectral

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("AutoSpectral"):
        rbridge._cache = None
        pytest.skip("R with AutoSpectral is not available here")
    truth = write_spectral(tmp_path / "mix.fcs", 20_000, seed=1)
    engine = Engine(cache_dir=tmp_path)
    mix = engine.add_sample(str(tmp_path / "mix.fcs"))
    s_true, _ = spectra()
    engine.set_unmixing({"detectors": SPEC_DETECTORS, "enabled": True,
                         "fluors": [{"name": n, "spectrum": s_true[k].tolist(), "source": "control"} for k, n in enumerate(SPEC_FLUORS)]})
    client = TestClient(create_app(engine))
    r = client.post("/api/unmix/extra", json={"method": "poisson"})
    assert r.status_code == 200, r.text
    names = [c["name"] for c in r.json()["samples"][0]["channels"]]
    assert [n for n in names if n.endswith(" (Poisson)")] == [f + " (Poisson)" for f in SPEC_FLUORS]
    got = np.column_stack([np.asarray(engine.values(mix, n + " (Poisson)"), dtype=np.float64) for n in SPEC_FLUORS])
    ols = np.column_stack([np.asarray(engine.values(mix, n + " (OLS)"), dtype=np.float64) for n in SPEC_FLUORS])
    assert got.shape == ols.shape and np.isfinite(got).all()
    bright = truth.max(axis=1) > 5_000  # where there is signal, the two methods give nearly the same abundances
    rel = np.abs(got[bright] - ols[bright]).max(axis=1) / truth[bright].max(axis=1)
    print("poisson vs OLS, bright events: median relative difference", float(np.median(rel)))
    assert np.median(rel) < 0.05 and not np.allclose(got, ols)



def test_compensaid_when_installed(monkeypatch, tmp_path):
    """CompensAID on the raw example file of the package, compensated here with the matrix in the file."""
    import os
    from pathlib import Path

    monkeypatch.setattr(rbridge, "_cache", None)
    f = Path(os.environ.get("CYTOWB_R_LIBS", "")) / "CompensAID/extdata/raw.68983.fcs"
    if not rbridge.has("flowCore", "CompensAID", "PeacoQC") or not f.is_file():
        rbridge._cache = None
        pytest.skip("R with CompensAID is not available here")
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(f))
    client = TestClient(create_app(engine))
    channels = [c["name"] for c in engine.channels(s) if c["name"] in s.comp["detectors"] and c["label"].strip()]
    r = client.post("/api/compcheck", json={"sample_id": s.id, "channels": channels})
    assert r.status_code == 200, r.text
    out = r.json()
    n = len(channels)
    assert out["channels"] == channels and len(out["matrix"]) == n and all(len(row) == n for row in out["matrix"])
    assert out["margins"] and out["events"] == s.data.n_events and 0 < out["events_used"] < out["events"]  # margin events removed
    values = [v for row in out["matrix"] for v in row if v is not None]
    assert len(values) > n and all(out["matrix"][i][i] is None for i in range(n))
    print("CompensAID flagged", out["flagged"])
    assert all(f["ssi"] < -1 for f in out["flagged"]) and {(f["primary"], f["secondary"]) for f in out["flagged"]} >= {("PE-A", "PE-Texas Red-A")}
    pair = out["pairs"]["PE-A|PE-Texas Red-A"]
    assert pair["primary_neg"] < pair["primary_pos"] and len(pair["segments"]) == 4 and pair["segments"][0]["min"] < pair["segments"][0]["max"]
    # an over-compensated pair is found: too much PE taken out of PE-Cy7 bends the PE-positive events downwards
    m = [list(row) for row in s.comp["matrix"]]
    d = s.comp["detectors"]
    m[d.index("PE-A")][d.index("PE-Cy7-A")] += 0.15
    engine.set_compensation(s.id, matrix=m)
    out2 = client.post("/api/compcheck", json={"sample_id": s.id, "channels": channels}).json()
    assert any(f["primary"] == "PE-A" and f["secondary"] == "PE-Cy7-A" for f in out2["flagged"])
    assert client.post("/api/compcheck", json={"sample_id": s.id, "channels": channels[:1]}).status_code == 400
    rbridge._cache = None


def test_autospill_scatter_gate_when_installed(monkeypatch, tmp_path):
    """AutoSpill's own scatter gate, made into an ordinary polygon gate of every control and used as the parent."""
    from test_compwizard import write

    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("autospill"):
        rbridge._cache = None
        pytest.skip("R with autospill is not available here")
    for k, name in enumerate(["Comp_FITC", "Comp_PE", "APC single"]):
        write(tmp_path / f"{name}.fcs", 8_000, 10 + k, (k,))
    write(tmp_path / "Unstained.fcs", 8_000, 20, ())
    engine = Engine(cache_dir=tmp_path)
    ids = {p.stem: engine.add_sample(str(p)).id for p in sorted(tmp_path.glob("*.fcs"))}
    client = TestClient(create_app(engine))
    body = {"controls": [{"sample_id": ids["Comp_FITC"], "detector": "FITC-A"}, {"sample_id": ids["Comp_PE"], "detector": "PE-A"},
                         {"sample_id": ids["APC single"], "detector": "APC-A"}], "unstained_id": ids["Unstained"]}
    r = client.post("/api/compwizard/autogate", json=body)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["parent"] == rbridge.AUTOGATE_NAME and j["scatter"] == ["FSC-A", "SSC-A"] and len(j["gates"]) == 4
    for g in j["gates"]:
        # the polygon is the hull of the events AutoSpill kept: the same events, but for those on its edge
        assert 0.3 * g["events"] < g["gated"] <= g["events"] and 0 <= g["gated"] - g["count"] <= 0.02 * g["gated"] + 20
    for s in engine.samples.values():
        gate = next(g for g in s.gates.values() if g.name == rbridge.AUTOGATE_NAME)
        assert gate.kind == "polygon" and (gate.x_channel, gate.y_channel) == ("FSC-A", "SSC-A") and len(gate.vertices) >= 3
    # the wizard takes it as the parent
    pre = client.post("/api/compwizard/preview", json={**body, "parent": j["parent"]})
    assert pre.status_code == 200 and all(c["n_parent"] == g["count"] for c, g in zip(pre.json()["controls"], j["gates"]))
    # the gate settings of the package can be changed: a lower density threshold keeps more events, a higher one fewer
    defs = client.get("/api/compwizard/autogate/settings").json()
    assert defs["density.threshold"] == {"default": 0.33, "min": 0.0, "max": 0.99, "whole": False} and defs["gate.bound.density.max.target"]["whole"]
    controls = [{"sample_id": c["sample_id"], "detector": c["detector"]} for c in body["controls"]]
    kept = {t: sum(int(i["events"].size) for i in rbridge.autospill_gate_events(engine, controls, ids["Unstained"], {"density.threshold": t})["samples"]) for t in (0.1, 0.33, 0.6)}
    assert kept[0.1] > kept[0.33] > kept[0.6] and kept[0.33] == sum(g["gated"] for g in j["gates"])
    log = rbridge.autospill_gate_events(engine, controls, ids["Unstained"], None, "log")
    assert log["scale"] == "log" and all(len(i["hull"]) % 16 == 0 and i["events"].size > 0 for i in log["samples"])  # sides drawn as curves
    assert rbridge.autogate_settings({"density.threshold": 0.33, "gate.bound.density.max.target": 2}) == {"gate.bound.density.max.target": 2}
    for bad in ({"density.threshold": 1.5}, {"gate.bound.density.max.target": 1.5}, {"no.such": 1}):
        assert client.post("/api/compwizard/autogate", json={**body, "gate_settings": bad}).status_code == 400
    # asked again: the gate is moved, not doubled; undo takes it back
    first = {s.id: next(g.id for g in s.gates.values() if g.name == rbridge.AUTOGATE_NAME) for s in engine.samples.values()}
    assert client.post("/api/compwizard/autogate", json=body).status_code == 200
    assert all(len(s.gates) == 1 and next(iter(s.gates)) == first[s.id] for s in engine.samples.values())
    assert client.post("/api/undo").status_code == 200  # the second call changed nothing, so one step takes the gates back
    assert not any(s.gates for s in engine.samples.values())


def test_embedsom_on_the_flowsom_map(monkeypatch, tmp_path):
    """EmbedSOM (R) places the cells on the SOM that FlowSOM trained here: the cells of a node lie around that node's
    place on the grid, which also checks that the grid is handed over in the node order of the Python flowsom."""
    monkeypatch.setattr(rbridge, "_cache", None)
    if not rbridge.has("EmbedSOM"):
        pytest.skip("R EmbedSOM is not installed")
    import json

    from cytowb import derive
    from cytowb.engine import Gate
    from synth import write_fcs

    engine = Engine(cache_dir=tmp_path)
    write_fcs(tmp_path / "e.fcs", 20_000, seed=3)
    s = engine.add_sample(str(tmp_path / "e.fcs"))
    ch = [c.name for c in s.data.channels if c.kind == "fluoro"]
    with pytest.raises(ValueError):  # no FlowSOM yet
        derive.embedsom(engine, s.id, None, folder=str(tmp_path / "out"))
    engine.add_gate(s.id, Gate(id="half", name="half", kind="range", x_channel="Time", vertices=[[0, 0], [float(np.median(engine.values(s, "Time"))), 0]]))
    inside = np.asarray(engine.mask(s, "half"), dtype=bool)
    derive.run(engine, s.id, "flowsom", ch, params={"xdim": 6, "ydim": 8}, gate_id="half", folder=str(tmp_path / "out"))
    r = derive.embedsom(engine, s.id, "half", folder=str(tmp_path / "out"))
    assert r["parameters"] == ["EmbedSOM_1", "EmbedSOM_2"] and r["n_events"] == int(inside.sum())
    e = np.column_stack([np.asarray(engine.values(s, n), dtype=np.float64) for n in r["parameters"]])
    assert np.all(e[~inside] == 0) and np.isfinite(e).all()
    nodes = np.rint(np.asarray(engine.values(s, "FlowSOM_node"))).astype(int)[inside] - 1
    used = np.array([k for k in range(48) if np.sum(nodes == k) >= 5])
    centre = np.array([e[inside][nodes == k].mean(axis=0) for k in used])
    assert abs(np.corrcoef(centre[:, 0], used // 8)[0, 1]) > 0.9 and abs(np.corrcoef(centre[:, 1], used % 8)[0, 1]) > 0.9
    runs = json.loads(s.keywords[derive.RUNS_KEY])
    assert [q["method"] for q in runs] == ["flowsom", "embedsom"] and runs[1]["gate_id"] == "half"
