"""Concatenation and derived parameters (UMAP / t-SNE / FlowSOM / PhenoGraph) written as ordinary FCS files."""

import json

import numpy as np
import pytest
from synth import write_fcs

from cytowb import derive, workspace
from cytowb.engine import Engine, Gate

CH = ["BV421-A", "APC-A"]


@pytest.fixture()
def two(tmp_path):
    d = tmp_path / "data"
    d.mkdir()
    write_fcs(d / "a.fcs", 6_000, seed=1)
    write_fcs(d / "b.fcs", 4_000, seed=2)
    engine = Engine(cache_dir=tmp_path)
    a, b = engine.add_sample(str(d / "a.fcs")), engine.add_sample(str(d / "b.fcs"))
    for s in (a, b):
        engine.add_gate(s.id, Gate(id="g" + s.id, name="Cells", kind="rect", x_channel="FSC-A", y_channel="SSC-A",
                                   vertices=[[50_000, 20_000], [120_000, 70_000]]))
    return engine, a, b, d


def test_concatenate(two):
    engine, a, b, d = two
    na, nb = engine.count(a, "g" + a.id), engine.count(b, "g" + b.id)
    engine.set_keyword(a.id, "Dose", "0.5")
    engine.set_keyword(b.id, "Dose", "10")
    items = [{"sample_id": a.id, "gate_id": "g" + a.id}, {"sample_id": b.id, "gate_id": "g" + b.id}]
    path = derive.concatenate(engine, items, "joined", keywords=["Dose"])
    assert path == derive.results_root() / "data" / "joined.fcs"
    c = engine.add_sample(str(path))
    assert c.data.n_events == na + nb and [x.name for x in c.data.channels][-2:] == ["SampleID", "Dose"]
    sid = np.asarray(c.data.events[c.data.channel_index("SampleID")])
    assert (sid[:na] == 1).all() and (sid[na:] == 2).all()
    assert set(np.unique(np.asarray(c.data.events[c.data.channel_index("Dose")])).tolist()) == {0.5, 10.0}
    # same uncompensated values, same matrix: compensated values equal those of the sources
    np.testing.assert_array_equal(np.asarray(c.data.events[2])[:na], np.asarray(a.data.events[2])[engine.mask(a, "g" + a.id)])
    assert c.comp["matrix"] == a.comp["matrix"]
    np.testing.assert_allclose(np.asarray(engine.values(c, "APC-A"))[:na], np.asarray(engine.values(a, "APC-A"))[engine.mask(a, "g" + a.id)], rtol=1e-5)
    assert [(s["id"], s["name"], s["population"], s["n"]) for s in derive.sources(c)] == [(1, "a.fcs", "Cells", na), (2, "b.fcs", "Cells", nb)]
    assert engine.transforms["SampleID"].kind == "linear" and engine.transforms["SampleID"].t == 3.0
    # the sources separate again by gating on SampleID
    engine.add_gate(c.id, Gate(id="s2", name="b", kind="range", x_channel="SampleID", vertices=[[1.5, 0], [2.5, 0]]))
    assert engine.count(c, "s2") == nb
    # downsampling: at most n per source, reproducible, a second file never overwrites the first
    p2 = derive.concatenate(engine, items, "joined", max_per_sample=500, seed=3)
    p3 = derive.concatenate(engine, items, "joined", max_per_sample=500, seed=3)
    assert p2.name == "joined_2.fcs" and p3.name == "joined_3.fcs"
    s2, s3 = engine.add_sample(str(p2)), engine.add_sample(str(p3))
    assert s2.data.n_events == 1000 and np.array_equal(np.asarray(s2.data.events), np.asarray(s3.data.events))
    engine.set_compensation(b.id, matrix=[[1.0, 0.3], [0.0, 1.0]])
    with pytest.raises(ValueError):
        derive.concatenate(engine, items, "x")
    with pytest.raises(ValueError):
        derive.concatenate(engine, items[:1], "x", keywords=["$FIL"])


@pytest.mark.parametrize("method", ["umap", "tsne", "flowsom", "phenograph", "leiden"])
def test_methods_add_parameters(two, method, tmp_path):
    engine, a, b, d = two
    path = derive.concatenate(engine, [{"sample_id": a.id, "gate_id": None}, {"sample_id": b.id, "gate_id": None}], "j", max_per_sample=1500)
    c = engine.add_sample(str(path))
    engine.add_gate(c.id, Gate(id="cd4", name="CD4+", kind="range", x_channel="BV421-A", vertices=[[3_000, 0], [1e6, 0]]))
    n_cd4 = engine.count(c, "cd4")
    x = derive.matrix(engine, c, CH)
    assert x.shape == (3000, 2) and x.min() >= 0 and x.max() <= 1
    r = derive.run(engine, c.id, method, CH, seed=1)
    outs = derive.METHODS[method]["outputs"]
    assert r["parameters"] == outs and r["path"] == str(path)  # a derived file is extended in place
    assert [ch.name for ch in c.data.channels][-len(outs):] == outs and c.data.n_events == 3000
    assert engine.count(c, "cd4") == n_cd4 and c.comp is not None  # gates and compensation survive
    v = np.asarray(engine.values(c, outs[0]), dtype=np.float64)
    if method in ("umap", "tsne"):
        assert v.min() > 0 and v.max() < engine.transforms[outs[0]].t
        # the two bright populations (CD4+ / CD8+) are apart on the map
        e = np.column_stack([engine.values(c, o) for o in outs])
        cd4 = np.asarray(engine.values(c, "BV421-A")) > 5_000
        cd8 = np.asarray(engine.values(c, "APC-A")) > 8_000
        gap = np.linalg.norm(np.median(e[cd4 & ~cd8], axis=0) - np.median(e[cd8 & ~cd4], axis=0))
        assert gap > 3 * np.median(np.abs(e[cd4 & ~cd8] - np.median(e[cd4 & ~cd8], axis=0)))
    else:
        assert np.allclose(v, np.rint(v)) and r["n_clusters"] >= 3
        if method == "flowsom":
            # default: 15 metaclusters of the SOM nodes; with 3000 events on 2 parameters a metacluster can
            # consist of nodes that got no event, so not every number has to appear
            assert set(np.unique(v).tolist()) <= set(range(1, 16)) and len(np.unique(v)) >= 8
        s = derive.cluster_summary(engine, c.id, outs[0], CH)
        assert sum(row["n"] for row in s["rows"]) == 3000 and abs(sum(row["pct"] for row in s["rows"]) - 100) < 1e-6
        k = s["rows"][0]["cluster"]
        assert s["rows"][0]["median"][0] == pytest.approx(float(np.median(np.asarray(engine.values(c, "BV421-A"), dtype=np.float64)[np.rint(v) == k])))
        sc = np.asarray([row["scaled"] for row in s["rows"]])
        assert sc.min() == 0 and sc.max() == 1
        dist = derive.distributions(engine, c.id, outs[0], "BV421-A")
        row = next(r for r in dist["rows"] if r["density"])
        xs = np.asarray(engine.display(c, "BV421-A"), dtype=np.float64)[np.rint(v) == row["cluster"]]
        assert row["median"] == pytest.approx(float(np.percentile(xs, 50))) and row["lo"] <= row["q1"] <= row["q3"] <= row["hi"]
        assert len(row["density"]) == 64 and max(row["density"]) == pytest.approx(1.0)
        pts = derive.cluster_points(engine, c.id, "BV421-A", "APC-A", outs[0])
        assert pts.shape == (3000, 3)
    # rerun replaces the parameters instead of adding duplicates; the workspace reopens the derived file
    derive.run(engine, c.id, method, CH, seed=1)
    assert [ch.name for ch in c.data.channels].count(outs[0]) == 1
    w = tmp_path / "w.cwb"
    workspace.save(engine, w)
    other = Engine(cache_dir=tmp_path)
    assert workspace.load(other, w) == [] and outs[0] in [ch.name for ch in other.samples[c.id].data.channels]


