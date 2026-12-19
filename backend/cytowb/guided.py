"""Guided preparation of high-dimensional data for dimensionality reduction and clustering.

This follows the cytometry workflow of SCALA (server.R, "CYTOMETRY": cyto_auto_classify, cyto_dist_classify,
cytoSelectTopVar, cytoRunScale, cytoRunPCA) step by step, with the same rules and defaults:

  1. classify()  parameter class, transform and whether it is used, from the parameter name
  2. analyze()   distribution of each used parameter: skewness, range, quality flags, a transform suggestion,
                 and a dip test for multimodality on the transformed values
  3. select()    choice of the features: by class, or the top N by dip statistic / CV / MAD / variance
  4. prepare()   transform -> scaling (robust z-score by median and MAD, clipped at |z| = 5; optional block
                 weighting) -> optional PCA; the result is the input matrix of UMAP / t-SNE / FlowSOM / PhenoGraph

The statistics are library calls, not written here: scipy.stats.skew (bias=False = the G1 of e1071 type 2),
diptest (Hartigan & Hartigan 1985, the same C routine as R's diptest), scipy.stats.median_abs_deviation
(scale="normal" = R's mad), scipy.stats.iqr, scikit-learn PCA (centred; the scores are U * d as in
Seurat's RunPCA. SCALA centres the scaled matrix before RunPCA for the same reason, decided 2026-11-18).
Random subsamples (dip test: 5000 events) come from numpy, so individual numbers differ slightly from SCALA.
"""

from __future__ import annotations

import json
import re

import numpy as np

from .engine import AF_INDEX, AF_NAME, Engine, Sample, unmixed_base
from .lang import tr

COFACTOR = 150.0  # SCALA: flow cytometry 150, mass cytometry 5
# arcsinh cofactor by kind of instrument, as recommended by cyCombine (Pedersen et al. 2022, Nat Commun 13:1698,
# Methods: "recommended cofactors are 5 for CyTOF, 150 for flow cytometry, and 6000 for spectral flow cytometry")
COFACTORS = {"mass": 5.0, "conventional": 150.0, "spectral": 6000.0}
_SPECTRAL_CYT = re.compile(r"aurora|northern\s*lights|id7000|sp6800|sa3800|xenith|discover|spectral|bigfoot", re.I)
_MASS_CYT = re.compile(r"cytof|helios|\bxt\b|dvs", re.I)
_MASS_NAME = re.compile(r"^(?:[A-Z][a-z]?\d{2,3}|\d{2,3}[A-Z][a-z]?)Di$")
DIP_N = 5000
CATEGORIES = ["fluorescence", "scatter", "morphology_intensity", "morphology_bounded", "morphology_moment",
              "morphology_position", "morphology_delta", "morphology_diffusivity", "autofluorescence", "raw_spectrum",
              "other", "exclude"]
PRESETS = {
    "fluor": ["fluorescence"],
    "morph_core": ["morphology_bounded", "morphology_moment", "morphology_intensity", "morphology_diffusivity"],
    "morph_scatter": ["morphology_bounded", "morphology_moment", "morphology_intensity", "morphology_diffusivity", "scatter"],
}
_META = {"Saturated", "Time", "Sorted", "Row", "Column", "Protocol", "EventLabel", "Gates", "IndexSort", "PhaseOffset",
         "PlateLocationX", "PlateLocationY", "DropId", "SpectralEventWidth", "EventWidthInDrops", "MergedTriggerCount",
         "WaveformPresent"}


def _row(name: str, category: str, transform: str = "none", include: bool = True, cofactor: float = COFACTOR) -> dict:
    return {"name": name, "category": category, "transform": transform, "cofactor": cofactor, "include": include}


