"""Spectral unmixing: reference spectra from controls, ordinary least squares, QC, compensation from controls."""

import numpy as np
import pytest
from fastapi.testclient import TestClient
from synth import SPEC_DETECTORS, SPEC_FLUORS, SPILL, spectra, write_fcs, write_spectral

from cytowb import workspace
from cytowb.api import create_app
from cytowb.engine import Engine, Gate


@pytest.fixture()
def spectral(tmp_path):
    """Engine with a fully stained sample, four single-stain controls and an unstained control."""
    d = tmp_path / "spectral"
    d.mkdir()
    truth = write_spectral(d / "mix.fcs", 40_000, seed=1)
    for k in range(4):
        write_spectral(d / f"single_F{k + 1}.fcs", 20_000, seed=10 + k, stained=(k,))
    write_spectral(d / "unstained.fcs", 20_000, seed=20, stained=())
    engine = Engine(cache_dir=tmp_path)
    ids = {p.stem: engine.add_sample(str(p)).id for p in sorted(d.glob("*.fcs"))}
    return engine, ids, truth


def add_controls(engine, ids, autofluorescence=True):
    """Spectra the way a user would: gate the positive cells of each single stain on its brightest detector,
    use the unstained control as the negative reference."""
    s_true, _ = spectra()
    fluors = []
    for k, name in enumerate(SPEC_FLUORS):
        peak = SPEC_DETECTORS[int(s_true[k].argmax())]
        sid = ids[f"single_F{k + 1}"]
        gate = Gate(name=f"{name}+", kind="range", x_channel=peak, vertices=[[8_000, 0], [1e9, 0]])
        engine.add_gate(sid, gate)
        spec = engine.control_spectrum(sid, gate.id, SPEC_DETECTORS, ids["unstained"], None)
        fluors.append({"name": name, "spectrum": spec, "source": "control"})
    if autofluorescence:
        fluors.append({"name": "AF", "spectrum": engine.control_spectrum(ids["unstained"], None, SPEC_DETECTORS), "source": "autofluorescence"})
    engine.set_unmixing({"detectors": SPEC_DETECTORS, "fluors": fluors, "enabled": True})
    return fluors


def test_spectra_from_controls_match_truth(spectral):
    engine, ids, _ = spectral
    fluors = add_controls(engine, ids)
    s_true, af_true = spectra()
    for k in range(4):
        np.testing.assert_allclose(fluors[k]["spectrum"], s_true[k], atol=0.01)
        assert max(fluors[k]["spectrum"]) == 1.0
    np.testing.assert_allclose(fluors[4]["spectrum"], af_true, atol=0.03)
    # without a negative reference the autofluorescence stays in the spectrum: it differs from the true one
    k0 = Gate(name="x", kind="range", x_channel="D3-A", vertices=[[8_000, 0], [1e9, 0]])
    engine.add_gate(ids["single_F1"], k0)
    raw_only = engine.control_spectrum(ids["single_F1"], k0.id, SPEC_DETECTORS)
    assert np.abs(np.asarray(raw_only) - s_true[0]).max() > np.abs(np.asarray(fluors[0]["spectrum"]) - s_true[0]).max()
    # an empty or non-positive population is refused
    empty = Gate(name="e", kind="range", x_channel="D3-A", vertices=[[5e8, 0], [1e9, 0]])
    engine.add_gate(ids["single_F1"], empty)
    with pytest.raises(ValueError):
        engine.control_spectrum(ids["single_F1"], empty.id, SPEC_DETECTORS, ids["unstained"], None)
    with pytest.raises(ValueError):
        engine.control_spectrum(ids["unstained"], None, SPEC_DETECTORS, ids["unstained"], None)


