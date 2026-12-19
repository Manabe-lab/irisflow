import warnings

import numpy as np
import pytest
from synth import SPILL, make_events

from cytowb import workspace
from cytowb.engine import Gate
from cytowb.transforms import TransformSpec, from_display, ticks, to_display

SCATTER_POLY = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
FLUORO_POLY = [[0.55, 0.0], [0.95, 0.02], [0.97, 0.45], [0.60, 0.50]]


def build_tree(engine, sid):
    g1 = Gate(name="Lymph", kind="polygon", x_channel="FSC-A", y_channel="SSC-A",
              vertices=engine.vertices_raw("FSC-A", "SSC-A", SCATTER_POLY))
    engine.add_gate(sid, g1)
    g2 = Gate(name="CD4", kind="polygon", x_channel="BV421-A", y_channel="APC-A",
              vertices=engine.vertices_raw("BV421-A", "APC-A", FLUORO_POLY), parent_id=g1.id)
    engine.add_gate(sid, g2)
    g3 = Gate(name="Small", kind="rect", x_channel="FSC-A", y_channel="SSC-A",
              vertices=[[60_000, 20_000], [90_000, 50_000]], parent_id=g2.id)
    engine.add_gate(sid, g3)
    return g1, g2, g3


def written_events(n=50_000, seed=1):
    """What synth.write_fcs stores: the two fluorescence channels mixed by SPILL."""
    ev = make_events(n, seed)
    ev[:, 2:4] = (ev[:, 2:4].astype(np.float64) @ SPILL).astype(np.float32)
    return ev


def fk_sample(path):
    import flowkit as fk

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return fk.Sample(str(path))


def test_load_matches_source(engine, fcs_path):
    s = engine.add_sample(str(fcs_path))
    expected = written_events()
    assert s.data.n_events == 50_000
    assert [c.name for c in s.data.channels] == ["FSC-A", "SSC-A", "BV421-A", "APC-A", "Time"]
    assert [c.kind for c in s.data.channels] == ["scatter", "scatter", "fluoro", "fluoro", "time"]
    np.testing.assert_array_equal(np.asarray(s.data.events).T, expected)
    # FlowJo defaults: Biex (width -10, positive 4.42, negative 0) and the acquisition matrix applied
    spec = engine.transforms["BV421-A"]
    assert (spec.kind, spec.width, spec.neg, round(spec.pos, 2)) == ("biex", -10.0, 0.0, 4.42)
    assert all(c.log_decades == 0 for c in s.data.channels)  # float data is always linear ($PnE 0,0)
    assert s.comp_enabled and s.comp["detectors"] == ["BV421-A", "APC-A"]
    np.testing.assert_array_equal(np.asarray(s.comp["matrix"]), SPILL)
    assert engine.transforms["FSC-A"].kind == "linear"


def test_load_matches_flowkit(engine, fcs_path):
    import flowkit as fk

    s = engine.add_sample(str(fcs_path))
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ref = fk.Sample(str(fcs_path))
    np.testing.assert_array_equal(np.asarray(s.data.events).T, ref.get_events(source="raw").astype(np.float32))
    assert [c.name for c in s.data.channels] == ref.pnn_labels
    assert [i for i, c in enumerate(s.data.channels) if c.kind == "fluoro"] == ref.fluoro_indices
    assert [i for i, c in enumerate(s.data.channels) if c.kind == "scatter"] == ref.scatter_indices


@pytest.mark.parametrize("kind", ["linear", "logicle", "asinh", "biex"])
def test_transform_roundtrip(kind):
    spec = TransformSpec(kind=kind)
    raw = np.array([-300.0, 0.0, 12.5, 1_000.0, 50_000.0, 262_144.0])
    if kind == "biex":  # the FlowJo lookup table clamps values outside its range onto the axis ends
        raw = np.array([-100.0, 0.0, 12.5, 1_000.0, 50_000.0, 200_000.0])
    back = from_display(spec, to_display(spec, raw))
    np.testing.assert_allclose(back, raw, rtol=1e-6, atol=1e-3)
    pos = [t["pos"] for t in ticks(spec)]
    assert pos == sorted(pos) and 0 <= pos[0] and pos[-1] <= 1 + 1e-9


def test_default_transform_follows_pne():
    from cytowb.transforms import default_transform

    assert default_transform("fluoro", 262144.0).kind == "biex"
    assert default_transform("scatter", 262144.0).kind == "linear"
    # analog data: 4 decades over 1024 channels, channel 0 = 1 -> log axis from 1 to 10^4
    spec = default_transform("fluoro", 1024.0, log_decades=4.0, log_zero=1.0)
    assert (spec.kind, spec.t, spec.m) == ("log", 10_000.0, 4.0)
    np.testing.assert_allclose(to_display(spec, np.array([1.0, 100.0, 10_000.0])), [0.0, 0.5, 1.0], atol=1e-12)
    assert default_transform("scatter", 1024.0, log_decades=4.0, log_zero=1.0).kind == "log"


def test_biex_matches_flowkit_wsp_transform():
    import flowkit as fk

    raw = np.random.default_rng(3).normal(2_000, 20_000, 20_000)
    ref = fk.transforms.WSPBiexTransform(negative=0.5, width=-100, positive=4.41854, max_value=262144).apply(raw)
    ours = to_display(TransformSpec(kind="biex", neg=0.5, width=-100), raw)
    np.testing.assert_array_equal(ours * 4096.0, ref)


def test_compensation_matches_flowkit(engine, fcs_path):
    import flowkit as fk

    s = engine.add_sample(str(fcs_path))
    ref = fk_sample(fcs_path)
    ref.apply_compensation(fk.Matrix(SPILL, ["BV421-A", "APC-A"]))
    comp = ref.get_events(source="comp")
    for i, ch in enumerate(["FSC-A", "SSC-A", "BV421-A", "APC-A", "Time"]):
        np.testing.assert_array_equal(np.asarray(engine.values(s, ch)), comp[:, i].astype(np.float32), err_msg=ch)
    # compensation undoes the mixing applied when the file was written
    truth = make_events(50_000, seed=1)
    np.testing.assert_allclose(engine.values(s, "BV421-A"), truth[:, 2], rtol=1e-4, atol=0.05)
    engine.set_compensation(s.id, enabled=False)
    np.testing.assert_array_equal(np.asarray(engine.values(s, "APC-A")), written_events()[:, 3])


