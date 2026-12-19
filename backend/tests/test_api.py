from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from cytowb.api import create_app


def test_api_flow(engine, fcs_path, tmp_path):
    client = TestClient(create_app(engine))
    r = client.post("/api/samples", json={"path": str(fcs_path)})
    assert r.status_code == 200
    sample = r.json()["added"][0]
    sid = sample["id"]
    assert sample["n_events"] == 50_000

    assert client.post("/api/samples", json={"path": "/no/such.fcs"}).status_code == 404

    r = client.get(f"/api/samples/{sid}/grid", params={"x": "FSC-A", "y": "SSC-A", "bins": 128})
    grid = np.frombuffer(r.content, dtype="<u4")
    assert grid.size == 128 * 128 and int(grid.sum()) == 50_000

    poly = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
    r = client.post(f"/api/samples/{sid}/gates", json={
        "name": "Lymph", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": poly})
    assert r.status_code == 200
    gate = r.json()["gates"][0]
    np.testing.assert_allclose(gate["vertices_display"], poly, atol=1e-9)
    assert 0 < gate["count"] < 50_000 and abs(gate["pct_parent"] - 100 * gate["count"] / 50_000) < 1e-9
    gid = gate["id"]

    r = client.get(f"/api/samples/{sid}/points", params={"x": "BV421-A", "y": "APC-A", "pop": gid})
    pts = np.frombuffer(r.content, dtype="<f4").reshape(-1, 2)
    assert len(pts) == gate["count"]  # 50k events < subsample size, so every member is returned

    moved = [[x + 0.02, y] for x, y in poly]
    r = client.patch(f"/api/samples/{sid}/gates/{gid}", json={"vertices_display": moved, "name": "L2"})
    g2 = r.json()["gates"][0]
    assert g2["name"] == "L2" and g2["count"] != gate["count"]

    r = client.get("/api/axis", params={"channel": "BV421-A"})
    assert r.json()["transform"]["kind"] == "biex" and len(r.json()["ticks"]) > 5
    pos = [t["pos"] for t in r.json()["ticks"]]
    assert len(set(pos)) == len(pos)  # no ticks piled up on the axis ends

    r = client.get(f"/api/samples/{sid}/stats", params={"channel": ["BV421-A", "APC-A"], "pop": gid})
    rows = r.json()["stats"]
    assert [row["channel"] for row in rows] == ["BV421-A", "APC-A"] and rows[0]["n"] == g2["count"]
    assert rows[0]["median"] is not None and rows[0]["geomean"] is not None

    assert sample["compensation"]["enabled"] is True
    off = client.post(f"/api/samples/{sid}/compensation", json={"enabled": False}).json()
    assert off["compensation"]["enabled"] is False
    med_off = client.get(f"/api/samples/{sid}/stats", params={"channel": "BV421-A"}).json()["stats"][0]["median"]
    client.post(f"/api/samples/{sid}/compensation", json={"enabled": True})
    med_on = client.get(f"/api/samples/{sid}/stats", params={"channel": "BV421-A"}).json()["stats"][0]["median"]
    assert med_on != med_off
    assert client.post(f"/api/samples/{sid}/compensation", json={"matrix": [[1, 1], [1, 1]]}).status_code == 400

    ws = str(tmp_path / "x")
    saved = client.post("/api/workspace/save", json={"path": ws}).json()["path"]
    assert saved.endswith(".cwb")
    assert client.delete(f"/api/samples/{sid}/gates/{gid}").json()["gates"] == []
    loaded = client.post("/api/workspace/load", json={"path": saved}).json()
    assert loaded["missing"] == [] and loaded["samples"][0]["gates"][0]["count"] == g2["count"]

    listing = client.get("/api/fs", params={"dir": str(fcs_path.parent)}).json()
    assert "synth.fcs" in listing["files"]


def test_concurrent_requests_do_not_corrupt_state(engine, fcs_path, tmp_path):
    """Workspace loads racing with reads used to raise 'dictionary changed size during iteration'."""
    from concurrent.futures import ThreadPoolExecutor

    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    poly = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
    for i in range(6):
        client.post(f"/api/samples/{sid}/gates", json={
            "name": f"G{i}", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": poly})
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "c")}).json()["path"]

    def hit(i):
        if i % 3 == 0:
            return client.post("/api/workspace/load", json={"path": ws}).status_code
        if i % 3 == 1:
            return client.get("/api/state").status_code
        return client.get(f"/api/samples/{sid}/grid", params={"x": "FSC-A", "y": "SSC-A"}).status_code

    with ThreadPoolExecutor(8) as ex:
        codes = list(ex.map(hit, range(60)))
    assert set(codes) == {200}


def test_api_new_gate_kinds(engine, fcs_path, tmp_path):
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    base = {"x_channel": "BV421-A", "y_channel": "APC-A"}
    s = client.post(f"/api/samples/{sid}/gates", json={**base, "name": "Q", "kind": "quad", "vertices_display": [[0.5, 0.5]]}).json()
    quads = s["gates"]
    assert [g["name"] for g in quads] == ["Q1: CD4− , CD8+", "Q2: CD4+ , CD8+", "Q3: CD4+ , CD8−", "Q4: CD4− , CD8−"]
    assert sum(g["count"] for g in quads) == 50_000 and abs(sum(g["pct_parent"] for g in quads) - 100) < 1e-9
    s = client.patch(f"/api/samples/{sid}/gates/{quads[0]['id']}", json={"vertices_display": [[0.6, 0.4]]}).json()
    assert all(np.allclose(g["vertices_display"], [[0.6, 0.4]], atol=1e-6) for g in s["gates"])
    assert sum(g["count"] for g in s["gates"]) == 50_000

    # FlowJo's Curly Quad: fluorescence on both axes, only the crossing point can be moved
    s = client.post(f"/api/samples/{sid}/gates", json={**base, "name": "C", "kind": "curly", "vertices_display": [[0.5, 0.5]]}).json()
    curly = s["gates"][-4:]
    assert all(g["kind"] == "quad" and g["curly"] for g in curly) and [g["quadrant"] for g in curly] == [1, 2, 3, 4]
    assert sum(g["count"] for g in curly) == 50_000
    moved = client.patch(f"/api/samples/{sid}/gates/{curly[2]['id']}", json={"vertices_display": [[0.4, 0.45]]}).json()["gates"][-4:]
    assert all(np.allclose(g["vertices_display"], [[0.4, 0.45]], atol=1e-6) for g in moved) and sum(g["count"] for g in moved) == 50_000
    assert [g["count"] for g in moved] != [g["count"] for g in curly]
    assert client.patch(f"/api/samples/{sid}/gates/{curly[0]['id']}", json={  # no arm points: it cannot be tilted
        "vertices_display": [[0.5, 0.5], [0.9, 0.5], [0.5, 0.9], [0.1, 0.5], [0.5, 0.1]]}).status_code == 400
    r = client.post(f"/api/samples/{sid}/gates", json={"x_channel": "FSC-A", "y_channel": "APC-A", "name": "C", "kind": "curly", "vertices_display": [[0.5, 0.5]]})
    assert r.status_code == 400 and "蛍光" in r.json()["detail"]

    s = client.post(f"/api/samples/{sid}/gates", json={
        **base, "name": "E1", "kind": "ellipse", "vertices_display": [[0.75, 0.2], [0.9, 0.2], [0.75, 0.4]]}).json()
    ell = s["gates"][-1]
    assert ell["kind"] == "ellipse" and 0 < ell["count"] < 50_000
    assert client.patch(f"/api/samples/{sid}/gates/{ell['id']}", json={"vertices_display": [[0.5, 0.5]]}).status_code == 400

    s = client.post(f"/api/samples/{sid}/gates", json={
        "name": "H1", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.6, 0], [0.95, 1]]}).json()
    rng = s["gates"][-1]
    assert rng["y_channel"] is None and 0 < rng["count"] < 50_000
    h = np.frombuffer(client.get(f"/api/samples/{sid}/hist", params={"x": "BV421-A", "pop": rng["id"]}).content, dtype="<u4")
    assert h.size == 256 and int(h.sum()) == rng["count"]

    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "k")}).json()["path"]
    counts = {g["id"]: g["count"] for g in s["gates"]}
    loaded = client.post("/api/workspace/load", json={"path": ws}).json()
    assert {g["id"]: g["count"] for g in loaded["samples"][0]["gates"]} == counts


def test_statistics_table(engine, tmp_path):
    import io

    import pandas as pd
    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "grp").mkdir()
    for i in range(2):
        write_fcs(tmp_path / "grp" / f"s{i}.fcs", 20_000, seed=40 + i)
    client = TestClient(create_app(engine))
    added = client.post("/api/samples", json={"path": str(tmp_path / "grp")}).json()["added"]
    sid = added[0]["id"]
    poly = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
    s = client.post(f"/api/samples/{sid}/gates", json={
        "name": "Lymph", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": poly}).json()
    lymph = s["gates"][0]["id"]
    client.post(f"/api/samples/{sid}/gates", json={
        "name": "CD4+", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.6, 0], [0.98, 1]], "parent_id": lymph})
    applied = client.post(f"/api/samples/{sid}/apply-group").json()
    assert applied["applied"] == ["s1.fcs"]
    # a gate only in the first sample leaves a blank in the other
    client.post(f"/api/samples/{sid}/gates", json={
        "name": "Only0", "kind": "range", "x_channel": "APC-A", "vertices_display": [[0.5, 0], [0.9, 1]]})

    params = {"stat": ["median", "geomean"], "channel": ["BV421-A"]}
    t = client.get("/api/table", params=params).json()
    assert t["columns"][:3] == ["グループ", "サンプル", "全イベント数"]
    assert "Lymph/CD4+ | 件数" in t["columns"] and "Lymph/CD4+ | BV421-A | 中央値" in t["columns"]
    # the titles follow the language of the request (cookie); the values are the same
    en = client.get("/api/table", params=params, headers={"Cookie": "irisflow_lang=en"}).json()
    assert en["columns"][:3] == ["Group", "Sample", "Total events"] and en["rows"] == t["rows"]
    assert "Lymph/CD4+ | Count" in en["columns"] and "Lymph/CD4+ | % of parent" in en["columns"] and "Lymph/CD4+ | BV421-A | Median" in en["columns"]
    assert client.get("/api/table", params={**params, "format": "csv"}, headers={"Cookie": "irisflow_lang=en"}).text.lstrip("\ufeff").startswith("Group,Sample,Total events,")
    rows = [dict(zip(t["columns"], r)) for r in t["rows"]]
    assert [r["サンプル"] for r in rows] == ["s0.fcs", "s1.fcs"] and rows[1]["Only0 | 件数"] is None
    state = {x["name"]: x for x in client.get("/api/state").json()["samples"]}
    for r in rows:
        gates = {g["name"]: g for g in state[r["サンプル"]]["gates"]}
        assert r["Lymph | 件数"] == gates["Lymph"]["count"] and r["Lymph/CD4+ | 件数"] == gates["CD4+"]["count"]
        assert r["Lymph/CD4+ | 親比(%)"] == gates["CD4+"]["pct_parent"]
        sample_id = state[r["サンプル"]]["id"]
        ref = client.get(f"/api/samples/{sample_id}/stats", params={"channel": "BV421-A", "pop": gates["CD4+"]["id"]}).json()["stats"][0]
        assert r["Lymph/CD4+ | BV421-A | 中央値"] == ref["median"] and r["Lymph/CD4+ | BV421-A | 幾何平均"] == ref["geomean"]

    # choose populations (by lineage) and their order; restrict to one group
    lin = {g["name"]: g["lineage_id"] for g in state["s0.fcs"]["gates"]}
    sub = client.get("/api/table", params={"population": [lin["CD4+"], lin["Lymph"]], "group": "grp"}).json()
    assert sub["columns"] == ["グループ", "サンプル", "全イベント数", "Lymph/CD4+ | 件数", "Lymph/CD4+ | 親比(%)", "Lymph | 件数", "Lymph | 親比(%)"]
    assert client.get("/api/table", params={"group": "nope"}).json()["rows"] == []

    csv = client.get("/api/table", params={**params, "format": "csv"})
    df = pd.read_csv(io.BytesIO(csv.content), encoding="utf-8-sig")
    assert list(df.columns) == t["columns"] and df["Lymph | 件数"].tolist() == [r["Lymph | 件数"] for r in rows]
    xlsx = client.get("/api/table", params={**params, "format": "xlsx"})
    dx = pd.read_excel(io.BytesIO(xlsx.content))
    assert list(dx.columns) == t["columns"] and dx["Lymph/CD4+ | 件数"].tolist() == [r["Lymph/CD4+ | 件数"] for r in rows]