def test_ols_unmixing_recovers_known_mixture(spectral):
    engine, ids, truth = spectral
    add_controls(engine, ids)
    mix = engine.samples[ids["mix"]]
    names = engine.unmixed_names(mix)
    assert names == ["F1 (OLS)", "F2 (OLS)", "F3 (OLS)", "F4 (OLS)", "AF (OLS)"]
    assert [c["name"] for c in engine.channels(mix) if c["kind"] == "fluoro_ols"] == names
    for k, name in enumerate(names[:4]):
        got = np.asarray(engine.values(mix, name), dtype=np.float64)
        pos = truth[:, k] > 0
        # stained cells: within 2 % of the true abundance at the median; unstained cells: centred on zero
        assert np.median(got[pos] / truth[pos, k]) == pytest.approx(1.0, abs=0.02)
        assert abs(np.median(got[~pos])) < 15 and np.percentile(np.abs(got[~pos]), 99) < 400
        assert np.corrcoef(got, truth[:, k])[0, 1] > 0.999
    # autofluorescence is dim next to the stains: checked on the unstained cells, where small errors in the
    # stain spectra cannot leak into it
    bare = (truth[:, :4] == 0).all(axis=1)
    assert bare.sum() > 1_000
    assert np.median(np.asarray(engine.values(mix, "AF (OLS)"))[bare] / truth[bare, 4]) == pytest.approx(1.0, abs=0.03)

    # the numbers are exactly numpy's least-squares solution on the raw detector values
    raw = np.column_stack([np.asarray(mix.data.events[mix.data.channel_index(d)], dtype=np.float64) for d in SPEC_DETECTORS])
    s = np.asarray([f["spectrum"] for f in engine.unmixing["fluors"]])
    ref = np.linalg.lstsq(s.T, raw.T, rcond=None)[0].T
    from flowutils.compensate import compensate_spectral_ols

    fu = compensate_spectral_ols(raw, s)[:, : len(names)]
    for k, name in enumerate(names):
        np.testing.assert_allclose(np.asarray(engine.values(mix, name)), ref[:, k], rtol=1e-5, atol=1e-2)
        np.testing.assert_allclose(np.asarray(engine.values(mix, name)), fu[:, k], rtol=1e-5, atol=1e-2)

    # ignoring autofluorescence biases the result: unstained cells are no longer centred on zero
    add_controls(engine, ids, autofluorescence=False)
    f1 = np.asarray(engine.values(mix, "F1 (OLS)"), dtype=np.float64)
    assert np.median(f1[truth[:, 0] == 0]) > 100


def test_gates_statistics_and_switching(spectral, tmp_path):
    engine, ids, truth = spectral
    add_controls(engine, ids)
    mix = engine.samples[ids["mix"]]
    gate = Gate(name="F1+", kind="range", x_channel="F1 (OLS)", vertices=[[5_000, 0], [1e9, 0]])
    engine.add_gate(mix.id, gate)
    assert engine.count(mix, gate.id) == pytest.approx((truth[:, 0] > 0).sum(), abs=5)
    poly = Gate(name="DP", kind="rect", x_channel="F1 (OLS)", y_channel="F2 (OLS)", vertices=[[5_000, 5_000], [1e9, 1e9]])
    engine.add_gate(mix.id, poly)
    assert engine.count(mix, poly.id) == pytest.approx(((truth[:, 0] > 0) & (truth[:, 1] > 0)).sum(), abs=5)
    row = engine.stats(mix.id, gate.id, ["F1 (OLS)"])[0]
    assert row["median"] == pytest.approx(np.median(truth[truth[:, 0] > 0, 0]), rel=0.02)
    assert int(engine.grid(mix.id, "F1 (OLS)", "F2 (OLS)", None, 64).sum()) == mix.data.n_events
    assert engine.transforms["F1 (OLS)"].kind == "biex"
    qc = engine.unmixing_qc()
    sim = np.asarray(qc["similarity"])
    assert sim.shape == (5, 5) and np.allclose(np.diag(sim), 1.0) and qc["condition"] > 1 and 0 < sim[0, 1] < 1

    # group propagation carries gates on recomputed channels to samples that have them
    engine.apply_to_group(mix.id)
    other = engine.samples[ids["single_F1"]]
    copy = next(g for g in other.gates.values() if g.lineage_id == gate.lineage_id)
    assert engine.count(other, copy.id) > 5_000

    # switching the recomputation off hides the channels; gates on them select nothing instead of failing
    n_before = engine.count(mix, gate.id)
    engine.set_unmixing({**engine.unmixing, "enabled": False})
    assert engine.unmixed_names(mix) == [] and engine.count(mix, gate.id) == 0
    assert engine.describe_sample(mix)["gates"][0]["count"] == 0
    engine.set_unmixing({**engine.unmixing, "enabled": True})
    assert engine.count(mix, gate.id) == n_before

    # stored in the workspace
    ws = tmp_path / "u.cwb"
    workspace.save(engine, ws)
    fresh = Engine(cache_dir=tmp_path)
    workspace.load(fresh, ws)
    assert fresh.count(fresh.samples[mix.id], gate.id) == n_before

    # invalid definitions
    u = engine.unmixing
    for bad in ({**u, "fluors": u["fluors"] + [dict(u["fluors"][0])]},                                   # duplicate name
                {**u, "fluors": u["fluors"][:1] + [{**u["fluors"][0], "name": "copy"}]},                 # dependent spectra
                {**u, "detectors": SPEC_DETECTORS[:3], "fluors": [{**f, "spectrum": f["spectrum"][:3]} for f in u["fluors"]]}):
        with pytest.raises(ValueError):
            engine.set_unmixing(bad)