@pytest.mark.parametrize("fluoro", ["biex", "logicle"])
def test_gates_match_flowkit(engine, fcs_path, fluoro):
    """Every population's membership must equal FlowKit's GatingStrategy result
    (compensated with the acquisition matrix, FlowJo biex or logicle axes)."""
    import flowkit as fk

    s = engine.add_sample(str(fcs_path))
    if fluoro == "logicle":
        for ch in ("BV421-A", "APC-A"):
            engine.set_transform(ch, TransformSpec(kind="logicle"))
    g1, g2, g3 = build_tree(engine, s.id)
    g4 = Gate(name="Bright", kind="rect", x_channel="BV421-A", y_channel="APC-A",
              vertices=[[5_000, -500], [200_000, 3_000]], parent_id=g1.id)
    engine.add_gate(s.id, g4)

    sample = fk_sample(fcs_path)
    gs = fk.GatingStrategy()
    gs.add_comp_matrix("spill", fk.Matrix(SPILL, ["BV421-A", "APC-A"]))
    gs.add_transform("lin", fk.transforms.LinearTransform(param_t=262144, param_a=0))
    if fluoro == "logicle":
        gs.add_transform("fl", fk.transforms.LogicleTransform(param_t=262144, param_w=0.5, param_m=4.5, param_a=0))
        fluoro_poly = FLUORO_POLY
    else:
        gs.add_transform("fl", fk.transforms.WSPBiexTransform())  # FlowJo defaults, output range 0..4096
        fluoro_poly = [[x * 4096.0, y * 4096.0] for x, y in FLUORO_POLY]
    d = fk.Dimension
    gs.add_gate(fk.gates.PolygonGate(
        "Lymph", [d("FSC-A", transformation_ref="lin"), d("SSC-A", transformation_ref="lin")], SCATTER_POLY),
        gate_path=("root",))
    gs.add_gate(fk.gates.PolygonGate(
        "CD4", [d("BV421-A", compensation_ref="spill", transformation_ref="fl"),
                d("APC-A", compensation_ref="spill", transformation_ref="fl")], fluoro_poly),
        gate_path=("root", "Lymph"))
    gs.add_gate(fk.gates.RectangleGate(
        "Small", [d("FSC-A", range_min=60_000, range_max=90_000), d("SSC-A", range_min=20_000, range_max=50_000)]),
        gate_path=("root", "Lymph", "CD4"))
    gs.add_gate(fk.gates.RectangleGate(
        "Bright", [d("BV421-A", compensation_ref="spill", range_min=5_000, range_max=200_000),
                   d("APC-A", compensation_ref="spill", range_min=-500, range_max=3_000)]),
        gate_path=("root", "Lymph"))
    res = gs.gate_sample(sample)

    for gate in (g1, g2, g3, g4):
        ours = engine.mask(s, gate.id)
        theirs = res.get_gate_membership(gate.name)
        assert ours.sum() > 100, gate.name  # the gate must not be trivially empty
        np.testing.assert_array_equal(ours, theirs, err_msg=gate.name)
        assert engine.count(s, gate.id) == int(theirs.sum())

    # switching compensation off changes fluorescence gates and leaves scatter gates alone
    before = {g.id: engine.count(s, g.id) for g in (g1, g4)}
    engine.set_compensation(s.id, enabled=False)
    assert engine.count(s, g1.id) == before[g1.id] and engine.count(s, g4.id) != before[g4.id]


def test_statistics(engine, fcs_path):
    from scipy import stats as st

    s = engine.add_sample(str(fcs_path))
    g1, g2, _ = build_tree(engine, s.id)
    m = engine.mask(s, g2.id)
    v = np.asarray(engine.values(s, "BV421-A"), dtype=np.float64)[m]
    row = engine.stats(s.id, g2.id, ["BV421-A"])[0]
    assert row["n"] == int(m.sum()) > 100
    assert row["mean"] == pytest.approx(v.mean()) and row["median"] == pytest.approx(np.median(v))
    assert row["sd"] == pytest.approx(v.std(ddof=1)) and row["cv"] == pytest.approx(100 * v.std(ddof=1) / v.mean())
    p16, p84 = np.percentile(v, [15.87, 84.13])
    assert row["robust_cv"] == pytest.approx(100 * 0.5 * (p84 - p16) / np.median(v))
    assert row["mad"] == pytest.approx(np.median(np.abs(v - np.median(v))))
    # FACSDiva's robust statistics: rSD = MAD x 1.4826, %rCV = 100 x rSD / median (Reference Manual)
    assert row["rsd"] == pytest.approx(1.4826 * row["mad"], rel=1e-5) and row["rcv"] == pytest.approx(100 * row["rsd"] / np.median(v))
    # on a log axis the graph-space mean is the textbook geometric mean
    engine.set_transform("BV421-A", TransformSpec(kind="log"))
    assert np.all(v > 0)
    assert engine.stats(s.id, g2.id, ["BV421-A"])[0]["geomean"] == pytest.approx(st.gmean(v), rel=1e-6)
    # biex axis: defined even though the whole sample contains values <= 0
    engine.set_transform("BV421-A", TransformSpec(kind="biex"))
    allrow = engine.stats(s.id, None, ["BV421-A", "FSC-A"])
    assert allrow[0]["n_nonpositive"] > 0 and allrow[0]["geomean"] is not None
    assert allrow[0]["geomean"] < allrow[0]["mean"]
    # mode: centre of the fullest of 256 display-space bins, mapped back to linear values
    row = engine.stats(s.id, g2.id, ["BV421-A", "FSC-A"])
    d = engine.display(s, "BV421-A")[m]
    counts = np.bincount(np.clip((d * 256).astype(int), 0, 255), minlength=256)
    centre = (np.argmax(counts) + 0.5) / 256
    assert row[0]["mode"] == pytest.approx(from_display(engine.transforms["BV421-A"], np.array([centre]))[0])
    lo, hi = np.percentile(v, [25, 75])
    assert lo < row[0]["mode"] < hi  # CD4+ cells are unimodal: the mode sits in the bulk
    fsc = np.asarray(engine.values(s, "FSC-A"), dtype=np.float64)[m]
    assert abs(row[1]["mode"] - np.median(fsc)) < 0.1 * np.median(fsc)
    # empty population
    empty = Gate(name="E", kind="rect", x_channel="FSC-A", y_channel="SSC-A", vertices=[[1, 1], [2, 2]])
    engine.add_gate(s.id, empty)
    e = engine.stats(s.id, empty.id, ["FSC-A"])[0]
    assert e["n"] == 0 and e["mean"] is None and e["geomean"] is None and e["mode"] is None


