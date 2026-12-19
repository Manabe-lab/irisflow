"""Workspace file (.cwb, JSON). Stores references and definitions only, never event data."""

from __future__ import annotations

import functools
import hashlib
import json
import os
from pathlib import Path

import numpy as np

from .engine import ALL_SAMPLES, Engine, Gate
from .transforms import TransformSpec

FORMAT_VERSION = 2  # 2: per-sample compensation


def save(engine: Engine, path: str | os.PathLike) -> None:
    path = Path(path)
    base = path.parent.resolve()
    samples = []
    for s in engine.samples.values():
        fcs = Path(s.data.path).resolve()
        try:
            rel = os.path.relpath(fcs, base)
        except ValueError:  # different drive on Windows
            rel = None
        samples.append(
            {
                "id": s.id,
                "groups": list(s.groups),
                "quality": s.quality,
                "keywords": s.user_keywords,
                "labels": s.user_labels,
                "path": str(fcs),
                "file": fingerprint(fcs, s.data.n_events),  # checked when the workspace is opened: is it still this file?
                "relative_path": rel,
                "gates": [g.model_dump() for g in s.gates.values()],
                # the detectors go with the matrix: a matrix from FlowJo or from controls need not be in the order of the file's $SPILLOVER
                "compensation": {"enabled": s.comp_enabled, "detectors": list(s.comp["detectors"]), "matrix": s.comp["matrix"]} if s.comp else None,
            }
        )
    doc = {
        "format": "cytowb-workspace",
        "version": FORMAT_VERSION,
        "transforms": {k: v.model_dump() for k, v in engine.transforms.items()},
        "unmixing": engine.unmixing,
        "groups": [{"name": k, **v} for k, v in engine.groups.items()],
        "synced": sorted(engine.synced),
        "comp_wizard": engine.comp_wizard,
        "cofactors": engine.cofactors,
        "tables": engine.table_defs,
        "calibrations": engine.calibrations,
        "layouts": engine.layouts,
        "maps": engine.maps,
        # samples whose data file was not found when the workspace was opened: kept, so that their gates are not lost
        "samples": samples + [e for e in getattr(engine, "unresolved", []) if e["id"] not in engine.samples],
    }
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    os.replace(tmp, path)
    if not path.name.endswith(".autosave.cwb"):  # the automatic save follows every change; a saved file must keep its data
        engine.unsaved_results.clear()


def save_template(engine: Engine, sample_id: str, path: str | os.PathLike) -> None:
    """Template (.cwt): one sample's gate tree and the axis transforms, without any sample."""
    sample = engine.samples[sample_id]
    order, stack = [], list(reversed(sample.children(None)))
    while stack:
        g = stack.pop()
        order.append(g)
        stack.extend(reversed(sample.children(g.id)))
    order.sort(key=lambda g: g.kind == "bool")  # boolean gates after their operands (stable sort keeps parents first)
    used = {c.removesuffix("@raw") for g in order for c in (g.x_channel, g.y_channel) if c}
    doc = {
        "format": "cytowb-template",
        "version": 1,
        "transforms": {k: v.model_dump() for k, v in engine.transforms.items() if k in used},
        "gates": [g.model_dump() for g in order],
    }
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1))
    os.replace(tmp, path)


def load_template(engine: Engine, sample_id: str, path: str | os.PathLike) -> int:
    """Merge a template's gates into a sample and adopt its axis transforms. Returns the number of gates."""
    doc = json.loads(Path(path).read_text())
    if doc.get("format") != "cytowb-template":
        raise ValueError("not a IrisFlow template file")
    if doc.get("version", 0) > 1:
        raise ValueError("template was saved by a newer version")
    gates = [Gate.model_validate(g) for g in doc["gates"]]
    engine.import_gates(sample_id, gates)
    for name, spec in doc.get("transforms", {}).items():
        if name in engine.transforms:
            engine.set_transform(name, TransformSpec.model_validate(spec))
    return len(gates)