def test_original_file_is_never_overwritten(two):
    engine, a, b, d = two
    before = (d / "a.fcs").read_bytes()
    r = derive.run(engine, a.id, "flowsom", CH, params={"n_clusters": 4, "xdim": 5, "ydim": 5})
    assert r["path"] == str(derive.results_root() / "data" / "a_derived.fcs") and (d / "a.fcs").read_bytes() == before
    assert a.data.path == r["path"] and a.name == "a_derived.fcs" and r["n_clusters"] == 4
    with pytest.raises(ValueError):
        derive.run(engine, a.id, "umap", [])
    with pytest.raises(ValueError):
        derive.run(engine, a.id, "nope", CH)


def test_derive_api(two):
    from fastapi.testclient import TestClient

    from cytowb.api import create_app

    engine, a, b, d = two
    client = TestClient(create_app(engine))
    assert set(client.get("/api/derive/methods").json()) == {"umap", "tsne", "optsne", "pacmap", "flowsom", "phenograph", "leiden", "flowmeans", "spade"}
    r = client.post("/api/derive/concatenate", json={"items": [{"sample_id": a.id, "gate_id": "g" + a.id}, {"sample_id": b.id}], "name": "both", "max_per_sample": 2000})
    assert r.status_code == 200
    j = r.json()
    assert len(j["samples"]) == 3 and [s["n"] for s in j["sources"]] == [2000, 2000]
    cid = j["sample_id"]
    assert next(s for s in j["samples"] if s["id"] == cid)["group"] == "Concatenated"
    r = client.post("/api/derive/run", json={"sample_id": cid, "method": "flowsom", "channels": CH, "params": {"n_clusters": 5}})
    assert r.status_code == 200 and r.json()["n_clusters"] == 5 and r.json()["parameters"] == ["FlowSOM", "FlowSOM_node"] and r.json()["map_id"]
    s = client.get(f"/api/samples/{cid}/clusters", params={"cluster": "FlowSOM", "channel": CH}).json()
    assert len(s["rows"]) == 5 and sum(x["n"] for x in s["rows"]) == 4000
    by_src = client.get(f"/api/samples/{cid}/clusters", params={"cluster": "SampleID", "channel": CH}).json()
    assert [x["n"] for x in by_src["rows"]] == [2000, 2000] and by_src["sources"][1]["name"] == "b.fcs"
    pts = np.frombuffer(client.get(f"/api/samples/{cid}/cluster-points", params={"x": CH[0], "y": CH[1], "cluster": "FlowSOM"}).content, dtype=np.float32)
    assert pts.size == 4000 * 3
    dist = client.get(f"/api/samples/{cid}/distributions", params={"cluster": "FlowSOM", "channel": CH[0]}).json()
    assert len(dist["rows"]) == 5 and len(dist["grid"]) == 64
    assert client.get(f"/api/samples/{cid}/clusters", params={"cluster": "FSC-A", "channel": CH}).status_code == 400
    assert client.post("/api/derive/run", json={"sample_id": cid, "method": "umap", "channels": []}).status_code == 400


def test_concatenate_ignores_parameters_added_by_an_earlier_analysis(two, tmp_path):
    """A sample that already carries UMAP / cluster parameters can be merged with one that does not."""
    engine, a, b, d = two
    derive.run(engine, a.id, "flowsom", CH, params={"n_clusters": 4, "xdim": 5, "ydim": 5}, folder=str(tmp_path / "o"))
    assert "FlowSOM" in [c.name for c in a.data.channels] and "FlowSOM" not in [c.name for c in b.data.channels]
    path = derive.concatenate(engine, [{"sample_id": a.id, "gate_id": None}, {"sample_id": b.id, "gate_id": None}], "m", folder=str(tmp_path / "o"))
    c = engine.add_sample(str(path))
    names = [ch.name for ch in c.data.channels]
    assert "FlowSOM" not in names and names[-1] == "SampleID" and c.data.n_events == a.data.n_events + b.data.n_events
    ia, ic = a.data.channel_index("BV421-A"), c.data.channel_index("BV421-A")
    np.testing.assert_array_equal(np.asarray(c.data.events[ic])[: a.data.n_events], np.asarray(a.data.events[ia]))
    # merging a merged sample again works too (its SampleID is replaced)
    again = derive.concatenate(engine, [{"sample_id": c.id, "gate_id": None}, {"sample_id": b.id, "gate_id": None}], "m2", folder=str(tmp_path / "o"))
    assert [ch.name for ch in engine.add_sample(str(again)).data.channels].count("SampleID") == 1