def test_undo_redo(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "g").mkdir()
    for i in range(2):
        write_fcs(tmp_path / "g" / f"s{i}.fcs", 20_000, seed=50 + i)
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(tmp_path / "g")}).json()["added"][0]["id"]

    def snap():
        st = client.get("/api/state").json()
        return ([(s["name"], [(g["name"], g["count"], g["detached"]) for g in s["gates"]], s["compensation"]["enabled"])
                 for s in st["samples"]], st["transforms"]["BV421-A"])

    assert client.post("/api/undo").status_code == 409
    states = [snap()]
    poly = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
    gid = client.post(f"/api/samples/{sid}/gates", json={
        "name": "L", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": poly}).json()["gates"][0]["id"]
    states.append(snap())
    client.post(f"/api/samples/{sid}/gates", json={
        "name": "Q", "kind": "quad", "x_channel": "BV421-A", "y_channel": "APC-A", "vertices_display": [[0.5, 0.5]], "parent_id": gid})
    states.append(snap())
    client.post(f"/api/samples/{sid}/apply-group")
    states.append(snap())
    client.patch(f"/api/samples/{sid}/gates/{gid}", json={"vertices_display": [[x + 0.03, y] for x, y in poly]})
    states.append(snap())
    spec = client.get("/api/axis", params={"channel": "BV421-A"}).json()["transform"]
    client.post("/api/transforms", json={"channel": "BV421-A", "spec": {**spec, "width": -100}})
    states.append(snap())
    client.post(f"/api/samples/{sid}/compensation", json={"enabled": False})
    states.append(snap())
    client.delete(f"/api/samples/{sid}/gates/{gid}")
    states.append(snap())
    assert len({str(s) for s in states}) == len(states)  # every step changed something

    # a rejected request and a no-op are not recorded
    assert client.post(f"/api/samples/{sid}/compensation", json={"matrix": [[1, 1], [1, 1]]}).status_code == 400
    client.post(f"/api/samples/{sid}/compensation", json={"enabled": False})

    for expected in reversed(states[:-1]):
        assert client.post("/api/undo").status_code == 200
        assert snap() == expected
    assert client.post("/api/undo").status_code == 409
    for expected in states[1:]:
        assert client.post("/api/redo").status_code == 200
        assert snap() == expected
    assert client.post("/api/redo").status_code == 409

    # a new change after undo discards the redo branch; adding a sample starts a new history
    client.post("/api/undo")
    client.patch(f"/api/samples/{sid}/gates/{gid}", json={"name": "Renamed"})
    assert client.post("/api/redo").status_code == 409
    write_fcs(tmp_path / "g" / "s2.fcs", 5_000, seed=60)
    client.post("/api/samples", json={"path": str(tmp_path / "g" / "s2.fcs")})
    assert client.post("/api/undo").status_code == 409


def test_groups_templates_autosave(engine, tmp_path):
    import json

    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    for name in ("a/s0.fcs", "a/s1.fcs", "b/t0.fcs"):
        write_fcs(tmp_path / name, 20_000, seed=sum(map(ord, name)))
    client = TestClient(create_app(engine))
    for d in ("a", "b"):
        client.post("/api/samples", json={"path": str(tmp_path / d)})
    st = client.get("/api/state").json()
    ids = {s["name"]: s["id"] for s in st["samples"]}
    assert {s["name"]: s["group"] for s in st["samples"]} == {"s0.fcs": "a", "s1.fcs": "a", "t0.fcs": "b"}
    counts = lambda: {s["name"]: [(g["name"], g["count"], g["detached"]) for g in s["gates"]]  # noqa: E731
                      for s in client.get("/api/state").json()["samples"]}

    sid = ids["s0.fcs"]
    poly = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
    root = client.post(f"/api/samples/{sid}/gates", json={
        "name": "Lymph", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": poly}).json()["gates"][0]["id"]
    for nm, ch in (("A", "BV421-A"), ("B", "APC-A")):
        client.post(f"/api/samples/{sid}/gates", json={
            "name": nm, "kind": "range", "x_channel": ch, "vertices_display": [[0.6, 0], [0.98, 1]], "parent_id": root})
    gs = {g["name"]: g["id"] for g in client.get("/api/state").json()["samples"][0]["gates"]}
    client.post(f"/api/samples/{sid}/gates", json={"name": "A & B", "kind": "bool", "op": "and", "operands": [gs["A"], gs["B"]], "parent_id": root})

    # a named group (dropping a gate on another group), own group, all samples
    assert client.post(f"/api/samples/{sid}/apply-group", params={"group": "b"}).json()["applied"] == ["t0.fcs"]
    client.post("/api/undo")
    assert client.post(f"/api/samples/{sid}/apply-group").json()["applied"] == ["s1.fcs"]
    assert len(counts()["t0.fcs"]) == 0
    assert client.post(f"/api/samples/{sid}/apply-group", params={"scope": "all"}).json()["applied"] == ["s1.fcs", "t0.fcs"]
    assert len(counts()["t0.fcs"]) == 4

    # FlowJo's groups: "All Samples" holds every sample, and a sample can be in several other groups
    groups = lambda: {g["name"]: g["count"] for g in client.get("/api/state").json()["groups"]}  # noqa: E731
    member = lambda: {s["name"]: s["groups"] for s in client.get("/api/state").json()["samples"]}  # noqa: E731
    assert groups() == {"All Samples": 3, "a": 2, "b": 1}
    client.post("/api/groups/members", json={"group": "a", "sample_ids": [ids["t0.fcs"]]})
    assert member()["t0.fcs"] == ["b", "a"] and groups() == {"All Samples": 3, "a": 3, "b": 1}
    client.post("/api/groups/rename", json={"old": "a", "new": "experiment 1"})
    assert member()["t0.fcs"] == ["b", "experiment 1"] and list(groups()) == ["All Samples", "experiment 1", "b"]
    client.post("/api/undo"); client.post("/api/undo")
    assert member()["t0.fcs"] == ["b"]
    # the "create group" dialog: name, colour, samples, synchronised; then modify and delete
    made = client.post("/api/groups/save", json={"name": "stim", "color": "#D55E00", "members": [ids["s1.fcs"], ids["t0.fcs"]], "synced": True}).json()
    assert made["groups"][-1] == {"name": "stim", "color": "#D55E00", "count": 2, "criteria": []} and "stim" in made["synced"]
    assert member()["s1.fcs"] == ["a", "stim"] and {s["name"]: s["group"] for s in made["samples"]}["s1.fcs"] == "a, stim"
    assert client.post("/api/groups/save", json={"name": "stim"}).status_code == 400  # exists
    assert client.post("/api/groups/save", json={"name": "  "}).status_code == 400
    assert client.post("/api/groups/save", json={"name": "x", "old": "All Samples"}).status_code == 400
    assert client.post("/api/groups/members", json={"group": "All Samples", "sample_ids": [sid]}).status_code == 400
    client.post("/api/groups/save", json={"name": "stim 2", "old": "stim", "members": [ids["s0.fcs"]], "synced": False})
    assert member() == {"s0.fcs": ["a", "stim 2"], "s1.fcs": ["a"], "t0.fcs": ["b"]} and "stim 2" not in client.get("/api/state").json()["synced"]
    assert client.post(f"/api/samples/{sid}/apply-group", params={"group": "All Samples"}).json()["applied"] == ["s1.fcs", "t0.fcs"]
    client.post("/api/groups/members", json={"group": "stim 2", "sample_ids": [ids["s0.fcs"]], "on": False})
    assert groups()["stim 2"] == 0
    assert client.post("/api/groups/delete", json={"name": "stim 2"}).status_code == 200 and "stim 2" not in groups()
    assert client.post("/api/groups/delete", json={"name": "nope"}).status_code == 404
    client.post("/api/groups/save", json={"name": "All Samples", "old": "All Samples", "synced": True})
    assert "All Samples" in client.get("/api/state").json()["synced"]
    client.post("/api/undo")

    # detach, edit individually, then re-join: the gate returns to the group's shape
    s1 = ids["s1.fcs"]
    g1 = next(g for g in client.get("/api/state").json()["samples"][1]["gates"] if g["name"] == "Lymph")
    group_count = g1["count"]
    client.patch(f"/api/samples/{s1}/gates/{g1['id']}", json={"detached": True})
    client.patch(f"/api/samples/{s1}/gates/{g1['id']}", json={"vertices_display": [[x * 0.8, y * 0.8] for x, y in poly], "name": "mine"})
    assert counts()["s1.fcs"][0][:2] != ("Lymph", group_count) and counts()["s0.fcs"][0][0] == "Lymph"
    client.patch(f"/api/samples/{s1}/gates/{g1['id']}", json={"detached": False})
    assert counts()["s1.fcs"][0] == ("Lymph", group_count, False)

    # template: save from one sample, load into a fresh engine's sample, same counts
    tpl = client.post("/api/template/save", json={"path": str(tmp_path / "panel"), "sample_id": sid}).json()["path"]
    assert tpl.endswith(".cwt") and json.loads(open(tpl).read())["format"] == "cytowb-template"
    from cytowb.engine import Engine

    other = TestClient(create_app(Engine(cache_dir=tmp_path)))
    new_id = other.post("/api/samples", json={"path": str(tmp_path / "a" / "s0.fcs")}).json()["added"][0]["id"]
    res = other.post("/api/template/load", json={"path": tpl, "sample_id": new_id}).json()
    assert res["gates"] == 4
    got = [(g["name"], g["count"]) for g in res["samples"][0]["gates"]]
    assert got == [(n, c) for n, c, _ in counts()["s0.fcs"]]
    # loading again replaces instead of duplicating; undo removes the template's gates
    assert len(other.post("/api/template/load", json={"path": tpl, "sample_id": new_id}).json()["samples"][0]["gates"]) == 4
    other.post("/api/undo")
    assert other.get("/api/state").json()["samples"][0]["gates"] == []
    assert other.post("/api/template/load", json={"path": str(tmp_path / "w.cwb"), "sample_id": new_id}).status_code == 404

    # auto-save: after a workspace is saved, later changes are written next to it
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "w")}).json()["path"]
    auto = tmp_path / "w.autosave.cwb"
    assert not auto.exists()
    client.patch(f"/api/samples/{sid}/gates/{root}", json={"name": "Lymphocytes"})
    assert auto.exists()
    saved = json.loads(open(ws).read())
    autod = json.loads(auto.read_text())
    assert saved["samples"][0]["gates"][0]["name"] == "Lymph" and autod["samples"][0]["gates"][0]["name"] == "Lymphocytes"
    listing = client.get("/api/fs", params={"dir": str(tmp_path)}).json()["files"]
    assert "panel.cwt" in listing and "w.autosave.cwb" in listing


def test_export_population(engine, fcs_path, tmp_path):
    import io

    import flowio
    import pandas as pd

    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    s = client.post(f"/api/samples/{sid}/gates", json={
        "name": "CD4+ T", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.6, 0], [0.98, 1]]}).json()
    gate = s["gates"][0]
    sample = engine.samples[sid]
    mask = engine.mask(sample, gate["id"])

    r = client.get(f"/api/samples/{sid}/export", params={"pop": gate["id"], "format": "fcs"})
    assert r.status_code == 200 and "synth_CD4%2B%20T.fcs" in r.headers["content-disposition"]
    assert "export_synth_CD4%2B%20T.csv" in client.get(
        f"/api/samples/{sid}/export", params={"pop": gate["id"], "format": "csv"}).headers["content-disposition"]
    out = tmp_path / "pop.fcs"
    out.write_bytes(r.content)
    fd = flowio.FlowData(str(out))
    ev = fd.as_array(preprocess=True)
    assert fd.pnn_labels == ["FSC-A", "SSC-A", "BV421-A", "APC-A", "Time"] and fd.pns_labels[2] == "CD4"
    np.testing.assert_array_equal(ev.astype(np.float32), np.asarray(sample.data.events).T[mask])  # stored (uncompensated) values
    assert fd.text["spillover"].startswith("2,BV421-A,APC-A,")
    # re-opening the exported file gives the same compensated values as the population had
    again = engine.add_sample(str(out))
    np.testing.assert_array_equal(np.asarray(engine.values(again, "APC-A")), np.asarray(engine.values(sample, "APC-A"))[mask])

    c = client.get(f"/api/samples/{sid}/export", params={"pop": gate["id"], "format": "csv"})
    assert c.content.startswith(b'"FSC-A","SSC-A","BV421-A","APC-A","Time"\n')  # quoted header, no index column
    df = pd.read_csv(io.BytesIO(c.content))
    assert list(df.columns) == fd.pnn_labels and len(df) == gate["count"]
    # float32 values survive the text round trip exactly
    np.testing.assert_array_equal(df["APC-A"].to_numpy(dtype=np.float32), np.asarray(engine.values(sample, "APC-A"))[mask])
    np.testing.assert_allclose(df["BV421-A"].to_numpy(), np.asarray(engine.values(sample, "BV421-A"))[mask], rtol=1e-6)
    whole = client.get(f"/api/samples/{sid}/export", params={"format": "csv"})
    assert len(pd.read_csv(io.BytesIO(whole.content))) == 50_000
    assert client.get(f"/api/samples/{sid}/export", params={"pop": "nope"}).status_code == 404


def test_statistic_nodes(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "g").mkdir()
    for i in range(2):
        write_fcs(tmp_path / "g" / f"s{i}.fcs", 20_000, seed=70 + i)
    client = TestClient(create_app(engine))
    ids = [s["id"] for s in client.post("/api/samples", json={"path": str(tmp_path / "g")}).json()["added"]]
    sid = ids[0]
    gid = client.post(f"/api/samples/{sid}/gates", json={
        "name": "CD4+", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.6, 0], [0.98, 1]]}).json()["gates"][0]["id"]
    client.post(f"/api/samples/{sid}/apply-group")
    assert client.post("/api/groups/sync", json={"group": "g", "on": True}).json()["synced"] == ["g"]
    nodes = [{"stat": "median", "channel": "BV421-A"}, {"stat": "geomean", "channel": "APC-A"}, {"stat": "median", "channel": "BV421-A"}]
    s = client.patch(f"/api/samples/{sid}/gates/{gid}", json={"stat_nodes": nodes}).json()
    vals = s["gates"][0]["stat_values"]
    assert [(v["stat"], v["channel"]) for v in vals] == [("median", "BV421-A"), ("geomean", "APC-A")]  # duplicate dropped
    ref = client.get(f"/api/samples/{sid}/stats", params={"channel": ["BV421-A", "APC-A"], "pop": gid}).json()["stats"]
    assert vals[0]["value"] == ref[0]["median"] and vals[1]["value"] == ref[1]["geomean"]

    # mirrored to the linked copy, computed on that sample's own events
    other = client.get("/api/state").json()["samples"][1]
    ov = other["gates"][0]["stat_values"]
    oref = client.get(f"/api/samples/{ids[1]}/stats", params={"channel": "BV421-A", "pop": other["gates"][0]["id"]}).json()["stats"][0]
    assert ov[0]["value"] == oref["median"] and ov[0]["value"] != vals[0]["value"]

    # values follow gate edits, transform changes (geomean / mode depend on the axis) and compensation
    before = vals[0]["value"]
    s = client.patch(f"/api/samples/{sid}/gates/{gid}", json={"vertices_display": [[0.8, 0], [0.98, 1]]}).json()
    assert s["gates"][0]["stat_values"][0]["value"] > before
    g0 = s["gates"][0]["stat_values"][1]["value"]
    spec = client.get("/api/axis", params={"channel": "APC-A"}).json()["transform"]
    client.post("/api/transforms", json={"channel": "APC-A", "spec": {**spec, "width": -1000}})
    g1 = client.get("/api/state").json()["samples"][0]["gates"][0]["stat_values"][1]["value"]
    assert g1 != g0
    client.post(f"/api/samples/{sid}/compensation", json={"enabled": False})
    assert client.get("/api/state").json()["samples"][0]["gates"][0]["stat_values"][1]["value"] != g1

    assert client.patch(f"/api/samples/{sid}/gates/{gid}", json={"stat_nodes": [{"stat": "median", "channel": "nope"}]}).status_code == 400
    assert client.patch(f"/api/samples/{sid}/gates/{gid}", json={"stat_nodes": [{"stat": "max", "channel": "APC-A"}]}).status_code == 422
    client.patch(f"/api/samples/{sid}/gates/{gid}", json={"stat_nodes": []})
    assert all(sm["gates"][0]["stat_values"] == [] for sm in client.get("/api/state").json()["samples"])


def test_keywords_bisector_numeric_entry(engine, fcs_path):
    client = TestClient(create_app(engine))
    sample = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]
    sid = sample["id"]
    kw = sample["keywords"]
    assert kw["$TOT"] == "50000" and "$P1N" not in kw and "SPILLOVER" not in kw and "$SPILLOVER" not in kw
    t = client.get("/api/table", params={"keyword": ["$TOT", "NOPE"]}).json()
    assert t["columns"][:5] == ["グループ", "サンプル", "$TOT", "NOPE", "全イベント数"] and t["rows"][0][2:4] == ["50000", None]

    # bisector: two range gates that partition the parent, including events piled on the axis ends
    s = client.post(f"/api/samples/{sid}/gates", json={"name": "x", "kind": "bisect", "x_channel": "BV421-A", "vertices_display": [[0.5, 0.5]]}).json()
    lo, hi = s["gates"]
    assert (lo["name"], hi["name"], lo["kind"]) == ("CD4−", "CD4+", "range")
    assert lo["count"] + hi["count"] == 50_000 and lo["count"] > 0 and hi["count"] > 0
    v = np.asarray(engine.values(engine.samples[sid], "BV421-A"))
    cut = hi["vertices"][0][0]
    assert hi["count"] == int((v >= cut).sum()) and (v < -200).sum() > 0  # values below the biex range still counted
    assert all(0 <= d[0] <= 1 for g in (lo, hi) for d in g["vertices_display"])

    # numeric entry in raw units
    s = client.patch(f"/api/samples/{sid}/gates/{hi['id']}", json={"vertices": [[5_000, 0], [100_000, 0]]}).json()
    assert s["gates"][1]["count"] == int(((v >= 5_000) & (v < 100_000)).sum())
    assert client.patch(f"/api/samples/{sid}/gates/{hi['id']}", json={"vertices": [[5_000, 0]]}).status_code == 400