def test_downstream_recompute_and_delete(engine, fcs_path):
    s = engine.add_sample(str(fcs_path))
    g1, g2, g3 = build_tree(engine, s.id)
    before = [engine.count(s, g.id) for g in (g1, g2, g3)]
    shrunk = [[x * 0.9, y * 0.9] for x, y in g1.vertices]
    engine.update_gate(s.id, g1.id, vertices=shrunk)
    after = [engine.count(s, g.id) for g in (g1, g2, g3)]
    assert after[0] != before[0] and after[1] <= after[0] and after[2] <= after[1]
    # child counts must equal a from-scratch evaluation
    s._masks.clear()
    assert [engine.count(s, g.id) for g in (g1, g2, g3)] == after
    engine.delete_gate(s.id, g2.id)
    assert set(s.gates) == {g1.id}


def test_grid_and_points(engine, fcs_path):
    s = engine.add_sample(str(fcs_path))
    g1, _, _ = build_tree(engine, s.id)
    grid_all = engine.grid(s.id, "FSC-A", "SSC-A", None, 128)
    assert grid_all.shape == (128, 128) and int(grid_all.sum()) == s.data.n_events
    grid_pop = engine.grid(s.id, "BV421-A", "APC-A", g1.id, 64)
    assert int(grid_pop.sum()) == engine.count(s, g1.id)
    pts = engine.points(s.id, "FSC-A", "SSC-A", g1.id)
    assert pts.dtype == np.float32 and pts.shape[1] == 2 and 0 < len(pts) <= len(s.sub_idx)


def test_transform_change_invalidates_polygon(engine, fcs_path):
    s = engine.add_sample(str(fcs_path))
    _, g2, _ = build_tree(engine, s.id)
    engine.count(s, g2.id)
    engine.set_transform("BV421-A", TransformSpec(kind="logicle", w=1.0))
    assert g2.id not in s._masks
    ours = engine.mask(s, g2.id).copy()
    s._masks.clear()
    s._display.clear()
    np.testing.assert_array_equal(engine.mask(s, g2.id), ours)


def test_workspace_roundtrip(engine, fcs_path, tmp_path):
    s = engine.add_sample(str(fcs_path))
    gates = build_tree(engine, s.id)
    engine.set_transform("APC-A", TransformSpec(kind="asinh"))
    engine.set_compensation(s.id, matrix=[[1.0, 0.2], [0.0, 1.0]])
    counts = {g.id: engine.count(s, g.id) for g in gates}
    ws = tmp_path / "w.cwb"
    workspace.save(engine, ws)

    from cytowb.engine import Engine

    fresh = Engine(cache_dir=tmp_path)
    assert workspace.load(fresh, ws) == []
    s2 = fresh.samples[s.id]
    assert fresh.transforms["APC-A"].kind == "asinh"
    assert {gid: fresh.count(s2, gid) for gid in counts} == counts
    assert s2.comp_enabled and s2.comp["matrix"] == [[1.0, 0.2], [0.0, 1.0]]

    # a version-1 workspace (no compensation entry) was gated on uncompensated data
    import json

    doc = json.loads(ws.read_text())
    doc["version"] = 1
    for entry in doc["samples"]:
        del entry["compensation"]
    old = tmp_path / "old.cwb"
    old.write_text(json.dumps(doc))
    legacy = Engine(cache_dir=tmp_path)
    workspace.load(legacy, old)
    assert legacy.samples[s.id].comp_enabled is False


def test_ellipse_range_quadrant_match_flowkit(engine, fcs_path):
    """Ellipse (display space), range and quadrant gates against FlowKit, compensated data."""
    import flowkit as fk

    from cytowb.engine import ellipse_covariance

    s = engine.add_sample(str(fcs_path))
    # rotated ellipse on linear scatter axes, given as centre + two semi-axis ends in display space
    ell_disp = [[0.30, 0.16], [0.40, 0.22], [0.27, 0.21]]
    ell = Gate(name="Ell", kind="ellipse", x_channel="FSC-A", y_channel="SSC-A",
               vertices=engine.vertices_raw("FSC-A", "SSC-A", ell_disp))
    engine.add_gate(s.id, ell)
    # ellipse on biex fluorescence axes
    ell2_disp = [[0.72, 0.15], [0.86, 0.15], [0.72, 0.30]]
    ell2 = Gate(name="Ell2", kind="ellipse", x_channel="BV421-A", y_channel="APC-A",
                vertices=engine.vertices_raw("BV421-A", "APC-A", ell2_disp), parent_id=ell.id)
    engine.add_gate(s.id, ell2)
    rng = Gate(name="Rng", kind="range", x_channel="BV421-A", vertices=[[3_000, 0], [60_000, 0]], parent_id=ell.id)
    engine.add_gate(s.id, rng)
    quads = engine.add_quadrants(s.id, "BV421-A", "APC-A", [2_000.0, 1_500.0], ell.id, ["Q1", "Q2", "Q3", "Q4"])
    assert [q.quadrant for q in quads] == [1, 2, 3, 4] and len({q.link_id for q in quads}) == 1

    sample = fk_sample(fcs_path)
    gs = fk.GatingStrategy()
    gs.add_comp_matrix("spill", fk.Matrix(SPILL, ["BV421-A", "APC-A"]))
    gs.add_transform("lin", fk.transforms.LinearTransform(param_t=262144, param_a=0))
    gs.add_transform("biex", fk.transforms.WSPBiexTransform())
    d = fk.Dimension
    c, cov = ellipse_covariance(np.asarray(ell_disp))
    gs.add_gate(fk.gates.EllipsoidGate(
        "Ell", [d("FSC-A", transformation_ref="lin"), d("SSC-A", transformation_ref="lin")], c, cov, 1.0),
        gate_path=("root",))
    c2, cov2 = ellipse_covariance(np.asarray(ell2_disp) * 4096.0)  # FlowKit's biex output range is 0..4096
    gs.add_gate(fk.gates.EllipsoidGate(
        "Ell2", [d("BV421-A", compensation_ref="spill", transformation_ref="biex"),
                 d("APC-A", compensation_ref="spill", transformation_ref="biex")], c2, cov2, 1.0),
        gate_path=("root", "Ell"))
    gs.add_gate(fk.gates.RectangleGate(
        "Rng", [d("BV421-A", compensation_ref="spill", range_min=3_000, range_max=60_000)]), gate_path=("root", "Ell"))
    bounds = {1: ((None, 2_000), (1_500, None)), 2: ((2_000, None), (1_500, None)),
              3: ((2_000, None), (None, 1_500)), 4: ((None, 2_000), (None, 1_500))}
    for q, ((x0, x1), (y0, y1)) in bounds.items():
        gs.add_gate(fk.gates.RectangleGate(
            f"Q{q}", [d("BV421-A", compensation_ref="spill", range_min=x0, range_max=x1),
                      d("APC-A", compensation_ref="spill", range_min=y0, range_max=y1)]), gate_path=("root", "Ell"))
    res = gs.gate_sample(sample)

    for gate in (ell, ell2, rng, *quads):
        ours = engine.mask(s, gate.id)
        theirs = res.get_gate_membership(gate.name)
        assert ours.sum() > 50, gate.name
        np.testing.assert_array_equal(ours, theirs, err_msg=gate.name)
    # the four quadrants partition the parent
    assert sum(engine.count(s, q.id) for q in quads) == engine.count(s, ell.id)

    # moving the crosshair through one quadrant moves all four and keeps the partition
    engine.update_gate(s.id, quads[2].id, vertices=[[5_000.0, 800.0]])
    assert all(s.gates[q.id].vertices == [[5_000.0, 800.0]] for q in quads)
    assert sum(engine.count(s, q.id) for q in quads) == engine.count(s, ell.id)
    m = engine.mask(s, ell.id)
    x = np.asarray(engine.values(s, "BV421-A")); y = np.asarray(engine.values(s, "APC-A"))
    assert engine.count(s, quads[1].id) == int((m & (x >= 5_000) & (y >= 800)).sum())

    # histogram counts every member once; an ellipse reacts to an axis transform change, a range gate does not
    h = engine.hist(s.id, "BV421-A", ell.id, 128)
    assert h.shape == (128,) and int(h.sum()) == engine.count(s, ell.id)
    before = (engine.count(s, ell2.id), engine.count(s, rng.id))
    engine.set_transform("BV421-A", TransformSpec(kind="biex", width=-1000))
    assert engine.count(s, ell2.id) != before[0] and engine.count(s, rng.id) == before[1]

    with pytest.raises(ValueError):
        engine.add_gate(s.id, Gate(name="bad", kind="ellipse", x_channel="FSC-A", y_channel="SSC-A",
                                   vertices=[[1, 1], [1, 1], [2, 2]]))
    with pytest.raises(ValueError):
        engine.add_gate(s.id, Gate(name="bad", kind="range", x_channel="FSC-A", y_channel="SSC-A", vertices=[[1, 0], [2, 0]]))


