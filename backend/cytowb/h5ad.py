"""Export of a sample (or one population) as an AnnData file (.h5ad), laid out like SCALA's export of its
cytometry data (seurat2ann: X = the "data" layer, raw.X = the "counts" layer):

    X        transformed values: arcsinh(x / cofactor), log(1 + x) or unchanged, per parameter, as chosen in
             the guided preparation (or its defaults when nothing was chosen)
    raw.X    the linear values the app works with (compensated / unmixed where that is enabled)
    var      parameter name (index), marker label, class, transform, cofactor
    obs      cluster numbers and other parameters this app added (categorical), SampleID with the name of the
             source sample, one boolean column per gate, the Batch / Condition keywords, other user keywords
    obsm     X_umap, X_tsne
    uns      what was exported, with which settings

Scaled values (robust z-scores) are not stored, as in SCALA: they depend on the chosen features and are cheap
to recompute. Written by the anndata library.
"""

from __future__ import annotations

import json
import os
import tempfile

import numpy as np

from . import derive, guided
from .engine import Engine
from .lang import tr as _tr  # `tr` is a local name below (the transformed values)

EMBEDDINGS = {"X_umap": ("UMAP_1", "UMAP_2"), "X_tsne": ("tSNE_1", "tSNE_2"), "X_pacmap": ("PaCMAP_1", "PaCMAP_2"), "X_optsne": ("optSNE_1", "optSNE_2"),
              "X_embedsom": ("EmbedSOM_1", "EmbedSOM_2")}


def default_rows(engine: Engine, sample) -> list[dict]:
    """The preparation a fresh guided analysis starts from: SCALA's classes, the recommended cofactor, and
    the transform its distribution analysis suggests (e.g. arcsinh instead of log where values are negative)."""
    rows = guided.classify(engine, sample, guided.COFACTORS[guided.instrument(engine, sample)])
    if guided.scale_type(engine, sample) == "scale":  # FlowJo scale values are already transformed
        return [{**r, "transform": "none"} for r in rows if r["include"]]
    return [{**r, "transform": r.get("suggestion") or r["transform"]} for r in guided.analyze(engine, sample, rows) if r["include"]]


def build(engine: Engine, sample_id: str, rows: list[dict] | None = None, gate_id: str | None = None):
    import anndata
    import pandas as pd

    sample = engine.samples[sample_id]
    rows = [r for r in (rows or default_rows(engine, sample)) if r.get("include", True)]
    if not rows:
        raise ValueError(_tr("書き出す項目がありません", "There is nothing to export"))
    m = engine.mask(sample, gate_id)
    keep = np.flatnonzero(m) if m is not None else np.arange(sample.data.n_events)
    if keep.size == 0:
        raise ValueError(_tr("この集団にはイベントがありません", "This population has no events"))
    lin, tr = [], []
    for r in rows:
        if not engine.has_channel(sample, r["name"]):
            raise ValueError(_tr(f"パラメータ {r['name']} がありません", f"Parameter {r['name']} not found"))
        v = np.asarray(engine.values(sample, r["name"]), dtype=np.float64)[keep]
        lin.append(v)
        tr.append(guided.transform(v, r["transform"], float(r.get("cofactor") or guided.COFACTOR), r["name"]))
    labels = {c.name: c.label for c in sample.data.channels}
    var = pd.DataFrame({
        "marker": [labels.get(r["name"], "") or r.get("label", "") for r in rows],
        "category": [r["category"] for r in rows],
        "transform": [r["transform"] for r in rows],
        "cofactor": [float(r["cofactor"]) if r["transform"] == "arcsinh" else np.nan for r in rows],
    }, index=pd.Index([r["name"] for r in rows], name="parameter"))

    obs = pd.DataFrame(index=pd.Index([f"cell_{i}" for i in keep], name="cell"))
    added = [n for n in json.loads(sample.keywords.get(derive.ADDED_KEY, "[]")) if engine.has_channel(sample, n)]
    in_obsm = {n for pair in EMBEDDINGS.values() for n in pair}
    used = {r["name"] for r in rows}
    for name in added:
        if name in in_obsm or name in used:
            continue
        v = np.asarray(engine.values(sample, name), dtype=np.float64)[keep]
        whole = np.all(np.isfinite(v)) and np.all(v == np.rint(v)) and np.unique(v).size <= 200
        obs[name] = pd.Categorical(np.rint(v).astype(int).astype(str), categories=[str(k) for k in sorted(set(np.rint(v).astype(int)))]) if whole else v
    srcs = {s["id"]: s for s in derive.sources(sample)}
    per_cell_keywords: dict[str, list[str]] = {}
    if srcs and engine.has_channel(sample, derive.SAMPLE_ID):
        ids = np.rint(np.asarray(engine.values(sample, derive.SAMPLE_ID), dtype=np.float64)[keep]).astype(int)
        obs["sample"] = pd.Categorical([srcs[i]["name"] if i in srcs else str(i) for i in ids])
        by_name = {s.name: s for s in engine.samples.values()}
        keys = sorted({k for s in srcs.values() if s["name"] in by_name for k in by_name[s["name"]].user_keywords})
        for k in keys:  # keywords typed in for the source samples (Batch, Condition ...), per cell
            per_cell_keywords[k] = [by_name[srcs[i]["name"]].user_keywords.get(k, "") if i in srcs and srcs[i]["name"] in by_name else "" for i in ids]
    else:
        obs["sample"] = pd.Categorical([sample.name] * keep.size)
        for k, v in sample.user_keywords.items():
            per_cell_keywords[k] = [v] * keep.size
    for k, v in per_cell_keywords.items():
        if k not in obs.columns:
            obs[k] = pd.Categorical(v)
    names = {}
    for g in sample.gates.values():
        gm = engine.mask(sample, g.id)
        if gm is None:
            continue
        col = f"gate_{g.name}"
        names[col] = names.get(col, 0) + 1
        obs[col if names[col] == 1 else f"{col}_{names[col]}"] = np.asarray(gm, dtype=bool)[keep]

    adata = anndata.AnnData(X=np.column_stack(tr).astype(np.float32), obs=obs, var=var)
    raw = anndata.AnnData(X=np.column_stack(lin).astype(np.float32), obs=obs[[]].copy(), var=var[["marker"]].copy())
    adata.raw = raw
    for key, (a, b) in EMBEDDINGS.items():
        if engine.has_channel(sample, a) and engine.has_channel(sample, b):
            adata.obsm[key] = np.column_stack([np.asarray(engine.values(sample, c), dtype=np.float64)[keep] for c in (a, b)]).astype(np.float32)
    adata.uns["irisflow"] = {
        "sample": sample.name, "population": sample.gates[gate_id].name if gate_id else "all events",
        "n_events": int(keep.size), "X": "transformed values (see var: transform, cofactor)",
        "raw": "linear values as used in the app (compensated / unmixed where enabled)",
        "compensation": "on" if (sample.comp is not None and sample.comp_enabled) else "off",
        "normalized": sample.keywords.get("CYTOWB_NORMALIZED", ""),
    }
    return adata


def export(engine: Engine, sample_id: str, rows: list[dict] | None = None, gate_id: str | None = None) -> bytes:
    adata = build(engine, sample_id, rows, gate_id)
    fd, path = tempfile.mkstemp(suffix=".h5ad", prefix="cytowb_")
    os.close(fd)
    try:
        adata.write_h5ad(path, compression="gzip")
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)
