"""P0 acceptance timings. Usage: python tests/bench.py [n_events]

Reports the median and the worst of several repetitions. Run on a quiet machine:
heavy memory pressure from other processes makes fresh allocations stall.
"""

from __future__ import annotations

import statistics
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from synth import write_fcs  # noqa: E402

from cytowb.api import create_app  # noqa: E402
from cytowb.engine import Engine  # noqa: E402

POLY = [[0.15, 0.05], [0.45, 0.06], [0.48, 0.25], [0.30, 0.30], [0.14, 0.20]]
FLUORO = [[0.55, 0.0], [0.95, 0.02], [0.97, 0.45], [0.60, 0.50]]


def timed(fn, reps=7):
    out = []
    for _ in range(reps):
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return statistics.median(out), max(out)


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
    tmp = Path(tempfile.mkdtemp(prefix="cytowb-bench-"))
    fcs = tmp / "bench.fcs"
    write_fcs(fcs, n, seed=3)
    cache = tmp / "cache"
    cache.mkdir()
    rows = []

    # 1. first load: FCS -> cache -> first plot
    t = time.perf_counter()
    client = TestClient(create_app(Engine(cache_dir=cache)))
    sid = client.post("/api/samples", json={"path": str(fcs)}).json()["added"][0]["id"]
    client.get(f"/api/samples/{sid}/grid", params={"x": "FSC-A", "y": "SSC-A"})
    rows.append(("FCS 初回読込からプロットまで", time.perf_counter() - t, None, 2.0))

    # 2. cached open: new engine, cached events -> first plot
    def cached_open():
        c = TestClient(create_app(Engine(cache_dir=cache)))
        s = c.post("/api/samples", json={"path": str(fcs)}).json()["added"][0]["id"]
        c.get(f"/api/samples/{s}/grid", params={"x": "FSC-A", "y": "SSC-A"})
        c.get(f"/api/samples/{s}/points", params={"x": "FSC-A", "y": "SSC-A"})

    rows.append(("キャッシュ済みサンプルのプロット表示", *timed(cached_open, 5), 0.3))

    # 3. warm plot of another channel pair (logicle on both axes)
    rows.append(("別の軸への切替(logicle 2 軸、初回)", *timed(lambda: (
        create_fresh_display(client, sid)), 5), 0.3))

    # 4. gate commit: move a parent polygon with two descendants, recount everything
    g1 = client.post(f"/api/samples/{sid}/gates", json={
        "name": "Lymph", "kind": "polygon", "x_channel": "FSC-A", "y_channel": "SSC-A", "vertices_display": POLY}).json()["gates"][-1]["id"]
    g2 = client.post(f"/api/samples/{sid}/gates", json={
        "name": "CD4", "kind": "polygon", "x_channel": "BV421-A", "y_channel": "APC-A", "vertices_display": FLUORO,
        "parent_id": g1}).json()["gates"][-1]["id"]
    client.post(f"/api/samples/{sid}/gates", json={
        "name": "Sub", "kind": "rect", "x_channel": "FSC-A", "y_channel": "SSC-A",
        "vertices_display": [[0.2, 0.08], [0.35, 0.2]], "parent_id": g2})
    state = {"i": 0}

    def commit():
        state["i"] += 1
        d = 0.002 * (state["i"] % 5)
        moved = [[x + d, y] for x, y in POLY]
        r = client.patch(f"/api/samples/{sid}/gates/{g1}", json={"vertices_display": moved})
        assert r.status_code == 200

    rows.append(("ゲート確定後の更新(子孫 2 段を含む)", *timed(commit), 0.2))

    # 5. replot of a gated population
    rows.append(("ゲート内集団のプロット再取得", *timed(lambda: client.get(
        f"/api/samples/{sid}/grid", params={"x": "BV421-A", "y": "APC-A", "pop": g1})), 0.3))

    print(f"\nイベント数: {n:,}")
    print(f"{'項目':<36}{'中央値':>10}{'最悪':>10}{'目標':>8}  判定")
    for label, med, worst, target in rows:
        worst_s = f"{worst:.3f}s" if worst is not None else "-"
        print(f"{label:<36}{med:>9.3f}s{worst_s:>10}{target:>7.1f}s  {'OK' if med <= target else 'NG'}")


def create_fresh_display(client, sid):
    engine = client.app.state.engine
    sample = engine.samples[sid]
    sample._display.pop("BV421-A", None)
    sample._display.pop("APC-A", None)
    client.get(f"/api/samples/{sid}/grid", params={"x": "BV421-A", "y": "APC-A"})


if __name__ == "__main__":
    np.seterr(all="ignore")
    main()