def test_unmix_api_and_undo(spectral):
    engine, ids, truth = spectral
    client = TestClient(create_app(engine))
    assert client.get("/api/unmix").json() == {"unmixing": None, "similarity": [], "condition": None, "applies_to": []}
    s_true, _ = spectra()
    for k, name in enumerate(SPEC_FLUORS):
        sid = ids[f"single_F{k + 1}"]
        peak = SPEC_DETECTORS[int(s_true[k].argmax())]
        g = client.post(f"/api/samples/{sid}/gates", json={"name": "pos", "kind": "range", "x_channel": peak,
                                                            "vertices_display": [[0.55, 0], [1.0, 1]]}).json()["gates"][-1]
        assert g["count"] > 5_000
        r = client.post("/api/unmix/spectrum", json={"name": name, "sample_id": sid, "pos_gate": g["id"], "neg_sample_id": ids["unstained"]})
        assert r.status_code == 200, r.text
    res = client.post("/api/unmix/spectrum", json={"name": "AF", "sample_id": ids["unstained"], "source": "autofluorescence"}).json()
    u = res["unmixing"]
    assert u["detectors"] == SPEC_DETECTORS and [f["name"] for f in u["fluors"]] == [*SPEC_FLUORS, "AF"]
    assert len(res["applies_to"]) == 6 and len(res["similarity"]) == 5
    mix = next(s for s in res["samples"] if s["id"] == ids["mix"])
    assert [c["name"] for c in mix["channels"] if c["kind"] == "fluoro_ols"][:2] == ["F1 (OLS)", "F2 (OLS)"]
    med = client.get(f"/api/samples/{ids['mix']}/stats", params={"channel": "F3 (OLS)"}).json()["stats"][0]
    assert med["n"] == 40_000

    # quadrant and bisector gates on recomputed channels are named after the channel
    q = client.post(f"/api/samples/{ids['mix']}/gates", json={"name": "q", "kind": "quad", "x_channel": "F1 (OLS)", "y_channel": "F2 (OLS)",
                                                              "vertices_display": [[0.5, 0.5]]}).json()["gates"]
    assert q[0]["name"] == "Q1: F1 (OLS)− , F2 (OLS)+" and sum(g["count"] for g in q) == 40_000
    b = client.post(f"/api/samples/{ids['mix']}/gates", json={"name": "b", "kind": "bisect", "x_channel": "F3 (OLS)",
                                                              "vertices_display": [[0.5, 0.5]]}).json()["gates"]
    assert [g["name"] for g in b[-2:]] == ["F3 (OLS)−", "F3 (OLS)+"] and b[-1]["count"] == pytest.approx((truth[:, 2] > 0).sum(), abs=20)

    # re-adding a fluorochrome replaces it; removing, disabling and undo
    again = client.post("/api/unmix/spectrum", json={"name": "F1", "sample_id": ids["single_F1"], "neg_sample_id": ids["unstained"]}).json()
    assert [f["name"] for f in again["unmixing"]["fluors"]].count("F1") == 1
    assert client.delete("/api/unmix/spectrum", params={"name": "nope"}).status_code == 404
    assert len(client.delete("/api/unmix/spectrum", params={"name": "AF"}).json()["unmixing"]["fluors"]) == 4
    client.post("/api/undo")
    assert len(client.get("/api/unmix").json()["unmixing"]["fluors"]) == 5
    off = client.patch("/api/unmix", json={"enabled": False}).json()
    assert off["applies_to"] == [] and all(c["kind"] != "fluoro_ols" for s in off["samples"] for c in s["channels"])
    client.post("/api/undo")
    assert client.get("/api/unmix").json()["unmixing"]["enabled"] is True
    assert client.delete("/api/unmix").json()["unmixing"] is None
    client.post("/api/undo")
    assert len(client.get("/api/unmix").json()["unmixing"]["fluors"]) == 5
    bad = client.post("/api/unmix/spectrum", json={"name": "X", "sample_id": ids["unstained"], "neg_sample_id": ids["unstained"]})
    assert bad.status_code == 400
    # the CSV export carries the recomputed channels
    head = client.get(f"/api/samples/{ids['mix']}/export", params={"format": "csv"}).content.split(b"\n")[0].decode()
    assert head.endswith('"Time","F1 (OLS)","F2 (OLS)","F3 (OLS)","F4 (OLS)","AF (OLS)","Unmixing residual (OLS)"')
    assert client.post("/api/unmix/from-file", json={"path": ids["mix"]}).status_code == 400  # no spectra in a plain file