def test_group_propagation(engine, tmp_path):
    from synth import write_fcs

    from cytowb.engine import Engine

    (tmp_path / "exp1").mkdir()
    (tmp_path / "other").mkdir()
    paths = [tmp_path / "exp1" / f"s{i}.fcs" for i in range(3)] + [tmp_path / "other" / "x.fcs"]
    for i, p in enumerate(paths):
        write_fcs(p, 20_000, seed=20 + i)
    a, b, c, x = (engine.add_sample(str(p), group=p.parent.name) for p in paths)
    assert (a.group, x.group) == ("exp1", "other") and list(engine.groups) == ["exp1", "other"]

    g1, g2, g3 = build_tree(engine, a.id)
    quads = engine.add_quadrants(a.id, "BV421-A", "APC-A", [2_000.0, 1_500.0], g1.id, ["Q1", "Q2", "Q3", "Q4"])
    res = engine.apply_to_group(a.id)
    assert res == {"applied": ["s1.fcs", "s2.fcs"], "skipped": []}
    engine.set_sync("exp1", True)  # the mirrored behaviour; the FlowJo default (off) is in test_group_owned_gates_default
    assert len(b.gates) == len(c.gates) == 7 and len(x.gates) == 0  # other group untouched

    def copy_of(sample, gate):
        return next(g for g in sample.gates.values() if g.lineage_id == gate.lineage_id)

    # same definitions, own ids, parents remapped; each sample evaluated on its own events
    for t in (b, c):
        for g in (g1, g2, g3, *quads):
            cp = copy_of(t, g)
            assert cp.id != g.id and cp.vertices == g.vertices and cp.name == g.name
            assert (cp.parent_id is None) == (g.parent_id is None)
            if g.parent_id:
                assert t.gates[cp.parent_id].lineage_id == a.gates[g.parent_id].lineage_id
        # counts equal an independent evaluation of the same tree built directly on that sample
        solo = Engine(cache_dir=tmp_path)
        s = solo.add_sample(t.data.path)
        h1, h2, h3 = build_tree(solo, s.id)
        assert [engine.count(t, copy_of(t, g).id) for g in (g1, g2, g3)] == [solo.count(s, h.id) for h in (h1, h2, h3)]
    assert engine.describe_gate(a, g1)["linked"] == 2

    # editing in one sample is mirrored (also from a copy back to the original)
    moved = [[vx * 0.95, vy * 0.95] for vx, vy in g1.vertices]
    before = engine.count(c, copy_of(c, g2).id)
    engine.update_gate(b.id, copy_of(b, g1).id, vertices=moved, name="Lymphocytes")
    assert a.gates[g1.id].vertices == moved and copy_of(c, g1).vertices == moved and copy_of(c, g1).name == "Lymphocytes"
    assert engine.count(c, copy_of(c, g2).id) != before  # downstream recomputed in the other samples
    # a linked quadrant edit moves all four quadrants in every sample
    engine.update_gate(a.id, quads[0].id, vertices=[[4_000.0, 900.0]])
    assert all(copy_of(c, q).vertices == [[4_000.0, 900.0]] for q in quads)

    # a synchronised group allows no sample variation: a sample-specific (detached) copy follows the next edit
    # made anywhere in the group, and editing it moves the others too
    cb = copy_of(b, g1)
    engine.update_gate(b.id, cb.id, detached=True)
    assert copy_of(a, g1).detached is False and engine.describe_gate(b, b.gates[cb.id])["linked"] == 0
    engine.update_gate(a.id, g1.id, vertices=g1.vertices)
    assert b.gates[cb.id].vertices == g1.vertices and not b.gates[cb.id].detached and copy_of(c, g1).vertices == g1.vertices
    engine.update_gate(b.id, cb.id, detached=True)
    half = [[v[0] * 0.5, v[1] * 0.5] for v in moved]
    engine.update_gate(b.id, cb.id, vertices=half)
    assert a.gates[g1.id].vertices == half and copy_of(c, g1).vertices == half and not b.gates[cb.id].detached
    engine.update_gate(a.id, g1.id, vertices=g1.vertices)
    assert b.gates[cb.id].vertices == g1.vertices and len(b.gates) == 7

    # a gate added later reaches the group on the next apply; deleting is mirrored
    extra = Gate(name="Extra", kind="range", x_channel="APC-A", vertices=[[100, 0], [9_000, 0]], parent_id=g2.id)
    engine.add_gate(a.id, extra)
    engine.apply_to_group(a.id)
    assert len(c.gates) == 8 and copy_of(c, extra).parent_id == copy_of(c, g2).id
    engine.delete_gate(a.id, g1.id)
    assert len(a.gates) == 0 and len(c.gates) == 0 and len(b.gates) == 0

    # a sample without the needed channels is skipped, not broken
    ws = tmp_path / "g.cwb"
    workspace.save(engine, ws)
    fresh = Engine(cache_dir=tmp_path)
    workspace.load(fresh, ws)
    assert {s.group for s in fresh.samples.values()} == {"exp1", "other"}
    assert fresh.synced == {"exp1"}  # the setting is kept in the workspace file


