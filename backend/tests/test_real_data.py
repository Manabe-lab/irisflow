"""Checks against public instrument files. Skipped when the files are not present.

Data (CC BY 4.0), placed under testdata/public/ (not in the repository):
- BD FACSAria III / FACSDiva 9: Zenodo 10.5281/zenodo.18212341, FCS_raw.tar.gz
- BD FACSDiscover A8 / FACSChorus 6.1: Zenodo 10.5281/zenodo.15726118, "HD BM 1.fcs"
"""

from pathlib import Path

import numpy as np
import pytest

from cytowb.engine import Engine, Gate

ROOT = Path(__file__).resolve().parents[2] / "testdata" / "public"
A8 = ROOT / "a8_zenodo15726118" / "HD BM 1.fcs"
ARIA = ROOT / "aria3_zenodo18212341" / "FCS_raw" / "Apoptosis_pIC"
CACHE = ROOT.parent / "cache"


@pytest.mark.skipif(not ARIA.is_dir(), reason="public FACSAria data not downloaded")
def test_facsaria_diva_files():
    engine = Engine(cache_dir=CACHE)
    samples = [engine.add_sample(str(p)) for p in sorted(ARIA.glob("*.fcs"))]
    assert len(samples) == 9 and {s.group for s in samples} == {"All Samples"}
    s = samples[0]
    kinds = {c.name: c.kind for c in s.data.channels}
    assert kinds["FSC-A"] == kinds["SSC-W"] == "scatter" and kinds["Time"] == "time"
    fluoro = [c for c in s.data.channels if c.kind == "fluoro"]
    assert fluoro and all(c.display == "log" for c in fluoro)  # Diva's P#DISPLAY
    assert all(engine.transforms[c.name].kind == "biex" and round(engine.transforms[c.name].pos, 2) == 4.42 for c in fluoro)
    assert engine.transforms["FSC-A"].kind == "linear" and engine.transforms["FSC-A"].t == 262144
    # $SPILLOVER is present (identity in this experiment) and applied
    assert s.comp_enabled and s.comp["detectors"] == [c.name for c in fluoro if c.name.endswith("-A")]
    assert s.data.keywords["$CYT"] == "FACSAriaIII" and s.data.spectral is None
    assert int(engine.grid(s.id, "FSC-A", "SSC-A", None, 64).sum()) == s.data.n_events


@pytest.mark.skipif(not A8.is_file(), reason="public FACSDiscover A8 data not downloaded")
def test_facsdiscover_a8_file():
    engine = Engine(cache_dir=CACHE)
    s = engine.add_sample(str(A8))
    assert s.data.n_events == 374_365 and len(s.data.channels) == 433
    kinds: dict[str, int] = {}
    for c in s.data.channels:
        kinds[c.kind] = kinds.get(c.kind, 0) + 1
    assert kinds == {"scatter": 15, "fluoro": 28, "image": 33, "other": 27, "time": 1, "detector": 81, "pulse": 248}
    ch = {c.name: c for c in s.data.channels}
    assert ch["BV421-A"].kind == "fluoro" and ch["BV421-A"].label == "CTLA-4-A"  # unmixed by the instrument
    assert ch["UV7 (500)-A"].kind == "detector" and ch["UV7 (500)-W"].kind == "pulse" and ch["Eccentricity (FSC)"].kind == "image"
    # the 78 x 78 SPILL holds reference spectra: kept for unmixing, never applied as compensation
    assert s.comp is None and s.data.spill is None
    sp = s.data.spectral
    assert sp["method"] == "SpectralFX" and len(sp["detectors"]) == 78 and len(sp["probes"]) == 28
    m = np.asarray(sp["matrix"])
    assert m.shape == (78, 78) and np.allclose(m.max(axis=1), 1.0)
    np.testing.assert_array_equal(np.asarray(engine.values(s, "UV7 (500)-A")), np.asarray(s.data.events[s.data.channel_index("UV7 (500)-A")]))
    # display defaults keep the data on the plot (2^31 range, wide linear ranges declared by the instrument)
    spec = engine.transforms["BV421-A"]
    assert spec.kind == "biex" and spec.t == 2**31 and spec.width == -1000 and 8.3 < spec.pos < 8.4
    for x, y in (("FSC-A", "SSC (Violet)-A"), ("BV570-A", "BUV496-A"), ("Size (FSC)", "Eccentricity (FSC)")):
        g = engine.grid(s.id, x, y, None, 64)
        edge = (g[0, :].sum() + g[-1, :].sum() + g[:, 0].sum() + g[:, -1].sum()) / g.sum()
        assert edge < 0.10, (x, y, edge)  # the fitted range keeps about 99 % of the events inside
        assert (g > 0).mean() > 0.15, (x, y)