def test_compensation_matrix_from_controls(tmp_path):
    """Conventional instrument: one fluorochrome per detector -> the spectra are the spillover matrix."""
    d = tmp_path / "conv"
    d.mkdir()
    write_fcs(d / "stained.fcs", 30_000, seed=3, spill=True)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(d / "stained.fcs"))
    engine.set_compensation(s.id, matrix=[[1.0, 0.0], [0.0, 1.0]])  # start from "no compensation"
    wrong = np.asarray(engine.values(s, "APC-A")).copy()
    engine.set_unmixing({"detectors": ["BV421-A", "APC-A"], "enabled": True,
                         "fluors": [{"name": "APC", "spectrum": SPILL[1].tolist(), "source": "control"},      # given out of order
                                    {"name": "BV421", "spectrum": SPILL[0].tolist(), "source": "control"}]})
    assert engine.unmixing_to_compensation() == ["stained.fcs"]
    np.testing.assert_allclose(s.comp["matrix"], SPILL)  # rows ordered by primary detector
    fresh = Engine(cache_dir=tmp_path)
    ref = fresh.add_sample(str(d / "stained.fcs"))  # compensated with the acquisition matrix (= SPILL)
    np.testing.assert_array_equal(np.asarray(engine.values(s, "APC-A")), np.asarray(fresh.values(ref, "APC-A")))
    assert not np.array_equal(wrong, np.asarray(engine.values(s, "APC-A")))
    # with a square, full-rank matrix least squares and compensation agree
    np.testing.assert_allclose(np.asarray(engine.values(s, "APC (OLS)")), np.asarray(engine.values(s, "APC-A")), rtol=1e-4, atol=0.05)
    engine.set_unmixing({**engine.unmixing, "fluors": engine.unmixing["fluors"][:1]})
    with pytest.raises(ValueError):
        engine.unmixing_to_compensation()