def classify_name(p: str, cofactor: float = COFACTOR) -> dict:
    """SCALA's cyto_auto_classify for one parameter name."""
    if re.search(r"-[HWT]$", p):
        return _row(p, "exclude", include=False)
    if p in _META or re.match(r"^Regions\d", p) or p.startswith("EventNumber") or p.startswith("SaturatedChannels"):
        return _row(p, "exclude", include=False)
    if re.match(r"^(UV|V|B|YG|R|ImgB)\d+\s*\(", p) and p.endswith("-A"):
        return _row(p, "raw_spectrum", include=False)
    if re.match(r"^\d{3}CH\d+-A$", p):  # raw detector of a Sony spectral analyzer ("405CH12-A")
        return _row(p, "raw_spectrum", include=False)
    if p == "FSC-A" or re.match(r"^(SSC|BSC|LightLoss)\b.*-A$", p):
        return _row(p, "scatter", "log")
    if re.match(r"^Autofluorescence\b.*-A$", p):
        return _row(p, "autofluorescence", "arcsinh", include=False, cofactor=cofactor)
    if p.endswith("-A"):
        return _row(p, "fluorescence", "arcsinh", cofactor=cofactor)
    if p.startswith("Eccentricity") or p.startswith("Correlation"):
        return _row(p, "morphology_bounded")
    if re.match(r"^Size\s*\(", p) or p.startswith("Max Intensity") or p.startswith("Total Intensity"):
        return _row(p, "morphology_intensity", "log")
    if re.match(r"^(Long Axis Moment|Short Axis Moment|Radial Moment)", p):
        return _row(p, "morphology_moment", "log")
    if p.startswith("Center of Mass"):
        return _row(p, "morphology_position", include=False)  # position on the chip: an acquisition artefact
    if p.startswith("Delta CoM"):
        return _row(p, "morphology_delta")
    if p.startswith("Diffusivity"):
        return _row(p, "morphology_diffusivity", "log")
    return _row(p, "other")


def instrument(engine: Engine, sample: Sample) -> str:
    """"mass", "spectral" or "conventional": which recommended cofactor applies. Spectral = the cytometer name
    ($CYT) says so, the file holds raw spectral detectors or imaging parameters (named as on the FACSDiscover),
    or the sample was unmixed in this app. A guess from names: the user can override it."""
    names = [c.name for c in sample.data.channels]
    cyt = str(sample.keywords.get("$CYT", sample.keywords.get("CYT", "")))
    if _MASS_CYT.search(cyt) or sum(bool(_MASS_NAME.match(n)) for n in names) >= 3:
        return "mass"
    if _SPECTRAL_CYT.search(cyt) or list(engine.unmixed_names(sample)):
        return "spectral"
    cats = [classify_name(n)["category"] for n in names]
    if sum(c == "raw_spectrum" for c in cats) >= 3 or any(c.startswith("morphology") for c in cats):
        return "spectral"
    if sum(c.kind == "detector" for c in sample.data.channels) >= 3:
        return "spectral"
    return "conventional"


