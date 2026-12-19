"""Compensation presets per instrument (as in NeoFlow): a matrix saved under the fingerprint of the cytometer
(model, serial number, detector list) can be applied to other files of the same instrument, and, when the
preset is marked automatic, is applied as such files are opened.

Stored outside the workspace, per user: $CYTOWB_CONFIG/comp_presets.json (default ~/.config/cytowb).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

import numpy as np

from .engine import Engine, Sample
from .lang import tr


def _file() -> Path:
    from . import session

    sess = session.current()
    if sess is not None:  # multi-user server mode: presets belong to the session
        return sess.root / "config" / "comp_presets.json"
    base = os.environ.get("CYTOWB_CONFIG") or os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "cytowb")
    return Path(base) / "comp_presets.json"


def _load() -> list[dict]:
    try:
        return json.loads(_file().read_text())["presets"]
    except (OSError, ValueError, KeyError):
        return []


def _save(presets: list[dict]) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"presets": presets}, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def fingerprint(sample: Sample) -> dict | None:
    """What identifies "the same instrument set-up": model, serial number and the compensated detectors."""
    if sample.comp is None:
        return None
    kw = sample.data.keywords or {}
    return {"cyt": kw.get("$CYT", ""), "serial": kw.get("$CYTSN") or kw.get("CYTNUM", ""), "detectors": list(sample.comp["detectors"])}


def matching(sample: Sample) -> list[dict]:
    fp = fingerprint(sample)
    return [p for p in _load() if fp is not None and p["fingerprint"] == fp]


def save(sample: Sample, name: str, auto: bool = False) -> dict:
    fp = fingerprint(sample)
    if fp is None:
        raise ValueError("sample has no compensation matrix")
    if not name.strip():
        raise ValueError(tr("プリセットの名前を入れてください", "Enter a name for the preset"))
    presets = [p for p in _load() if not (p["fingerprint"] == fp and p["name"] == name.strip())]  # same name: replaced
    if auto:
        for p in presets:  # one automatic preset per instrument
            if p["fingerprint"] == fp:
                p["auto"] = False
    entry = {"id": uuid.uuid4().hex[:12], "name": name.strip(), "auto": bool(auto), "fingerprint": fp,
             "matrix": [list(map(float, r)) for r in sample.comp["matrix"]], "saved": time.strftime("%Y-%m-%d %H:%M"), "from": sample.name}
    presets.append(entry)
    _save(presets)
    return entry


def delete(preset_id: str) -> None:
    presets = _load()
    if not any(p["id"] == preset_id for p in presets):
        raise KeyError(preset_id)
    _save([p for p in presets if p["id"] != preset_id])


def apply(engine: Engine, preset_id: str, sample_id: str, scope: str = "sample") -> list[str]:
    preset = next((p for p in _load() if p["id"] == preset_id), None)
    if preset is None:
        raise KeyError(preset_id)
    sample = engine.samples[sample_id]
    if fingerprint(sample) != preset["fingerprint"]:
        raise ValueError(tr("このプリセットは別の装置(または別の検出器の組)のものです", "This preset belongs to another instrument (or another set of detectors)"))
    return engine.set_compensation(sample_id, enabled=True, matrix=preset["matrix"], scope=scope)


def apply_automatic(engine: Engine, sample: Sample) -> str | None:
    """On opening a file: use the instrument's automatic preset, if there is one. Returns its name."""
    preset = next((p for p in matching(sample) if p.get("auto")), None)
    if preset is None or np.allclose(preset["matrix"], sample.comp["matrix"]):
        return None
    engine.set_compensation(sample.id, enabled=True, matrix=preset["matrix"])
    return preset["name"]