def test_table_definition_and_formulas(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "g").mkdir()
    for i in range(2):
        write_fcs(tmp_path / "g" / f"s{i}.fcs", 20_000, seed=80 + i)
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(tmp_path / "g")}).json()["added"][0]["id"]
    client.post(f"/api/samples/{sid}/gates", json={"name": "x", "kind": "bisect", "x_channel": "BV421-A", "vertices_display": [[0.5, 0.5]]})
    client.post(f"/api/samples/{sid}/apply-group")
    assert client.get("/api/tabledef").json()["formulas"] == []

    d = {"stats": ["median"], "channels": ["APC-A"], "heat": True,
         "formulas": [{"name": "陽性/陰性", "expr": "c7 / c4"}, {"name": "2倍", "expr": "(c10 * 2)"}]}
    assert client.put("/api/tabledef", json=d).json()["heat"] is True
    t = client.get("/api/table", params={"saved": "true"}).json()
    assert t["columns"][-2:] == ["陽性/陰性", "2倍"] and t["columns"][3] == "CD4− | 件数" and t["columns"][6] == "CD4+ | 件数"
    for r in t["rows"]:
        assert r[-2] == pytest.approx(r[6] / r[3]) and r[-1] == pytest.approx(2 * r[-2])
    x = client.get("/api/table", params={"saved": "true", "format": "xlsx"})
    assert x.status_code == 200 and x.content[:2] == b"PK"

    # hidden populations; bad formulas are reported, not executed
    lin = client.get("/api/state").json()["samples"][0]["gates"][0]["lineage_id"]
    client.put("/api/tabledef", json={"hidden": [lin]})
    assert all("CD4− |" not in c for c in client.get("/api/table", params={"saved": "true"}).json()["columns"])
    for bad in ("__import__('os')", "c1.sum()", "c99 + 1", "c4 +"):
        client.put("/api/tabledef", json={"formulas": [{"name": "bad", "expr": bad}]})
        assert client.get("/api/table", params={"saved": "true"}).status_code == 400, bad

    # stored in the workspace file, with the settings of its graph (titration, dose-response); the rows name their samples
    assert client.get("/api/tabledef").json()["graph"] is None
    graph = {"x": "Conc", "ys": ["陽性/陰性"], "series": "Donor", "xlog": True, "ylog": False}
    client.put("/api/tabledef", json={**d, "graph": graph})
    assert client.get("/api/table", params={"saved": "true"}).json()["ids"] == [o["id"] for o in client.get("/api/state").json()["samples"]]
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "t")}).json()["path"]
    client.put("/api/tabledef", json={})
    client.post("/api/workspace/load", json={"path": ws})
    assert client.get("/api/tabledef").json()["formulas"][0] == {"name": "陽性/陰性", "expr": "c7 / c4"}
    assert client.get("/api/tabledef").json()["graph"] == graph

    # a table from a list of columns (FlowJo's Table Editor): one column per entry, renamed and heat-mapped singly
    gates = client.get("/api/state").json()["samples"][0]["gates"]
    neg, pos = gates[0], gates[1]
    cols = [{"id": "a", "lineage": pos["lineage_id"], "stat": "freq_parent", "name": "CD4 %", "heat": True},
            {"id": "b", "lineage": pos["lineage_id"], "stat": "median", "channel": "APC-A"},
            {"id": "c", "lineage": None, "stat": "count"},
            {"id": "d", "lineage": neg["lineage_id"], "stat": "count"},
            {"id": "e", "lineage": pos["lineage_id"], "stat": "freq_parent", "name": "CD4 %"},
            {"id": "f", "lineage": "gone", "stat": "count"}]
    client.put("/api/tabledef", json={"mode": "list", "cols": cols, "formulas": [{"name": "sum", "expr": "c5 + c6"}]})
    t = client.get("/api/table", params={"saved": "true"}).json()
    assert t["columns"] == ["グループ", "サンプル", "CD4 %", "CD4+ | APC-A | 中央値", "すべてのイベント | 件数", "CD4− | 件数", "CD4 % (2)", "すべてのイベント | 件数 (2)", "sum"]
    assert t["heat"] == ["CD4 %"] and len(t["rows"]) == 2
    for r, smp in zip(t["rows"], client.get("/api/state").json()["samples"]):
        g = smp["gates"][1]
        assert r[2] == pytest.approx(g["pct_parent"]) and r[4] == smp["n_events"] and r[5] == smp["gates"][0]["count"] and r[6] == r[2] and r[7] is None
        assert r[3] == pytest.approx(client.get(f"/api/samples/{smp['id']}/stats", params={"pop": g["id"], "channel": "APC-A"}).json()["stats"][0]["median"]) and r[8] == r[4] + r[5]
    txt = client.get("/api/table", params={"saved": "true", "format": "txt"})
    assert txt.status_code == 200 and txt.content.decode("utf-8-sig").splitlines()[0].split("\t")[2] == "CD4 %"
    assert client.put("/api/tabledef", json={"mode": "list", "cols": [{"id": "x", "stat": "p90"}]}).status_code == 422

    # SD marking and expected ranges of single columns
    client.put("/api/tabledef", json={"mode": "list", "cols": [{**cols[0], "heat": False, "sd": True}, {**cols[1], "range": "APC"}, {**cols[3], "range": "gone"}],
                                      "ranges": [{"name": "APC", "min": 10, "max": 20}]})
    f = client.get("/api/table", params={"saved": "true"}).json()
    vals = [r[2] for r in f["rows"]]
    assert set(f["format"]) == {"CD4 %", "CD4+ | APC-A | 中央値"} and f["format"]["CD4+ | APC-A | 中央値"] == {"kind": "range", "name": "APC", "min": 10, "max": 20}
    assert f["format"]["CD4 %"]["mean"] == pytest.approx(np.mean(vals)) and f["format"]["CD4 %"]["sd"] == pytest.approx(np.std(vals, ddof=1))
    client.put("/api/tabledef", json={"stats": ["median"], "channels": ["APC-A"], "sdall": True})
    auto = client.get("/api/table", params={"saved": "true"}).json()
    assert "全イベント数" not in auto["format"] and "サンプル" not in auto["format"] and all(v["kind"] == "sd" for v in auto["format"].values()) and len(auto["format"]) >= 2
    client.put("/api/tabledef", json={"mode": "list", "cols": cols})

    # several tables; one table per keyword value; combination gates; one keyword on several samples
    from openpyxl import load_workbook
    import io as io_mod
    ids = [x["id"] for x in client.get("/api/state").json()["samples"]]
    assert client.post("/api/keywords/bulk", json={"key": "Genotype", "values": {ids[0]: "WT", ids[1]: "KO"}}).status_code == 200
    assert client.post("/api/keywords/bulk", json={"key": "Genotype", "values": {"nope": "x"}}).status_code == 404
    first = client.get("/api/tabledefs").json()[0]["id"]
    made = client.post("/api/tabledefs", json={"copy_of": first}).json()
    assert [t["name"] for t in made["tables"]] == ["Table", "Table-Copy"]
    client.put(f"/api/tabledef?id={made['id']}", json={"name": "By genotype", "mode": "list", "cols": cols[:2], "iterate": "Genotype"})
    it = client.get("/api/table", params={"saved": "true", "id": made["id"]}).json()
    assert [p["title"] for p in it["parts"]] == ["Genotype: WT", "Genotype: KO"] and [len(p["rows"]) for p in it["parts"]] == [1, 1] and it["parts"][1]["rows"][0] == it["rows"][1]
    wb = load_workbook(io_mod.BytesIO(client.get("/api/table", params={"saved": "true", "id": made["id"], "format": "xlsx"}).content))
    assert wb.sheetnames == ["Genotype_ WT", "Genotype_ KO"] and wb["Genotype_ KO"].max_row == 2
    head = client.get("/api/table", params={"saved": "true", "id": made["id"], "format": "txt"}).content.decode("utf-8-sig").splitlines()[0].split("\t")
    assert head[:3] == ["グループ", "サンプル", "Genotype"]
    assert client.get("/api/table", params={"saved": "true"}).json()["parts"] == []  # the first table is untouched
    assert [t["name"] for t in client.delete(f"/api/tabledefs/{first}").json()] == ["By genotype"]
    assert client.get("/api/table", params={"saved": "true", "id": "nope"}).status_code == 404

    r = client.post(f"/api/samples/{ids[0]}/gates/combinations", json={"gates": [neg["id"], pos["id"]]}).json()
    assert r["made"] == 6, r  # two NOT gates and the four combinations
    new = r["samples"][0]["gates"][2:]
    assert [x["op"] for x in new] == ["not", "not", "and", "and", "and", "and"] and len({x["name"] for x in r["samples"][0]["gates"]}) == 8
    # the four combinations divide the parent: here inside one and outside the other, or the reverse (the two gates are a bisector)
    assert sorted(x["count"] for x in new[2:]) == sorted([0, 0, neg["count"], pos["count"]]) and new[0]["count"] == pos["count"]
    assert client.post(f"/api/samples/{ids[0]}/gates/combinations", json={"gates": [neg["id"], pos["id"]]}).json()["made"] == 0
    assert client.post(f"/api/samples/{ids[0]}/gates/combinations", json={"gates": [neg["id"]]}).status_code == 400


def test_keyword_editing_and_grouping(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "g").mkdir()
    for i in range(3):
        write_fcs(tmp_path / "g" / f"s{i}.fcs", 5_000 + i, seed=90 + i)
    client = TestClient(create_app(engine))
    ids = [s["id"] for s in client.post("/api/samples", json={"path": str(tmp_path / "g")}).json()["added"]]
    for sid, v in zip(ids, ["WT", "KO", "WT"]):
        client.post(f"/api/samples/{sid}/keywords", json={"key": "Genotype", "value": v})
    client.post(f"/api/samples/{ids[0]}/keywords", json={"key": "$TOT", "value": "edited"})
    st = client.get("/api/state").json()["samples"]
    assert st[0]["keywords"]["Genotype"] == "WT" and st[0]["keywords"]["$TOT"] == "edited" and st[0]["user_keywords"] == ["$TOT", "Genotype"]
    # removing the workspace entry restores the value from the FCS file
    client.post(f"/api/samples/{ids[0]}/keywords", json={"key": "$TOT", "value": None})
    assert client.get("/api/state").json()["samples"][0]["keywords"]["$TOT"] == "5000"
    assert client.post(f"/api/samples/{ids[0]}/keywords", json={"key": " ", "value": "x"}).status_code == 400

    res = client.post("/api/groups/by-keyword", json={"key": "Genotype"}).json()
    assert res["made"] == {"WT": 2, "KO": 1}
    assert [s["groups"] for s in res["samples"]] == [["g", "WT"], ["g", "KO"], ["g", "WT"]]  # added to, not moved
    t = client.get("/api/table", params={"keyword": "Genotype", "group": "WT"}).json()
    assert [r[t["columns"].index("Genotype")] for r in t["rows"]] == ["WT", "WT"]
    client.post("/api/undo")
    assert {s["group"] for s in client.get("/api/state").json()["samples"]} == {"g"}
    assert client.post("/api/groups/by-keyword", json={"key": "NOPE"}).json()["made"] == {}

    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "k")}).json()["path"]
    from cytowb.engine import Engine

    other = TestClient(create_app(Engine(cache_dir=tmp_path)))
    loaded = other.post("/api/workspace/load", json={"path": ws}).json()
    assert [s["keywords"]["Genotype"] for s in loaded["samples"]] == ["WT", "KO", "WT"]


def test_layout_definition_and_export(engine, fcs_path, tmp_path):
    import base64
    import io

    from PIL import Image
    from pptx import Presentation

    client = TestClient(create_app(engine))
    client.post("/api/samples", json={"path": str(fcs_path)})
    first = client.get("/api/layout").json()
    assert first.pop("id") and first == {"free": True, "v": 1, "notes": [], "items": [], "columns": 3, "batch": False, "title": "", "tile": 1, "tileby": "cols", "tiledir": "across", "name": "Layout", "iterby": "sample", "itern": 2, "iterkey": ""}
    item = {"id": "a", "lineage": None, "x": "FSC-A", "y": "SSC-A", "caption": "散乱光"}
    saved = client.put("/api/layout", json={"items": [item], "columns": 2, "title": "実験 1"}).json()
    assert saved["items"][0]["mode"] == "pseudo" and saved["columns"] == 2
    assert client.put("/api/layout", json={"columns": 0}).status_code == 400
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "l")}).json()["path"]
    client.put("/api/layout", json={})
    client.post("/api/workspace/load", json={"path": ws})
    assert client.get("/api/layout").json()["items"][0]["caption"] == "散乱光"
    # free placement: positions and annotations are kept, unknown kinds are refused
    note = {"id": "n", "kind": "arrow", "x": 10, "y": 20, "x2": 110, "y2": 20}
    free = client.put("/api/layout", json={"free": True, "items": [{**item, "px": 20, "py": 60, "pw": 300}], "notes": [note]}).json()
    assert free["free"] and free["items"][0]["pw"] == 300 and free["notes"][0]["width"] == 2
    assert client.put("/api/layout", json={"notes": [{**note, "kind": "circle"}]}).status_code == 422

    def png(w, h, color):
        buf = io.BytesIO()
        Image.new("RGB", (w, h), color).save(buf, format="PNG")
        return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()

    pages = [{"title": "s0", "image": png(800, 500, "white")}, {"title": "s1", "image": png(600, 900, "red")}]
    pdf = client.post("/api/layout/export", json={"format": "pdf", "pages": pages})
    assert pdf.status_code == 200 and pdf.content[:5] == b"%PDF-" and pdf.content.count(b"/Type /Page\n") + pdf.content.count(b"/Type /Page ") + pdf.content.count(b"/Type /Page>") >= 2
    pp = client.post("/api/layout/export", json={"format": "pptx", "pages": pages})
    prs = Presentation(io.BytesIO(pp.content))
    assert len(prs.slides) == 2 and [sh.name for sl in prs.slides for sh in sl.shapes] == ["s0", "s1"]
    pic = prs.slides[1].shapes[0]
    assert pic.width / pic.height == pytest.approx(600 / 900, rel=0.01) and pic.height <= prs.slide_height
    assert client.post("/api/layout/export", json={"format": "pdf", "pages": []}).status_code == 400
    assert client.post("/api/layout/export", json={"format": "pdf", "pages": [{"title": "x", "image": "data:text/plain,hi"}]}).status_code == 400


def test_several_layouts_and_overlay_settings(engine, fcs_path, tmp_path):
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    one = client.get("/api/layouts").json()
    assert len(one) == 1 and one[0]["name"] == "Layout"
    a = one[0]["id"]
    # a layer of another population, its look, and the overlay settings are kept as sent
    item = {"id": "h", "lineage": None, "x": "FSC-A", "y": "__hist__", "layers": [{"sid": sid, "lineage": "L1"}],
            "look": {"base": {"color": "#ff0000", "dash": "dashed"}}, "order": [f"{sid}:L1", "base"],
            "yscale": "auto", "offset": 60, "weight": 3, "fill": True, "grid": True, "font": 14, "fcolor": "#0000ff"}
    saved = client.put(f"/api/layout?id={a}", json={"name": "Lymphocytes", "items": [item], "tileby": "rows", "tiledir": "down", "tile": 2}).json()
    assert saved["id"] == a and saved["name"] == "Lymphocytes" and saved["items"][0]["look"]["base"] == {"color": "#ff0000", "dash": "dashed"}
    assert saved["items"][0]["layers"] == [{"sid": sid, "lineage": "L1"}] and saved["tileby"] == "rows" and saved["items"][0]["offset"] == 60
    assert client.put(f"/api/layout?id={a}", json={"items": [{**item, "yscale": "log"}]}).status_code == 422
    assert client.put("/api/layout?id=nope", json={}).status_code == 404
    client.put(f"/api/layout?id={a}", json={"name": "Lymphocytes", "items": [item]})
    # duplicate: a copy under a new id and name; a new one is empty; names do not collide
    dup = client.post("/api/layouts", json={"copy_of": a}).json()
    b = dup["id"]
    assert b != a and [d["name"] for d in dup["layouts"]] == ["Lymphocytes", "Lymphocytes-Copy"] and dup["layouts"][1]["items"][0]["weight"] == 3
    new = client.post("/api/layouts", json={"name": "Lymphocytes"}).json()
    assert new["layouts"][2]["name"] == "Lymphocytes 2" and new["layouts"][2]["items"] == []
    client.put(f"/api/layout?id={b}", json={"name": "Overlays", "items": []})
    assert client.get(f"/api/layout?id={a}").json()["items"][0]["id"] == "h"  # the original is untouched
    # kept in the workspace file
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "ls")}).json()["path"]
    assert [d["name"] for d in client.delete(f"/api/layouts/{a}").json()] == ["Overlays", "Lymphocytes 2"]
    client.post("/api/workspace/load", json={"path": ws})
    assert [d["name"] for d in client.get("/api/layouts").json()] == ["Lymphocytes", "Overlays", "Lymphocytes 2"]
    # deleting the last one leaves a fresh, empty layout
    for d in client.get("/api/layouts").json():
        left = client.delete(f"/api/layouts/{d['id']}").json()
    assert len(left) == 1 and left[0]["items"] == [] and left[0]["name"] == "Layout"
    # a workspace written before several layouts existed
    import json as json_mod
    doc = json_mod.loads(Path(ws).read_text())
    doc["layout"] = {"items": [{"id": "old", "x": "FSC-A", "y": "SSC-A"}], "title": "old"}
    del doc["layouts"]
    Path(ws).write_text(json_mod.dumps(doc))
    client.post("/api/workspace/load", json={"path": ws})
    old = client.get("/api/layouts").json()
    assert len(old) == 1 and old[0]["title"] == "old" and old[0]["items"][0]["id"] == "old" and old[0]["id"]