@pytest.mark.skipif(not A8.is_file(), reason="public FACSDiscover A8 data not downloaded")
def test_facsdiscover_a8_unmixing_from_file():
    """Reference spectra stored in the file + OLS. The instrument's own algorithm (SpectralFX) is not OLS, so the
    recomputed values track the instrument's for most markers but are not identical."""
    engine = Engine(cache_dir=CACHE)
    s = engine.add_sample(str(A8))
    engine.set_unmixing(engine.unmixing_from_file(s.id))
    u = engine.unmixing
    assert len(u["fluors"]) == 28 and len(u["detectors"]) == 78 and all(max(f["spectrum"]) == 1.0 for f in u["fluors"])
    assert u["fluors"][7]["name"] == "CTLA-4 BV421-A" and u["detectors"][int(np.argmax(u["fluors"][7]["spectrum"]))] == "V1 (420)-A"
    names = engine.unmixed_names(s)
    assert len(names) == 28 and names[-1] == "Autofluorescence 1-A (OLS)"
    corr = {}
    for n in names:
        probe = n[: -len(" (OLS)")]
        inst = next(c.name for c in s.data.channels if c.kind == "fluoro" and probe.endswith(c.name))
        a = np.asarray(s.data.events[s.data.channel_index(inst)], dtype=np.float64)
        b = np.asarray(engine.values(s, n), dtype=np.float64)
        corr[probe] = float(np.corrcoef(a, b)[0, 1])
    values = np.array(list(corr.values()))
    assert np.median(values) > 0.95 and (values > 0.95).sum() >= 18 and corr["CTLA-4 BV421-A"] > 0.99
    assert values.min() < 0.9  # some dim markers differ clearly: the two methods are not interchangeable
    qc = engine.unmixing_qc()
    assert 10 < qc["condition"] < 30 and np.asarray(qc["similarity"]).shape == (28, 28)
    assert int(engine.grid(s.id, "CD3 BV570-A (OLS)", "CD4 BUV496-A (OLS)", None, 64).sum()) == s.data.n_events


@pytest.mark.skipif(not ARIA.is_dir(), reason="public FACSAria data not downloaded")
def test_facsaria_compensation_from_single_stains():
    """Three single-stain controls and an unstained control from a real experiment -> spillover matrix."""
    engine = Engine(cache_dir=CACHE)
    S = {n: engine.add_sample(str(ARIA / f"{n}.fcs")) for n in
         ("WT_unstained", "WT_apotracker_single_control", "WT_zombie_single", "mCherry_single")}
    det = ["APC-Cy7-A", "Alexa Fluor 488-A", "PI-A"]
    assert engine.default_detectors(S["WT_unstained"]) == det
    assert np.allclose(S["WT_unstained"].comp["matrix"], np.eye(3))  # the experiment was acquired uncompensated
    controls = [("Zombie", "WT_zombie_single", "APC-Cy7-A", 500), ("Apotracker", "WT_apotracker_single_control", "Alexa Fluor 488-A", 2_000),
                ("mCherry", "mCherry_single", "PI-A", 5_000)]
    spectra = {}
    for name, sample, primary, threshold in controls:
        gate = Gate(name=f"{name}+", kind="range", x_channel=primary + "@raw", vertices=[[threshold, 0], [1e9, 0]])
        engine.add_gate(S[sample].id, gate)
        assert engine.count(S[sample], gate.id) > 100
        spectra[name] = engine.control_spectrum(S[sample].id, gate.id, det, S["WT_unstained"].id, None)
    assert det[int(np.argmax(spectra["Apotracker"]))] == "Alexa Fluor 488-A" and det[int(np.argmax(spectra["mCherry"]))] == "PI-A"

    # A real-world trap: the viability dye's positive cells are dead cells, whose autofluorescence differs from
    # the live unstained cells used as the negative reference. Their largest difference lands in the PI detector,
    # not in the dye's own detector, and the tool refuses to build a compensation matrix from it.
    assert det[int(np.argmax(spectra["Zombie"]))] == "PI-A" and spectra["Zombie"][0] > 0.8
    engine.set_unmixing({"detectors": det, "enabled": True,
                         "fluors": [{"name": n, "spectrum": sp, "source": "control"} for n, sp in spectra.items()]})
    with pytest.raises(ValueError, match="same detector"):
        engine.unmixing_to_compensation()

    # the two well-behaved controls on their two detectors
    two = ["Alexa Fluor 488-A", "PI-A"]
    fluors = []
    for name, sample, primary in (("Apotracker", "WT_apotracker_single_control", two[0]), ("mCherry", "mCherry_single", two[1])):
        gate = next(g for g in S[sample].gates.values())
        fluors.append({"name": name, "spectrum": engine.control_spectrum(S[sample].id, gate.id, two, S["WT_unstained"].id, None), "source": "control"})
    engine.set_unmixing({"detectors": two, "fluors": fluors, "enabled": True})
    assert len(engine.unmixing_to_compensation()) == 4
    m = np.asarray(S["WT_unstained"].comp["matrix"])
    assert S["WT_unstained"].comp["detectors"] == two and np.allclose(np.diag(m), 1.0)
    assert 0.001 < m[0, 1] < 0.05 and 0.005 < m[1, 0] < 0.1  # Apotracker -> PI about 0.7 %, mCherry -> 488 about 2 %
    # in each single stain, the bright cells' signal in the other detector returns towards the unstained level
    unstained = {d: float(np.median(np.asarray(S["WT_unstained"].data.events[S["WT_unstained"].data.channel_index(d)]))) for d in two}
    for sample, primary, other in (("WT_apotracker_single_control", two[0], two[1]), ("mCherry_single", two[1], two[0])):
        smp = S[sample]
        pos = engine.mask(smp, next(iter(smp.gates)))
        after = float(np.median(np.asarray(engine.values(smp, other))[pos]))
        raw = float(np.median(np.asarray(engine.values(smp, other + "@raw"))[pos]))
        assert abs(after - unstained[other]) < abs(raw - unstained[other])
        assert abs(after - unstained[other]) < 0.25 * abs(raw - unstained[other]) + 5