def test_residual_channel_and_report(spectral):
    """The residual of the fit is a channel (share of the signal left unexplained), and the per-detector report
    shows a missing reference: without the autofluorescence spectrum the unstained cells leave a residual with
    the shape of the part of autofluorescence the dyes cannot imitate."""
    engine, ids, _ = spectral
    add_controls(engine, ids)
    mix = engine.samples[ids["mix"]]
    assert engine.ols_names(mix)[-1] == "Unmixing residual (OLS)" and engine.unmixed_names(mix)[-1] == "AF (OLS)"
    ch = {c["name"]: c for c in engine.channels(mix)}["Unmixing residual (OLS)"]
    assert ch["kind"] == "other" and engine.spec("Unmixing residual (OLS)").kind == "linear" and engine.spec("Unmixing residual (OLS)").t == 1.0
    # independent computation with numpy.linalg.lstsq
    s = np.asarray([f["spectrum"] for f in engine.unmixing["fluors"]])
    raw = np.asarray(mix.data.events[[mix.data.channel_index(d) for d in SPEC_DETECTORS]], dtype=np.float64)
    fit = np.linalg.lstsq(s.T, raw, rcond=None)[0]
    want = np.linalg.norm(raw - s.T @ fit, axis=0) / np.linalg.norm(raw, axis=0)
    got = np.asarray(engine.values(mix, "Unmixing residual (OLS)"), dtype=np.float64)
    np.testing.assert_allclose(got, want, rtol=1e-4, atol=1e-6)
    assert 0 <= got.min() and got.max() <= 1.0 and np.median(got) < 0.02  # bright cells, complete model: noise only

    full = engine.unmixing_residuals(ids["unstained"])
    assert full["detectors"] == SPEC_DETECTORS and full["n"] == full["total"] == 20_000 and len(full["bins"]) == 12
    np.testing.assert_allclose(full["median"], np.median(
        (lambda r: r - s.T @ np.linalg.lstsq(s.T, r, rcond=None)[0])(
            np.asarray(engine.samples[ids["unstained"]].data.events[[engine.samples[ids["unstained"]].data.channel_index(d) for d in SPEC_DETECTORS]], dtype=np.float64)),
        axis=1), atol=1e-6)
    assert np.abs(full["percent"]).max() < 1.0  # complete model: nothing systematic is left
    engine.set_unmixing({**engine.unmixing, "fluors": engine.unmixing["fluors"][:4]})  # drop the autofluorescence spectrum
    part = engine.unmixing_residuals(ids["unstained"])
    assert np.abs(part["percent"]).max() > 5.0 and part["median_relative"] > 3 * full["median_relative"]
    assert np.abs(np.asarray(part["bins"])).max() > 5.0
    # a population, thinning of large populations, errors
    g = Gate(name="g", kind="range", x_channel="D3-A", vertices=[[8_000, 0], [1e9, 0]])
    engine.add_gate(ids["mix"], g)
    r = engine.unmixing_residuals(ids["mix"], g.id, max_events=1_000)
    assert r["n"] == 1_000 and r["total"] == engine.count(mix, g.id) > 1_000
    engine.set_unmixing(None)
    with pytest.raises(ValueError):
        engine.unmixing_residuals(ids["mix"])