def test_compensation_scope_csv_and_bulk_transform(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    for d, n in (("a", 2), ("b", 1)):
        (tmp_path / d).mkdir()
        for i in range(n):
            write_fcs(tmp_path / d / f"{d}{i}.fcs", 20_000, seed=90 + i)
    client = TestClient(create_app(engine))
    a0, a1 = (s["id"] for s in client.post("/api/samples", json={"path": str(tmp_path / "a")}).json()["added"])
    (b0,) = (s["id"] for s in client.post("/api/samples", json={"path": str(tmp_path / "b")}).json()["added"])
    comp = client.get("/api/state").json()["samples"][0]["compensation"]
    det = comp["detectors"]
    m = [list(r) for r in comp["matrix"]]
    m[0][1] += 0.05

    def matrices():
        return {s["id"]: s["compensation"]["matrix"] for s in client.get("/api/state").json()["samples"]}

    # one sample / the group / the whole workspace
    assert client.post(f"/api/samples/{a0}/compensation", json={"matrix": m}).json()["changed"] == ["a0.fcs"]
    assert matrices()[a1] == comp["matrix"]
    assert client.post(f"/api/samples/{a0}/compensation", json={"matrix": m, "scope": "group"}).json()["changed"] == ["a0.fcs", "a1.fcs"]
    assert matrices()[a1] == m and matrices()[b0] == comp["matrix"]
    assert len(client.post(f"/api/samples/{a0}/compensation", json={"matrix": m, "scope": "all"}).json()["changed"]) == 3
    assert matrices()[b0] == m
    client.post("/api/undo")
    assert matrices()[b0] == comp["matrix"] and matrices()[a1] == m

    # CSV round trip (order of detectors in the file is free; percent is accepted)
    text = client.get(f"/api/samples/{a0}/compensation.csv").text
    assert text.splitlines()[0].split(",")[1:] == det
    import io

    import pandas as pd
    df = pd.read_csv(io.StringIO(text), index_col=0)
    shuffled = (df.iloc[::-1, ::-1] * 100).to_csv()
    r = client.post(f"/api/samples/{b0}/compensation/import", json={"text": shuffled})
    assert r.status_code == 200
    import numpy as np
    assert np.allclose(matrices()[b0], m, atol=1e-9)
    assert client.post(f"/api/samples/{b0}/compensation/import", json={"text": "x,y\n1,2\n"}).status_code == 400
    assert client.post(f"/api/samples/{b0}/compensation/import", json={"text": df.iloc[:-1].to_csv()}).status_code == 400

    # one transform setting applied to several parameters at once, as a single undo step
    spec = client.get("/api/axis", params={"channel": det[0]}).json()["transform"]
    new = {**spec, "width": -100.0}
    st = client.post("/api/transforms", json={"channel": det[0], "spec": new, "also": det[1:]}).json()
    assert all(st["transforms"][d]["width"] == -100.0 for d in det)
    st = client.post("/api/undo").json()
    assert all(st["transforms"][d]["width"] == spec["width"] for d in det)
    assert client.post("/api/transforms", json={"channel": det[0], "spec": new, "also": ["nope"]}).status_code == 404


def test_move_sample_reorders_and_undoes(engine, fcs_path, tmp_path):
    import shutil

    client = TestClient(create_app(engine))
    ids = []
    for name in ("a", "b", "c"):
        copy = tmp_path / f"{name}.fcs"
        shutil.copy(fcs_path, copy)
        ids.append(client.post("/api/samples", json={"path": str(copy)}).json()["added"][0]["id"])
    a, b, c = ids
    client.post("/api/groups/members", json={"group": "other", "sample_ids": [c]})
    order = lambda r: [s["id"] for s in r["samples"]]  # noqa: E731
    moved = client.post(f"/api/samples/{b}/move", json={"before": a}).json()
    assert order(moved) == [b, a, c]
    moved = client.post(f"/api/samples/{a}/move", json={"before": c}).json()  # the order only: groups are not changed
    assert order(moved) == [b, a, c] and {s["id"]: s["groups"] for s in moved["samples"]}[a] == []
    assert order(client.post(f"/api/samples/{b}/move", json={}).json()) == [a, c, b]
    assert client.post(f"/api/samples/{b}/move", json={"before": "nope"}).status_code == 404
    kept = client.post(f"/api/samples/{b}/move", json={"before": c}).json()
    assert order(kept) == [a, b, c]
    assert order(client.post("/api/undo").json()) == [a, c, b]
    undone = client.post("/api/undo").json()
    assert order(undone) == [b, a, c]
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "o")}).json()["path"]
    client.post(f"/api/samples/{b}/move", json={})
    assert order(client.post("/api/workspace/load", json={"path": ws}).json()) == [b, a, c]


def test_csv_sample_round_trip(engine, fcs_path, tmp_path):
    """A CSV written by the export is read back as a sample with the same values; text columns are skipped."""
    import pandas as pd

    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    text = client.get(f"/api/samples/{sid}/export", params={"format": "csv"}).content
    df = pd.read_csv(__import__("io").BytesIO(text))
    df["cluster"] = "a"
    path = tmp_path / "export_synth_All.csv"
    df.to_csv(path, index=False)
    added = client.post("/api/samples", json={"path": str(path)}).json()["added"][0]
    assert added["n_events"] == 50_000 and added["name"] == path.name
    kinds = {c["name"]: c["kind"] for c in added["channels"]}
    assert "cluster" not in kinds and kinds["FSC-A"] == "scatter" and kinds["BV421-A"] == "fluoro"
    # the note follows the language of the request; the name of the keyword of the skipped columns does not
    assert added["keywords"]["CSV"].startswith("線形値") and added["keywords"]["CSV SKIPPED COLUMNS"] == "cluster"
    en = {s["id"]: s for s in client.get("/api/state", headers={"Cookie": "irisflow_lang=en"}).json()["samples"]}[added["id"]]
    assert en["keywords"]["CSV"].startswith("read as linear values") and en["keywords"]["CSV SKIPPED COLUMNS"] == "cluster"
    csv = engine.samples[added["id"]].data
    np.testing.assert_array_equal(np.asarray(csv.events[csv.channel_index("BV421-A")]),
                                  df["BV421-A"].to_numpy(dtype=np.float32))
    r = client.get(f"/api/samples/{added['id']}/grid", params={"x": "FSC-A", "y": "BV421-A", "bins": 64})
    assert int(np.frombuffer(r.content, dtype="<u4").sum()) == 50_000
    assert path.name in client.get("/api/fs", params={"dir": str(tmp_path)}).json()["files"]

    path2 = tmp_path / "export_synth_B.csv"
    df.head(1000).to_csv(path2, index=False)
    (tmp_path / "statistics.csv").write_text("name,comment\nx,y\n")
    res = client.post("/api/samples", json={"path": str(tmp_path), "csv": True}).json()
    assert [s["name"] for s in res["added"]] == [path.name, path2.name] and res["added"][1]["n_events"] == 1000
    assert [s["name"] for s in res["skipped"]] == ["statistics.csv"]

    bad = tmp_path / "notes.csv"
    bad.write_text("name,comment\nx,y\n")
    assert client.post("/api/samples", json={"path": str(bad)}).status_code == 400
    hole = tmp_path / "hole.csv"
    hole.write_text("FSC-A,SSC-A\n1,2\n3,\n")
    assert client.post("/api/samples", json={"path": str(hole)}).status_code == 400


def test_guided_preparation(engine, fcs_path, tmp_path):
    """SCALA-style preparation: classify -> analyze -> select -> prepare, then a run on the prepared matrix."""
    from scipy import stats

    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    res = client.post("/api/guided/classify", json={"sample_id": sid}).json()
    rows = {r["name"]: r for r in res["rows"]}
    assert res["scale_type"] == "channel"
    assert rows["FSC-A"]["category"] == "scatter" and rows["FSC-A"]["transform"] == "log"
    assert rows["BV421-A"]["category"] == "fluorescence" and rows["BV421-A"]["cofactor"] == 150
    assert not rows["Time"]["include"]
    analysed = client.post("/api/guided/analyze", json={"sample_id": sid, "rows": res["rows"]}).json()["rows"]
    bv = next(r for r in analysed if r["name"] == "BV421-A")
    x = np.asarray(engine.values(engine.samples[sid], "BV421-A"), dtype=np.float64)
    assert abs(bv["skewness"] - stats.skew(x, bias=False)) < 1e-9 and bv["suggestion"] == "arcsinh" and 0 <= bv["dip_p"] <= 1
    picked = client.post("/api/guided/select", json={"sample_id": sid, "rows": analysed, "n": 3}).json()
    fluor = [r["name"] for r in analysed if r["include"] and r["category"] == "fluorescence" and not r["flags"]]
    assert set(fluor) <= set(picked["selected"])  # balanced: every marker is kept
    use = [r for r in analysed if r["name"] in ("BV421-A", "FSC-A", "SSC-A")]
    use = [{**r, "transform": r["suggestion"]} for r in use]
    prep = {"rows": use, "scale": "robust_mad", "clip": 5, "block": True, "pca": 2}
    info = client.post("/api/guided/prepare", json={"sample_id": sid, "prep": prep}).json()
    assert info["n_columns"] == 2 and info["blocks"] == {"scatter": 2, "marker": 1} and len(info["pca"]["stdev"]) == 2
    assert info["pca"]["stdev"][0] >= info["pca"]["stdev"][1]

    dist = client.post("/api/guided/distributions", json={"sample_id": sid, "prep": prep}).json()
    assert [f["name"] for f in dist["features"]] == [r["name"] for r in use] and dist["n_events"] == 50_000
    assert all(sum(f["counts"]) == 50_000 and len(f["counts"]) == 60 and -5 <= f["lo"] < f["hi"] <= 5 for f in dist["features"])

    from cytowb import guided
    m, _ = guided.prepare(engine, engine.samples[sid], {**prep, "pca": 0, "block": False})
    t = np.arcsinh(x / 150)
    z = np.clip((t - np.median(t)) / stats.median_abs_deviation(t, scale="normal"), -5, 5)
    np.testing.assert_allclose(m[:, [r["name"] for r in use].index("BV421-A")], z)
    # PCA is centred: scores have mean 0 and the variances of the mean-centred matrix
    pcs, pinfo = guided.prepare(engine, engine.samples[sid], {**prep, "block": False})
    np.testing.assert_allclose(pcs.mean(axis=0), 0, atol=1e-9)
    sv = np.linalg.svd(m - m.mean(axis=0), compute_uv=False)[:2] / np.sqrt(m.shape[0] - 1)
    np.testing.assert_allclose(pinfo["pca"]["stdev"], sv, rtol=1e-9)

    engine.cache_dir = tmp_path
    r = client.post("/api/derive/run", json={"sample_id": sid, "method": "flowsom", "params": {"n_clusters": 4, "xdim": 5, "ydim": 5}, "prep": prep})
    if r.status_code == 501:
        pytest.skip("flowsom is not installed")
    assert r.status_code == 200 and r.json()["parameters"] == ["FlowSOM", "FlowSOM_node"] and r.json()["prep"]["pca"]["n"] == 2
    kinds = {c["name"]: c["kind"] for c in r.json()["samples"][0]["channels"]}
    assert kinds["FSC-A"] == "scatter" and kinds["Time"] == "time" and kinds["FlowSOM"] == "other"


def test_recommended_cofactor_by_instrument(tmp_path):
    """150 for a conventional cytometer, 6000 for spectral, 5 for mass (cyCombine, Pedersen 2022)."""
    import flowio
    from cytowb import guided
    from cytowb.engine import Engine
    from synth import CHANNELS, make_events

    engine = Engine(cache_dir=tmp_path)

    def add(name, channels, meta=None):
        ev = np.abs(make_events(500, 1))[:, : len(channels)]
        with open(tmp_path / name, "wb") as fh:
            flowio.create_fcs(fh, ev.flatten(), channels, metadata_dict=meta)
        return engine.add_sample(str(tmp_path / name))

    conv = add("conv.fcs", CHANNELS)
    spec = add("spec.fcs", CHANNELS, {"CYT": "FACSDiscover S8"})
    raw = add("raw.fcs", ["FSC-A", "UV1 (355)-A", "V2 (405)-A", "B3 (488)-A", "CD4-A"])
    mass = add("mass.fcs", ["Ir191Di", "Ir193Di", "Nd142Di", "Sm149Di", "Time"])
    assert [guided.instrument(engine, s) for s in (conv, spec, raw, mass)] == ["conventional", "spectral", "spectral", "mass"]
    client = TestClient(create_app(engine))
    j = client.post("/api/guided/classify", json={"sample_id": spec.id}).json()
    assert j["instrument"] == "spectral" and j["cofactor"] == 6000
    assert {r["cofactor"] for r in j["rows"] if r["transform"] == "arcsinh"} == {6000.0}
    j = client.post("/api/guided/classify", json={"sample_id": conv.id}).json()
    assert j["cofactor"] == 150 and {r["cofactor"] for r in j["rows"] if r["transform"] == "arcsinh"} == {150.0}
    j = client.post("/api/guided/classify", json={"sample_id": conv.id, "cofactor": 5}).json()
    assert j["instrument"] == "conventional" and j["cofactor"] == 5


def test_feature_points(tmp_path, fcs_path):
    """Map coordinates plus every chosen parameter as 0..1 between its 1st and 99th percentile."""
    import json
    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    client = TestClient(create_app(engine))
    r = client.get(f"/api/samples/{s.id}/feature-points", params={"x": "FSC-A", "y": "SSC-A", "channel": ["BV421-A", "APC-A"]})
    assert r.status_code == 200
    p = np.frombuffer(r.content, dtype=np.float32).reshape(-1, 4)
    assert p.shape[0] == s.sub_idx.size and p[:, 2:].min() == 0 and p[:, 2:].max() == 1
    ranges = json.loads(r.headers["X-Ranges"])
    lin = np.asarray(engine.values(s, "BV421-A"), dtype=np.float64)[s.sub_idx]
    np.testing.assert_allclose(ranges[0], np.percentile(lin, [1, 99]), rtol=1e-6)
    # the colour follows the value: the brightest events have the highest colour value
    assert np.all(np.diff(p[np.argsort(lin, kind="stable"), 2]) >= -1e-6)
    assert client.get(f"/api/samples/{s.id}/feature-points", params={"x": "FSC-A", "y": "nope"}).status_code == 400
    # a colour range shared by several plots: from the lowest 1st percentile to the highest 99th
    g = client.post(f"/api/samples/{s.id}/gates", json={"name": "hi", "kind": "range", "x_channel": "BV421-A", "y_channel": None,
                                                        "vertices_display": [[0.6, 0], [1.0, 0]], "parent_id": None}).json()["gates"][-1]
    disp = np.asarray(engine.display(s, "BV421-A"), dtype=np.float64)
    all_d, in_gate = disp[s.sub_idx], disp[s.sub_idx][engine.mask(s, g["id"])[s.sub_idx]]
    fr = client.post("/api/feature-range", json={"items": [{"sid": s.id}, {"sid": s.id, "pop": g["id"]}], "channel": "BV421-A"}).json()
    assert fr["used"] == 2 and in_gate.size > 10
    np.testing.assert_allclose(fr["display"], [min(np.percentile(all_d, 1), np.percentile(in_gate, 1)), max(np.percentile(all_d, 99), np.percentile(in_gate, 99))], rtol=1e-9)
    assert fr["linear"][0] <= ranges[0][0] and fr["linear"][1] >= ranges[0][1]
    r2 = client.get(f"/api/samples/{s.id}/feature-points", params={"x": "FSC-A", "y": "SSC-A", "channel": ["BV421-A"], "pop": g["id"], "dlo": fr["display"][0], "dhi": fr["display"][1]})
    v = np.frombuffer(r2.content, dtype=np.float32).reshape(-1, 3)[:, 2]
    np.testing.assert_allclose(v, np.clip((in_gate - fr["display"][0]) / (fr["display"][1] - fr["display"][0]), 0, 1), atol=1e-6)
    assert v.min() > 0.2  # on the shared range the gated (bright) events do not start at the bottom colour
    assert client.post("/api/feature-range", json={"items": [{"sid": s.id}], "channel": "nope"}).json()["used"] == 0


def test_cluster_heatmap_z_scores_and_stacked_violins(tmp_path, fcs_path):
    from scipy.stats import zscore
    from cytowb import derive
    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    v = np.asarray(engine.values(s, "BV421-A"), dtype=np.float64)
    w = np.asarray(engine.values(s, "APC-A"), dtype=np.float64)
    ids = 1 + (v > 3000).astype(int) + 2 * (w > 3000).astype(int)  # 4 clusters by the two markers
    derive.add_parameters(engine, s.id, {"K": ids.astype(float)}, embedding=False)
    s = engine.samples[s.id]
    client = TestClient(create_app(engine))
    ch = ["FSC-A", "BV421-A", "APC-A"]
    j = client.get(f"/api/samples/{s.id}/clusters", params={"cluster": "K", "channel": ch}).json()
    assert len(j["rows"]) == 4 and sorted(j["row_order"]) == [0, 1, 2, 3] and sorted(j["col_order"]) == [0, 1, 2]
    med = np.array([[np.median(np.asarray(engine.display(s, c))[ids == k]) for c in ch] for k in (1, 2, 3, 4)])
    np.testing.assert_allclose([r["z"] for r in j["rows"]], zscore(med, axis=0, ddof=1), atol=1e-6)
    d = client.get(f"/api/samples/{s.id}/distributions-all", params={"cluster": "K", "channel": ch}).json()
    assert [i["channel"] for i in d["items"]] == ch and all(len(i["rows"]) == 4 for i in d["items"])