def test_same_seed_gives_the_same_result():
    """UMAP and FlowSOM are repeatable for a fixed seed (and differ for another seed)."""
    rng = np.random.default_rng(1)
    x = np.vstack([rng.normal(m, 1.0, size=(400, 6)) for m in (0, 4, -4)])
    a, b = (derive.compute("flowsom", x, {"n_clusters": 5}, seed=0)["FlowSOM"] for _ in range(2))
    np.testing.assert_array_equal(a, b)
    u, v = (derive.compute("umap", x, {}, seed=0)["UMAP_1"] for _ in range(2))
    np.testing.assert_array_equal(u, v)
    assert not np.array_equal(u, derive.compute("umap", x, {}, seed=1)["UMAP_1"])


@pytest.mark.parametrize("method", ["umap", "pacmap", "optsne", "flowsom"])
def test_run_on_one_population(two, method):
    """FlowJo-style entry: the computation uses the events of the chosen population only; the other events get 0."""
    engine, a, b, d = two
    path = derive.concatenate(engine, [{"sample_id": a.id, "gate_id": None}], "j", max_per_sample=2500)
    c = engine.add_sample(str(path))
    engine.add_gate(c.id, Gate(id="cd4", name="CD4+", kind="range", x_channel="BV421-A", vertices=[[3_000, 0], [1e6, 0]]))
    inside = np.asarray(engine.mask(c, "cd4"), dtype=bool)
    n_in = int(inside.sum())
    assert 100 < n_in < 2500
    r = derive.run(engine, c.id, method, CH, seed=1, gate_id="cd4")
    outs = derive.METHODS[method]["outputs"]
    assert r["n_events"] == n_in and c.data.n_events == 2500 and engine.count(c, "cd4") == n_in
    runs = json.loads(c.keywords[derive.RUNS_KEY])  # the run is listed with its population, for the tree
    assert [(q["method"], q["gate_id"], q["parameters"], q["n"]) for q in runs] == [(method, "cd4", outs, n_in)]
    derive.run(engine, c.id, method, CH, seed=2)  # the same parameters again: the earlier entry is replaced
    runs = json.loads(c.keywords[derive.RUNS_KEY])
    assert len(runs) == 1 and runs[0]["gate_id"] is None and runs[0]["n"] == 2500
    r = derive.run(engine, c.id, method, CH, seed=1, gate_id="cd4")
    for o in outs:
        v = np.asarray(engine.values(c, o), dtype=np.float64)
        assert np.all(v[~inside] == 0) and np.all(v[inside] > 0)
    if method == "umap":  # the same events alone give the same map (the population is the whole input)
        alone = derive.compute("umap", derive.matrix(engine, c, CH)[inside], {}, seed=1)
        got = np.asarray(engine.values(c, "UMAP_1"), dtype=np.float64)[inside]
        assert np.allclose(got - got.min(), alone["UMAP_1"] - alone["UMAP_1"].min(), atol=1e-3)
    else:
        s = derive.cluster_summary(engine, c.id, outs[0], CH, "cd4")
        assert sum(row["n"] for row in s["rows"]) == n_in and all(row["cluster"] >= 1 for row in s["rows"])
    with pytest.raises(ValueError):
        derive.run(engine, c.id, method, CH, seed=1, gate_id="nope")


def test_keep_and_drop_a_result(two):
    """A kept result survives the next run of the same method under its own name; a dropped one leaves the file."""
    engine, a, b, d = two
    path = derive.concatenate(engine, [{"sample_id": a.id, "gate_id": None}], "k", max_per_sample=1500)
    c = engine.add_sample(str(path))
    derive.run(engine, c.id, "flowsom", CH, {"n_clusters": 4}, seed=1)
    first = np.asarray(engine.values(c, "FlowSOM"), dtype=np.float64).copy()
    run = json.loads(c.keywords[derive.RUNS_KEY])[0]
    assert run["settings"]["n_clusters"] == 4 and run["settings"]["xdim"] == 10 and run["channels"] == CH and run["seed"] == 1 and "flowsom" in run["versions"]
    new = derive.keep_run(engine, c.id, ["FlowSOM", "FlowSOM_node"], "k4")
    assert new == ["k4", "k4_node"]
    derive.run(engine, c.id, "flowsom", CH, {"n_clusters": 7}, seed=1)
    assert np.array_equal(np.asarray(engine.values(c, "k4"), dtype=np.float64), first)
    assert len(np.unique(np.asarray(engine.values(c, "FlowSOM")))) == 7
    runs = json.loads(c.keywords[derive.RUNS_KEY])
    assert sorted((r["parameters"][0], r["settings"]["n_clusters"], bool(r.get("kept"))) for r in runs) == [("FlowSOM", 7, False), ("k4", 4, True)]
    with pytest.raises(ValueError):
        derive.keep_run(engine, c.id, ["FlowSOM", "FlowSOM_node"], "k4")  # the name is taken
    # a clustering result can be tied to a map (two parameters of the sample), and untied
    derive.link_run(engine, c.id, ["k4", "k4_node"], [CH[0], CH[1]])
    assert next(r for r in json.loads(c.keywords[derive.RUNS_KEY]) if r["parameters"][0] == "k4")["map"] == [CH[0], CH[1]]
    with pytest.raises(ValueError):
        derive.link_run(engine, c.id, ["k4", "k4_node"], ["nope_1", "nope_2"])
    with pytest.raises(ValueError):
        derive.link_run(engine, c.id, ["nope"], [CH[0], CH[1]])
    derive.link_run(engine, c.id, ["k4", "k4_node"], None)
    assert "map" not in next(r for r in json.loads(c.keywords[derive.RUNS_KEY]) if r["parameters"][0] == "k4")
    engine.add_gate(c.id, Gate(id="g1", name="k4 1", kind="range", x_channel="k4", vertices=[[0.5, 0], [1.5, 0]]))
    with pytest.raises(ValueError):
        derive.drop_run(engine, c.id, ["k4", "k4_node"])  # a gate uses it
    engine.delete_gate(c.id, "g1")
    derive.drop_run(engine, c.id, ["k4", "k4_node"])
    assert not engine.has_channel(c, "k4") and engine.has_channel(c, "FlowSOM") and c.data.n_events == 1500
    assert [r["parameters"][0] for r in json.loads(c.keywords[derive.RUNS_KEY])] == ["FlowSOM"]
    assert "k4" not in json.loads(c.keywords[derive.ADDED_KEY])