def test_boolean_gates_match_flowkit(engine, fcs_path, tmp_path):
    import flowkit as fk

    s = engine.add_sample(str(fcs_path))
    g1, _, _ = build_tree(engine, s.id)
    a = Gate(name="A", kind="range", x_channel="BV421-A", vertices=[[3_000, 0], [200_000, 0]], parent_id=g1.id)
    b = Gate(name="B", kind="range", x_channel="APC-A", vertices=[[3_000, 0], [200_000, 0]], parent_id=g1.id)
    engine.add_gate(s.id, a)
    engine.add_gate(s.id, b)
    mk = lambda name, op, ops: engine.add_gate(s.id, Gate(name=name, kind="bool", op=op, operands=ops, parent_id=g1.id))  # noqa: E731
    g_and, g_or, g_not = mk("AandB", "and", [a.id, b.id]), mk("AorB", "or", [a.id, b.id]), mk("notA", "not", [a.id])
    g_nn = mk("neither", "not", [g_or.id])  # boolean of a boolean
    child = Gate(name="Small", kind="rect", x_channel="FSC-A", y_channel="SSC-A",
                 vertices=[[60_000, 20_000], [90_000, 50_000]], parent_id=g_not.id)
    engine.add_gate(s.id, child)

    sample = fk_sample(fcs_path)
    gs = fk.GatingStrategy()
    gs.add_comp_matrix("spill", fk.Matrix(SPILL, ["BV421-A", "APC-A"]))
    gs.add_transform("lin", fk.transforms.LinearTransform(param_t=262144, param_a=0))
    d = fk.Dimension
    gs.add_gate(fk.gates.PolygonGate(
        "Lymph", [d("FSC-A", transformation_ref="lin"), d("SSC-A", transformation_ref="lin")], SCATTER_POLY), gate_path=("root",))
    path = ("root", "Lymph")
    gs.add_gate(fk.gates.RectangleGate("A", [d("BV421-A", compensation_ref="spill", range_min=3_000, range_max=200_000)]), gate_path=path)
    gs.add_gate(fk.gates.RectangleGate("B", [d("APC-A", compensation_ref="spill", range_min=3_000, range_max=200_000)]), gate_path=path)
    ref = lambda n: {"ref": n, "path": path, "complement": False}  # noqa: E731
    gs.add_gate(fk.gates.BooleanGate("AandB", "and", [ref("A"), ref("B")]), gate_path=path)
    gs.add_gate(fk.gates.BooleanGate("AorB", "or", [ref("A"), ref("B")]), gate_path=path)
    gs.add_gate(fk.gates.BooleanGate("notA", "not", [ref("A")]), gate_path=path)
    gs.add_gate(fk.gates.BooleanGate("neither", "not", [ref("AorB")]), gate_path=path)
    res = gs.gate_sample(sample)
    lymph = res.get_gate_membership("Lymph")
    for gate in (g_and, g_or, g_not, g_nn):
        ours = engine.mask(s, gate.id)
        theirs = res.get_gate_membership(gate.name) & lymph  # ours are populations: always inside the parent
        assert ours.sum() > 20, gate.name
        np.testing.assert_array_equal(ours, theirs, err_msg=gate.name)
    n = lambda g: engine.count(s, g.id)  # noqa: E731
    assert n(g_and) + n(g_or) == n(a) + n(b) and n(g_not) + n(a) == n(g1) and n(g_nn) + n(g_or) == n(g1)

    # editing an operand recomputes the boolean gates and their children
    before = (n(g_and), n(g_nn), n(child))
    engine.update_gate(s.id, a.id, vertices=[[20_000, 0], [200_000, 0]])
    after = (n(g_and), n(g_nn), n(child))
    assert all(x != y for x, y in zip(before, after))
    s._masks.clear()
    assert (n(g_and), n(g_nn), n(child)) == after

    # invalid definitions
    for bad in (dict(op="and", operands=[a.id]), dict(op="not", operands=[a.id, b.id]),
                dict(op="or", operands=[a.id, g1.id]), dict(op="and", operands=[a.id, a.id]), dict(op=None, operands=[a.id, b.id])):
        with pytest.raises(ValueError):
            engine.add_gate(s.id, Gate(name="bad", kind="bool", parent_id=g1.id, **bad))

    # workspace round trip, group copy with remapped operands, and deleting an operand removes its booleans
    ws = tmp_path / "b.cwb"
    workspace.save(engine, ws)
    from cytowb.engine import Engine

    fresh = Engine(cache_dir=tmp_path)
    workspace.load(fresh, ws)
    assert fresh.count(fresh.samples[s.id], g_nn.id) == n(g_nn)

    from synth import write_fcs

    twin = fcs_path.parent / "twin.fcs"
    write_fcs(twin, 20_000, seed=77)
    t = engine.add_sample(str(twin))
    assert s.groups == [] and engine.apply_to_group(s.id)["applied"] == ["twin.fcs"]  # both only in "All Samples"
    engine.set_sync("All Samples", True)
    cp = {g.lineage_id: g for g in t.gates.values()}
    assert [t.gates[o].lineage_id for o in cp[g_and.lineage_id].operands] == [a.lineage_id, b.lineage_id]
    assert engine.count(t, cp[g_and.lineage_id].id) + engine.count(t, cp[g_or.lineage_id].id) == \
        engine.count(t, cp[a.lineage_id].id) + engine.count(t, cp[b.lineage_id].id)
    engine.delete_gate(s.id, a.id)
    assert {g.name for g in s.gates.values()} == {"Lymph", "CD4", "Small", "B"}
    assert {g.name for g in t.gates.values()} == {"Lymph", "CD4", "Small", "B"}