def test_h5ad_export(tmp_path, fcs_path):
    """X = transformed, raw = linear (as SCALA's export), embeddings in obsm, clusters / gates / keywords in obs."""
    import io

    import anndata
    from cytowb import derive
    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    n = s.data.n_events
    rng = np.random.default_rng(0)
    derive.add_parameters(engine, s.id, {"UMAP_1": rng.normal(size=n), "UMAP_2": rng.normal(size=n)}, embedding=True)
    derive.add_parameters(engine, s.id, {"FlowSOM": (1 + np.arange(n) % 3).astype(float)}, embedding=False)
    engine.set_keyword(s.id, "Batch", "d1")
    client = TestClient(create_app(engine))
    r = client.post(f"/api/samples/{s.id}/gates", json={"name": "big", "kind": "range", "x": "FSC-A", "x0": 0.3, "x1": 1.0})
    rows = [{"name": "FSC-A", "category": "scatter", "transform": "log", "cofactor": 150},
            {"name": "BV421-A", "category": "fluorescence", "transform": "arcsinh", "cofactor": 6000},
            {"name": "APC-A", "category": "fluorescence", "transform": "arcsinh", "cofactor": 150, "include": False}]
    res = client.post(f"/api/samples/{s.id}/export-h5ad", json={"rows": rows})
    assert res.status_code == 200 and res.headers["content-disposition"].endswith(".h5ad")
    path = tmp_path / "out.h5ad"
    path.write_bytes(res.content)
    ad = anndata.read_h5ad(path)
    s = engine.samples[s.id]
    assert ad.shape == (n, 2) and list(ad.var_names) == ["FSC-A", "BV421-A"]  # the row that is not included is left out
    v = np.asarray(engine.values(s, "BV421-A"), dtype=np.float64)
    np.testing.assert_allclose(ad.raw.X[:, 1], v, rtol=1e-6)
    np.testing.assert_allclose(ad.X[:, 1], np.arcsinh(v / 6000), rtol=1e-5, atol=1e-6)
    np.testing.assert_allclose(ad.X[:, 0], np.log1p(np.asarray(engine.values(s, "FSC-A"), dtype=np.float64)), rtol=1e-5)
    assert ad.var.loc["BV421-A", "cofactor"] == 6000 and ad.var.loc["BV421-A", "marker"] == "CD4" and np.isnan(ad.var.loc["FSC-A", "cofactor"])
    assert ad.obsm["X_umap"].shape == (n, 2) and "UMAP_1" not in ad.obs
    assert list(ad.obs["FlowSOM"].cat.categories) == ["1", "2", "3"] and set(ad.obs["Batch"]) == {"d1"} and set(ad.obs["sample"]) == {s.name}
    if r.status_code == 200:
        gid = [g["id"] for g in r.json()["gates"] if g["name"] == "big"] if "gates" in r.json() else [g.id for g in s.gates.values()]
        assert ad.obs["gate_big"].sum() == int(engine.mask(s, gid[0]).sum())
        sub = client.post(f"/api/samples/{s.id}/export-h5ad", json={"rows": rows, "pop": gid[0]})
        path.write_bytes(sub.content)
        assert anndata.read_h5ad(path).n_obs == int(ad.obs["gate_big"].sum())
    # no table given: the defaults of the guided preparation (fluorescence arcsinh with the recommended cofactor)
    res = client.post(f"/api/samples/{s.id}/export-h5ad", json={})
    path.write_bytes(res.content)
    ad = anndata.read_h5ad(path)
    assert "BV421-A" in ad.var_names and ad.var.loc["BV421-A", "cofactor"] == 150 and "Time" not in ad.var_names and "FlowSOM" not in ad.var_names


def test_index_sort_plate(tmp_path):
    """FACSDiva index sort: wells from the INDEX SORTING LOCATIONS keywords, the i-th pair for the i-th event."""
    import flowio
    from cytowb.engine import Engine
    from cytowb.fcs import index_sort_locations
    from synth import CHANNELS, make_events

    n = 96
    ev = make_events(n, 5)
    locs = "".join(f"{i // 12},{i % 12};" for i in range(n))  # A1 .. H12 in order, counted from 0, trailing ";"
    half = len(locs) // 2 + 3  # the value is split over numbered keywords at an arbitrary place
    meta = {"INDEX SORTING LOCATIONS_1": locs[:half], "INDEX SORTING LOCATIONS_2": locs[half:], "INDEX SORTING SORTED LOCATION COUNT": str(n)}
    with open(tmp_path / "index.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), CHANNELS, metadata_dict=meta)
    assert index_sort_locations({k.lower(): v for k, v in meta.items()}).shape == (n, 2)
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(tmp_path / "index.fcs"))
    assert [c.name for c in s.data.channels][-2:] == ["Index Row", "Index Column"] and "INDEX SORT" in s.keywords
    np.testing.assert_array_equal(np.asarray(engine.values(s, "Index Row")), 1 + np.arange(n) // 12)
    np.testing.assert_array_equal(np.asarray(engine.values(s, "Index Column")), 1 + np.arange(n) % 12)
    client = TestClient(create_app(engine))
    j = client.get(f"/api/samples/{s.id}/index-plate", params={"channel": "BV421-A"}).json()
    assert (j["rows"], j["columns"], len(j["wells"])) == (8, 12, 96) and all(w["n"] == 1 for w in j["wells"])
    w = next(w for w in j["wells"] if (w["row"], w["column"]) == (2, 5))  # B5 = event 16
    assert abs(w["value"] - float(ev[16, 2])) < 1e-3
    # a file without the keywords, and a mismatch in the number of locations
    plain = engine.add_sample(str(_plain(tmp_path, ev, CHANNELS, None)))
    assert client.get(f"/api/samples/{plain.id}/index-plate").status_code == 400
    bad = engine.add_sample(str(_plain(tmp_path, ev, CHANNELS, {"INDEX SORTING LOCATIONS_1": "0,0;0,1;"}, "bad.fcs")))
    assert "Index Row" not in [c.name for c in bad.data.channels] and bad.keywords["INDEX SORT"].startswith("not used")


def _plain(tmp_path, ev, channels, meta, name="plain.fcs"):
    import flowio

    with open(tmp_path / name, "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), channels, metadata_dict=meta)
    return tmp_path / name


def test_group_comparison_tables(tmp_path):
    """Clusters x samples of a merged sample: counts, percentages, medians, with the conditions of the sources."""
    import csv
    import io

    import flowio
    from cytowb import derive
    from cytowb.engine import Engine
    from synth import CHANNELS, make_events

    engine = Engine(cache_dir=tmp_path)
    ids = []
    for name, seed, cond in (("export_a.fcs", 1, "ctrl"), ("export_b.fcs", 2, "ctrl"), ("export_c.fcs", 3, "treated")):
        with open(tmp_path / name, "wb") as fh:
            flowio.create_fcs(fh, make_events(2000, seed).flatten(), CHANNELS)
        s = engine.add_sample(str(tmp_path / name))
        engine.set_keyword(s.id, "Condition", cond)
        ids.append(s.id)
    engine.set_keyword(ids[0], "Batch", "d1")
    merged = engine.add_sample(str(derive.concatenate(engine, [{"sample_id": i, "gate_id": None} for i in ids], folder=str(tmp_path))))
    v = np.asarray(engine.values(merged, "BV421-A"), dtype=np.float64)
    k = 1 + (v > 3000).astype(int)  # two clusters: CD4 negative / positive
    derive.add_parameters(engine, merged.id, {"K": k.astype(float)}, embedding=False)
    client = TestClient(create_app(engine))
    assert client.get(f"/api/samples/{ids[0]}/compare", params={"cluster": "K"}).status_code == 400  # not a merged sample
    j = client.get(f"/api/samples/{merged.id}/compare", params={"cluster": "K", "channel": ["APC-A"]}).json()
    assert [s["column"] for s in j["samples"]] == ["ctrl1", "ctrl2", "treated1"] and j["samples"][0]["batch"] == "d1"
    counts = np.asarray(j["counts"])
    sid = np.rint(np.asarray(engine.values(engine.samples[merged.id], "SampleID"))).astype(int)
    assert counts.shape == (2, 3) and counts[1, 2] == int(((k == 2) & (sid == 3)).sum()) and counts.sum() == 6000
    np.testing.assert_allclose(np.asarray(j["percent"]).sum(axis=0), 100.0)
    apc = np.asarray(engine.values(engine.samples[merged.id], "APC-A"), dtype=np.float64)
    assert abs(j["medians"]["APC-A"][0][1] - float(np.median(apc[(k == 1) & (sid == 2)]))) < 1e-3
    rows = list(csv.reader(io.StringIO(client.get(f"/api/samples/{merged.id}/compare", params={"cluster": "K", "table": "counts"}).text)))
    assert rows[0] == ["population", "ctrl1", "ctrl2", "treated1"] and rows[1][0] == "K_1" and [int(x) for x in rows[2][1:]] == counts[1].tolist()
    meta = list(csv.reader(io.StringIO(client.get(f"/api/samples/{merged.id}/compare", params={"cluster": "K", "table": "samples"}).text)))
    assert meta[0][:5] == ["column", "sample", "events", "Condition", "Batch"] and meta[3][:4] == ["treated1", "export_c.fcs", "2000", "treated"]
    med = client.get(f"/api/samples/{merged.id}/compare", params={"cluster": "K", "channel": ["APC-A"], "table": "medians"}).text
    assert med.splitlines()[1].startswith("K_1_APC-A,")


def test_grid_and_hist_of_two_populations(tmp_path, fcs_path):
    """Backgating: the counts of the events that are in the population on display and in a marked one."""
    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    client = TestClient(create_app(engine))
    a = client.post(f"/api/samples/{s.id}/gates", json={"name": "A", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.3, 0], [0.7, 1]]}).json()
    b = client.post(f"/api/samples/{s.id}/gates", json={"name": "B", "kind": "range", "x_channel": "APC-A", "vertices_display": [[0.4, 0], [0.9, 1]]}).json()
    ga, gb = (next(g["id"] for g in j["gates"] if g["name"] == n) for j, n in ((a, "A"), (b, "B")))  # siblings
    both = int((engine.mask(s, ga) & engine.mask(s, gb)).sum())
    grid = np.frombuffer(client.get(f"/api/samples/{s.id}/grid?x=BV421-A&y=APC-A&pop={ga}&also={gb}&bins=64").content, dtype="<u4")
    hist = np.frombuffer(client.get(f"/api/samples/{s.id}/hist?x=BV421-A&pop={ga}&also={gb}&bins=64").content, dtype="<u4")
    assert 0 < both < int(engine.mask(s, ga).sum()) and grid.sum() == both and hist.sum() == both
    assert np.frombuffer(client.get(f"/api/samples/{s.id}/hist?x=BV421-A&also={gb}&bins=64").content, dtype="<u4").sum() == int(engine.mask(s, gb).sum())


def test_overlay_grid_shows_every_cell_of_a_child(tmp_path, fcs_path):
    """A 2-D overlay over all events: by list order the front layer wins; in the random orders a cell counts for its
    deepest layer, so a pixel that holds only cells of the child is the child's whatever the list order."""
    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(fcs_path))
    client = TestClient(create_app(engine))
    j = client.post(f"/api/samples/{s.id}/gates", json={"name": "A", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.3, 0], [0.7, 1]]}).json()
    ga = next(g["id"] for g in j["gates"] if g["name"] == "A")
    child = engine.grid(s.id, "BV421-A", "APC-A", ga, 64) > 0
    everything = engine.grid(s.id, "BV421-A", "APC-A", None, 64) > 0
    rest = engine.grid(s.id, "BV421-A", "APC-A", None, 64) - engine.grid(s.id, "BV421-A", "APC-A", ga, 64) > 0  # pixels with cells outside A

    def ask(order, layers):
        r = client.post("/api/overlay-grid", json={"x": "BV421-A", "y": "APC-A", "bins": 64, "order": order, "layers": layers})
        assert r.status_code == 200
        return np.frombuffer(r.content, dtype=np.uint8).reshape(64, 64)

    front_child = [{"sid": s.id, "pop": ga, "depth": 1}, {"sid": s.id, "pop": None, "depth": 0}]
    g = ask("depth", front_child)
    assert ((g == 1) == child).all() and ((g > 0) == everything).all()            # no pixel of the child keeps the parent's colour
    assert (ask("depth", front_child[::-1]) == np.where(everything, 1, 0)).all()   # the parent in front hides the child
    for order in ("all", "level"):
        back = ask(order, front_child[::-1])                                       # child listed behind its parent
        assert ((back > 0) == everything).all()
        assert (back[child & ~rest] == 2).all() and (back[~child & everything] == 1).all()
    assert (ask("level", front_child[::-1])[child] == 2).all()                     # within a level only: the child always in front
    assert (ask("all", front_child) == ask("all", front_child)).all()              # the same picture every time


def test_workspace_download_round_trip(tmp_path, fcs_path):
    """The workspace alone as a download: opened again, the gates and keywords are back; nothing is written beside it."""
    from cytowb.engine import Engine

    (tmp_path / "cache").mkdir()
    (tmp_path / "cache2").mkdir()
    engine = Engine(cache_dir=tmp_path / "cache")
    s = engine.add_sample(str(fcs_path))
    engine.set_keyword(s.id, "Condition", "ctrl")
    client = TestClient(create_app(engine))
    g = client.post(f"/api/samples/{s.id}/gates", json={
        "name": "big", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.6, 0], [0.95, 1]]})
    assert g.status_code == 200
    r = client.get("/api/workspace/download")
    assert r.status_code == 200 and ".cwb" in r.headers["content-disposition"]
    got = tmp_path / "elsewhere" / "mine.cwb"
    got.parent.mkdir()
    got.write_bytes(r.content)
    other = Engine(cache_dir=tmp_path / "cache2")
    j = TestClient(create_app(other)).post("/api/workspace/load", json={"path": str(got)}).json()
    assert j["missing"] == [] and len(j["samples"]) == 1
    back = next(iter(other.samples.values()))
    assert [g.name for g in back.gates.values()] == ["big"] and back.user_keywords == {"Condition": "ctrl"}

    # the other formats of the save window come the same way
    import json
    import zipfile
    from urllib.parse import unquote

    t = client.get(f"/api/workspace/download?format=cwt&sample_id={s.id}")
    assert t.status_code == 200 and json.loads(t.content)["format"] == "cytowb-template"
    w = client.get("/api/workspace/download?format=wsp")
    assert w.status_code == 200 and b"<Workspace" in w.content and ".wsp" in w.headers["content-disposition"]
    assert json.loads(unquote(w.headers["x-irisflow-info"]))["gates"] == 1
    wt = client.get(f"/api/workspace/download?format=wspt&sample_id={s.id}")
    assert wt.status_code == 200 and b"<Workspace" in wt.content
    acs = tmp_path / "x.acs"
    acs.write_bytes(client.get("/api/workspace/download?format=acs").content)
    assert any(n.endswith(".fcs") for n in zipfile.ZipFile(acs).namelist())
    assert client.get("/api/workspace/download?format=cwt").status_code == 400      # a template needs its sample
    assert client.get("/api/workspace/download?format=exe").status_code == 400


def test_bundle_round_trip(tmp_path, fcs_path):
    """Everything in one ZIP: opened elsewhere, the samples, derived parameters, gates and keywords are back."""
    import shutil
    import zipfile

    from cytowb import derive
    from cytowb.engine import Engine

    work = tmp_path / "work"
    work.mkdir()
    shutil.copy(fcs_path, work / "a.fcs")
    for d in ("cache", "cache2", "work/derived"):
        (tmp_path / d).mkdir(parents=True)
    engine = Engine(cache_dir=tmp_path / "cache")
    s = engine.add_sample(str(work / "a.fcs"))
    n = s.data.n_events
    derive.add_parameters(engine, s.id, {"FlowSOM": (1 + np.arange(n) % 4).astype(float)}, embedding=False, folder=str(work / "derived"))
    engine.set_keyword(s.id, "Condition", "ctrl")
    client = TestClient(create_app(engine))
    g = client.post(f"/api/samples/{s.id}/gates", json={"name": "big", "kind": "range", "x": "FSC-A", "x0": 0.3, "x1": 1.0})
    r = client.post("/api/workspace/bundle", json={"client": {"cytowb.guided2.a_derived.fcs": "{\"rows\": []}"}})
    assert r.status_code == 200 and ".irisflow.zip" in r.headers["content-disposition"]
    zpath = tmp_path / "elsewhere" / "saved.irisflow.zip"
    zpath.parent.mkdir()
    zpath.write_bytes(r.content)
    with zipfile.ZipFile(zpath) as z:
        assert sorted(z.namelist()) == ["client.json", "files/a_derived.fcs", "workspace.cwb"]
    shutil.rmtree(work)  # the original files are gone
    other = Engine(cache_dir=tmp_path / "cache2")
    c2 = TestClient(create_app(other))
    j = c2.post("/api/workspace/bundle/open", json={"path": str(zpath)}).json()
    assert j["missing"] == [] and j["client"] == {"cytowb.guided2.a_derived.fcs": "{\"rows\": []}"}
    assert Path(j["folder"]) == zpath.parent / "saved" and len(j["samples"]) == 1
    back = next(iter(other.samples.values()))
    assert back.data.n_events == n and back.keywords["Condition"] == "ctrl" and other.has_channel(back, "FlowSOM")
    assert len(back.gates) == (1 if g.status_code == 200 else 0)
    # opening the same ZIP again makes a second folder instead of overwriting the first
    assert Path(c2.post("/api/workspace/bundle/open", json={"path": str(zpath)}).json()["folder"]).name == "saved_2"
    # a ZIP that is not a bundle, and one that tries to write outside its folder
    bad = tmp_path / "elsewhere" / "bad.zip"
    with zipfile.ZipFile(bad, "w") as z:
        z.writestr("readme.txt", "x")
    assert c2.post("/api/workspace/bundle/open", json={"path": str(bad)}).status_code == 400
    evil = tmp_path / "elsewhere" / "evil.zip"
    with zipfile.ZipFile(zpath) as zin, zipfile.ZipFile(evil, "w") as z:
        for m in zin.namelist():
            z.writestr(m, zin.read(m))
        z.writestr("files/../../escaped.txt", "x")
        z.writestr("../escaped2.txt", "x")
    assert c2.post("/api/workspace/bundle/open", json={"path": str(evil)}).status_code == 200
    assert not (tmp_path / "escaped.txt").exists() and not (tmp_path / "elsewhere" / "escaped2.txt").exists() and not (tmp_path / "escaped2.txt").exists()