def test_clusters_become_populations(two):
    """A chosen cluster becomes a range gate on the cluster parameter; several clusters a Boolean OR of such gates."""
    from fastapi.testclient import TestClient

    from cytowb.api import create_app

    engine, a, b, d = two
    path = derive.concatenate(engine, [{"sample_id": a.id, "gate_id": None}], "j", max_per_sample=2500)
    c = engine.add_sample(str(path))
    derive.run(engine, c.id, "flowsom", CH, seed=1)
    ids = np.rint(np.asarray(engine.values(c, "FlowSOM"), dtype=np.float64)).astype(int)
    top = [int(i) for i in np.argsort(-np.bincount(ids))[:2]]
    client = TestClient(create_app(engine))
    r = client.post(f"/api/samples/{c.id}/cluster-gates", json={"cluster": "FlowSOM", "clusters": [top[0]]})
    assert r.status_code == 200
    g1 = next(g for g in r.json()["gates"] if g["id"] == r.json()["gate_id"])
    assert g1["name"] == f"FlowSOM {top[0]}" and g1["count"] == int((ids == top[0]).sum())
    r = client.post(f"/api/samples/{c.id}/cluster-gates", json={"cluster": "FlowSOM", "clusters": top})
    body = r.json()
    union = next(g for g in body["gates"] if g["id"] == body["gate_id"])
    assert union["kind"] == "bool" and union["count"] == int(np.isin(ids, top).sum())
    assert sum(g["name"] == f"FlowSOM {top[0]}" for g in body["gates"]) == 1  # the first cluster's gate is reused
    again = client.post(f"/api/samples/{c.id}/cluster-gates", json={"cluster": "FlowSOM", "clusters": top}).json()
    assert again["gate_id"] == body["gate_id"] and len(again["gates"]) == len(body["gates"])  # merging the same clusters again makes nothing new
    assert client.post(f"/api/samples/{c.id}/cluster-gates", json={"cluster": "FlowSOM", "clusters": []}).status_code == 400
    # one population per cluster, without their union (the tree's "every cluster as a population")
    every = sorted(int(i) for i in np.unique(ids))
    body = client.post(f"/api/samples/{c.id}/cluster-gates", json={"cluster": "FlowSOM", "clusters": every, "union": False}).json()
    made = {g["name"]: g for g in body["gates"] if g["kind"] == "range" and g["x_channel"] == "FlowSOM"}
    assert set(made) == {f"FlowSOM {i}" for i in every} and sum(g["count"] for g in made.values()) == len(ids)
    assert sum(g["kind"] == "bool" for g in body["gates"]) == 1  # only the union made above


def test_flowsom_map_is_applied_to_another_sample(two, tmp_path):
    """A FlowSOM trained on one sample's population assigns the same population of another sample to its nodes."""
    from flowsom.models import map_data_to_codes

    engine, a, b, d = two
    r = derive.run(engine, a.id, "flowsom", CH, seed=1, gate_id="g" + a.id)
    assert r["parameters"] == ["FlowSOM", "FlowSOM_node"] and r["map_id"]
    m = engine.maps[-1]
    assert len(m["codes"]) == 100 and len(m["node_meta"]) == 100 and m["population"] == "Cells" and not m["blocked"]
    inside = np.asarray(engine.mask(a, "g" + a.id), dtype=bool)
    node = np.rint(np.asarray(engine.values(a, "FlowSOM_node"), dtype=np.float64)).astype(int)
    meta = np.rint(np.asarray(engine.values(a, "FlowSOM"), dtype=np.float64)).astype(int)
    assert np.all(node[~inside] == 0) and node[inside].min() >= 1 and node[inside].max() <= 100
    assert np.array_equal(meta[inside], np.asarray(m["node_meta"])[node[inside] - 1])  # metacluster = that of the node
    # the map applied to its own training sample gives the training result back
    again = derive.apply_map(engine, m["id"], [a.id])
    assert again["rows"][0]["n"] == int(inside.sum())
    assert np.array_equal(np.rint(np.asarray(engine.values(a, "FlowSOM_node"), dtype=np.float64)).astype(int), node)
    # the gate of the other sample has another lineage: skipped, with the reason
    assert "skipped" in derive.apply_map(engine, m["id"], [b.id])["rows"][0]
    gb = b.gates["g" + b.id]
    gb.lineage_id = a.gates["g" + a.id].lineage_id  # as when the gate is copied to the group
    res = derive.apply_map(engine, m["id"], [b.id])["rows"][0]
    inb = np.asarray(engine.mask(b, "g" + b.id), dtype=bool)
    assert res["n"] == int(inb.sum()) and 0 <= res["far"] <= res["n"]
    nb = np.rint(np.asarray(engine.values(b, "FlowSOM_node"), dtype=np.float64)).astype(int)
    want, _ = map_data_to_codes(data=np.ascontiguousarray(derive.matrix(engine, b, CH)[inb]), codes=np.asarray(m["codes"]))
    assert np.array_equal(nb[inb] - 1, np.asarray(want).astype(int)) and np.all(nb[~inb] == 0)
    mb = np.rint(np.asarray(engine.values(b, "FlowSOM"), dtype=np.float64)).astype(int)
    assert np.array_equal(mb[inb], np.asarray(m["node_meta"])[nb[inb] - 1])
    # the map travels with the workspace
    w = tmp_path / "w.cwb"
    workspace.save(engine, w)
    other = Engine(cache_dir=tmp_path)
    workspace.load(other, w)
    assert other.maps and other.maps[-1]["id"] == m["id"] and other.maps[-1]["codes"] == m["codes"]
    # a changed axis transform makes the stored map unusable for display-value maps
    t = engine.transforms[CH[0]]
    engine.transforms[CH[0]] = t.model_copy(update={"t": float(t.t) * 2})
    with pytest.raises(ValueError):
        derive.apply_map(engine, m["id"], [b.id])