def test_control_quality_checks(spectral):
    engine, ids, _ = spectral
    s_true, _ = spectra()
    sid = ids["single_F1"]
    good = Gate(name="pos", kind="range", x_channel="D3-A", vertices=[[8_000, 0], [1e9, 0]])
    engine.add_gate(sid, good)
    q = engine.control_quality(sid, good.id, SPEC_DETECTORS, ids["unstained"], None)
    assert q["warnings"] == [] and q["peak"] == "D3-A" and q["separation"] > 100 and q["similarity"] > 0.999 and q["saturated"] == 0
    assert q["n_pos"] == engine.count(engine.samples[sid], good.id) and q["n_neg"] == 20_000
    # a mixture: the "positive" gate takes in the unstained cells too -> dim and bright thirds differ
    q = engine.control_quality(sid, None, SPEC_DETECTORS, ids["unstained"], None)
    assert q["similarity"] < 0.98 and any("スペクトルが違います" in w for w in q["warnings"])
    # too few events
    few = Gate(name="few", kind="range", x_channel="D3-A", vertices=[[90_000, 0], [1e9, 0]])
    engine.add_gate(sid, few)
    n = engine.count(engine.samples[sid], few.id)
    assert 0 < n < 200
    assert any("陽性のイベントが" in w for w in engine.control_quality(sid, few.id, SPEC_DETECTORS, ids["unstained"], None)["warnings"])
    # a dim "control": the unstained cells split on their own noise
    dim = Gate(name="dim", kind="range", x_channel="D3-A", vertices=[[600, 0], [1e9, 0]])
    engine.add_gate(ids["unstained"], dim)
    q = engine.control_quality(ids["unstained"], dim.id, SPEC_DETECTORS, ids["unstained"], None)
    assert q["separation"] < 10 and any("暗い" in w for w in q["warnings"])
    # the API stores the checks and the populations with the spectrum
    client = TestClient(create_app(engine))
    u = client.post("/api/unmix/spectrum", json={"name": "F1", "sample_id": sid, "pos_gate": good.id, "neg_sample_id": ids["unstained"]}).json()["unmixing"]
    assert u["fluors"][0]["quality"]["warnings"] == [] and u["fluors"][0]["control"] == {"sample_id": sid, "pos_gate": good.id, "neg_sample_id": ids["unstained"], "neg_gate": None}
    af = client.post("/api/unmix/spectrum", json={"name": "AF", "sample_id": ids["unstained"], "source": "autofluorescence"}).json()["unmixing"]
    assert "quality" not in af["fluors"][1] and "control" not in af["fluors"][1]
    # the warnings are worded again from the stored numbers when shown: an old workspace with Japanese texts reads in English
    client.post("/api/unmix/spectrum", json={"name": "Few", "sample_id": sid, "pos_gate": few.id, "neg_sample_id": ids["unstained"]})
    stored = next(f for f in engine.unmixing["fluors"] if f["name"] == "Few")["quality"]
    assert any("陽性のイベントが" in w for w in stored["warnings"])
    shown = lambda lang: next(f for f in client.get("/api/unmix", headers={"Cookie": f"irisflow_lang={lang}"}).json()["unmixing"]["fluors"] if f["name"] == "Few")["quality"]["warnings"]
    assert any(w.startswith(f"Only {n} positive events") for w in shown("en")) and shown("ja") == stored["warnings"]