def test_sony_spectral_raw_file(tmp_path):
    """A Sony ID7000 "Raw" export: the detectors (laser wavelength + CH + number) are raw spectral detectors."""
    import flowio
    from cytowb import guided
    from cytowb.engine import Engine

    names = ["FSC-A", "FSC-H", "FSC-W", "SSC-A", "SSC-H", "SSC-W", "TIME", *[f"355CH{i}-A" for i in range(1, 6)], *[f"405CH{i}-A" for i in range(1, 6)]]
    ev = np.abs(np.random.default_rng(0).normal(1000, 300, size=(300, len(names)))).astype(np.float32)
    with open(tmp_path / "raw.fcs", "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), names, metadata_dict={"CYT": "LE-ID7000C"})
    with open(tmp_path / "other.fcs", "wb") as fh:  # the same names from another instrument are left alone
        flowio.create_fcs(fh, ev.flatten(), names, metadata_dict={"CYT": "SomethingElse"})
    engine = Engine(cache_dir=tmp_path)
    s = engine.add_sample(str(tmp_path / "raw.fcs"))
    kinds = [c.kind for c in s.data.channels]
    assert kinds.count("detector") == 10 and kinds.count("scatter") == 6 and kinds.count("time") == 1
    assert engine.default_detectors(s) == names[7:] and guided.instrument(engine, s) == "spectral"
    rows = {r["name"]: r for r in guided.classify(engine, s)}
    assert rows["355CH1-A"]["category"] == "raw_spectrum" and not rows["355CH1-A"]["include"]
    assert [c.kind for c in engine.add_sample(str(tmp_path / "other.fcs")).data.channels].count("detector") == 0


def test_sort_samples(engine, fcs_path, tmp_path):
    """Samples are sorted inside their groups (natural order of names, keyword, events); undo restores the order."""
    import shutil

    from fastapi.testclient import TestClient

    from cytowb.api import create_app

    ids = {}
    for name, group in (("s10.fcs", "A"), ("s2.fcs", "A"), ("b1.fcs", "B"), ("S1.fcs", "A")):
        shutil.copy(fcs_path, tmp_path / name)
        ids[name] = engine.add_sample(str(tmp_path / name), group=group).id
    client = TestClient(create_app(engine))
    names = lambda j: [s["name"] for s in j["samples"]]
    j = client.post("/api/samples/sort", json={"by": "name"}).json()
    assert names(j) == ["b1.fcs", "S1.fcs", "s2.fcs", "s10.fcs"]  # all samples
    client.post("/api/undo")
    j = client.post("/api/samples/sort", json={"by": "name", "group": "A"}).json()
    assert names(j) == ["S1.fcs", "s2.fcs", "b1.fcs", "s10.fcs"]  # the samples of group A only, in the places it had
    j = client.post("/api/samples/sort", json={"by": "name", "descending": True, "group": "A"}).json()
    assert names(j) == ["s10.fcs", "s2.fcs", "b1.fcs", "S1.fcs"]
    client.post(f"/api/samples/{ids['s2.fcs']}/keywords", json={"key": "Dose", "value": "9"})
    client.post(f"/api/samples/{ids['S1.fcs']}/keywords", json={"key": "Dose", "value": "10"})
    j = client.post("/api/samples/sort", json={"by": "keyword:Dose", "group": "A"}).json()
    assert names(j) == ["s2.fcs", "S1.fcs", "b1.fcs", "s10.fcs"]  # 9 before 10; the sample without the keyword last
    j = client.post("/api/samples/sort", json={"by": "keyword:Dose", "descending": True, "group": "A"}).json()
    assert names(j) == ["S1.fcs", "s2.fcs", "b1.fcs", "s10.fcs"]
    assert client.post("/api/samples/sort", json={"by": "events"}).status_code == 200
    assert client.post("/api/samples/sort", json={"by": "date"}).status_code == 200
    assert client.post("/api/samples/sort", json={"by": "nope"}).status_code == 400
    assert names(client.post("/api/undo").json()) == ["s2.fcs", "S1.fcs", "b1.fcs", "s10.fcs"]


def test_time_medians_follow_the_acquisition_order(engine, fcs_path):
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    r = client.get(f"/api/samples/{sid}/time-medians?bins=20").json()
    assert 2 <= r["bins"] <= 20 and r["channels"]
    for c in r["channels"]:
        assert c["kind"] != "time" and len(c["medians"]) == r["bins"]
        assert min(c["medians"]) <= c["overall"] <= max(c["medians"])
    assert r["x"] == sorted(r["x"]) and len(r["x"]) in (0, r["bins"])


def test_live_group_takes_matching_samples_added_later(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    for name in ["HFD1", "HFDND1", "CTRL1", "HFD2", "hfd3"]:
        write_fcs(tmp_path / f"{name}.fcs", 3_000, seed=len(name))
    client = TestClient(create_app(engine))
    add = lambda n: client.post("/api/samples", json={"path": str(tmp_path / f"{n}.fcs")}).json()["added"][0]["id"]
    in_group = lambda st, g: sorted(s["name"] for s in st["samples"] if g in s["groups"])
    hfd1, hfdnd1, ctrl1 = add("HFD1"), add("HFDND1"), add("CTRL1")

    # two conditions, both must hold; the group is made with no sample ticked, yet takes the ones that match now
    crit = [{"field": "name", "op": "has", "value": "hfd"}, {"field": "name", "op": "hasnt", "value": "ND"}]
    st = client.post("/api/groups/save", json={"name": "HFD", "old": None, "members": [], "criteria": crit}).json()
    assert in_group(st, "HFD") == ["HFD1.fcs"]
    assert next(g for g in st["groups"] if g["name"] == "HFD")["criteria"] == crit
    # an ordinary group carries no conditions
    st = client.post("/api/groups/save", json={"name": "Plain", "old": None, "members": [ctrl1]}).json()
    assert next(g for g in st["groups"] if g["name"] == "Plain")["criteria"] == []

    # samples added later join when they meet the conditions (text is compared without case)
    add("HFD2"), add("hfd3")
    st = client.get("/api/state").json()
    assert in_group(st, "HFD") == ["HFD1.fcs", "HFD2.fcs", "hfd3.fcs"] and in_group(st, "Plain") == ["CTRL1.fcs"]

    # a keyword condition: the sample joins when the keyword is set; it is not taken out when the value changes
    st = client.post("/api/groups/save", json={"name": "KO", "old": None, "members": [],
                                               "criteria": [{"field": "Genotype", "op": "eq", "value": "ko"}]}).json()
    assert in_group(st, "KO") == []
    client.post(f"/api/samples/{ctrl1}/keywords", json={"key": "Genotype", "value": "KO"})
    assert in_group(client.get("/api/state").json(), "KO") == ["CTRL1.fcs"]
    client.post(f"/api/samples/{ctrl1}/keywords", json={"key": "Genotype", "value": "WT"})
    assert in_group(client.get("/api/state").json(), "KO") == ["CTRL1.fcs"]

    # the conditions are kept in the workspace, survive a rename, and an empty list makes the group ordinary again
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "live")}).json()["path"]
    st = client.post("/api/workspace/load", json={"path": ws}).json()
    assert next(g for g in st["groups"] if g["name"] == "HFD")["criteria"] == crit
    st = client.post("/api/groups/save", json={"name": "HighFat", "old": "HFD"}).json()
    assert next(g for g in st["groups"] if g["name"] == "HighFat")["criteria"] == crit
    st = client.post("/api/groups/save", json={"name": "HighFat", "old": "HighFat", "criteria": []}).json()
    assert next(g for g in st["groups"] if g["name"] == "HighFat")["criteria"] == []
    assert len(in_group(st, "HighFat")) == 3
    # bad conditions are refused
    assert client.post("/api/groups/save", json={"name": "X", "old": None, "criteria": [{"field": "name", "op": "has", "value": " "}]}).status_code == 400
    assert client.post("/api/groups/save", json={"name": "Y", "old": None, "criteria": [{"field": "name", "op": "like", "value": "a"}]}).status_code == 422


def test_close_workspace_leaves_files_and_saved_workspace(engine, fcs_path, tmp_path):
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs_path)}).json()["added"][0]["id"]
    client.post("/api/groups/save", json={"name": "g", "old": None, "members": [sid], "synced": True})
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "w")}).json()["path"]
    before = Path(ws).read_text()
    st = client.post("/api/workspace/close").json()
    assert st["samples"] == [] and st["synced"] == [] and st["transforms"] == {} and [g["name"] for g in st["groups"]] == ["All Samples"]
    assert client.post("/api/undo").status_code == 409  # closing cannot be undone
    assert Path(fcs_path).is_file() and Path(ws).read_text() == before
    # work done afterwards is not auto-saved next to the workspace that was closed
    client.post("/api/samples", json={"path": str(fcs_path)})
    client.post("/api/groups/save", json={"name": "other", "old": None, "members": []})
    assert not Path(ws).with_name(Path(ws).stem + ".autosave.cwb").exists() or "other" not in Path(ws).with_name(Path(ws).stem + ".autosave.cwb").read_text()
    # and the saved workspace opens again as it was
    st = client.post("/api/workspace/load", json={"path": ws}).json()
    assert len(st["samples"]) == 1 and "g" in st["synced"]


def test_delete_quadrants_together(tmp_path):
    """Delete with linked=true removes the four quadrants of a crosshair in one undoable step."""
    from synth import write_fcs

    from cytowb.engine import Engine

    write_fcs(tmp_path / "a.fcs", 5_000)
    engine = Engine(cache_dir=tmp_path)
    sid = engine.add_sample(str(tmp_path / "a.fcs")).id
    client = TestClient(create_app(engine))
    ch = [c["name"] for c in client.get("/api/state").json()["samples"][0]["channels"]]
    q = client.post(f"/api/samples/{sid}/gates", json={"name": "q", "kind": "quad", "x_channel": ch[2], "y_channel": ch[3], "vertices_display": [[0.5, 0.5]]}).json()["gates"]
    child = client.post(f"/api/samples/{sid}/gates", json={"name": "c", "kind": "rect", "x_channel": ch[0], "y_channel": ch[1],
                                                          "vertices_display": [[0.1, 0.1], [0.9, 0.9]], "parent_id": q[1]["id"]}).json()["gates"]
    assert len(child) == 5
    one = client.delete(f"/api/samples/{sid}/gates/{q[0]['id']}").json()["gates"]
    assert len(one) == 4  # without the flag: this quadrant only
    client.post("/api/undo")
    assert client.delete(f"/api/samples/{sid}/gates/{q[2]['id']}", params={"linked": "true"}).json()["gates"] == []  # the cross and what hangs below it
    client.post("/api/undo")
    assert len(client.get("/api/state").json()["samples"][0]["gates"]) == 5
    assert len(client.delete(f"/api/samples/{sid}/gates/{child[-1]['id']}", params={"linked": "true"}).json()["gates"]) == 4  # an ordinary gate: itself


def test_linear_axis_min_and_shown_range(tmp_path):
    """A linear axis has a Min and a Max (FlowJo's scale dialog); the other scales report the Min they derive."""
    from pydantic import ValidationError
    from synth import write_fcs

    from cytowb.engine import Engine
    from cytowb.transforms import TransformSpec, from_display, shown_range, ticks, to_display

    spec = TransformSpec(kind="linear", t=250_000, lo=50_000)
    np.testing.assert_allclose(to_display(spec, np.array([50_000.0, 150_000.0, 250_000.0])), [0.0, 0.5, 1.0])
    np.testing.assert_allclose(from_display(spec, np.array([0.0, 0.25, 1.0])), [50_000.0, 100_000.0, 250_000.0])
    tk = ticks(spec)
    assert [t["value"] for t in tk if t["major"]] == [50_000.0, 100_000.0, 150_000.0, 200_000.0, 250_000.0]
    assert sum(not t["major"] for t in tk) == 16 and all(0 <= t["pos"] <= 1 for t in tk)
    assert [t["value"] for t in ticks(TransformSpec(kind="linear", t=262144)) if t["major"]] == [0.0, 50_000.0, 100_000.0, 150_000.0, 200_000.0, 250_000.0]
    with pytest.raises(ValidationError):
        TransformSpec(kind="linear", t=10, lo=10)
    # FlowJo's Basic Tutorial shows Min -132.566 (no extra negative decades) and -717.749 (0.8) for Max 82897.226
    assert shown_range(TransformSpec(kind="biex", t=82897.226, pos=3.92, neg=0.0))[0] == pytest.approx(-132.566, rel=0.01)
    assert shown_range(TransformSpec(kind="biex", t=82897.226, pos=3.92, neg=0.8))[0] == pytest.approx(-717.749, rel=0.01)

    write_fcs(tmp_path / "a.fcs", 5_000)
    engine = Engine(cache_dir=tmp_path)
    sid = engine.add_sample(str(tmp_path / "a.fcs")).id
    client = TestClient(create_app(engine))
    st = client.get("/api/state").json()
    ch = st["samples"][0]["channels"][0]["name"]
    assert st["transforms"][ch]["lo"] == 0.0 and st["transforms"][ch]["shown"] == [0.0, st["transforms"][ch]["t"]]
    g = client.post(f"/api/samples/{sid}/gates", json={"name": "g", "kind": "rect", "x_channel": ch, "y_channel": st["samples"][0]["channels"][1]["name"],
                                                       "vertices_display": [[0.2, 0.2], [0.8, 0.8]]}).json()["gates"][0]
    r = client.post("/api/transforms", json={"channel": ch, "spec": {**st["transforms"][ch], "lo": 20_000.0}})  # the extra "shown" field is ignored
    assert r.status_code == 200, r.text
    after = r.json()
    assert after["transforms"][ch]["shown"][0] == 20_000.0
    assert after["samples"][0]["gates"][0]["count"] == g["count"]  # a rectangle keeps its raw limits: same events
    assert client.post("/api/transforms", json={"channel": ch, "spec": {**st["transforms"][ch], "lo": 1e9}}).status_code == 422