def test_flowsom_map_api(two):
    from fastapi.testclient import TestClient

    from cytowb.api import create_app

    engine, a, b, d = two
    b.gates["g" + b.id].lineage_id = a.gates["g" + a.id].lineage_id
    client = TestClient(create_app(engine))
    r = client.post("/api/derive/run", json={"sample_id": a.id, "method": "flowsom", "channels": CH, "gate_id": "g" + a.id})
    assert r.status_code == 200
    maps = client.get("/api/derive/maps").json()["maps"]
    assert len(maps) == 1 and maps[0]["nodes"] == 100 and maps[0]["sample"].startswith("a") and "codes" not in maps[0]
    r = client.post(f"/api/derive/maps/{maps[0]['id']}/apply", json={"sample_ids": [b.id]})
    assert r.status_code == 200 and r.json()["rows"][0]["n"] == engine.count(b, "g" + b.id)
    assert "FlowSOM_node" in [c["name"] for c in next(s for s in r.json()["samples"] if s["id"] == b.id)["channels"]]
    assert client.post("/api/derive/maps/nope/apply", json={"sample_ids": [b.id]}).status_code == 404
    assert client.delete(f"/api/derive/maps/{maps[0]['id']}").json()["maps"] == []


def test_cluster_names_and_table_columns(two):
    """Names given to clusters are kept with the sample, follow onto the populations made from the clusters, and
    title the cluster columns of a statistics table (count and share of the population's events)."""
    from cytowb import table

    engine, a, b, d = two
    path = derive.concatenate(engine, [{"sample_id": a.id, "gate_id": None}], "n", max_per_sample=1500)
    c = engine.add_sample(str(path))
    derive.run(engine, c.id, "flowsom", CH, {"n_clusters": 4}, seed=1)
    engine.add_gate(c.id, Gate(id="c2", name="FlowSOM 2", kind="range", x_channel="FlowSOM", vertices=[[1.5, 0.0], [2.5, 0.0]]))
    engine.add_gate(c.id, Gate(id="c3", name="mine", kind="range", x_channel="FlowSOM", vertices=[[2.5, 0.0], [3.5, 0.0]]))
    derive.set_cluster_names(engine, c.id, "FlowSOM", {2: "T cells", 3: "B cells"})
    assert derive.cluster_names(c, "FlowSOM") == {2: "T cells", 3: "B cells"} and derive.cluster_label(c, "FlowSOM", 1) == "FlowSOM 1"
    assert c.gates["c2"].name == "T cells" and c.gates["c3"].name == "mine"  # a name the user chose stays
    with pytest.raises(ValueError):
        derive.set_cluster_names(engine, c.id, "FlowSOM", {1: "T cells"})  # taken
    derive.set_cluster_names(engine, c.id, "FlowSOM", {2: ""})
    assert derive.cluster_names(c, "FlowSOM") == {3: "B cells"} and c.gates["c2"].name == "FlowSOM 2"
    import pandas as pd
    ids = np.rint(np.asarray(engine.values(c, "FlowSOM"))).astype(int)
    df = table.add_clusters(engine, pd.DataFrame({"s": [s.name for s in engine.members(None)]}), [{"cluster": "FlowSOM", "lineage": None, "count": True, "pct": True}])
    row = df[df["s"] == c.name].iloc[0]
    cols = [t for t in df.columns if "FlowSOM 3 B cells" in t]
    assert len(cols) == 2 and row[[t for t in cols if t.endswith("%")][0]] == pytest.approx(100.0 * (ids == 3).sum() / ids.size)
    assert sum(row[t] for t in df.columns if t.endswith("%")) == pytest.approx(100.0)
    assert df[df["s"] == a.name].iloc[0][cols[0]] is None or pd.isna(df[df["s"] == a.name].iloc[0][cols[0]])  # no such parameter there


def test_derived_parameter(two):
    """A parameter computed from others is added to the sample, replaced by the next definition of the same name,
    and refuses what is not plain arithmetic."""
    engine, a, b, d = two
    x, y = np.asarray(engine.values(a, CH[0]), dtype=np.float64), np.asarray(engine.values(a, CH[1]), dtype=np.float64)
    got = derive.derived_parameter(engine, [a.id], "ratio", f"[{CH[0]}] / [{CH[1]}]")
    assert got["done"] and not got["skipped"]
    want = x / y
    off = ~np.isfinite(want)
    assert got["nonfinite"] == int(off.sum())
    assert np.allclose(np.asarray(engine.values(a, "ratio")), np.where(off, 0.0, want), rtol=1e-5)
    assert derive.formulas(a) == {"ratio": f"[{CH[0]}] / [{CH[1]}]"}
    derive.derived_parameter(engine, [a.id], "ratio", f"log10(abs([{CH[0]}]) + 1) - 2 * [{CH[1]}]")
    assert np.allclose(np.asarray(engine.values(a, "ratio")), np.log10(np.abs(x) + 1) - 2 * y, rtol=1e-4, atol=1e-3)
    for bad in ("__import__('os')", f"[{CH[0]}].sum()", f"open([{CH[0]}])", "1 + 2"):
        with pytest.raises(ValueError):
            derive.derived_parameter(engine, [a.id], "bad", bad)
    assert derive.derived_parameter(engine, [a.id], CH[0], f"[{CH[1]}] * 2")["skipped"]  # the name of a measured parameter
    assert derive.derived_parameter(engine, [a.id], "r2", "[nope] * 2")["skipped"]
    derive.drop_derived_parameter(engine, a.id, "ratio")
    assert not engine.has_channel(a, "ratio") and derive.formulas(a) == {}


def test_stain_index(two):
    """Stain Index of a positive population against a negative one: (median+ - median-) / (2 x rSD-)."""
    from scipy.stats import median_abs_deviation

    from cytowb.engine import StatNode

    engine, a, b, d = two
    v = np.asarray(engine.values(a, CH[0]), dtype=np.float64)
    cut = float(np.median(v))
    lo, hi = float(v.min()) - 1, float(v.max()) + 1
    neg = engine.add_gate(a.id, Gate(name="neg", kind="range", x_channel=CH[0], vertices=[[lo, 0.0], [cut, 0.0]]))
    pos = engine.add_gate(a.id, Gate(name="pos", kind="range", x_channel=CH[0], vertices=[[cut, 0.0], [hi, 0.0]]))
    node = StatNode(stat="stain_index", channel=CH[1], of=neg.lineage_id)
    w = np.asarray(engine.values(a, CH[1]), dtype=np.float64)
    mp, mn = np.asarray(engine.mask(a, pos.id), dtype=bool), np.asarray(engine.mask(a, neg.id), dtype=bool)
    want = (np.median(w[mp]) - np.median(w[mn])) / (2 * median_abs_deviation(w[mn], scale="normal"))
    assert engine.stat_node_value(a, a.gates[pos.id], node) == pytest.approx(want)
    engine.update_gate(a.id, pos.id, stat_nodes=[node])
    got = engine.describe_gate(a, a.gates[pos.id])["stat_values"][0]
    assert got["value"] == pytest.approx(want) and got["of_name"] == "neg"
    with pytest.raises(ValueError):
        engine.update_gate(a.id, pos.id, stat_nodes=[StatNode(stat="stain_index", channel=CH[1], of=pos.lineage_id)])  # itself