def test_uncompensated_view(engine, fcs_path, tmp_path):
    """"name@raw" shows a detector's uncompensated values next to the compensated ones."""
    s = engine.add_sample(str(fcs_path))
    raw = written_events()
    np.testing.assert_array_equal(np.asarray(engine.values(s, "APC-A@raw")), raw[:, 3])
    assert not np.array_equal(np.asarray(engine.values(s, "APC-A")), raw[:, 3])
    # same axis transform; grid and histogram work on the uncompensated view
    np.testing.assert_array_equal(engine.display(s, "APC-A@raw"), to_display(engine.transforms["APC-A"], raw[:, 3]))
    assert int(engine.grid(s.id, "BV421-A@raw", "APC-A@raw", None, 64).sum()) == 50_000
    # gates: a range on the uncompensated values differs from the same range on compensated values
    a = Gate(name="comp", kind="range", x_channel="APC-A", vertices=[[1_000, 0], [200_000, 0]])
    b = Gate(name="uncomp", kind="range", x_channel="APC-A@raw", vertices=[[1_000, 0], [200_000, 0]])
    poly = Gate(name="poly", kind="polygon", x_channel="BV421-A@raw", y_channel="APC-A@raw",
                vertices=engine.vertices_raw("BV421-A@raw", "APC-A@raw", FLUORO_POLY))
    for g in (a, b, poly):
        engine.add_gate(s.id, g)
    assert engine.count(s, b.id) == int(((raw[:, 3] >= 1_000) & (raw[:, 3] < 200_000)).sum()) != engine.count(s, a.id)
    # switching compensation off makes both views equal; the uncompensated gate does not change
    n_b, n_poly = engine.count(s, b.id), engine.count(s, poly.id)
    engine.set_compensation(s.id, enabled=False)
    assert engine.count(s, a.id) == engine.count(s, b.id) == n_b and engine.count(s, poly.id) == n_poly
    engine.set_compensation(s.id, enabled=True)
    # a transform change reaches gates drawn on the uncompensated view
    engine.set_transform("APC-A", TransformSpec(kind="biex", width=-1000))
    assert engine.count(s, poly.id) != n_poly
    assert engine.stats(s.id, None, ["APC-A@raw"])[0]["median"] == pytest.approx(np.median(raw[:, 3]))
    with pytest.raises(KeyError):
        engine.add_gate(s.id, Gate(name="bad", kind="range", x_channel="NOPE@raw", vertices=[[0, 0], [1, 0]]))
    ws = tmp_path / "u.cwb"
    workspace.save(engine, ws)
    from cytowb.engine import Engine

    fresh = Engine(cache_dir=tmp_path)
    workspace.load(fresh, ws)
    assert fresh.count(fresh.samples[s.id], b.id) == n_b


def test_group_owned_gates_default(engine, tmp_path):
    """FlowJo default: a group-owned gate edited on one sample becomes specific to that sample;
    "copy analysis to group" makes the group identical again; synchronising a group mirrors edits."""
    from synth import write_fcs

    from cytowb import workspace
    from cytowb.engine import Engine

    (tmp_path / "grp").mkdir()
    paths = [tmp_path / "grp" / f"s{i}.fcs" for i in range(3)]
    for i, p in enumerate(paths):
        write_fcs(p, 20_000, seed=40 + i)
    a, b, c = (engine.add_sample(str(p), group="grp") for p in paths)
    g1, g2, g3 = build_tree(engine, a.id)
    quads = engine.add_quadrants(a.id, "BV421-A", "APC-A", [2_000.0, 1_500.0], g1.id, ["Q1", "Q2", "Q3", "Q4"])
    engine.apply_to_group(a.id)
    assert engine.describe()["synced"] == []

    def copy_of(sample, gate):
        return next(g for g in sample.gates.values() if g.lineage_id == gate.lineage_id)

    # an edit on one sample stays there and marks the gate as sample-specific
    moved = [[vx * 0.95, vy * 0.95] for vx, vy in g1.vertices]
    engine.update_gate(b.id, copy_of(b, g1).id, vertices=moved)
    assert copy_of(b, g1).detached and copy_of(b, g1).vertices == moved
    assert a.gates[g1.id].vertices == g1.vertices and copy_of(c, g1).vertices == g1.vertices
    assert not a.gates[g1.id].detached and not copy_of(b, g2).detached
    # all four quadrants move and become sample-specific together
    engine.update_gate(b.id, copy_of(b, quads[0]).id, vertices=[[4_000.0, 900.0]])
    assert all(copy_of(b, q).detached and copy_of(b, q).vertices == [[4_000.0, 900.0]] for q in quads)
    assert all(copy_of(c, q).vertices == [[2_000.0, 1_500.0]] for q in quads)
    # deleting on one sample does not touch the others
    engine.delete_gate(c.id, copy_of(c, g3).id)
    assert g3.id in a.gates and len(c.gates) == 6
    # resetting returns to the group's gate
    engine.update_gate(b.id, copy_of(b, quads[0]).id, detached=False)
    assert all(copy_of(b, q).vertices == [[2_000.0, 1_500.0]] and not copy_of(b, q).detached for q in quads)

    # copying the edited sample's analysis to the group replaces the others; everything is group-owned again
    engine.apply_to_group(b.id)
    for t in (a, c):
        assert copy_of(t, g1).vertices == moved and not copy_of(t, g1).detached
    assert not copy_of(b, g1).detached and len(c.gates) == 7

    # synchronised group: edits are mirrored; the setting survives rename, undo snapshots and the workspace file
    engine.set_sync("grp", True)
    engine.update_gate(c.id, copy_of(c, g1).id, vertices=g1.vertices)
    assert a.gates[g1.id].vertices == g1.vertices and not copy_of(c, g1).detached
    # ... including gates that were edited on one sample while the group was not synchronised (FlowJo: all the
    # gates are the same as the last adjusted gate on any sample in the group)
    engine.set_sync("grp", False)
    engine.update_gate(b.id, copy_of(b, g1).id, vertices=moved)
    assert copy_of(b, g1).detached and a.gates[g1.id].vertices == g1.vertices
    engine.set_sync("grp", True)
    again = [[vx * 0.9, vy * 0.9] for vx, vy in g1.vertices]
    engine.update_gate(a.id, g1.id, vertices=again)  # the sample-specific copy on b follows
    assert copy_of(b, g1).vertices == again and not copy_of(b, g1).detached and copy_of(c, g1).vertices == again
    engine.set_sync("grp", False)
    engine.update_gate(b.id, copy_of(b, g1).id, vertices=moved)
    engine.set_sync("grp", True)
    engine.update_gate(b.id, copy_of(b, g1).id, vertices=g1.vertices)  # editing the sample-specific gate itself
    assert all(copy_of(t, g1).vertices == g1.vertices and not copy_of(t, g1).detached for t in (a, b, c))
    # a gate drawn in a synchronised group is created on the other samples; without sync it stays on its sample
    assert not engine.group_differs("grp")
    known = set(a.gates)
    kid = engine.add_gate(a.id, Gate(name="Kid", kind="range", x_channel="APC-A", vertices=[[100, 0], [9_000, 0]], parent_id=g1.id))
    assert engine.share_new_gates(a.id, known) == {"shared": ["s1.fcs", "s2.fcs"], "skipped": []}
    assert all(copy_of(t, kid).parent_id == copy_of(t, g1).id and copy_of(t, kid).id != kid.id for t in (b, c))
    assert not engine.group_differs("grp")
    engine.delete_gate(b.id, copy_of(b, g1).id)  # mirrored: the parent is gone everywhere
    engine.set_sync("grp", False)
    known = set(a.gates)
    solo = engine.add_gate(a.id, Gate(name="Solo", kind="range", x_channel="APC-A", vertices=[[100, 0], [9_000, 0]]))
    assert engine.share_new_gates(a.id, known) == {"shared": [], "skipped": []}
    assert all(solo.lineage_id not in {g.lineage_id for g in t.gates.values()} for t in (b, c)) and engine.group_differs("grp")
    engine.set_sync("grp", True)
    snap = engine.snapshot()
    engine.rename_group("grp", "panel A")
    assert engine.synced == {"panel A"}
    engine.restore(snap)
    assert engine.synced == {"grp"}
    ws = tmp_path / "sync.cwb"
    workspace.save(engine, ws)
    fresh = Engine(cache_dir=tmp_path)
    workspace.load(fresh, ws)
    assert fresh.synced == {"grp"}