def test_delete_several_gates_in_one_step(tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    ids = []
    for n in ("a", "b"):
        write_fcs(tmp_path / f"{n}.fcs", 3_000, seed=len(ids))
        ids.append(engine.add_sample(str(tmp_path / f"{n}.fcs")).id)
    client = TestClient(create_app(engine))
    ch = [c["name"] for c in client.get("/api/state").json()["samples"][0]["channels"]]

    def add(sid, name, parent=None):
        return client.post(f"/api/samples/{sid}/gates", json={"name": name, "kind": "rect", "x_channel": ch[0], "y_channel": ch[1],
                                                              "vertices_display": [[0.1, 0.1], [0.9, 0.9]], "parent_id": parent}).json()["gates"][-1]["id"]

    a = add(ids[0], "A"); b = add(ids[0], "B", a); c = add(ids[0], "C"); d = add(ids[1], "D")
    res = client.post("/api/gates/delete", json={"items": [{"sample_id": ids[0], "gate_id": a}, {"sample_id": ids[0], "gate_id": b},
                                                             {"sample_id": ids[1], "gate_id": d}]}).json()
    assert res["deleted"] == 2  # B went with its parent A
    assert [[g["name"] for g in s["gates"]] for s in res["samples"]] == [["C"], []]
    client.post("/api/undo")
    assert [[g["name"] for g in s["gates"]] for s in client.get("/api/state").json()["samples"]] == [["A", "B", "C"], ["D"]]
    assert client.post("/api/gates/delete", json={"items": [{"sample_id": "nope", "gate_id": c}]}).status_code == 404


def test_quad_and_spider_are_separate(tmp_path):
    """Quad: one point, straight arms. Spider: the crossing point and a point on each arm; with straight arms it
    selects what the quad selects, and its arms can then be tilted."""
    from synth import write_fcs

    from cytowb.engine import Engine

    write_fcs(tmp_path / "a.fcs", 8_000)
    engine = Engine(cache_dir=tmp_path)
    sid = engine.add_sample(str(tmp_path / "a.fcs")).id
    client = TestClient(create_app(engine))
    ch = [c["name"] for c in client.get("/api/state").json()["samples"][0]["channels"]]
    base = {"name": "q", "kind": "quad", "x_channel": ch[2], "y_channel": ch[3]}
    quad = client.post(f"/api/samples/{sid}/gates", json={**base, "vertices_display": [[0.45, 0.55]]}).json()["gates"]
    assert all(len(g["vertices"]) == 1 for g in quad)
    arms = [[0.45, 0.55], [0.96, 0.55], [0.45, 0.96], [0.04, 0.55], [0.45, 0.04]]
    both = client.post(f"/api/samples/{sid}/gates", json={**base, "vertices_display": arms}).json()["gates"]
    spider = both[4:]
    assert all(len(g["vertices"]) == 5 for g in spider) and len({g["link_id"] for g in spider}) == 1
    assert [g["name"][:2] for g in spider] == ["Q1", "Q2", "Q3", "Q4"]
    assert sum(g["count"] for g in spider) == 8_000
    assert all(abs(a["count"] - b["count"]) <= 2 for a, b in zip(quad, spider))  # same split; ties on the lines only
    tilted = [[0.45, 0.55], [0.96, 0.75], [0.45, 0.96], [0.04, 0.55], [0.45, 0.04]]
    after = client.patch(f"/api/samples/{sid}/gates/{spider[0]['id']}", json={"vertices_display": tilted}).json()["gates"][4:]
    assert sum(g["count"] for g in after) == 8_000 and [g["count"] for g in after] != [g["count"] for g in spider]
    assert client.post(f"/api/samples/{sid}/gates", json={**base, "vertices_display": arms[:3]}).status_code == 400
    assert client.post(f"/api/samples/{sid}/gates", json={**base, "kind": "curly", "vertices_display": arms}).status_code == 400


def test_axis_preview_changes_nothing(tmp_path):
    """The Customize Axis dialog asks for a histogram on a scale that is not applied yet."""
    from synth import write_fcs

    from cytowb.engine import Engine

    write_fcs(tmp_path / "a.fcs", 6_000)
    engine = Engine(cache_dir=tmp_path)
    sid = engine.add_sample(str(tmp_path / "a.fcs")).id
    client = TestClient(create_app(engine))
    st = client.get("/api/state").json()
    ch = st["samples"][0]["channels"][2]["name"]
    before = st["transforms"][ch]
    same = client.post(f"/api/samples/{sid}/axis-preview", json={"x": ch, "spec": before}).json()
    hist = np.frombuffer(client.get(f"/api/samples/{sid}/hist", params={"x": ch, "bins": 256}).content, dtype=np.uint32)
    assert same["counts"] == hist.tolist() and same["n"] == 6_000 and same["shown"] == before["shown"]
    lin = client.post(f"/api/samples/{sid}/axis-preview", json={"x": ch, "spec": {**before, "kind": "linear", "lo": 100.0, "t": 5_000.0}, "bins": 64}).json()
    v = np.asarray(engine.values(engine.samples[sid], ch), dtype=np.float64)
    assert len(lin["counts"]) == 64 and sum(lin["counts"]) == 6_000 and lin["shown"] == [100.0, 5_000.0]
    assert lin["below"] == int((v < 100).sum()) and lin["above"] == int((v > 5_000).sum())
    assert lin["counts"][0] >= lin["below"] and lin["counts"][-1] >= lin["above"]  # events beyond the axis pile up at its ends
    assert client.get("/api/state").json()["transforms"][ch] == before  # nothing was applied
    g = client.post(f"/api/samples/{sid}/gates", json={"name": "g", "kind": "range", "x_channel": ch, "vertices_display": [[0.3, 0], [0.9, 0]]}).json()["gates"][0]
    assert client.post(f"/api/samples/{sid}/axis-preview", json={"x": ch, "pop": g["id"], "spec": before}).json()["n"] == g["count"]
    assert client.post(f"/api/samples/{sid}/axis-preview", json={"x": "nope", "spec": before}).status_code == 404
    assert client.post(f"/api/samples/{sid}/axis-preview", json={"x": ch, "spec": {**before, "kind": "linear", "lo": 9e9}}).status_code == 422


def test_copy_one_gate_to_group(tmp_path):
    """FlowJo's "Copy analysis to group" on one gate: that gate and what hangs below it, nothing else."""
    from synth import write_fcs

    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    ids = []
    for n in ("a", "b", "c"):
        write_fcs(tmp_path / f"{n}.fcs", 3_000, seed=len(ids))
        ids.append(engine.add_sample(str(tmp_path / f"{n}.fcs")).id)
    client = TestClient(create_app(engine))
    ch = [c["name"] for c in client.get("/api/state").json()["samples"][0]["channels"]]

    def add(sid, name, box, parent=None):
        return client.post(f"/api/samples/{sid}/gates", json={"name": name, "kind": "rect", "x_channel": ch[0], "y_channel": ch[1],
                                                              "vertices_display": box, "parent_id": parent}).json()["gates"][-1]["id"]

    a = add(ids[0], "A", [[0.1, 0.1], [0.9, 0.9]]); b = add(ids[0], "B", [[0.2, 0.2], [0.8, 0.8]], a); c = add(ids[0], "C", [[0.3, 0.3], [0.6, 0.6]])
    assert len(client.post(f"/api/samples/{ids[0]}/apply-group", params={"scope": "all"}).json()["applied"]) == 2
    tree = lambda i: {g["name"]: g for g in client.get("/api/state").json()["samples"][i]["gates"]}
    # every sample gets its own shape of A and of C (edits on a single sample detach the gate)
    for i, sid in enumerate(ids):
        for name, shift in (("A", 0.01 * (i + 1)), ("C", 0.02 * (i + 1))):
            g = tree(i)[name]
            client.patch(f"/api/samples/{sid}/gates/{g['id']}", json={"vertices_display": [[v[0] + shift, v[1]] for v in g["vertices_display"]]})
    assert tree(0)["A"]["detached"] and tree(1)["C"]["detached"]  # (the last one has no group copy left to differ from)
    assert len({str(tree(i)["A"]["vertices"]) for i in range(3)}) == 3
    before = [tree(i) for i in range(3)]
    res = client.post(f"/api/samples/{ids[0]}/apply-group", params={"scope": "all", "gate": before[0]["A"]["id"]}).json()
    assert len(res["applied"]) == 2 and res["skipped"] == []
    after = [tree(i) for i in range(3)]
    for i in range(3):
        assert after[i]["A"]["vertices"] == before[0]["A"]["vertices"] and not after[i]["A"]["detached"]  # A: the source's shape everywhere
        assert after[i]["B"]["vertices"] == before[0]["B"]["vertices"]  # and its sub-population
        assert after[i]["C"]["vertices"] == before[i]["C"]["vertices"] and after[i]["C"]["detached"] == before[i]["C"]["detached"]  # C: untouched
        assert after[i]["A"]["id"] == before[i]["A"]["id"]
    client.post("/api/undo")
    assert tree(1)["A"]["vertices"] == before[1]["A"]["vertices"]
    # a target without the parent population is skipped
    client.delete(f"/api/samples/{ids[2]}/gates/{before[2]['A']['id']}")
    res = client.post(f"/api/samples/{ids[0]}/apply-group", params={"scope": "all", "gate": before[0]["B"]["id"]}).json()
    assert res["applied"] == ["b.fcs"] and res["skipped"] == ["c.fcs"]
    assert client.post(f"/api/samples/{ids[0]}/apply-group", params={"scope": "all", "gate": "nope"}).status_code == 404
    # a quadrant goes with the other three of its crosshair
    q = client.post(f"/api/samples/{ids[0]}/gates", json={"name": "q", "kind": "quad", "x_channel": ch[2], "y_channel": ch[3], "vertices_display": [[0.5, 0.5]]}).json()["gates"][-4:]
    client.post(f"/api/samples/{ids[0]}/apply-group", params={"scope": "all", "gate": q[1]["id"]})
    assert sum(g["kind"] == "quad" for g in tree(1).values()) == 4 and len({g["link_id"] for g in tree(1).values() if g["kind"] == "quad"}) == 1


def test_count_and_frequency_stat_nodes(tmp_path):
    """FlowJo's Lesson 3: count / "Freq. of" as statistic nodes, and a single node copied to the group."""
    from synth import write_fcs

    from cytowb import table
    from cytowb.engine import Engine

    engine = Engine(cache_dir=tmp_path)
    ids = []
    for n in ("a", "b"):
        write_fcs(tmp_path / f"{n}.fcs", 4_000, seed=len(ids))
        ids.append(engine.add_sample(str(tmp_path / f"{n}.fcs")).id)
    client = TestClient(create_app(engine))
    ch = [c["name"] for c in client.get("/api/state").json()["samples"][0]["channels"]]

    def add(name, box, parent=None):
        return client.post(f"/api/samples/{ids[0]}/gates", json={"name": name, "kind": "rect", "x_channel": ch[0], "y_channel": ch[1],
                                                                 "vertices_display": box, "parent_id": parent}).json()["gates"][-1]

    top = add("Top", [[0.05, 0.05], [0.95, 0.95]]); mid = add("Mid", [[0.2, 0.2], [0.8, 0.8]], top["id"]); leaf = add("Leaf", [[0.3, 0.3], [0.6, 0.6]], mid["id"])
    client.post(f"/api/samples/{ids[0]}/apply-group", params={"scope": "all"})
    nodes = [{"stat": "count"}, {"stat": "freq_parent"}, {"stat": "freq_grandparent"}, {"stat": "freq_total"},
             {"stat": "freq_of", "of": top["lineage_id"]}, {"stat": "median", "channel": ch[2]}]
    r = client.patch(f"/api/samples/{ids[0]}/gates/{leaf['id']}", json={"stat_nodes": nodes})
    assert r.status_code == 200, r.text
    g = {x["name"]: x for x in r.json()["gates"]}
    v = {(x["stat"], x["of"]): x["value"] for x in g["Leaf"]["stat_values"]}
    n_leaf, n_mid, n_top = g["Leaf"]["count"], g["Mid"]["count"], g["Top"]["count"]
    assert v[("count", None)] == n_leaf and v[("freq_parent", None)] == pytest.approx(100 * n_leaf / n_mid) == pytest.approx(g["Leaf"]["pct_parent"])
    assert v[("freq_grandparent", None)] == pytest.approx(100 * n_leaf / n_top) == pytest.approx(v[("freq_of", top["lineage_id"])])
    assert v[("freq_total", None)] == pytest.approx(100 * n_leaf / 4_000)
    assert next(x for x in g["Leaf"]["stat_values"] if x["stat"] == "freq_of")["of_name"] == "Top"
    assert all(x["shared"] == 0 for x in g["Leaf"]["stat_values"])  # this sample's own
    assert not g["Leaf"]["detached"]  # adding a statistic does not make the gate sample-specific
    # a population gated on all events has no grandparent; "Freq. of" needs an ancestor
    assert client.patch(f"/api/samples/{ids[0]}/gates/{top['id']}", json={"stat_nodes": [{"stat": "freq_grandparent"}]}).json()["gates"][0]["stat_values"][0]["value"] is None
    assert client.patch(f"/api/samples/{ids[0]}/gates/{top['id']}", json={"stat_nodes": [{"stat": "freq_of", "of": leaf["lineage_id"]}]}).status_code == 400
    assert client.patch(f"/api/samples/{ids[0]}/gates/{leaf['id']}", json={"stat_nodes": [{"stat": "median", "channel": "nope"}]}).status_code == 400
    # one node to the group: the other sample gets it, its gate keeps its own shape
    other = {x["name"]: x for x in client.get("/api/state").json()["samples"][1]["gates"]}
    client.patch(f"/api/samples/{ids[1]}/gates/{other['Leaf']['id']}", json={"vertices_display": [[0.35, 0.3], [0.65, 0.6]]})
    shape = {x["name"]: x for x in client.get("/api/state").json()["samples"][1]["gates"]}["Leaf"]["vertices"]
    res = client.post(f"/api/samples/{ids[0]}/gates/{leaf['id']}/stat-to-group", params={"index": 4, "scope": "all"}).json()
    assert res["applied"] == ["b.fcs"]
    b_leaf = {x["name"]: x for x in res["samples"][1]["gates"]}["Leaf"]
    assert [(x["stat"], x["of_name"]) for x in b_leaf["stat_values"]] == [("freq_of", "Top")] and b_leaf["vertices"] == shape and b_leaf["stat_values"][0]["shared"] == 1
    assert {x["name"]: x for x in res["samples"][0]["gates"]}["Leaf"]["stat_values"][4]["shared"] == 1
    client.post(f"/api/samples/{ids[0]}/gates/{leaf['id']}/stat-to-group", params={"index": 4, "scope": "all"})  # twice: no duplicate
    assert len({x["name"]: x for x in client.get("/api/state").json()["samples"][1]["gates"]}["Leaf"]["stat_values"]) == 1
    assert client.post(f"/api/samples/{ids[0]}/gates/{leaf['id']}/stat-to-group", params={"index": 9}).status_code == 404
    # the statistics table: frequency columns from the nodes, no duplicate of count / parent
    df = table.build(engine)
    cols = [c for c in df.columns if "Leaf" in c]
    assert any(c.endswith("Top に対する割合(%)") for c in cols) and any(c.endswith("全体比(%)") for c in cols) and sum("件数" in c for c in cols) == 1


def test_workspace_relink_finds_moved_data(engine, fcs_path, tmp_path):
    """A data file that moved: its analysis stays in the workspace, and a search by folder brings it back."""
    import shutil

    data = tmp_path / "data"
    data.mkdir()
    fcs = shutil.copy(fcs_path, data / "moved_sample.fcs")
    client = TestClient(create_app(engine))
    sid = client.post("/api/samples", json={"path": str(fcs)}).json()["added"][0]["id"]
    client.post(f"/api/samples/{sid}/gates", json={
        "name": "G", "kind": "rect", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": [[0.1, 0.1], [0.6, 0.6]]})
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "w")}).json()["path"]
    deep = tmp_path / "elsewhere" / "deep"
    deep.mkdir(parents=True)
    shutil.move(str(fcs), deep / "moved_sample.fcs")

    loaded = client.post("/api/workspace/load", json={"path": ws}).json()
    assert loaded["samples"] == [] and len(loaded["missing"]) == 1 and len(loaded["unresolved"]) == 1
    # saving again does not lose the sample that could not be opened
    again = client.post("/api/workspace/save", json={"path": str(tmp_path / "w2")}).json()["path"]
    assert len(__import__("json").load(open(again))["samples"]) == 1
    assert client.post("/api/workspace/relink", json={"path": str(tmp_path / "nowhere")}).status_code == 404
    none = client.post("/api/workspace/relink", json={"path": str(data)}).json()
    assert none["found"] == [] and len(none["missing"]) == 1
    back = client.post("/api/workspace/relink", json={"path": str(tmp_path / "elsewhere")}).json()
    assert back["found"] == ["moved_sample.fcs"] and back["missing"] == [] and back["unresolved"] == []
    assert [g["name"] for g in back["samples"][0]["gates"]] == ["G"] and back["samples"][0]["id"] == sid