def test_absolute_count(two):
    """Counting beads: events of the population / events of the bead population x the number of beads."""
    from cytowb import table
    from cytowb.engine import StatNode

    engine, a, b, d = two
    v = np.asarray(engine.values(a, CH[0]), dtype=np.float64)
    cut = float(np.quantile(v, 0.1))
    lo, hi = float(v.min()) - 1, float(v.max()) + 1
    beads = engine.add_gate(a.id, Gate(name="beads", kind="range", x_channel=CH[0], vertices=[[lo, 0.0], [cut, 0.0]]))
    cells = engine.add_gate(a.id, Gate(name="cells", kind="range", x_channel=CH[0], vertices=[[cut, 0.0], [hi, 0.0]]))
    node = StatNode(stat="abs_count", of=beads.lineage_id, amount=50000)
    nb, nc = engine.count(a, beads.id), engine.count(a, cells.id)
    assert nb > 0 and nc > 0
    engine.update_gate(a.id, cells.id, stat_nodes=[node])
    got = engine.describe_gate(a, a.gates[cells.id])["stat_values"][0]
    assert got["value"] == pytest.approx(nc / nb * 50000) and got["of_name"] == "beads" and got["amount"] == 50000
    cols = [{"lineage": cells.lineage_id, "stat": "abs_count", "channel": "", "of": beads.lineage_id, "amount": 50000, "name": ""}]
    df = table.build_list(engine, cols)
    row = df[df.iloc[:, 1] == a.name].iloc[0]
    assert row.iloc[-1] == pytest.approx(nc / nb * 50000) and "beads" in df.columns[-1]
    for bad in (StatNode(stat="abs_count", of=beads.lineage_id), StatNode(stat="abs_count", of=beads.lineage_id, amount=0),
                StatNode(stat="abs_count", of=cells.lineage_id, amount=10)):
        with pytest.raises(ValueError):
            engine.update_gate(a.id, cells.id, stat_nodes=[bad])
    # no bead recorded: no value rather than a division by zero
    empty = engine.add_gate(a.id, Gate(name="none", kind="range", x_channel=CH[0], vertices=[[lo - 10, 0.0], [lo - 5, 0.0]]))
    assert engine.stat_node_value(a, a.gates[cells.id], StatNode(stat="abs_count", of=empty.lineage_id, amount=10)) is None


def test_percentile_statistic(two):
    """Percentile of a parameter in a population = numpy.percentile on the linear values of its events."""
    from cytowb import table
    from cytowb.engine import StatNode

    engine, a, b, d = two
    v = np.asarray(engine.values(a, CH[0]), dtype=np.float64)
    lo, cut = float(v.min()) - 1, float(np.quantile(v, 0.6))
    low = engine.add_gate(a.id, Gate(name="low", kind="range", x_channel=CH[0], vertices=[[lo, 0.0], [cut, 0.0]]))
    w = np.asarray(engine.values(a, CH[1]), dtype=np.float64)[engine.mask(a, low.id)]
    nodes = [StatNode(stat="percentile", channel=CH[1], amount=95), StatNode(stat="percentile", channel=CH[1], amount=2.5)]
    engine.update_gate(a.id, low.id, stat_nodes=nodes)
    got = engine.describe_gate(a, a.gates[low.id])["stat_values"]
    assert got[0]["value"] == pytest.approx(np.percentile(w, 95)) and got[1]["value"] == pytest.approx(np.percentile(w, 2.5))
    assert engine.percentile(a, low.id, CH[1], 50) == pytest.approx(engine.stats(a.id, low.id, [CH[1]])[0]["median"])
    cols = [{"lineage": low.lineage_id, "stat": "percentile", "channel": CH[1], "of": None, "amount": 95, "name": ""},
            {"lineage": None, "stat": "percentile", "channel": CH[1], "of": None, "amount": 10, "name": ""}]
    df = table.build_list(engine, cols)
    row = df[df.iloc[:, 1] == a.name].iloc[0]
    assert row.iloc[-2] == pytest.approx(np.percentile(w, 95)) and "95" in df.columns[-2]
    assert row.iloc[-1] == pytest.approx(np.percentile(np.asarray(engine.values(a, CH[1]), dtype=np.float64), 10))
    full = table.build(engine)  # both percentiles of the tree get their own column
    assert sum("percentile" in c.lower() or "パーセンタイル" in c for c in full.columns) == 2
    for bad in (None, 0, 100, 150):
        with pytest.raises(ValueError):
            engine.update_gate(a.id, low.id, stat_nodes=[StatNode(stat="percentile", channel=CH[1], amount=bad)])


def test_rewritten_labels(two, tmp_path):
    """A label ($PnS) rewritten in the workspace replaces the label of the file everywhere, is saved and undone."""
    engine, a, b, d = two
    was = a.data.channels[a.data.channel_index(CH[0])].label
    assert engine.set_label(a.id, CH[0], "  CD3   new ") and not engine.set_label(a.id, "nope", "x")
    assert a.data.channels[a.data.channel_index(CH[0])].label == "CD3 new" and a.user_labels == {CH[0]: "CD3 new"}
    assert b.data.channels[b.data.channel_index(CH[0])].label == was  # the other sample is untouched
    desc = engine.describe_sample(a)
    assert next(c for c in desc["channels"] if c["name"] == CH[0])["label"] == "CD3 new" and desc["file_labels"] == {CH[0]: was}
    snap = engine.snapshot()
    engine.set_label(a.id, CH[0], None)
    assert a.user_labels == {} and a.data.channels[a.data.channel_index(CH[0])].label == was
    engine.restore(snap)
    assert a.user_labels == {CH[0]: "CD3 new"} and a.data.channels[a.data.channel_index(CH[0])].label == "CD3 new"
    path = tmp_path / "w.cwb"
    workspace.save(engine, path)
    other = Engine(cache_dir=tmp_path)
    workspace.load(other, path)
    a2 = other.samples[a.id]
    assert a2.user_labels == {CH[0]: "CD3 new"} and a2.data.channels[a2.data.channel_index(CH[0])].label == "CD3 new"
    assert a2.file_labels[CH[0]] == was
    engine.set_label(a.id, CH[0], was)  # the label of the file = nothing rewritten
    assert a.user_labels == {}