def test_spillover_spreading_matrix(spectral):
    """Nguyen et al. 2013, Eq. 1-4, on the unmixed controls; checked against a separate computation."""
    engine, ids, _ = spectral
    client = TestClient(create_app(engine))
    assert client.get("/api/unmix/spread").json() == {"names": [], "rows": []}
    s_true, _ = spectra()
    gates = {}
    for k, name in enumerate(SPEC_FLUORS):
        sid = ids[f"single_F{k + 1}"]
        g = Gate(name="pos", kind="range", x_channel=SPEC_DETECTORS[int(s_true[k].argmax())], vertices=[[8_000, 0], [1e9, 0]])
        engine.add_gate(sid, g)
        gates[name] = g.id
        assert client.post("/api/unmix/spectrum", json={"name": name, "sample_id": sid, "pos_gate": g.id, "neg_sample_id": ids["unstained"]}).status_code == 200
    client.post("/api/unmix/spectrum", json={"name": "AF", "sample_id": ids["unstained"], "source": "autofluorescence"})
    res = client.get("/api/unmix/spread").json()
    assert res["names"] == [*SPEC_FLUORS, "AF"] and [r["name"] for r in res["rows"]] == SPEC_FLUORS  # no row for autofluorescence
    s = np.asarray([f["spectrum"] for f in engine.unmixing["fluors"]])

    def unmix(sid, mask=None):
        smp = engine.samples[sid]
        raw = np.asarray(smp.data.events[[smp.data.channel_index(d) for d in SPEC_DETECTORS]], dtype=np.float64)
        a = np.linalg.lstsq(s.T, raw, rcond=None)[0]
        return a if mask is None else a[:, mask]

    ref = unmix(ids["unstained"])
    for i, row in enumerate(res["rows"]):
        sid = ids[f"single_F{i + 1}"]
        st = unmix(sid, engine.mask(engine.samples[sid], gates[row["name"]]))
        d_f = np.quantile(st[i], 0.5) - np.quantile(ref[i], 0.5)
        assert row["values"][i] is None and row["delta"] == pytest.approx(d_f, rel=1e-4)
        for j in range(5):
            if j == i:
                continue
            sig_s = np.quantile(st[j], 0.84) - np.quantile(st[j], 0.5)
            sig_r = np.quantile(ref[j], 0.84) - np.quantile(ref[j], 0.5)
            want = np.sqrt(max(sig_s**2 - sig_r**2, 0.0)) / np.sqrt(d_f)
            assert row["values"][j] == pytest.approx(want, rel=2e-3, abs=1e-4)
    # neighbours in the spectrum spread into each other more than distant dyes do
    v = res["rows"][0]["values"]
    assert v[1] > v[3] and v[1] > 0.1
    # a control whose population was deleted is reported, not guessed
    client.delete(f"/api/samples/{ids['single_F2']}/gates/{gates['F2']}")
    res = client.get("/api/unmix/spread").json()
    assert res["rows"][1]["values"] is None and "ゲート" in res["rows"][1]["reason"] and res["rows"][0]["values"] is not None


def test_nnls_unmixing(tmp_path):
    """Non-negative least squares as a second set of unmixed channels (scipy, no R)."""
    from fastapi.testclient import TestClient
    from scipy.optimize import nnls
    from synth import SPEC_DETECTORS, SPEC_FLUORS, spectra, write_spectral

    from cytowb.api import create_app

    write_spectral(tmp_path / "mix.fcs", 3_000, seed=1)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(tmp_path / "mix.fcs"))
    s_true, _ = spectra()
    engine.set_unmixing({"detectors": SPEC_DETECTORS, "enabled": True,
                         "fluors": [{"name": n, "spectrum": s_true[k].tolist(), "source": "control"} for k, n in enumerate(SPEC_FLUORS)]})
    client = TestClient(create_app(engine))
    r = client.post("/api/unmix/extra", json={"method": "nnls"})
    assert r.status_code == 200, r.text
    assert r.json()["unmixing"]["extra"]["method"] == "nnls" and r.json()["unmixing"]["extra"]["version"].startswith("scipy ")
    names = [c["name"] for c in r.json()["samples"][0]["channels"]]
    assert [n for n in names if n.endswith(" (NNLS)")] == [f + " (NNLS)" for f in SPEC_FLUORS]
    got = np.column_stack([np.asarray(engine.values(s, f + " (NNLS)"), dtype=np.float64) for f in SPEC_FLUORS])
    ols = np.column_stack([np.asarray(engine.values(s, f + " (OLS)"), dtype=np.float64) for f in SPEC_FLUORS])
    assert got.min() >= 0 and ols.min() < 0  # what the constraint changes
    raw = np.asarray(s.data.events[[s.data.channel_index(d) for d in SPEC_DETECTORS]], dtype=np.float64).T
    for i in (0, 7, 2_999):  # scipy's own answer, event by event
        assert np.allclose(got[i], nnls(s_true.T, raw[i])[0], rtol=1e-4, atol=1e-2)
    inside = (ols > 0).all(axis=1)  # where the unconstrained answer is already positive, the two agree
    assert inside.any() and np.allclose(got[inside], ols[inside], rtol=1e-3, atol=0.5)
    assert list(tmp_path.glob("unmix_*.npy")) and client.post("/api/undo").status_code == 200 and "extra" not in engine.unmixing