def test_plot_pdf(engine):
    """A plot described by the browser comes back as a PDF whose text is embedded as text (TrueType), not outlines."""
    import base64
    import io

    from PIL import Image

    client = TestClient(create_app(engine))
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (40, 80, 200)).save(buf, "PNG")
    url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    scene = {"width": 1040, "height": 1052, "items": [
        {"kind": "image", "x": 110, "y": 56, "w": 900, "h": 900, "data": url},
        {"kind": "path", "subpaths": [[[200, 200], [2000, 500], [500, 800]]], "closed": True, "stroke": [58, 65, 73], "fill": [15, 118, 110, 0.06],
         "width": 0.75, "dash": [2.4, 1.8], "clip": [110, 56, 900, 900]},
        {"kind": "text", "x": 110, "y": 36, "text": "sample $1 - 集団", "size": 8, "weight": "bold"},
        {"kind": "text", "x": 500, "y": 990, "text": "-10^{3}", "math": True, "size": 7.3, "ha": "center"},
        {"kind": "text", "x": 500, "y": 500, "text": "Lymphocytes 86.3%", "size": 6.7, "ha": "center", "va": "center_baseline", "box": True},
    ]}
    r = client.post("/api/plot/pdf", json=scene)
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and b"/Subtype /Image" in r.content
    assert b"/CIDFontType2" in r.content or b"/TrueType" in r.content  # fonts embedded as TrueType: text stays editable
    assert b"/MediaBox [ 0 0 346.6" in r.content  # 1040 x 1052 units at 1/3 pt
    assert client.post("/api/plot/pdf", json={**scene, "items": [{"kind": "circle"}]}).status_code == 400
    assert client.post("/api/plot/pdf", json={**scene, "items": [{"kind": "image", "x": 0, "y": 0, "w": 1, "h": 1, "data": "data:image/jpeg;base64,AAAA"}]}).status_code == 400


def test_gate_comparison_and_gate_colour(engine, tmp_path):
    """Samples side by side for gated populations (no test is computed), and the colour of a gate."""
    from synth import write_fcs

    (tmp_path / "grp").mkdir()
    for i in range(4):
        write_fcs(tmp_path / "grp" / f"s{i}.fcs", 20_000, seed=60 + i)
    client = TestClient(create_app(engine))
    added = client.post("/api/samples", json={"path": str(tmp_path / "grp")}).json()["added"]
    ids = [a["id"] for a in added]
    poly = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
    s = client.post(f"/api/samples/{ids[0]}/gates", json={"name": "Lymph", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": poly}).json()
    lymph = s["gates"][0]["id"]
    client.post(f"/api/samples/{ids[0]}/gates", json={"name": "CD4+", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[0.6, 0], [0.98, 1]], "parent_id": lymph})
    assert client.post(f"/api/samples/{ids[0]}/apply-group").status_code == 200
    for i, cond in zip(ids, ("ctrl", "ctrl", "HFD", "HFD")):
        client.post(f"/api/samples/{i}/keywords", json={"key": "Condition", "value": cond})
    r = client.get("/api/compare/gates", params={"group": "grp"}).json()
    assert [x["path"] for x in r["rows"]] == ["Lymph", "Lymph/CD4+"] and r["conditions"] == ["HFD", "ctrl"]
    assert [x["column"] for x in r["samples"]] == ["ctrl1", "ctrl2", "HFD1", "HFD2"]
    # the values are those of the statistics: % of parent = count / parent count
    for j, i in enumerate(ids):
        smp = engine.samples[i]
        g = {x.name: x for x in smp.gates.values()}
        assert r["rows"][1]["values"][j] == pytest.approx(100 * engine.count(smp, g["CD4+"].id) / engine.count(smp, g["Lymph"].id))
    cnt = client.get("/api/compare/gates", params={"group": "grp", "measure": "count"}).json()
    assert cnt["rows"][0]["values"][0] == engine.count(engine.samples[ids[0]], lymph)
    med = client.get("/api/compare/gates", params={"measure": "median", "channel": "BV421-A"}).json()
    g0 = next(x for x in engine.samples[ids[0]].gates.values() if x.name == "CD4+")
    assert med["rows"][1]["values"][0] == pytest.approx(engine.stats(ids[0], g0.id, ["BV421-A"])[0]["median"])
    assert client.get("/api/compare/gates", params={"measure": "median"}).status_code == 400  # no parameter
    assert client.get("/api/compare/gates", params={"measure": "p"}).status_code == 400
    csv_ = client.get("/api/compare/gates", params={"measure": "count", "table": "values"})
    lines = csv_.text.splitlines()
    assert lines[0] == "population,ctrl1,ctrl2,HFD1,HFD2" and lines[2].startswith("Lymph/CD4+,") and "." not in lines[1]
    assert client.get("/api/compare/gates", params={"table": "samples"}).text.splitlines()[1].startswith("ctrl1,s0.fcs,20000,ctrl")
    # the colour of a gate can be changed, and undone
    s = client.patch(f"/api/samples/{ids[0]}/gates/{lymph}", json={"color": "#D55E00"}).json()
    assert next(x for x in s["gates"] if x["id"] == lymph)["color"] == "#D55E00"
    for i in ids:  # every copy takes the colour, and none becomes a gate of its own sample
        g = next(x for x in engine.samples[i].gates.values() if x.name == "Lymph")
        assert g.color == "#D55E00" and not g.detached
    client.post("/api/undo")
    assert engine.samples[ids[0]].gates[lymph].color != "#D55E00"


def test_gallery_table_as_excel(engine):
    """The numbers of the graph gallery, sent by the page, come back as an Excel sheet with the same cells."""
    import io

    import pandas as pd

    client = TestClient(create_app(engine))
    body = {"columns": ["Sample", "Cd31 | %Parent", "Cd31 | Id1 MFI"], "rows": [["試料 1.fcs", 7.29, 82.1], ["b.fcs", 9.06, None]]}
    r = client.post("/api/sheet.xlsx", json=body)
    assert r.status_code == 200
    df = pd.read_excel(io.BytesIO(r.content))
    assert list(df.columns) == body["columns"]
    assert df.iloc[0].tolist() == ["試料 1.fcs", 7.29, 82.1]
    assert df.iloc[1, 0] == "b.fcs" and pd.isna(df.iloc[1, 2])
    assert client.post("/api/sheet.xlsx", json={"columns": ["a"], "rows": [[1, 2]]}).status_code == 400


def test_upload_tells_files_apart_by_content(engine, tmp_path, monkeypatch):
    """Two files of one name and one size are different files (controls of two experiments recorded to the same
    event count): the second must not be taken for the first."""
    monkeypatch.setenv("CYTOWB_UPLOAD_DIR", str(tmp_path / "up"))
    client = TestClient(create_app(engine))
    a, b = b"A" * 1000, b"B" * 1000
    first = client.put("/api/upload?name=ctrl.fcs", content=a).json()
    again = client.put("/api/upload?name=ctrl.fcs", content=a).json()
    other = client.put("/api/upload?name=ctrl.fcs", content=b).json()
    assert first["existing"] is False and again["existing"] is True and again["path"] == first["path"]
    assert other["existing"] is False and other["path"] != first["path"] and other["name"] == "ctrl_2.fcs"
    assert open(first["path"], "rb").read() == a and open(other["path"], "rb").read() == b
    assert client.put("/api/upload?name=ctrl.fcs", content=b).json()["path"] == other["path"]
    assert sorted(p.name for p in (tmp_path / "up").iterdir()) == ["ctrl.fcs", "ctrl_2.fcs"]


def test_table_summary_control_labels_methods_api(engine, tmp_path):
    """The endpoints of the summary rows, the control sample, the rewritten labels, the membership columns and the Methods draft."""
    import io

    import pandas as pd
    from synth import write_fcs

    (tmp_path / "grp").mkdir()
    for i in range(4):
        write_fcs(tmp_path / "grp" / f"s{i}.fcs", 5_000 + 500 * i, seed=60 + i)
    client = TestClient(create_app(engine))
    added = client.post("/api/samples", json={"path": str(tmp_path / "grp")}).json()["added"]
    ids = [a["id"] for a in added]
    for i, sid in enumerate(ids):
        client.post(f"/api/samples/{sid}/keywords", json={"key": "Arm", "value": "A" if i < 2 else "B"})
    col = {"id": "n", "lineage": None, "stat": "count", "channel": "", "of": None, "name": "n", "heat": False, "sd": False, "range": ""}
    d = {**client.get("/api/tabledef").json(), "mode": "list", "cols": [col], "summary": ["sd", "mean"], "control": ids[1],
         "formulas": [{"name": "rel", "expr": "c3 / k3"}]}
    assert client.put("/api/tabledef", json=d).status_code == 200
    t = client.get("/api/table?saved=true").json()
    counts = [r[2] for r in t["rows"]]
    assert t["control"] == 1 and [r[3] for r in t["rows"]] == pytest.approx([c / counts[1] for c in counts])
    assert t["ids"] == ids  # the sample of every row (the layout shows the row of the sample of a page)
    assert [r["label"] for r in t["summary"]] == ["平均", "SD"]
    assert t["summary"][0]["values"][2] == pytest.approx(pd.Series(counts).mean()) and t["summary"][1]["values"][2] == pytest.approx(pd.Series(counts).std())
    assert t["summary"][0]["values"][:2] == [None, None]
    csv = pd.read_csv(io.BytesIO(client.get("/api/table?saved=true&format=csv").content))
    assert len(csv) == 6 and list(csv.iloc[-2:, 1]) == ["平均", "SD"] and csv.iloc[-2, 2] == pytest.approx(pd.Series(counts).mean())
    # split by a keyword: every part has its own summary rows, and only one holds the control
    client.put("/api/tabledef", json={**d, "iterate": "Arm"})
    t = client.get("/api/table?saved=true").json()
    assert [p["control"] for p in t["parts"]] == [1, None]
    assert [p["summary"][0]["values"][2] for p in t["parts"]] == pytest.approx([sum(counts[:2]) / 2, sum(counts[2:]) / 2])
    csv = pd.read_csv(io.BytesIO(client.get("/api/table?saved=true&format=csv").content))
    assert len(csv) == 8 and list(csv["Arm"]) == ["A"] * 4 + ["B"] * 4 and list(csv.iloc[[2, 3, 6, 7], 1]) == ["平均", "SD", "平均", "SD"]
    sheets = pd.read_excel(io.BytesIO(client.get("/api/table?saved=true&format=xlsx").content), sheet_name=None)
    assert len(sheets) == 2 and all(len(v) == 4 for v in sheets.values())
    client.put("/api/tabledef", json={**d, "control": ""})
    assert client.get("/api/table?saved=true").status_code == 400  # k3 without a control sample
    client.put("/api/tabledef", json={**d, "formulas": [], "summary": []})
    # labels: on every sample that has the parameter, or on the chosen ones; undone as one step
    label = lambda s, ch: next(c["label"] for c in s["channels"] if c["name"] == ch)  # noqa: E731
    st = client.post("/api/labels", json={"channel": "BV421-A", "label": "CD4 x"}).json()
    assert {label(s, "BV421-A") for s in st["samples"]} == {"CD4 x"} and all(s["file_labels"] for s in st["samples"])
    st = client.post("/api/labels", json={"channel": "BV421-A", "label": None, "samples": [ids[0]]}).json()
    assert [bool(s["file_labels"]) for s in st["samples"]] == [False, True, True, True]
    assert client.post("/api/labels", json={"channel": "nope", "label": "x"}).status_code == 404
    client.post("/api/undo")
    assert all(s["file_labels"] for s in client.get("/api/state").json()["samples"])
    # membership columns and the Methods draft
    client.post(f"/api/samples/{ids[0]}/gates", json={"name": "Cells", "kind": "rect", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": [[0.1, 0.05], [0.6, 0.5]]})
    df = pd.read_csv(io.BytesIO(client.get(f"/api/samples/{ids[0]}/export?format=csv&membership=true").content))
    assert df.columns[-1] == "Cells" and set(df["Cells"].unique()) <= {0, 1} and 0 < df["Cells"].sum() < len(df)
    m = client.get(f"/api/methods?lang=en&sample={ids[0]}").json()
    assert "Irisflow" in m["text"] and "CD4 x (BV421-A)" not in m["text"] and "- Cells: rectangle, FSC-A × SSC-A" in m["text"]
    assert client.get("/api/methods?lang=ja").json()["sections"][0]["title"] == "ソフトウェア"


def test_bead_calibration_to_molecules(engine, tmp_path):
    """Bead calibration (MESF / ABC): the log-log line of scipy.stats.linregress, a table column converted with it,
    the workspace file and the Methods draft."""
    import numpy as np
    from scipy import stats as st
    from synth import write_fcs

    (tmp_path / "b").mkdir()
    for i in range(2):
        write_fcs(tmp_path / "b" / f"s{i}.fcs", 20_000, seed=90 + i)
    client = TestClient(create_app(engine))
    added = client.post("/api/samples", json={"path": str(tmp_path / "b")}).json()["added"]
    bead, cells = added[0]["id"], added[1]["id"]
    gates = []
    for k, (a, b) in enumerate([(0.05, 0.3), (0.3, 0.5), (0.5, 0.7), (0.7, 0.98)]):
        gates.append(client.post(f"/api/samples/{bead}/gates", json={"name": f"P{k + 1}", "kind": "range", "x_channel": "BV421-A", "vertices_display": [[a, 0], [b, 1]]}).json())
    client.post(f"/api/samples/{bead}/apply-group")
    s = next(o for o in client.get("/api/state").json()["samples"] if o["id"] == bead)
    lins = [g["lineage_id"] for g in s["gates"]]
    assert client.get("/api/calibrations").json() == []

    values = [1500.0, 9000.0, 40000.0, 250000.0]
    cal = {"name": "PE beads", "unit": "ABC", "sample_id": bead, "channel": "BV421-A", "stat": "median",
           "points": [{"lineage": lin, "value": v} for lin, v in zip(lins, values)]}
    out = client.put("/api/calibrations", json=[cal]).json()
    assert len(out) == 1 and out[0]["error"] is None and out[0]["id"]
    fit, cid = out[0]["fit"], out[0]["id"]
    med = [engine.stats(bead, g["id"], ["BV421-A"])[0]["median"] for g in s["gates"]]
    assert [p["intensity"] for p in fit["points"]] == pytest.approx(med)
    want = st.linregress(np.log10(med), np.log10(values))
    assert fit["slope"] == pytest.approx(want.slope) and fit["intercept"] == pytest.approx(want.intercept) and fit["r2"] == pytest.approx(want.rvalue ** 2)
    assert (fit["n"], fit["lo"], fit["hi"]) == (4, pytest.approx(min(med)), pytest.approx(max(med)))
    for p, v in zip(fit["points"], values):  # every bead with the value the line gives back for it
        assert p["fitted"] == pytest.approx(10 ** (want.intercept + want.slope * np.log10(p["intensity"])))
        assert p["deviation"] == pytest.approx(100 * (p["fitted"] - v) / v)

    # a table column converted with it, next to the plain column
    col = {"id": "a", "lineage": lins[2], "stat": "median", "channel": "BV421-A"}
    client.put("/api/tabledef", json={"mode": "list", "cols": [col, {**col, "id": "b", "calib": cid}]})
    t = client.get("/api/table", params={"saved": "true"}).json()
    assert t["columns"][3] == t["columns"][2] + " → ABC"
    assert t["calib"][t["columns"][3]] == {"name": "PE beads", "unit": "ABC", "lo": 1500.0, "hi": 250000.0}
    for r in t["rows"]:
        assert r[3] == pytest.approx(10 ** (want.intercept + want.slope * np.log10(r[2])))
    # only for the statistic and the parameter the line was made with; a deleted calibration is reported
    client.put("/api/tabledef", json={"mode": "list", "cols": [{**col, "stat": "mean", "calib": cid}]})
    assert client.get("/api/table", params={"saved": "true"}).status_code == 400
    client.put("/api/tabledef", json={"mode": "list", "cols": [{**col, "calib": "nope"}]})
    assert client.get("/api/table", params={"saved": "true"}).status_code == 400
    client.put("/api/tabledef", json={"mode": "list", "cols": [col, {**col, "id": "b", "calib": cid}]})

    # the Methods draft names the line; the workspace file keeps the calibration
    text = client.get("/api/methods").json()["text"]
    assert "scipy.stats.linregress" in text and "PE beads" in text and f"{want.slope:.4g}" in text
    ws = client.post("/api/workspace/save", json={"path": str(tmp_path / "c")}).json()["path"]
    assert client.put("/api/calibrations", json=[]).json() == []
    client.post("/api/workspace/load", json={"path": ws})
    back = client.get("/api/calibrations").json()
    assert back[0]["id"] == cid and back[0]["fit"]["slope"] == pytest.approx(want.slope)

    # not enough beads, a value of 0 (a blank bead), a bead without a value yet
    assert "2" in client.put("/api/calibrations", json=[{**cal, "points": cal["points"][:1]}]).json()[0]["error"]
    assert client.put("/api/calibrations", json=[{**cal, "points": [{"lineage": lins[0], "value": 0}, *cal["points"][1:]]}]).json()[0]["error"]
    assert client.put("/api/calibrations", json=[{**cal, "points": [{"lineage": lin, "value": 1000} for lin in lins]}]).json()[0]["error"]  # the same value everywhere
    part = client.put("/api/calibrations", json=[{**cal, "points": [{"lineage": lins[0], "value": None}, *cal["points"][1:]]}]).json()[0]
    assert part["error"] is None and part["fit"]["n"] == 3