def _locate(entry: dict, base: Path) -> Path | None:
    candidates = []
    if entry.get("relative_path"):
        candidates.append(base / entry["relative_path"])
    candidates.append(Path(entry["path"]))
    candidates.append(base / Path(entry["path"]).name)
    for c in candidates:
        if c.is_file():
            return c
    return None


_EDGE = 1 << 20  # bytes read at each end of a data file for its fingerprint


@functools.lru_cache(maxsize=4096)
def _fingerprint_of(path: str, size: int, mtime_ns: int) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        h.update(fh.read(_EDGE))
        if size > 2 * _EDGE:
            fh.seek(size - _EDGE)
        h.update(fh.read(_EDGE))
    return h.hexdigest()


def fingerprint(path: str | os.PathLike, events: int) -> dict | None:
    """What tells a data file from another of the same name: its size, its number of events and a hash of its
    first and last megabyte (the header and keywords of an FCS file are at its start; reading the ends keeps
    opening a large experiment quick). None if the file cannot be read."""
    try:
        st = os.stat(path)
        return {"size": st.st_size, "events": int(events), "sha256_ends": _fingerprint_of(str(path), st.st_size, st.st_mtime_ns)}
    except OSError:
        return None


def _order_suspect(sample, matrix) -> bool:
    """A matrix saved without its detectors that looks written in another order than the file's: read in the
    alphabetical order of the detectors (how FlowJo lists them) it is much closer to the file's own matrix than
    read as saved. Only a sign to warn on: the matrix is used as saved either way."""
    spill = sample.data.spill
    if not spill:
        return False
    det = list(spill["detectors"])
    order = sorted(range(len(det)), key=lambda i: det[i])
    a, m = np.asarray(spill["matrix"], dtype=np.float64), np.asarray(matrix, dtype=np.float64)
    if order == list(range(len(det))) or m.shape != a.shape or np.allclose(m, a, atol=1e-9):
        return False
    back = np.argsort(order)
    as_saved, alphabetical = float(np.abs(m - a).sum()), float(np.abs(m[np.ix_(back, back)] - a).sum())
    return alphabetical < 0.5 * as_saved


def _restore(engine: Engine, entry: dict, fcs: Path) -> bool:
    """Open the data file of a saved sample and put its groups, keywords, gates and compensation back."""
    try:
        sample = engine.add_sample(str(fcs), sample_id=entry["id"])
    except PermissionError:  # multi-user server mode: a file outside the folders this user may read
        return False
    if not hasattr(engine, "data_changed"):
        engine.data_changed = []
    was = entry.get("file")  # absent in files saved before 2026-12-05: nothing to compare with
    if was and fingerprint(fcs, sample.data.n_events) != was:
        engine.data_changed.append(sample.name)
    # before groups could overlap, a sample had exactly one group (by default the name of its folder)
    sample.groups = [g for g in (entry["groups"] if "groups" in entry else [entry.get("group")]) if g and g != ALL_SAMPLES]
    for g in sample.groups:
        engine._ensure_group(g)
    sample.user_keywords = dict(entry.get("keywords") or {})
    engine.apply_labels(sample, entry.get("labels") or {})
    sample.quality = entry.get("quality")
    for g in entry["gates"]:
        sample.gates[g["id"]] = Gate.model_validate(g)
    comp = entry.get("compensation")
    detectors = (comp or {}).get("detectors")
    if detectors and all(engine.has_channel(sample, d) for d in detectors):
        # saved with its detectors: the matrix is theirs, in their order (also for a file without $SPILLOVER)
        sample.comp = {"detectors": list(detectors), "matrix": [list(r) for r in comp["matrix"]]}
        sample._display.clear()
        engine.set_compensation(sample.id, enabled=comp["enabled"], matrix=comp["matrix"])
    elif sample.comp is not None:
        if comp is None:  # version 1 workspaces were gated on uncompensated data
            engine.set_compensation(sample.id, enabled=False)
        else:  # saved before the detectors were stored: taken in the order of the file's matrix
            if _order_suspect(sample, comp["matrix"]):
                engine.comp_suspect.append(sample.name)
            engine.set_compensation(sample.id, enabled=comp["enabled"], matrix=comp["matrix"])
    return True


