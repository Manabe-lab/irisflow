"""Figures for combination gates: shares of the parent over every combination of positive / negative markers."""

import numpy as np
import pytest

from cytowb import combos
from cytowb.engine import Gate
from test_derive import CH, two  # noqa: F401


def test_combination_shares(two):  # noqa: F811
    engine, a, b, d = two
    made = {}
    for s in (a, b):
        ids = []
        for i, ch in enumerate(CH[:2]):
            v = np.asarray(engine.values(s, ch), dtype=np.float64)
            g = Gate(name=f"M{i}+", kind="range", x_channel=ch, vertices=[[float(np.median(v)), 0.0], [float(v.max()) + 1, 0.0]])
            if s is b:
                g = g.model_copy(update={"lineage_id": made[i]})
            got = engine.add_gate(s.id, g)
            made.setdefault(i, got.lineage_id)
            ids.append(got.id)
        engine.add_combinations(s.id, ids)
    engine.unify_lineages()
    sets = combos.find(a)
    assert len(sets) == 1 and [m["name"] for m in sets[0]["markers"]] == ["M0", "M1"] and len(sets[0]["combos"]) == 4
    assert sets[0]["combos"][0]["on"] == [True, True] and sets[0]["combos"][-1]["on"] == [False, False]
    res = combos.run(engine, a.id)
    rows = {r["id"]: r for r in res["samples"]}
    assert a.id in rows and b.id in rows
    r = rows[a.id]
    assert sum(r["counts"]) == r["parent"] == a.data.n_events  # every event is in exactly one combination
    assert sum(r["pct"]) == pytest.approx(100.0) and sum(r["degree"]) == pytest.approx(100.0)
    masks = [np.asarray(engine.values(a, ch), dtype=np.float64) for ch in CH[:2]]
    pos = [m >= np.median(m) for m in masks]
    assert r["counts"][0] == pytest.approx(int((pos[0] & pos[1]).sum()), abs=3)  # edge of the gate
    assert res["groups"][0]["n"] == len(res["samples"])
    assert res["groups"][0]["pct"][0] == pytest.approx(np.mean([x["pct"][0] for x in res["samples"]]))
    assert "M0+ M1+ (%)" in combos.to_csv(res).splitlines()[0]
    # a deleted combination: the set is no longer complete
    engine.delete_gate(a.id, next(c["id"] for c in sets[0]["combos"] if not any(c["on"])))
    assert combos.find(a) == []
    with pytest.raises(ValueError):
        combos.run(engine, a.id)