def test_spectra_catalogue(tmp_path, monkeypatch):
    """A set of reference spectra saved under a name is used again in another experiment (another engine) of the
    same detectors; spectra of another detector list are refused."""
    import flowio
    from fastapi.testclient import TestClient

    from cytowb.api import create_app

    monkeypatch.setenv("CYTOWB_CONFIG", str(tmp_path / "cfg"))
    dets = [f"D{i}-A" for i in range(1, 7)]
    rng = np.random.default_rng(3)

    def experiment(name, channels):
        ev = rng.uniform(100, 50_000, (2_000, len(channels))).astype(np.float32)
        with open(tmp_path / name, "wb") as fh:
            flowio.create_fcs(fh, ev.flatten(), channels)
        engine = Engine(cache_dir=tmp_path)
        s = engine.add_sample(str(tmp_path / name))
        return engine, s, TestClient(create_app(engine))

    spectra = [np.roll([1.0, 0.5, 0.2, 0.05, 0.0, 0.0], k).tolist() for k in range(3)]
    e1, s1, c1 = experiment("a.fcs", dets)
    assert c1.post("/api/unmix/catalog", json={"name": "panel"}).status_code == 400  # nothing to save
    e1.set_unmixing({"detectors": dets, "enabled": True, "fluors": [
        {"name": n, "spectrum": sp, "source": src} for n, sp, src in zip(("FITC", "PE", "AF lymph"), spectra, ("control", "control", "autofluorescence"))]})
    r = c1.post("/api/unmix/catalog", json={"name": "panel", "sample_id": s1.id})
    assert r.status_code == 200 and [(x["name"], len(x["fluors"]), x["detectors"], x["source"]) for x in r.json()["sets"]] == [("panel", 3, 6, "a.fcs")]
    assert len(c1.post("/api/unmix/catalog", json={"name": "panel", "sample_id": s1.id}).json()["sets"]) == 1  # same name: replaced
    # another experiment, same detectors: the whole set, then undo
    e2, s2, c2 = experiment("b.fcs", dets)
    item = c2.get("/api/unmix/catalog").json()["sets"][0]
    assert item["can_load"] and not item["can_add"]
    assert c2.post(f"/api/unmix/catalog/{item['id']}/apply", json={"mode": "add"}).status_code == 400  # nothing to add to
    r = c2.post(f"/api/unmix/catalog/{item['id']}/apply", json={"mode": "replace"})
    assert r.status_code == 200 and r.json()["taken"] == ["FITC", "PE", "AF lymph"]
    assert [f["spectrum"] for f in e2.unmixing["fluors"]] == spectra and e2.unmixing["fluors"][2]["source"] == "autofluorescence"
    assert "FITC (OLS)" in [c["name"] for c in e2.channels(s2)] and e2.unmixing["fluors"][0]["catalog"].startswith("panel(")
    # one spectrum of the set added to a definition of the same detectors
    e2.set_unmixing({"detectors": dets, "enabled": True, "fluors": [{"name": "APC", "spectrum": np.roll(spectra[0], 4).tolist(), "source": "control"}]})
    r = c2.post(f"/api/unmix/catalog/{item['id']}/apply", json={"mode": "add", "names": ["PE"]})
    assert r.status_code == 200 and [f["name"] for f in e2.unmixing["fluors"]] == ["APC", "PE"]
    assert c2.post("/api/undo").status_code == 200 and [f["name"] for f in e2.unmixing["fluors"]] == ["APC"]
    # another optical configuration: neither loaded nor added
    e3, s3, c3 = experiment("c.fcs", dets[:5] + ["X-A"])
    item3 = c3.get("/api/unmix/catalog").json()["sets"][0]
    assert not item3["can_load"] and c3.post(f"/api/unmix/catalog/{item['id']}/apply", json={"mode": "replace"}).status_code == 400
    assert c3.delete(f"/api/unmix/catalog/{item['id']}").json()["sets"] == [] and c3.delete(f"/api/unmix/catalog/{item['id']}").status_code == 404