def test_table_summary_and_control(two):
    """Summary rows = pandas over the samples of each column; k1, k2, ... in a formula = the control sample's row."""
    import pandas as pd

    from cytowb import table

    engine, a, b, d = two
    df = table.build(engine)
    count = list(df.columns).index("全イベント数")  # 6000 and 4000 (the two "Cells" gates are separate populations)
    v = pd.to_numeric(df.iloc[:, count])
    rows = dict(table.summary_rows(df, ["max", "mean", "sd", "cv", "median", "min"]))
    assert list(rows) == ["平均", "SD", "CV(%)", "中央値", "最小", "最大"]  # always in the fixed order
    assert rows["平均"][count] == pytest.approx(v.mean()) and rows["SD"][count] == pytest.approx(v.std(ddof=1))
    assert rows["CV(%)"][count] == pytest.approx(100 * v.std(ddof=1) / v.mean())
    assert rows["中央値"][count] == pytest.approx(v.median()) and rows["最小"][count] == v.min() and rows["最大"][count] == v.max()
    assert rows["平均"][0] is None and rows["平均"][1] is None  # group and sample name
    out = table.with_summary(df, ["mean", "sd"])
    assert len(out) == len(df) + 2 and list(out.iloc[-2:, 1]) == ["平均", "SD"] and out.iloc[-2, count] == pytest.approx(v.mean())
    assert table.with_summary(df, []) is df
    one = table.summary_rows(df.iloc[:1], ["sd", "mean"])
    assert dict(one)["SD"][count] is None and dict(one)["平均"][count] == v.iloc[0]
    # the control sample: k<n> is its value in column n
    f = [{"name": "ratio", "expr": f"c{count + 1} / k{count + 1}"}]
    got = table.build(engine, formulas=f, control=b.id)
    assert got.attrs["control"] == 1
    assert list(got["ratio"]) == pytest.approx([v.iloc[0] / v.iloc[1], 1.0])
    cols = [{"lineage": None, "stat": "count", "channel": "", "of": None, "name": "n"}]
    got = table.build_list(engine, cols, formulas=[{"name": "d", "expr": "c3 - k3"}], control=a.id)
    assert list(got["d"]) == pytest.approx([0.0, v.iloc[1] - v.iloc[0]]) and got.attrs["control"] == 0
    for control in (None, "gone"):
        with pytest.raises(ValueError):
            table.build(engine, formulas=f, control=control)


def test_export_membership_columns(two):
    """The export can carry a 0 / 1 column for every population of the sample."""
    import io

    import flowio
    import pandas as pd

    from cytowb import table

    engine, a, b, d = two
    cells = "g" + a.id
    v = np.asarray(engine.values(a, CH[0]), dtype=np.float64)
    cut = float(np.median(v[engine.mask(a, cells)]))
    hi = engine.add_gate(a.id, Gate(name="hi", kind="range", x_channel=CH[0], parent_id=cells, vertices=[[cut, 0.0], [float(v.max()) + 1, 0.0]]))
    engine.add_gate(a.id, Gate(name="hi", kind="range", x_channel=CH[1], vertices=[[0.0, 0.0], [1e9, 0.0]]))  # the same name twice
    plain = pd.read_csv(io.BytesIO(table.export_population(engine, a.id, None, "csv")))
    df = pd.read_csv(io.BytesIO(table.export_population(engine, a.id, None, "csv", membership=True)))
    assert list(df.columns[:len(plain.columns)]) == list(plain.columns)
    assert list(df.columns[len(plain.columns):]) == ["Cells", "Cells/hi", "hi"]
    assert df["Cells"].sum() == engine.count(a, cells) and df["Cells/hi"].sum() == engine.count(a, hi.id)
    assert set(df["Cells"].unique()) <= {0, 1} and (df["Cells/hi"] <= df["Cells"]).all()
    sub = pd.read_csv(io.BytesIO(table.export_population(engine, a.id, cells, "csv", membership=True)))
    assert len(sub) == engine.count(a, cells) and (sub["Cells"] == 1).all() and sub["Cells/hi"].sum() == engine.count(a, hi.id)
    fd = flowio.FlowData(io.BytesIO(table.export_population(engine, a.id, None, "fcs", membership=True)))
    assert fd.pnn_labels[-3:] == ["Cells", "Cells/hi", "hi"] and fd.event_count == a.data.n_events
    ev = np.reshape(fd.events, (-1, fd.channel_count))
    assert ev[:, -3].sum() == engine.count(a, cells)
    assert flowio.FlowData(io.BytesIO(table.export_population(engine, a.id, None, "fcs"))).channel_count == fd.channel_count - 3


def test_methods_text(two):
    """The Methods draft states what the workspace records, in English or Japanese."""
    from cytowb import __version__, methods
    from cytowb.engine import StatNode

    engine, a, b, d = two
    engine.update_gate(a.id, "g" + a.id, stat_nodes=[StatNode(stat="median", channel=CH[0]), StatNode(stat="rsd", channel=CH[0])])
    out = methods.build(engine, None, a.id, "en")
    titles = [s["title"] for s in out["sections"]]
    assert titles[0] == "Software" and {"Compensation", "Axis transforms", "Gating", "Statistics"} <= set(titles)
    text = out["text"]
    assert f"Irisflow {__version__}" in text and "2 FCS files" in text and "FlowUtils" in text
    assert "stored in the FCS file by the acquisition software (2 samples)" in text
    assert "- Cells: rectangle, FSC-A × SSC-A" in text and f"sample {a.name}" in text
    assert "the median" in text and "MAD × 1.4826" in text and "geometric" not in text  # only the statistics in use
    assert "Dimension reduction" not in text
    engine.set_compensation(b.id, matrix=[[1.0, 0.3], [0.0, 1.0]])
    engine.set_compensation(a.id, enabled=False)
    text = methods.build(engine, None, None, "en")["text"]
    assert "differs from the one stored in the file" in text and "switched off" in text
    ja = methods.build(engine, None, a.id, "ja")["text"]
    assert "ソフトウェア" in ja and "四角形" in ja and "中央値" in ja
    derive.run(engine, a.id, "flowsom", CH, params={"n_clusters": 4, "xdim": 4, "ydim": 4}, seed=3, gate_id="g" + a.id)
    text = methods.build(engine, None, a.id, "en")["text"]
    assert "FlowSOM was computed on" in text and "n_clusters = 4" in text and "seed 3" in text and "flowsom " in text