def classify(engine: Engine, sample: Sample, cofactor: float = COFACTOR) -> list[dict]:
    """One row per parameter of the sample. SCALA's name rules, with three additions needed because this app also
    opens FCS files of other instruments (each is marked in "note"):
      * parameters added by this app (UMAP, cluster numbers, SampleID ...) are never used;
      * a name the rules do not know is classed by the FCS parameter class (fluorescence / scatter / time);
      * a height-only fluorescence or scatter parameter ("FL1-H" with no "FL1-A") is used like an area parameter.
    """
    added = set(json.loads(sample.keywords.get("CYTOWB_PARAMETERS", "[]")))
    names = [c.name for c in sample.data.channels] + list(engine.unmixed_names(sample)) + [
        n for n in engine.extra_names(sample) if unmixed_base(n) not in (AF_NAME, AF_INDEX)]
    have = set(names)
    kinds = {c.name: c.kind for c in sample.data.channels}
    rows = []
    for name in names:
        base = unmixed_base(name) if name not in kinds else None
        ols = base is not None
        base = base if ols else name
        if name in added:
            row = {**_row(name, "exclude", include=False), "note": tr("このアプリが追加したパラメータ", "Parameter added by this app")}
        elif ols:
            row = {**classify_name(base if base.endswith("-A") else base + "-A", cofactor), "name": name}
        else:
            row = classify_name(name, cofactor)
            kind = kinds.get(name, "other")
            m = re.match(r"^(.*)-H$", name)
            if m and (m.group(1) + "-A") not in have and kind in ("fluoro", "scatter"):
                row = {**classify_name(m.group(1) + "-A", cofactor), "name": name, "note": tr("面積(-A)が無いので高さ(-H)を使用", "No area (-A) parameter, so the height (-H) is used")}
            elif row["category"] == "other" and kind == "fluoro":
                row = {**_row(name, "fluorescence", "arcsinh", cofactor=cofactor), "note": tr("FCS の種類から蛍光と判定", "Classed as fluorescence from the FCS parameter type")}
            elif row["category"] == "other" and kind == "scatter":
                row = {**_row(name, "scatter", "log"), "note": tr("FCS の種類から散乱光と判定", "Classed as scatter from the FCS parameter type")}
            elif row["category"] == "other" and kind == "time":
                row = _row(name, "exclude", include=False)
        row["label"] = next((c.label for c in sample.data.channels if c.name == base), "")
        rows.append(row)
    return rows


def scale_type(engine: Engine, sample: Sample) -> str:
    """SCALA's cyto_detect_scale_type: "channel" (linear channel values) or "scale" (a CSV of FlowJo scale values,
    already transformed for display: transforming it again would be wrong). Only a CSV can hold scale values."""
    if not sample.data.path.lower().endswith(".csv"):
        return "channel"
    names = [c.name for c in sample.data.channels]
    fsc = float(np.max(engine.values(sample, "FSC-A"))) if "FSC-A" in names else None
    if fsc is not None and fsc > 300000:
        return "channel"
    fluor = [n for n in names if n.endswith("-A") and not re.match(r"^(FSC|SSC|LightLoss|Autofluorescence|UV|V|B|YG|R|ImgB)\d", n)]
    if fluor:
        lo = min(float(np.min(engine.values(sample, n))) for n in fluor)
        hi = max(float(np.max(engine.values(sample, n))) for n in fluor)
        if lo < -1000 or hi > 300000:
            return "channel"
    if fsc is not None and fsc <= 262144:
        return "scale"
    if fluor and hi <= 262144:
        return "scale"
    return "channel"


def transform(x: np.ndarray, method: str, cofactor: float, name: str = "") -> np.ndarray:
    if method == "arcsinh":
        if not cofactor > 0:
            raise ValueError(tr(f"{name}: cofactor は正の数で指定してください", f"{name}: the cofactor must be a positive number"))
        return np.arcsinh(x / cofactor)
    if method == "log":
        if np.any(x <= -1):
            raise ValueError(tr(f"{name}: −1 以下の値があるので log(log1p)は使えません。arcsinh にしてください(「分布を調べる」→「提案を適用」で切り替わります)",
                                f"{name}: there are values of −1 or less, so log (log1p) cannot be used. Use arcsinh (\"Examine distributions\" → \"Apply suggestions\" switches to it)"))
        return np.log1p(x)
    if method != "none":
        raise ValueError(f"unknown transform: {method}")
    return x


def _values(engine: Engine, sample: Sample, name: str) -> np.ndarray:
    if not engine.has_channel(sample, name):
        raise ValueError(tr(f"パラメータ {name} がありません", f"Parameter {name} does not exist"))
    return np.asarray(engine.values(sample, name), dtype=np.float64)


