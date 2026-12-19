"""Catalogue of reference spectra (as BD FACSChorus' Matrix Catalog and its reuse of controls from earlier
experiments): the unmixing definition of a workspace - detectors and the spectrum of every fluorochrome and
autofluorescence - saved under a name, to be used again in another experiment of the same instrument set-up.

A saved set is tied to its list of detectors: it can be loaded where the open samples have every one of them,
and spectra can be added to a definition only when its detectors are the same list in the same order (FACSChorus
likewise refuses controls of another optical configuration). The spectra are stored as they are; nothing is
re-scaled. What is not carried over: the control populations (they belong to the files of that experiment, so
the spreading matrix of a loaded spectrum cannot be computed) and the per-cell autofluorescence spectra (valid
only for the samples they were extracted from).

Stored outside the workspace, per user: $CYTOWB_CONFIG/spectra_catalog.json (default ~/.config/cytowb).
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from .engine import Engine
from .lang import tr


def _file() -> Path:
    from . import session

    sess = session.current()
    if sess is not None:  # multi-user server mode: the catalogue belongs to the account
        return sess.root / "config" / "spectra_catalog.json"
    base = os.environ.get("CYTOWB_CONFIG") or os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")), "cytowb")
    return Path(base) / "spectra_catalog.json"


def _load() -> list[dict]:
    try:
        return json.loads(_file().read_text())["sets"]
    except (OSError, ValueError, KeyError):
        return []


def _save(sets: list[dict]) -> None:
    path = _file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"sets": sets}, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def _usable(engine: Engine, item: dict) -> tuple[bool, bool]:
    """(can replace the definition: some open sample has every detector; can be added to the current definition:
    the same detectors in the same order)"""
    need = item["detectors"]
    load = any(all(engine.has_channel(s, d) for d in need) for s in engine.samples.values())
    cur = engine.unmixing
    return load, bool(cur) and list(cur["detectors"]) == list(need)


def listing(engine: Engine) -> list[dict]:
    out = []
    for item in _load():
        load, add = _usable(engine, item)
        out.append({"id": item["id"], "name": item["name"], "saved": item["saved"], "cyt": item.get("cyt", ""), "source": item.get("source", ""),
                    "detectors": len(item["detectors"]), "fluors": [{"name": f["name"], "source": f["source"]} for f in item["fluors"]],
                    "can_load": load, "can_add": add})
    return out


def save(engine: Engine, name: str, sample_id: str | None = None) -> dict:
    cur = engine.unmixing
    name = name.strip()
    if not cur or not cur["fluors"]:
        raise ValueError(tr("保存する参照スペクトルがありません", "There are no reference spectra to save"))
    if not name:
        raise ValueError(tr("名前を入れてください", "Enter a name"))
    sample = engine.samples.get(sample_id) if sample_id else None
    kw = (sample.data.keywords or {}) if sample is not None else {}
    item = {"id": uuid.uuid4().hex[:12], "name": name, "saved": time.strftime("%Y-%m-%d %H:%M"),
            "cyt": str(kw.get("$CYT", "")), "source": sample.name if sample is not None else "",
            "detectors": list(cur["detectors"]),
            "fluors": [{"name": f["name"], "spectrum": [float(v) for v in f["spectrum"]], "source": f["source"]} for f in cur["fluors"]]}
    sets = [s for s in _load() if s["name"] != name]  # the same name replaces the set
    _save([*sets, item])
    return item


def delete(set_id: str) -> None:
    sets = _load()
    if all(s["id"] != set_id for s in sets):
        raise KeyError(set_id)
    _save([s for s in sets if s["id"] != set_id])


def apply(engine: Engine, set_id: str, mode: str = "replace", names: list[str] | None = None) -> list[str]:
    """mode "replace": the saved set becomes the definition. mode "add": the chosen spectra (all when `names` is
    None) are added to the current definition; one of the same name is replaced. Returns the names taken."""
    item = next((s for s in _load() if s["id"] == set_id), None)
    if item is None:
        raise KeyError(set_id)
    load, add = _usable(engine, item)
    picked = [f for f in item["fluors"] if names is None or f["name"] in names]
    if not picked:
        raise ValueError(tr("取り込むスペクトルを選んでください", "Choose the spectra to import"))
    origin = f"{item['name']}({item['saved']})"
    new = [{"name": f["name"], "spectrum": list(f["spectrum"]), "source": f["source"], "catalog": origin} for f in picked]
    cur = engine.unmixing
    if mode == "add":
        if not cur:
            raise ValueError(tr("追加先の定義がありません。「この一式を使う」で読み込んでください", "There is no definition to add to. Load one with \"Use this set\""))
        if not add:
            raise ValueError(tr("検出器の並びが今の定義と違うので、追加できません(別の光学構成のスペクトルは使えません)", "Cannot add: the detectors differ from those of the current definition (spectra from another optical configuration cannot be used)"))
        fluors = list(cur["fluors"])
        for f in new:
            at = next((i for i, o in enumerate(fluors) if o["name"] == f["name"]), None)
            if at is None:
                fluors.append(f)
            else:
                fluors[at] = f
        engine.set_unmixing({"detectors": list(cur["detectors"]), "fluors": fluors, "enabled": cur["enabled"]})
    else:
        if not load:
            raise ValueError(tr("開いているサンプルに、この一式の検出器がそろっているものがありません(別の機種か、別の光学構成のデータです)", "None of the open samples has all the detectors of this set (the data are from another instrument model or another optical configuration)"))
        engine.set_unmixing({"detectors": list(item["detectors"]), "fluors": new, "enabled": cur["enabled"] if cur else True})
    return [f["name"] for f in new]