@pytest.mark.skipif(not A8.is_file(), reason="public FACSDiscover A8 data not downloaded")
def test_facsdiscover_a8_chorus_gates():
    """Gates FACSChorus 6.1.0 recorded in the file: tree, shapes, and counts against matplotlib's point-in-polygon."""
    from fastapi.testclient import TestClient
    from matplotlib.path import Path as MplPath

    from cytowb import chorus
    from cytowb.api import create_app

    record = chorus.read_record(str(A8))
    assert [g["kind"] for g in record[:2]] == ["Saturated", "Unsaturated"] and len(record) == 13
    engine = Engine(cache_dir=CACHE)
    s = engine.add_sample(str(A8))
    client = TestClient(create_app(engine))
    res = client.post("/api/chorus/import", json={})
    assert res.status_code == 200, res.text
    res = res.json()
    assert res["imported"] == [{"name": "HD BM 1.fcs", "gates": 11}] and res["skipped"] == [] and res["none"] == []
    assert len(res["approximate"]) == 1 and "P5" in res["approximate"][0]  # the only polygon on a Biexponential axis
    by = {g.name: g for g in s.gates.values()}
    parent = {n: (s.gates[g.parent_id].name if g.parent_id else None) for n, g in by.items()}
    assert parent == {"Scatter": None, "SSC Singlets": "Scatter", "FSC Singlets": "SSC Singlets", "P1": "Scatter", "P2": "FSC Singlets",
                      "P3": "Scatter", "P4": "FSC Singlets", "P5": "P4", "P6": "P4", "P7": "P6", "P8": "P6"}
    assert by["Scatter"].color == "#CEDA4A" and by["P4"].kind == "rect" and by["P4"].x_channel == "Live Dead Fix Blue Dye*-A"
    raw = {g["name"]: g for g in record}

    def inside(name):  # independent of the engine: raw values, the recorded vertices
        g = raw[name]
        x, y = (np.asarray(s.data.events[s.data.channel_index(p[0])], dtype=np.float64) for p in g["parameters"])
        v = np.asarray(g["vertices"])
        if g["kind"] == "Rectangle":
            return (x >= v[:, 0].min()) & (x < v[:, 0].max()) & (y >= v[:, 1].min()) & (y < v[:, 1].max())
        return MplPath(v).contains_points(np.column_stack([x, y]))

    m = inside("Scatter")
    assert abs(engine.count(s, by["Scatter"].id) - int(m.sum())) <= 3  # linear axes: the same outline; ties on the edge only
    m2 = m & inside("SSC Singlets")
    assert abs(engine.count(s, by["SSC Singlets"].id) - int(m2.sum())) <= 3
    m3 = m2 & inside("FSC Singlets")
    assert abs(engine.count(s, by["FSC Singlets"].id) - int(m3.sum())) <= 3
    assert engine.count(s, by["P1"].id) == int((m & inside("P1")).sum())  # rectangles are exact
    m4 = m3 & inside("P4")
    assert abs(engine.count(s, by["P4"].id) - int(m4.sum())) <= 3
    assert abs(engine.count(s, by["P6"].id) - int((m4 & inside("P6")).sum())) <= 3
    client.post("/api/undo")
    assert s.gates == {}
    # a second import would only duplicate; a sample list limits the import
    assert client.post("/api/chorus/import", json={"sample_ids": ["nope"]}).status_code == 404


def test_chorus_outline_on_other_axes():
    """A polygon drawn on FACSChorus's Log axis keeps its outline when the axis here is not a log axis."""
    from cytowb import chorus

    square = [[10.0, 10.0], [1000.0, 10.0], [1000.0, 1000.0], [10.0, 1000.0]]
    same, exact = chorus._outline(square, ["Linear", "Linear"], ["linear", "linear"])
    assert same == square and exact
    pts, exact = chorus._outline([[10.0, 10.0], [1000.0, 1000.0], [10.0, 1000.0]], ["Log", "Linear"], ["biex", "linear"])
    assert exact and len(pts) == 3 * chorus.EDGE_POINTS
    p = np.asarray(pts)[: chorus.EDGE_POINTS]  # first edge: straight in (log10 x, y)
    np.testing.assert_allclose(p[:, 1], 10 + (np.log10(p[:, 0]) - 1) / 2 * 990, rtol=1e-9)
    kept, exact = chorus._outline(square, ["Biexponential", "Linear"], ["biex", "linear"])
    assert kept == square and not exact