def _dip_sample(x: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    return rng.choice(x, DIP_N, replace=False) if x.size > DIP_N else x


def analyze(engine: Engine, sample: Sample, rows: list[dict], seed: int = 0) -> list[dict]:
    """SCALA's cyto_dist_classify: adds skewness, has_negative, range, quality flags, a suggested transform and
    the dip test (on the values after the suggested transform) to every used row."""
    import diptest
    from scipy import stats

    rng = np.random.default_rng(seed)
    out = []
    for row in rows:
        row = {**row, "suggestion": row["transform"], "skewness": None, "has_negative": None, "range": None,
               "dip": None, "dip_p": None, "flags": []}
        out.append(row)
        if not row["include"]:
            continue
        x = _values(engine, sample, row["name"])
        x = x[np.isfinite(x)]
        if x.size < 10:
            continue
        lo, hi, med = float(x.min()), float(x.max()), float(np.median(x))
        skew = float(stats.skew(x, bias=False)) if hi > lo else None
        neg = lo < 0
        row.update(skewness=skew, has_negative=neg, range=[lo, hi])
        span = hi - lo
        flags = []
        if span > 0:
            if np.mean(x >= hi - span * 0.01) > 0.05:
                flags.append("saturated")
            if np.mean(x >= hi * (1 - 1e-6)) > 0.01:
                flags.append("edge_spike")
        if lo >= 0 and np.mean(x == 0) > 0.05:
            flags.append("zero_spike")
        if med > 0 and span / med < 0.1:
            flags.append("low_dynamic_range")
        row["flags"] = flags
        cat = row["category"]
        if cat == "fluorescence":
            sug = "arcsinh"
        elif cat == "scatter":
            sug = "arcsinh" if neg else "log"
        elif cat == "morphology_position":
            sug = "none"
        elif lo >= -1.05 and hi <= 1.05:
            sug = "none"
        elif neg:
            sug = "arcsinh"
        elif skew is not None and abs(skew) > 0.5:
            sug = "log"
        else:
            sug = "none"
        row["suggestion"] = sug
        if span > 0:
            # SCALA leaves a "log" suggestion untransformed here when there are negative values; that cannot happen,
            # because negative values always lead to the arcsinh suggestion above
            dip, p = diptest.diptest(_dip_sample(transform(x, sug, float(row["cofactor"]), row["name"]), rng))
            row.update(dip=float(dip), dip_p=float(p))
    return out


def _transformed(engine: Engine, sample: Sample, row: dict) -> np.ndarray:
    return transform(_values(engine, sample, row["name"]), row["transform"], float(row["cofactor"]), row["name"])


def select(engine: Engine, sample: Sample, rows: list[dict], metric: str = "dip", n: int = 20, balance: bool = True,
           skip_flagged: bool = True, seed: int = 0) -> dict:
    """SCALA's cytoSelectTopVar: score every used parameter on its transformed values and pick the top N.
    balance: every fluorescence marker, then up to 3 scatter parameters, then morphology, then the rest."""
    import diptest
    from scipy import stats

    rng = np.random.default_rng(seed)
    used = [r for r in rows if r["include"]]
    scores = {}
    for row in used:
        x = _transformed(engine, sample, row)
        x = x[np.isfinite(x)]
        if metric == "dip":
            scores[row["name"]] = float(diptest.dipstat(_dip_sample(x, rng))) if x.size >= 10 and x.max() > x.min() else 0.0
        elif metric == "cv":
            mean = abs(float(np.mean(x)))
            scores[row["name"]] = float(np.std(x, ddof=1)) / mean if mean > 1e-10 else 0.0
        elif metric == "mad":
            scores[row["name"]] = float(stats.median_abs_deviation(x, scale="normal"))
        elif metric == "var":
            scores[row["name"]] = float(np.var(x, ddof=1))
        else:
            raise ValueError(f"unknown metric: {metric}")
    flagged = [r["name"] for r in used if skip_flagged and r.get("flags")]
    pool = [r for r in used if r["name"] not in flagged]
    top_n = min(int(n), len(pool))
    rank = lambda names: sorted(names, key=lambda k: -scores[k])  # noqa: E731
    if balance:
        cat = {r["name"]: r["category"] for r in pool}
        markers = [k for k in cat if cat[k] == "fluorescence"]
        scatter = [k for k in cat if cat[k] == "scatter"]
        morph = [k for k in cat if cat[k].startswith("morphology")]
        other = [k for k in cat if k not in markers and k not in scatter and k not in morph]
        picked = list(markers)
        picked += rank(scatter)[: min(3, len(scatter), max(0, top_n - len(markers)))]
        picked += rank(morph)[: max(0, top_n - len(picked))]
        picked += rank(other)[: max(0, top_n - len(picked))]
    else:
        picked = rank([r["name"] for r in pool])[:top_n]
    return {"selected": picked, "scores": scores, "flagged": flagged}


def block_of(category: str) -> str:
    return ("marker" if category == "fluorescence" else "scatter" if category == "scatter"
            else "morphology" if category.startswith("morphology") else "other")


def prepare(engine: Engine, sample: Sample, prep: dict) -> tuple[np.ndarray, dict]:
    """(n_events, n_features or n_PCs) input matrix from a preparation:
    {"rows": [{"name", "category", "transform", "cofactor"}], "scale": "robust_mad" | "robust_iqr" | "standard",
     "clip": 5, "block": false, "pca": 0, "harmony": None | "sample" | "<keyword>"}
    harmony (needs PCA and a merged sample): the PCA scores are integrated with Harmony, the batch of a cell
    being its source sample ("sample") or the value of that keyword of its source sample."""
    from scipy import stats

    rows = prep.get("rows") or []
    if not rows:
        raise ValueError(tr("パラメータを 1 つ以上選んでください", "Choose at least one parameter"))
    method, clip = prep.get("scale", "robust_mad"), float(prep.get("clip", 5))
    if not clip > 0:
        raise ValueError(tr("クリップの値は正の数で指定してください", "The clip value must be a positive number"))
    cols, flat = [], []
    # "frozen": the centre and scale of every row from an earlier preparation (a trained FlowSOM map applied to
    # another sample must see values on the scale the map was trained on, not rescaled per sample)
    frozen = prep.get("frozen")
    centres, scales = [], []
    for k, row in enumerate(rows):
        x = _transformed(engine, sample, row)
        if not np.all(np.isfinite(x)):
            raise ValueError(tr(f"{row['name']}: 変換後に数値でない値があります", f"{row['name']}: there are non-numeric values after the transform"))
        if method == "standard":  # Seurat ScaleData: mean / SD, clipped only at the top (scale.max)
            centre, scale = float(np.mean(x)), float(np.std(x, ddof=1))
        elif method == "robust_mad":
            centre, scale = float(np.median(x)), float(stats.median_abs_deviation(x, scale="normal"))
        elif method == "robust_iqr":
            centre, scale = float(np.median(x)), float(stats.iqr(x))
        else:
            raise ValueError(f"unknown scaling: {method}")
        if not np.isfinite(scale) or scale == 0:
            scale = 1.0
            flat.append(row["name"])
        if frozen:
            centre, scale = float(frozen["centres"][k]), float(frozen["scales"][k])
        centres.append(centre)
        scales.append(scale)
        z = (x - centre) / scale
        cols.append(np.minimum(z, clip) if method == "standard" else np.clip(z, -clip, clip))
    m = np.column_stack(cols)
    info = {"features": [r["name"] for r in rows], "scale": method, "clip": clip, "flat": flat, "blocks": None, "pca": None,
            "centres": centres, "scales": scales}
    if prep.get("block"):
        blocks = [block_of(r["category"]) for r in rows]
        sizes = {b: blocks.count(b) for b in dict.fromkeys(blocks)}
        m = m / np.sqrt([sizes[b] for b in blocks])
        info["blocks"] = sizes
    n_pcs = int(prep.get("pca") or 0)
    if n_pcs:
        from sklearn.decomposition import PCA

        n_pcs = min(n_pcs, len(rows) - 1)
        if n_pcs < 2:
            raise ValueError(tr("PCA には 3 つ以上のパラメータが必要です", "PCA needs 3 or more parameters"))
        # Centred PCA. A robust z-score has median 0 but not mean 0 (and clipping moves the mean further), so
        # the columns are centred here; Seurat's RunPCA alone would not do it. Scores = U * d, as in Seurat.
        pca = PCA(n_components=n_pcs, svd_solver="full")
        m = pca.fit_transform(m)
        stdev = np.sqrt(pca.explained_variance_)  # = d / sqrt(n - 1)
        info["pca"] = {"n": n_pcs, "stdev": [float(v) for v in stdev]}
    info["harmony"] = None
    if prep.get("harmony"):
        from . import rbridge

        if not n_pcs:
            raise ValueError(tr("Harmony は PCA の座標を補正する方法なので、PCA を使う設定にしてください", "Harmony corrects the PCA coordinates, so turn on Use PCA"))
        labels, levels = cell_batches(engine, sample, prep["harmony"])
        res = rbridge.harmony(m, labels, seed=int(prep.get("seed") or 0))
        m = res["embedding"]
        info["harmony"] = {"by": prep["harmony"], "batches": levels, "version": res["version"]}
    return m, info


def cell_batches(engine: Engine, sample: Sample, by: str) -> tuple[list[str], dict[str, int]]:
    """Batch label of every cell of a merged sample: its source sample (by = "sample") or the value of the
    keyword `by` of that source sample (found by name among the open samples). Returns (labels, cells per batch)."""
    from . import derive

    srcs = derive.sources(sample)
    if not srcs or not engine.has_channel(sample, derive.SAMPLE_ID):
        raise ValueError(tr("Harmony は、複数のサンプルをまとめたサンプル(手順 1 で 2 つ以上を選ぶ)に使います", "Harmony is for a sample merged from several samples (choose two or more in step 1)"))
    of = {}
    for src in srcs:
        if by == "sample":
            of[src["id"]] = src["name"]
            continue
        found = [s for s in engine.samples.values() if s.name == src["name"]]
        value = found[0].keywords.get(by, "").strip() if found else ""
        if not value:
            raise ValueError(tr(f"{src['name']}: キーワード {by} がありません(「バッチ補正」のタブでバッチを入力してください)", f"{src['name']}: keyword {by} does not exist (enter the batches in the \"Batch correction\" tab)"))
        of[src["id"]] = value
    ids = np.rint(np.asarray(engine.values(sample, derive.SAMPLE_ID), dtype=np.float64)).astype(np.int64)
    if not set(np.unique(ids).tolist()) <= set(of):
        raise ValueError(tr("SampleID に由来の分からない値があります", "SampleID has values whose source is unknown"))
    labels = [of[int(i)] for i in ids]
    levels: dict[str, int] = {}
    for v in labels:
        levels[v] = levels.get(v, 0) + 1
    if len(levels) < 2:
        raise ValueError(tr("Harmony にはバッチが 2 つ以上必要です", "Harmony needs 2 or more batches"))
    return labels, levels


def distributions(engine: Engine, sample: Sample, prep: dict, bins: int = 60) -> dict:
    """Histogram of every chosen feature after its transform and after the scaling (PCA left out): what the
    reduction and the clustering will see. Per feature: counts over `bins` equal bins between lo and hi, the
    fraction of events sitting at the clip limits, and the transform used."""
    m, info = prepare(engine, sample, {**prep, "pca": 0, "block": False, "harmony": None})
    clip = info["clip"]
    out = []
    for j, row in enumerate(prep["rows"]):
        x = m[:, j]
        lo, hi = float(x.min()), float(x.max())
        if hi <= lo:
            hi = lo + 1.0
        counts, _ = np.histogram(x, bins=bins, range=(lo, hi))
        out.append({"name": row["name"], "transform": row["transform"], "lo": lo, "hi": hi, "counts": counts.tolist(),
                    "clipped": float(np.mean(np.abs(x) >= clip * (1 - 1e-9)))})
    return {"features": out, "scale": info["scale"], "clip": clip, "n_events": int(m.shape[0]), "flat": info["flat"]}