def test_values_below_zero_on_a_log_axis_are_named(tmp_path):
    """A log axis has no place for values of 0 or less: the message names the parameter, and only the events of the
    population count."""
    import flowio
    from fastapi.testclient import TestClient

    from cytowb.api import create_app
    from cytowb.transforms import TransformSpec

    rng = np.random.default_rng(3)
    ev = rng.uniform(10, 1e5, (400, 4)).astype(np.float32)
    ev[:100, 2] = -50.0
    ev[:100, 3] = 1.0
    path = tmp_path / "log.fcs"
    with path.open("wb") as fh:
        flowio.create_fcs(fh, ev.ravel().tolist(), ["FSC-A", "SSC-A", "PE-A", "APC-A"])
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(path)
    engine.set_transform("PE-A", TransformSpec(kind="log", t=1e5, m=5.0))
    with pytest.raises(ValueError, match=r"PE-A \(100 / 400\)"):
        derive.matrix(engine, s, ["PE-A", "APC-A"])
    inside = np.arange(400) >= 100
    x = derive.matrix(engine, s, ["PE-A", "APC-A"], inside)
    assert x.shape == (300, 2) and np.isfinite(x).all()
    with pytest.raises(ValueError, match=r"PE-A \(50 / 350\)"):
        derive.matrix(engine, s, ["PE-A"], np.arange(400) >= 50)
    assert derive.unusable(engine, s, ["PE-A", "APC-A"]) == [{"channel": "PE-A", "n": 100, "of": 400, "log": True}]
    assert derive.unusable(engine, s, ["PE-A", "APC-A"], inside) == []
    client = TestClient(create_app(engine))
    assert [u["channel"] for u in client.get(f"/api/samples/{s.id}/unusable").json()["unusable"]] == ["PE-A"]
    r = client.post("/api/derive/run", json={"sample_id": s.id, "method": "umap", "channels": ["PE-A", "APC-A"]})
    assert r.status_code == 400 and "PE-A" in r.json()["detail"]


def test_results_go_to_their_own_folder(two, tmp_path, monkeypatch):
    engine, a, b, d = two
    files, out = sorted(d.rglob("*")), derive.results_root() / "data" / "a_derived.fcs"
    assert derive.add_parameters(engine, a.id, {"X1": np.arange(6_000)}, embedding=False) == out
    assert json.loads(a.keywords[derive.SOURCE_KEY]) == str(d / "a.fcs")
    # another folder of the same name does not overwrite it
    e = tmp_path / "個人" / "data"
    e.mkdir(parents=True)
    write_fcs(e / "a.fcs", 500, seed=3)
    s = engine.add_sample(str(e / "a.fcs"))
    assert derive.add_parameters(engine, s.id, {"X1": np.arange(500)}, embedding=False) == out.with_name("a_derived_2.fcs")
    assert json.loads(s.keywords[derive.SOURCE_KEY]) == str(e / "a.fcs")
    joined = derive.concatenate(engine, [{"sample_id": a.id}, {"sample_id": s.id}], "joined")
    c = engine.add_sample(str(joined))
    assert joined.parent == out.parent and json.loads(c.keywords[derive.SOURCE_KEY + "_2"]) == str(e / "a.fcs") and len(derive.sources(c)) == 2
    assert sorted(d.rglob("*")) == files
    monkeypatch.delenv("CYTOWB_DERIVED_DIR")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    assert derive.default_folder(b) == tmp_path / "home" / "Irisflow" / "derived" / "data"


def test_a_saved_workspace_keeps_its_results(two, tmp_path):
    """Computing again after a save writes a new file: the saved workspace opens with the values it was saved with."""
    engine, a, b, d = two
    n = a.data.n_events

    def add(value):
        return derive.add_parameters(engine, a.id, {"X": np.full(n, value)}, embedding=False)

    first = add(1.0)
    workspace.save(engine, tmp_path / "w.autosave.cwb")
    assert add(2.0) == first  # only the automatic save knows it: rewritten, no pile of files
    workspace.save(engine, tmp_path / "w.cwb")
    second = add(3.0)
    assert second == first.with_name("a_derived_2.fcs") and add(4.0) == second
    workspace.save(engine, tmp_path / "w2.cwb")
    assert add(5.0) == first.with_name("a_derived_3.fcs")  # not a_derived_2_2
    for name, value in (("w.cwb", 2.0), ("w2.cwb", 4.0)):
        assert workspace.load(engine, tmp_path / name) == [] and engine.data_changed == []
        assert set(np.asarray(engine.values(engine.samples[a.id], "X")).tolist()) == {value}
    assert derive.add_parameters(engine, a.id, {"X": np.zeros(n)}, embedding=False) not in (first, second)  # opened from a saved file
    # a file used by two samples is not rewritten under the other one
    used = engine.samples[a.id].data.path
    twin = engine.add_sample(used)
    assert str(derive.add_parameters(engine, twin.id, {"Y": np.zeros(n)}, embedding=False)) != used


def test_failed_write_leaves_no_file(two, monkeypatch):
    import flowio

    engine, a, b, d = two

    def full(*args, **kwargs):
        raise OSError("No space left on device")

    monkeypatch.setattr(flowio, "create_fcs", full)
    with pytest.raises(OSError):
        derive.add_parameters(engine, a.id, {"X": np.zeros(a.data.n_events)}, embedding=False)
    assert list(derive.results_root().rglob("*.*")) == [] and a.data.path == str(d / "a.fcs")
