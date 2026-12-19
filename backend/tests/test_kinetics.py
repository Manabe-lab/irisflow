"""Kinetics: interval medians along Time, moving average, baseline, peak and area."""

import flowio
import numpy as np
import pytest

from cytowb import kinetics
from cytowb.engine import Engine


@pytest.fixture()
def flux(tmp_path):
    """60 s of acquisition: the signal is 100 until 20 s, 500 from 20 to 30 s, then 200."""
    rng = np.random.default_rng(3)
    n = 30_000
    t = np.sort(rng.uniform(0, 60, n))
    level = np.where(t < 20, 100.0, np.where(t < 30, 500.0, 200.0))
    sig = level + rng.normal(0, 5, n)
    ev = np.column_stack([t * 100, sig, rng.normal(50_000, 5_000, n)]).astype(np.float32)  # Time in ticks of 0.01 s
    path = tmp_path / "flux.fcs"
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.flatten(), ["Time", "FL1-A", "FSC-A"], metadata_dict={"TIMESTEP": "0.01"})
    engine = Engine(cache_dir=tmp_path)
    return engine, engine.add_sample(str(path))


def test_medians_baseline_peak_and_area(flux):
    engine, s = flux
    t = np.asarray(engine.values(s, "Time"), dtype=np.float64)
    assert 55 < t.max() < 61  # seconds
    r = kinetics.run(engine, s.id, "FL1-A", bins=60, window=1, b0=0, b1=19)
    med = np.asarray([np.nan if v is None else v for v in r["median"]])
    centre = np.asarray(r["t"])
    assert sum(r["n"]) == 30_000 and len(med) == 60
    assert np.allclose(med[centre < 19], 100, atol=3) and np.allclose(med[(centre > 21) & (centre < 29)], 500, atol=3)
    m = r["metrics"]
    assert m["baseline"] == pytest.approx(100, abs=2) and m["peak"] == pytest.approx(500, abs=5) and 20 < m["peak_time"] < 30
    assert m["rise"] == pytest.approx(m["peak"] - m["baseline"])
    # area above the baseline after 19 s: about 400 x 10 s + 100 x 30 s
    assert m["auc"] == pytest.approx(400 * 10 + 100 * 30, rel=0.08)
    smooth = kinetics.run(engine, s.id, "FL1-A", bins=60, window=5)
    assert smooth["metrics"] is None and smooth["smooth"] != smooth["median"]
    import pandas as pd
    assert np.allclose(np.asarray(smooth["smooth"], dtype=float), pd.Series(med).rolling(5, center=True, min_periods=1).mean().to_numpy())
    assert "median_FL1-A" in kinetics.to_csv(r) and "baseline" in kinetics.to_csv(r)
    for bad in ({"bins": 2}, {"window": 4}, {"b0": 10, "b1": 5}):
        with pytest.raises(ValueError):
            kinetics.run(engine, s.id, "FL1-A", **bad)