def relink(engine: Engine, folder: str | os.PathLike) -> tuple[list[str], list[str]]:
    """FlowJo's "Search for FCS files": look in `folder` and the folders below it for the data files that were not
    found when the workspace was opened, by file name. Returns (names found, paths still missing)."""
    names: dict[str, Path] = {}
    for root, _dirs, files in os.walk(folder):
        for f in files:
            names.setdefault(f, Path(root) / f)
    found, left = [], []
    for entry in getattr(engine, "unresolved", []):
        # a path saved on Windows keeps its backslashes
        name = entry["path"].replace("\\", "/").rsplit("/", 1)[-1]
        fcs = names.get(name)
        if entry["id"] not in engine.samples and fcs is not None and _restore(engine, entry, fcs):
            found.append(name)
        else:
            left.append(entry)
    engine.unresolved = left
    return found, [e["path"] for e in left]


def clear(engine: Engine) -> None:
    """Close the workspace: no samples, groups, transforms or saved table / layout. Files on disk are untouched."""
    engine.samples.clear()
    engine.unsaved_results.clear()
    engine.transforms.clear()
    engine.unmixing = None
    engine.synced = set()
    engine.groups = {}
    engine.comp_wizard = None
    engine.cofactors = {}
    engine.table_defs = []
    engine.calibrations = []
    engine.layouts = []
    engine.maps = []
    engine.unresolved = []


def load(engine: Engine, path: str | os.PathLike) -> list[str]:
    """Replace the engine state with the workspace. Returns FCS paths that could not be found."""
    path = Path(path)
    doc = json.loads(path.read_text())
    if doc.get("format") != "cytowb-workspace":
        raise ValueError("not a IrisFlow workspace file")
    if doc.get("version", 0) > FORMAT_VERSION:
        raise ValueError("workspace was saved by a newer version")
    base = path.parent.resolve()
    engine.samples.clear()
    engine.unsaved_results.clear()
    engine.transforms.clear()
    engine.unmixing = None
    engine.synced = set()
    engine.data_changed = []  # samples whose data file is not the one the workspace was saved with (see fingerprint)
    engine.comp_suspect = []  # samples whose saved matrix looks to be in another detector order (see _order_suspect)
    engine.groups = {g["name"]: {k: v for k, v in g.items() if k != "name"} for g in doc.get("groups") or [] if g.get("name") and g["name"] != ALL_SAMPLES}
    engine.comp_wizard = None
    engine.cofactors = dict(doc.get("cofactors") or {})
    engine.table_defs = list(doc.get("tables") or ([doc["table"]] if doc.get("table") else []))  # one table only in older files
    engine.calibrations = list(doc.get("calibrations") or [])
    # one layout only in files written before several layouts existed
    engine.layouts = list(doc.get("layouts") or ([doc["layout"]] if doc.get("layout") else []))
    engine.maps = list(doc.get("maps") or [])
    missing = []
    engine.unresolved = []
    for entry in doc["samples"]:
        fcs = _locate(entry, base)
        if fcs is None or not _restore(engine, entry, fcs):
            missing.append(entry["path"])
            engine.unresolved.append(entry)
    engine.unify_lineages()  # workspaces saved after an import that kept each sample's populations apart
    # workspaces saved before the per-group setting existed always mirrored edits: keep them that way
    engine.synced = set(doc["synced"]) if "synced" in doc else set(engine.groups)
    wiz = doc.get("comp_wizard")
    if wiz and all(c["sample_id"] in engine.samples for c in wiz["controls"]) and (wiz.get("unstained_id") is None or wiz["unstained_id"] in engine.samples):
        engine.comp_wizard = wiz
    if doc.get("unmixing"):
        engine.set_unmixing(doc["unmixing"])
    for name, spec in doc["transforms"].items():
        engine.set_transform(name, TransformSpec.model_validate(spec))
    return missing