def test_tilted_quadrants(engine, fcs_path):
    """Quadrant gate with tilted arms: four exclusive regions in display space that add up to the parent."""
    import flowkit as fk
    import pandas as pd

    from cytowb.engine import quad_sectors

    s = engine.add_sample(str(fcs_path))
    g1, _, _ = build_tree(engine, s.id)
    xc, yc = "BV421-A", "APC-A"
    centre = [2_000.0, 1_500.0]
    quads = engine.add_quadrants(s.id, xc, yc, centre, g1.id, ["Q1", "Q2", "Q3", "Q4"])
    straight = [engine.count(s, q.id) for q in quads]
    parent = engine.count(s, g1.id)
    assert sum(straight) == parent

    # arm points on straight arms give the same four populations as the plain crossing point
    (cx, cy), = engine.vertices_display(quads[0])
    arms = [[cx, cy], [0.96, cy], [cx, 0.96], [0.04, cy], [cx, 0.04]]
    engine.update_gate(s.id, quads[0].id, vertices=engine.vertices_raw(xc, yc, arms))
    assert all(len(s.gates[q.id].vertices) == 5 for q in quads)  # the four share the geometry
    assert [engine.count(s, q.id) for q in quads] == straight

    # tilted: checked against FlowKit polygon gates built from the same regions, and an independent side test
    tilted = [[cx, cy], [0.97, cy + 0.12], [cx - 0.08, 0.95], [0.05, cy - 0.1], [cx + 0.1, 0.03]]
    engine.update_gate(s.id, quads[2].id, vertices=engine.vertices_raw(xc, yc, tilted))
    counts = {s.gates[q.id].quadrant: engine.count(s, q.id) for q in quads}
    assert sum(counts.values()) == parent and counts != dict(zip((1, 2, 3, 4), straight))
    v = np.asarray(engine.vertices_display(s.gates[quads[0].id]))
    pm = engine.mask(s, g1.id)
    px, py = engine.display(s, xc)[pm].astype(np.float64), engine.display(s, yc)[pm].astype(np.float64)
    arm = {2: (1, 2), 1: (2, 3), 4: (3, 4), 3: (4, 1)}
    sectors = quad_sectors(v)
    events = np.column_stack([engine.display(s, xc), engine.display(s, yc)]).astype(np.float64)
    for q, (a, b) in arm.items():
        ax, ay = v[a] - v[0]
        bx, by = v[b] - v[0]
        side = ((ax * (py - v[0][1]) - ay * (px - v[0][0])) >= 0) & (((px - v[0][0]) * by - (py - v[0][1]) * bx) > 0)
        assert abs(int(side.sum()) - counts[q]) <= 2  # only events exactly on an arm can differ
        dims = [fk.Dimension(xc, range_min=None, range_max=None), fk.Dimension(yc, range_min=None, range_max=None)]
        ref = fk.gates.PolygonGate("q", dims, [tuple(p) for p in sectors[q]]).apply(pd.DataFrame(events, columns=[xc, yc]))
        assert abs(int((np.asarray(ref) & pm).sum()) - counts[q]) <= 2

    # the regions follow the axis transform (the arms are straight on screen), like polygons
    spec = engine.spec(xc)
    engine.set_transform(xc, spec.model_copy(update={"width": -200.0}))
    assert sum(engine.count(s, q.id) for q in quads) == parent
    engine.set_transform(xc, spec)
    assert {s.gates[q.id].quadrant: engine.count(s, q.id) for q in quads} == counts

    # arms out of order (regions would overlap) are refused; the crossing point alone straightens the arms
    crossed = [tilted[0], tilted[2], tilted[1], tilted[3], tilted[4]]
    with pytest.raises(ValueError):
        engine.update_gate(s.id, quads[0].id, vertices=engine.vertices_raw(xc, yc, crossed))
    engine.update_gate(s.id, quads[0].id, vertices=[centre])
    assert [engine.count(s, q.id) for q in quads] == straight


def test_curly_quadrant_matches_cytolib_construction(engine, fcs_path):
    """Curly quadrant against the polygons cytolib builds for FlowJo's Curly Quad.

    cytolib (CurlyQuadGate::interpolate): on the axis scaled to 0 - 255, 40 points along each curved arm,
    offset = 0.001 * distance^2, then one polygon per quadrant. Rebuilt here independently with FlowUtils'
    point-in-polygon. Its curves stop one step short of the edge of the plot, so the comparison leaves out
    the last step of each axis; and its straight pieces differ from the curve by far less than one event.
    """
    from flowutils import gating as fg
    from cytowb.engine import curly_masks

    s = engine.add_sample(fcs_path)
    quads = engine.add_quadrants(s.id, "BV421-A", "APC-A", [800.0, 600.0], None, ["Q1", "Q2", "Q3", "Q4"], curly=True)
    assert all(q.curly for q in quads)
    counts = {q.quadrant: engine.count(s, q.id) for q in quads}
    assert sum(counts.values()) == s.data.n_events and all(c > 0 for c in counts.values())

    u = engine.display(s, "BV421-A").astype(np.float64) * 255
    v = engine.display(s, "APC-A").astype(np.float64) * 255
    u0, v0 = (np.asarray(engine.vertices_display(quads[0])[0]) * 255).tolist()
    n, big = 40, 4e3
    d1 = (255 - u0) / n * np.arange(n)
    curve1 = np.column_stack([u0 + d1, v0 + 0.001 * d1**2])  # the arm to the right
    d2 = (255 - v0) / n * np.arange(n)
    curve2 = np.column_stack([u0 + 0.001 * d2**2, v0 + d2])  # the arm upwards
    polys = {
        1: np.vstack([curve2, [[-big, 255], [-big, v0]]]),
        2: np.vstack([curve1, [[255, 255]], curve2[::-1]]),
        3: np.vstack([curve1, [[255, -big], [u0, -big]]]),
        4: np.array([[u0, v0], [u0, -big], [-big, -big], [-big, v0]]),
    }
    inside = (u < curve1[-1, 0]) & (v < curve2[-1, 1])  # where cytolib's curves reach
    pts = np.column_stack([u, v])
    ours = curly_masks(u / 255, v / 255, u0 / 255, v0 / 255)
    for q, poly in polys.items():
        ref = np.asarray(fg.points_in_polygon(poly, pts), dtype=bool)
        assert int(np.sum(ref[inside] != ours[q][inside])) <= 2, q  # events lying on a boundary

    # the arms are curved: the quadrants differ from those of a straight crosshair at the same point
    straight = engine.add_quadrants(s.id, "BV421-A", "APC-A", [800.0, 600.0], None, ["a", "b", "c", "d"])
    assert engine.count(s, straight[1].id) > counts[2]  # Q2 loses the events under and beside the curved arms
    assert engine.count(s, straight[3].id) == counts[4]  # Q4 is the same rectangle


def test_workspace_keeps_the_detector_order_of_a_matrix(engine, fcs_path, tmp_path):
    """A matrix whose detectors are not in the order of the file's $SPILLOVER (FlowJo's, or one made from controls)
    comes back with its own detectors: read by position it would compensate each detector with another's row."""
    from cytowb import workspace
    from cytowb.engine import Engine

    s = engine.add_sample(fcs_path)
    det = list(s.comp["detectors"])
    assert len(det) >= 2
    order = [1, 0, *range(2, len(det))]  # the first two detectors the other way round
    m = np.asarray(s.comp["matrix"], dtype=float)
    m[0, 1] += 0.2  # an asymmetric matrix: a swap of two detectors must show
    s.comp = {"detectors": [det[i] for i in order], "matrix": m[np.ix_(order, order)].tolist()}
    s._display.clear()
    engine.set_compensation(s.id, enabled=True, matrix=s.comp["matrix"])
    before = {d: np.array(engine.values(s, d)) for d in det[:2]}
    path = str(tmp_path / "order.cwb")
    workspace.save(engine, path)
    other = Engine()
    workspace.load(other, path)
    t = next(iter(other.samples.values()))
    assert t.comp["detectors"] == [det[i] for i in order]
    # the acquisition matrix is described in the same order as the matrix in use
    shown = other.describe_sample(t)["compensation"]
    spill = np.asarray(t.data.spill["matrix"], dtype=float)
    np.testing.assert_allclose(shown["acquisition"], spill[np.ix_(order, order)])
    for d in det[:2]:
        np.testing.assert_allclose(other.values(t, d), before[d])


def test_old_workspace_with_a_matrix_in_another_order_is_flagged(engine, fcs_path, tmp_path):
    """A file saved before the detectors were stored: a matrix written in alphabetical detector order (FlowJo's)
    is read by position, and the load says so; one in the file's own order is not flagged."""
    import json

    from cytowb import workspace
    from cytowb.engine import Engine

    s = engine.add_sample(fcs_path)
    det = list(s.comp["detectors"])
    order = sorted(range(len(det)), key=lambda i: det[i])
    if order == list(range(len(det))):
        pytest.skip("the detectors of this file are already in alphabetical order")
    edited = np.asarray(s.comp["matrix"], dtype=float).copy()
    edited[0, 1] += 0.001  # a matrix recomputed elsewhere: close to the file's, not equal
    path = tmp_path / "old.cwb"

    def saved_as(matrix):
        workspace.save(engine, path)
        doc = json.loads(path.read_text())
        doc["samples"][0]["compensation"] = {"enabled": True, "matrix": np.asarray(matrix).tolist()}  # no detectors: the old format
        path.write_text(json.dumps(doc))
        other = Engine()
        workspace.load(other, path)
        return other.comp_suspect

    assert saved_as(edited[np.ix_(order, order)]) == [s.name]
    assert saved_as(edited) == []


def test_workspace_notices_a_data_file_that_was_replaced(fcs_path, tmp_path):
    """The workspace records what its data files were (size, events, a hash of both ends); opened with another
    file under the same name it says which samples, and with the same file (even moved along) it says nothing."""
    import shutil

    from cytowb import workspace
    from cytowb.engine import Engine

    folder = tmp_path / "exp"
    folder.mkdir()
    data = folder / "tube.fcs"
    shutil.copy(fcs_path, data)
    for c in ("c1", "c2", "c3", "c4"):
        (tmp_path / c).mkdir()
    first = Engine(cache_dir=tmp_path / "c1")
    s = first.add_sample(str(data))
    ws = folder / "w.cwb"
    workspace.save(first, ws)

    def opened(path, cache):
        e = Engine(cache_dir=tmp_path / cache)
        assert workspace.load(e, path) == []
        return e.data_changed

    assert opened(ws, "c2") == []
    moved = tmp_path / "moved"
    shutil.copytree(folder, moved)  # the same files in another place
    assert opened(moved / "w.cwb", "c3") == []

    raw = bytearray(data.read_bytes())
    raw[-200] ^= 0x01  # one bit of one value near the end: the same name, size and number of events
    data.write_bytes(bytes(raw))
    assert opened(ws, "c4") == [s.name]
