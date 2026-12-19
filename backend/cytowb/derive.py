"""Concatenation, dimensionality reduction and clustering (FlowJo: "advanced analysis").

Everything here ends in an ordinary FCS file that the app opens like any other sample, so gating, statistics,
tables, layouts and exports work on the new parameters without special cases:

  * concatenate(): the events of several populations in one file, with a SampleID parameter (and optional
    parameters taken from numeric keywords) to separate them again by gating. Optional random downsampling.
  * run(): UMAP / t-SNE / FlowSOM / PhenoGraph on chosen parameters of one sample; the result is written as
    new parameters of that sample (a copy of its file with extra columns).

The algorithms are the published implementations, not rewritten here:
  UMAP       umap-learn (McInnes, Healy, Melville 2018)
  PaCMAP     pacmap (Wang, Huang, Rudin, Shaposhnik 2021), the authors' package with its defaults
  t-SNE      openTSNE (Policar et al. 2024), FFT-accelerated, learning rate n/12 (Belkina et al. 2019)
  opt-SNE    Multicore-opt-SNE (Belkina et al. 2019), the authors' C++ program (tools/install_optsne.sh)
  FlowSOM    flowsom (Van Gassen et al. 2015; Python port by Couckuyt et al. 2024)
  PhenoGraph phenograph (Levine et al. 2015)
Input values are the compensated values on the current axis transform of each parameter (0..1 display scale),
i.e. what is seen on the plots. The libraries are imported on first use; they are optional dependencies.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import numpy as np

from .engine import Engine, Sample
from .fcs import load_fcs
from .lang import tr
from .transforms import default_transform

DERIVED_KEY = "CYTOWB_DERIVED"
ADDED_KEY = "CYTOWB_PARAMETERS"
KINDS_KEY = "CYTOWB_KINDS"
SOURCE_KEY = "CYTOWB_SOURCE"  # keyword: path of the measured file the result was made from, see source_of
SAMPLE_ID = "SampleID"
RUNS_KEY = "CYTOWB_RUNS"  # keyword holding the list of analyses run on the sample: see note_run
TREE_KEY = "SPADE tree"  # keyword holding the tree of the last SPADE run: {"edges", "xy"}
JOBS = min(8, os.cpu_count() or 1)  # all cores of a large shared machine is slower, not faster
METHODS = {
    "umap": {"outputs": ["UMAP_1", "UMAP_2"], "params": {"n_neighbors": 15, "min_dist": 0.5}},
    "tsne": {"outputs": ["tSNE_1", "tSNE_2"], "params": {"perplexity": 30, "n_iter": 1000}},
    # opt-SNE: n_iter is the upper limit (the run stops by itself), end = the authors' stopping constant (run_optsne.py's defaults)
    "optsne": {"outputs": ["optSNE_1", "optSNE_2"], "params": {"perplexity": 30, "n_iter": 1000, "end": 5000}},
    "pacmap": {"outputs": ["PaCMAP_1", "PaCMAP_2"], "params": {"n_neighbors": 10, "MN_ratio": 0.5, "FP_ratio": 2.0}},  # pacmap's defaults
    "flowsom": {"outputs": ["FlowSOM", "FlowSOM_node"], "params": {"n_clusters": 15, "xdim": 10, "ydim": 10}},  # 15: SCALA's default
    "phenograph": {"outputs": ["PhenoGraph"], "params": {"k": 30}},
    "leiden": {"outputs": ["Leiden"], "params": {"n_neighbors": 15, "resolution": 1.0}},  # scanpy's defaults
    "flowmeans": {"outputs": ["flowMeans"], "params": {"n_clusters": 0}},  # R (rbridge.flowmeans); 0 = chosen by flowMeans
    "spade": {"outputs": ["SPADE"], "params": {"n_clusters": 200, "downsample_pct": 10}},  # R (rbridge.spade); SPADE.driver's defaults
}


# What the long computation is doing, for the progress display (read without the engine lock by /api/progress).
# fraction is None where the library gives no way to know how far it is.
PROGRESS: dict = {}


def progress_state() -> dict:
    """The progress record of the running computation: per session in multi-user server mode."""
    from . import session

    sess = session.current()
    return sess.progress if sess is not None else PROGRESS


def progress(stage: str | None, fraction: float | None = None) -> None:
    import time

    state = progress_state()
    if stage is None:
        state.clear()
        return
    state.update(stage=stage, fraction=fraction, started=state.get("started") or time.time())


class _TqdmSink:
    """File-like target for a library's tqdm bar: turns its "NN%" text into a progress fraction."""

    def __init__(self, stage: str):
        self.stage = stage

    def write(self, text: str) -> int:
        import re

        found = re.findall(r"(\d+)%", text)
        if found:
            progress(self.stage, int(found[-1]) / 100.0)
        return len(text)

    def flush(self) -> None:
        pass


def _write(path: Path, events: np.ndarray, names: list[str], labels: list[str], ranges: list[float], meta: dict,
           added: list[str], channels: list | None = None) -> None:
    """events: (n_events, n_channels). Written through a temporary file so a failure leaves nothing half-made.
    `channels`: the source's Channel objects; their class and display hint are stored (KINDS_KEY) because they
    come from instrument keywords, or from a CSV's column names, that the new file does not carry."""
    import flowio

    path.parent.mkdir(parents=True, exist_ok=True)
    md = {DERIVED_KEY: "1", ADDED_KEY: json.dumps(added), **meta}  # `added`: shown on a linear axis, not as fluorescence
    if channels:
        kept = {c.name: [c.kind, c.display, c.hi] for c in channels if c.name in names and c.name not in added}
        md[KINDS_KEY] = json.dumps(kept)
    for i, r in enumerate(ranges):
        md[f"p{i + 1}r"] = repr(float(r))
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        with open(tmp, "wb") as fh:
            flowio.create_fcs(fh, np.ascontiguousarray(events, dtype=np.float32).flatten(), names, opt_channel_names=labels, metadata_dict=md)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)  # e.g. the disk is full


def _spill_meta(sample: Sample) -> dict:
    if not sample.comp:
        return {}
    det, m = sample.comp["detectors"], sample.comp["matrix"]
    return {"SPILLOVER": ",".join([str(len(det)), *det, *(repr(float(v)) for row in m for v in row)])}


def _free_path(folder: Path, stem: str) -> Path:
    stem = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in stem)
    path, n = folder / f"{stem}.fcs", 1
    while path.exists():
        n += 1
        path = folder / f"{stem}_{n}.fcs"
    return path


def results_root() -> Path:
    """The folder of all result files (concatenated samples, samples with added parameters, normalised samples).
    Never the folder of the source data, which is often a shared network drive: the user's own folder in the
    multi-user server mode, else CYTOWB_DERIVED_DIR or ~/Irisflow/derived."""
    from . import session

    sess = session.current()
    if sess is not None:
        return sess.root / "derived"
    return Path(os.path.expanduser(os.environ.get("CYTOWB_DERIVED_DIR") or "~/Irisflow/derived"))


def default_folder(sample: Sample) -> Path:
    """Where a result made from this sample goes: one sub-folder per source folder, named after it, so that the
    results of several experiments stay apart (no sub-folders in the multi-user mode)."""
    from . import session

    src, root = Path(sample.data.path), results_root()
    if src.resolve().is_relative_to(root.resolve()):  # made from a result: kept with it
        return src.parent
    return root if session.current() is not None else root / (src.parent.resolve().name or "data")


def source_of(sample: Sample) -> str:
    """The measured file a result was made from, as a JSON string: kept in the result, which is not in the folder
    of the data. (Not the bare path: a value that starts with "/", the delimiter FlowIO writes, breaks the file.)"""
    return sample.keywords.get(SOURCE_KEY) or json.dumps(str(Path(sample.data.path).resolve()), ensure_ascii=False)


def concatenate(engine: Engine, items: list[dict], name: str = "concatenated", folder: str | None = None,
                max_per_sample: int | None = None, seed: int = 0, keywords: list[str] | None = None) -> Path:
    """items: [{"sample_id", "gate_id" or None}]. Values are written as stored in the source files
    (uncompensated) and the current compensation matrix is carried in $SPILLOVER, so the new file is
    compensated like its sources. All sources must have the same measured parameters (in any order) and the
    same matrix. Parameters this app added to a source (UMAP, cluster numbers, SampleID ...) are left out:
    they belong to an earlier analysis of that sample alone and the other sources do not have them."""
    if not items:
        raise ValueError(tr("連結する集団がありません", "There are no populations to concatenate"))
    samples = [engine.samples[it["sample_id"]] for it in items]
    first = samples[0]

    def measured(s: Sample) -> list:
        added = set(json.loads(s.keywords.get(ADDED_KEY, "[]")))
        return [c for c in s.data.channels if c.name not in added]

    channels = measured(first)
    names = [c.name for c in channels]
    columns = {first.id: [first.data.channel_index(n) for n in names]}
    for s in samples[1:]:
        own = {c.name for c in measured(s)}
        if own != set(names):
            diff = sorted(own ^ set(names))
            raise ValueError(tr(f"{s.name}: 測定した項目が {first.name} と違うため連結できません(片方にしかない項目: "
                                f"{', '.join(diff[:6])}{' ほか' if len(diff) > 6 else ''})",
                                f"{s.name}: cannot be concatenated, its measured parameters differ from those of {first.name} "
                                f"(parameters in only one of them: {', '.join(diff[:6])}{' and others' if len(diff) > 6 else ''})"))
        columns[s.id] = [s.data.channel_index(n) for n in names]
        a, b = first.comp, s.comp
        if (a is None) != (b is None) or (a and (a["detectors"] != b["detectors"] or not np.allclose(a["matrix"], b["matrix"]))):
            raise ValueError(tr(f"{s.name}: 補正行列が {first.name} と違うため連結できません", f"{s.name}: cannot be concatenated, its compensation matrix differs from that of {first.name}"))
    keywords = keywords or []
    for key in (SAMPLE_ID, *keywords):
        if key in names:
            raise ValueError(tr(f"パラメータ {key} は既にあります", f"Parameter {key} already exists"))
    kw_values = []
    for s in samples:
        row = []
        for key in keywords:
            try:
                row.append(float(s.keywords[key]))
            except (KeyError, ValueError):
                raise ValueError(tr(f"{s.name}: キーワード {key} が数値ではありません", f"{s.name}: keyword {key} is not a number"))
        kw_values.append(row)
    rng = np.random.default_rng(seed)
    parts, meta = [], {}
    for k, (it, s) in enumerate(zip(items, samples), start=1):
        m = engine.mask(s, it.get("gate_id"))
        rows = np.flatnonzero(m) if m is not None else np.arange(s.data.n_events)
        if max_per_sample and rows.size > max_per_sample:
            rows = np.sort(rng.choice(rows, size=max_per_sample, replace=False))
        ev = np.asarray(s.data.events, dtype=np.float32)[columns[s.id]][:, rows].T
        extra = np.column_stack([np.full(rows.size, k, dtype=np.float32),
                                 *(np.full(rows.size, v, dtype=np.float32) for v in kw_values[k - 1])])
        parts.append(np.hstack([ev, extra]))
        pop = s.gates[it["gate_id"]].name if it.get("gate_id") else "all"
        meta[f"CYTOWB_SRC_{k}"] = f"{s.name} // {pop} // {rows.size}"  # not "|": that is the FCS delimiter
        meta[f"{SOURCE_KEY}_{k}"] = source_of(s)
    events = np.vstack(parts)
    if events.shape[0] == 0:
        raise ValueError(tr("連結する集団にイベントがありません", "The populations to concatenate have no events"))
    ranges = [c.range for c in channels] + [len(items) + 1.0]
    ranges += [max(1.0, float(np.max(np.abs([r[j] for r in kw_values]))) * 1.1) for j in range(len(keywords))]
    labels = [c.label for c in channels] + [""] * (1 + len(keywords))
    out = _free_path(Path(folder) if folder else default_folder(first), name)
    _write(out, events, [*names, SAMPLE_ID, *keywords], labels, ranges, {**meta, **_spill_meta(first), "FIL": out.name},
           [SAMPLE_ID, *keywords], channels=first.data.channels)
    engine.unsaved_results.add(str(out))
    return out


def sources(sample: Sample) -> list[dict]:
    """What SampleID means in a concatenated file."""
    out = []
    for key, value in sample.keywords.items():
        if key.startswith("CYTOWB_SRC_"):
            parts = [p.strip() for p in value.split(" // ")]
            if len(parts) == 3:
                out.append({"id": int(key.rsplit("_", 1)[1]), "name": parts[0], "population": parts[1], "n": int(parts[2])})
    return sorted(out, key=lambda e: e["id"])


def unusable(engine: Engine, sample: Sample, channels: list[str], mask: np.ndarray | None = None) -> list[dict]:
    """The parameters `matrix` refuses for these events, with the number of events and why: values of 0 or less on a
    log axis, or values that are not numbers."""
    out = []
    for c in channels:
        v = np.asarray(engine.values(sample, c))
        v = v if mask is None else v[mask]
        log = engine.spec(c).kind == "log"
        n = int(np.count_nonzero(~(v > 0) | ~np.isfinite(v) if log else ~np.isfinite(v)))
        if n:
            out.append({"channel": c, "n": n, "of": int(v.size), "log": log})
    return out


def matrix(engine: Engine, sample: Sample, channels: list[str], mask: np.ndarray | None = None) -> np.ndarray:
    """(n_events, n_channels) input of the algorithms: compensated values on the display scale. `mask`: only these
    events (the others are not looked at either: a log axis has no place for values of 0 or less)."""
    if not channels:
        raise ValueError(tr("パラメータを 1 つ以上選んでください", "Choose at least one parameter"))
    for c in channels:
        if not engine.has_channel(sample, c):
            raise ValueError(tr(f"パラメータ {c} がありません", f"Parameter {c} does not exist"))
    x = np.column_stack([np.asarray(engine.display(sample, c), dtype=np.float64) for c in channels])
    if mask is not None:
        x = x[mask]
    bad = np.count_nonzero(~np.isfinite(x), axis=0)
    if bad.any():
        # not moved to the end of the axis: they would pile up there as a population of their own
        on_log = [f"{c} ({n:,} / {x.shape[0]:,})" for c, n in zip(channels, bad) if n and engine.spec(c).kind == "log"]
        other = [f"{c} ({n:,} / {x.shape[0]:,})" for c, n in zip(channels, bad) if n and engine.spec(c).kind != "log"]
        parts = []
        if on_log:
            parts.append(tr(f"log の軸では 0 以下の値を計算に使えません: {', '.join(on_log)}。プロットの軸の「T」で Biex などに変えるか、このパラメータを外してください",
                            f"Values of 0 or less cannot be used on a log axis: {', '.join(on_log)}. Change the axis to Biex or similar with \"T\" at the plot axis, or leave the parameter out"))
        if other:
            parts.append(tr(f"数値でない値があります: {', '.join(other)}。このパラメータを外してください",
                            f"There are non-numeric values: {', '.join(other)}. Leave the parameter out"))
        raise ValueError(tr("。", ". ").join(parts))
    return x


def compute(method: str, x: np.ndarray, params: dict, seed: int = 0, auto_k: int = 0) -> dict[str, np.ndarray]:
    """Run one algorithm; returns {output parameter name: values per event}.
    auto_k (FlowSOM only): > 0 = let the R FlowSOM package choose the number of metaclusters, at most auto_k
    (consensus clustering of the SOM codes for every number up to it, elbow of the within-cluster sum of
    squares); the SOM itself is the one built here. The chosen number is returned under "_k"."""
    if method not in METHODS:
        raise ValueError(f"unknown method: {method}")
    p = {**METHODS[method]["params"], **{k: v for k, v in (params or {}).items() if k in METHODS[method]["params"]}}
    n = x.shape[0]
    if method == "umap":
        import umap

        if n <= int(p["n_neighbors"]):
            raise ValueError(tr("イベントが少なすぎます", "Too few events"))
        progress(tr("UMAP: 近傍を探しています", "UMAP: finding neighbours"))
        emb = umap.UMAP(n_neighbors=int(p["n_neighbors"]), min_dist=float(p["min_dist"]), n_components=2,
                        metric="euclidean", random_state=seed, n_jobs=1,  # a fixed seed needs one thread
                        tqdm_kwds={"disable": False, "file": _TqdmSink(tr("UMAP: 配置を最適化しています", "UMAP: optimising the layout"))}).fit_transform(x)
        return {"UMAP_1": emb[:, 0], "UMAP_2": emb[:, 1]}
    if method == "pacmap":
        import pacmap

        if n <= int(p["n_neighbors"]):
            raise ValueError(tr("イベントが少なすぎます", "Too few events"))
        progress(tr("PaCMAP: 近傍を探して、配置を最適化しています", "PaCMAP: finding neighbours and optimising the layout"))
        # everything else is the package's default (PCA start, 450 iterations, Euclidean distance)
        emb = pacmap.PaCMAP(n_components=2, n_neighbors=int(p["n_neighbors"]), MN_ratio=float(p["MN_ratio"]), FP_ratio=float(p["FP_ratio"]),
                            random_state=seed).fit_transform(np.ascontiguousarray(x, dtype=np.float32))
        return {"PaCMAP_1": emb[:, 0], "PaCMAP_2": emb[:, 1]}
    if method == "tsne":
        from openTSNE import TSNE

        if n <= 3 * float(p["perplexity"]):
            raise ValueError(tr("イベントが少なすぎます(perplexity の 3 倍より多く必要)", "Too few events (more than 3 × the perplexity are needed)"))
        early = 250
        total, done = max(int(p["n_iter"]), early + 1), [0]

        def tick(_iteration, _error, _embedding):  # called every 25 iterations of both phases
            done[0] += 25
            progress(tr("t-SNE: 配置を最適化しています", "t-SNE: optimising the layout"), min(done[0] / total, 1.0))

        progress(tr("t-SNE: 近傍を探しています", "t-SNE: finding neighbours"))
        emb = np.asarray(TSNE(perplexity=float(p["perplexity"]), early_exaggeration_iter=early,
                              n_iter=max(int(p["n_iter"]) - early, 1), metric="euclidean", random_state=seed, n_jobs=JOBS,
                              callbacks=tick, callbacks_every_iters=25).fit(x))
        return {"tSNE_1": emb[:, 0], "tSNE_2": emb[:, 1]}
    if method == "optsne":
        import MulticoreTSNE  # noqa: F401  (the error for a missing package is raised here, not in the child process)

        if n <= 3 * float(p["perplexity"]):
            raise ValueError(tr("イベントが少なすぎます(perplexity の 3 倍より多く必要)", "Too few events (more than 3 × the perplexity are needed)"))
        progress(tr("opt-SNE: 近傍を探して、配置を最適化しています(終わりは自動で決まります)", "opt-SNE: finding neighbours and optimising the layout (it stops by itself)"))
        # In a process of its own: the program draws from C's rand(), whose state lives on in the process, so a second
        # run in the same process gives another map for the same seed. A fresh process gives the same map every time
        # (checked with 1 and with 8 threads).
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor

        with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
            emb = pool.submit(_optsne, x, float(p["perplexity"]), int(p["n_iter"]), float(p["end"]), seed, JOBS).result()
        return {"optSNE_1": emb[:, 0], "optSNE_2": emb[:, 1]}
    if method == "flowsom":
        import anndata
        import flowsom

        if n < int(p["xdim"]) * int(p["ydim"]):
            raise ValueError(tr("イベントが SOM の格子点より少ないです", "There are fewer events than SOM grid nodes"))
        progress(tr("FlowSOM: SOM を学習しています", "FlowSOM: training the SOM"))
        adata = anndata.AnnData(x.astype(np.float32))
        fsom = flowsom.FlowSOM(adata, n_clusters=int(p["n_clusters"]), cols_to_use=list(range(x.shape[1])),
                               xdim=int(p["xdim"]), ydim=int(p["ydim"]), seed=seed)
        chosen = None
        if auto_k:
            from . import rbridge

            progress(tr("FlowSOM: クラスタ数を決めています(R)", "FlowSOM: choosing the number of clusters (R)"))
            chosen = rbridge.flowsom_k(np.asarray(fsom.model.codes), int(auto_k), seed)
            # metacluster the same SOM again with the chosen number: the steps of the estimator's fit_predict
            # (FlowSOM.metacluster() of flowsom 0.2.2 computes the labels but does not keep them)
            mc = fsom.model.metacluster_model
            mc.n_clusters = mc.K = chosen["k"]
            node_meta = np.asarray(mc.fit_predict(fsom.model.codes)).astype(np.int64)  # metacluster of every SOM node
        else:
            node_meta = np.asarray(fsom.model._y_codes).astype(np.int64)
        nodes = np.asarray(fsom.model.cluster_labels).astype(np.int64)  # SOM node of every event, from 0
        meta = node_meta[nodes]
        out = {"FlowSOM": meta + 1, "FlowSOM_node": nodes + 1}  # clusters and nodes numbered from 1
        out["_map"] = _som_map(np.asarray(fsom.model.codes, dtype=np.float64), node_meta + 1, nodes,
                               np.asarray(fsom.model.distances, dtype=np.float64), int(p["xdim"]), int(p["ydim"]))
        if chosen:
            out["_k"] = chosen
        return out
    if method == "flowmeans":
        from . import rbridge

        if n < 100:
            raise ValueError(tr("イベントが少なすぎます", "Too few events"))
        progress(tr("flowMeans: クラスタに分けています(R)", "flowMeans: clustering (R)"))
        return {"flowMeans": rbridge.flowmeans(x, int(p["n_clusters"]), seed)}
    if method == "spade":
        from . import rbridge

        progress(tr("SPADE: 密度に応じて間引き、クラスタに分けています(R)", "SPADE: density-dependent downsampling and clustering (R)"))
        labels, tree = rbridge.spade(x, int(p["n_clusters"]), float(p["downsample_pct"]), seed)
        return {"SPADE": labels, "_tree": tree}
    if method == "leiden":
        return _leiden(x, p, seed)
    import phenograph

    if n <= int(p["k"]):
        raise ValueError(tr("イベントが少なすぎます", "Too few events"))
    progress(tr("PhenoGraph: 近傍グラフを作ってクラスタに分けています", "PhenoGraph: building the neighbour graph and clustering"))
    # In a process of its own: phenograph forks a pool of workers (multiprocessing.Pool) for the Jaccard graph, and a
    # fork from this server's worker thread, with the threads of numba / BLAS already running (after a UMAP, say),
    # leaves the workers deadlocked - the computation then never ends. A freshly spawned process forks safely.
    import multiprocessing
    from concurrent.futures import ProcessPoolExecutor

    with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
        communities = pool.submit(_phenograph_labels, x, int(p["k"]), seed, JOBS).result()
    return {"PhenoGraph": np.asarray(communities).astype(np.int64) + 1}  # 0 = not assigned (PhenoGraph's -1)


def _optsne(x: np.ndarray, perplexity: float, n_iter: int, end: float, seed: int, jobs: int) -> np.ndarray:
    """opt-SNE as the authors' run_optsne.py calls it: learning rate = events / early exaggeration (12), the end of
    the early exaggeration and of the run found from the KL divergence (auto_iter); Barnes-Hut, theta 0.5.
    Runs in the spawned process (see compute)."""
    from MulticoreTSNE import MulticoreTSNE

    model = MulticoreTSNE(n_components=2, perplexity=perplexity, early_exaggeration=12, learning_rate=x.shape[0] / 12,
                          n_iter=n_iter, angle=0.5, random_state=seed, n_jobs=jobs, auto_iter=True, auto_iter_end=end)
    return np.asarray(model.fit_transform(x), dtype=np.float64)


def _som_map(codes: np.ndarray, node_meta: np.ndarray, nodes: np.ndarray, dists: np.ndarray, xdim: int, ydim: int) -> dict:
    """What is kept of a trained FlowSOM to assign further samples to it: the node positions, the metacluster of
    every node, and per node the distance beyond which a cell counts as far from it - FlowSOM's TestOutliers rule,
    median + 4 x MAD of the distances of the training cells of that node (numpy.median, scipy median_abs_deviation
    as in flowsom's test_outliers; a node without training cells gets 0)."""
    from scipy.stats import median_abs_deviation

    limits = []
    for k in range(codes.shape[0]):
        d = dists[nodes == k]
        limits.append(float(np.median(d) + 4 * median_abs_deviation(d)) if d.size else 0.0)
    return {"codes": codes.tolist(), "node_meta": [int(v) for v in node_meta], "limits": limits, "xdim": xdim, "ydim": ydim}


def keep_map(engine: Engine, sample: Sample, gate_id: str | None, channels: list[str], prep: dict | None, info: dict | None,
             som: dict, params: dict, seed: int) -> dict:
    """Store a trained FlowSOM map with the workspace (engine.maps). A map trained on values that are not a fixed
    function of each cell (PCA scores, Harmony-corrected scores) cannot be applied to other samples: `blocked`
    says why."""
    import datetime
    import uuid

    gate = sample.gates.get(gate_id) if gate_id else None
    blocked = None
    kept_prep = None
    if prep:
        if prep.get("harmony"):
            blocked = tr("Harmony で補正した座標で学習したマップは、ほかのサンプルに当てはめられません", "A map trained on Harmony-corrected scores cannot be applied to other samples")
        elif int(prep.get("pca") or 0):
            blocked = tr("PCA の座標で学習したマップは、ほかのサンプルに当てはめられません(PCA なしで学習してください)", "A map trained on PCA scores cannot be applied to other samples (train it without PCA)")
        # the centre and scale of every parameter, as used in training: applied unchanged to the other samples
        kept_prep = {**{k: v for k, v in prep.items() if k not in ("pca", "harmony", "frozen")},
                     "frozen": {"centres": (info or {}).get("centres"), "scales": (info or {}).get("scales")}}
    record = {
        "id": uuid.uuid4().hex[:12], "method": "flowsom", "created": datetime.datetime.now().isoformat(timespec="seconds"),
        "sample_id": sample.id, "sample": sample.name, "lineage": gate.lineage_id if gate else None, "population": gate.name if gate else None,
        "channels": list(channels) if not prep else [r["name"] for r in prep.get("rows") or []], "prep": kept_prep, "blocked": blocked,
        "n_clusters": int(len(set(som["node_meta"]))), "seed": int(seed), "params": {k: float(v) for k, v in (params or {}).items()},
        "transforms": {c: engine.transforms[c].model_dump() for c in channels if c in engine.transforms} if not prep else {},
        **som,
    }
    # one map per sample and population: a new run replaces the earlier one (the sample's FlowSOM parameter is replaced too)
    engine.maps = [m for m in engine.maps if not (m["sample_id"] == sample.id and m["lineage"] == record["lineage"])] + [record]
    return record


def describe_map(m: dict) -> dict:
    """A map without its numbers, for the list on the screen."""
    return {k: v for k, v in m.items() if k not in ("codes", "limits", "node_meta", "prep", "transforms")} | {
        "nodes": len(m["codes"]), "scaled": bool(m.get("prep")), "scale": (m.get("prep") or {}).get("scale")}


def apply_map(engine: Engine, map_id: str, sample_ids: list[str], folder: str | None = None) -> dict:
    """Assign the cells of other samples to a trained FlowSOM map: every cell goes to its nearest node
    (flowsom's map_data_to_codes, what FlowSOM.new_data does) and takes that node's metacluster. The input of
    every sample is built as in training: the same parameters, and either the display-scale values or the
    guided preparation with the training's centres and scales. The population is the one of the same lineage
    as in training (the same gate copied to the sample); samples without it are skipped.
    Per sample: cells assigned, and cells farther from their node than the training limit (see _som_map)."""
    from flowsom.models import map_data_to_codes

    m = next((o for o in engine.maps if o["id"] == map_id), None)
    if m is None:
        raise KeyError(map_id)
    if m.get("blocked"):
        raise ValueError(m["blocked"])
    codes = np.ascontiguousarray(np.asarray(m["codes"], dtype=np.float64))
    node_meta = np.asarray(m["node_meta"], dtype=np.int64)
    limits = np.asarray(m["limits"], dtype=np.float64)
    if not m.get("prep"):
        moved = [c for c, t in (m.get("transforms") or {}).items() if c in engine.transforms and engine.transforms[c].model_dump() != t]
        if moved:
            raise ValueError(tr(f"マップを学習したあとで、軸の変換が変わっています: {', '.join(moved)}。入力の値が学習のときと違うので当てはめられません(FlowSOM を計算し直してください)",
                                f"The axis transform has changed since the map was trained: {', '.join(moved)}. The input values differ from those in training, so the map cannot be applied (compute FlowSOM again)"))
    rows = []
    for n, sid in enumerate(sample_ids):
        sample = engine.samples[sid]
        progress(tr(f"マップを当てはめています: {sample.name}", f"Applying the map: {sample.name}"), n / max(len(sample_ids), 1))
        gate_id = None
        if m["lineage"]:
            gate_id = next((g.id for g in sample.gates.values() if g.lineage_id == m["lineage"]), None)
            if gate_id is None:
                rows.append({"sample_id": sid, "sample": sample.name, "skipped": tr(f"集団「{m['population']}」がありません", f"No population \"{m['population']}\"")})
                continue
        mask = np.asarray(engine.mask(sample, gate_id), dtype=bool) if gate_id else None
        try:
            if m.get("prep"):
                from . import guided

                x, _ = guided.prepare(engine, sample, m["prep"])
            else:
                x = matrix(engine, sample, m["channels"], mask)
        except ValueError as e:
            rows.append({"sample_id": sid, "sample": sample.name, "skipped": str(e)})
            continue
        if mask is not None and m.get("prep"):
            x = x[mask]
        if not x.shape[0]:
            rows.append({"sample_id": sid, "sample": sample.name, "skipped": tr("イベントがありません", "No events")})
            continue
        nodes, dists = map_data_to_codes(data=np.ascontiguousarray(x, dtype=np.float64), codes=codes)
        nodes = np.asarray(nodes).astype(np.int64)
        far = int(np.sum(np.asarray(dists) > limits[nodes]))
        add_parameters(engine, sid, {"FlowSOM": node_meta[nodes], "FlowSOM_node": nodes + 1}, embedding=False, folder=folder, mask=mask)
        note_run(engine, sample, "flowsom", gate_id, ["FlowSOM", "FlowSOM_node"], int(x.shape[0]), int(len(np.unique(node_meta[nodes]))), applied=True,
                 conditions={"channels": list(m["channels"]), "settings": m.get("params") or {}, "seed": m.get("seed"), "versions": _versions("flowsom"),
                             "map_from": m.get("sample")})
        rows.append({"sample_id": sid, "sample": sample.name, "n": int(x.shape[0]), "far": far, "far_pct": 100.0 * far / x.shape[0],
                     "population": m["population"]})
    return {"map": describe_map(m), "rows": rows}


def embedsom(engine: Engine, sample_id: str, gate_id: str | None, folder: str | None = None) -> dict:
    """EmbedSOM map of a sample on the FlowSOM map trained on it (the SOM of the last FlowSOM run on this population):
    the parameters EmbedSOM_1 / EmbedSOM_2. The input is built as in the FlowSOM run, so the map and the FlowSOM
    clusters rest on the same SOM. Needs R with the EmbedSOM package (rbridge.embedsom)."""
    from . import rbridge

    sample = engine.samples[sample_id]
    gate = sample.gates.get(gate_id) if gate_id else None
    lineage = gate.lineage_id if gate else None
    m = next((o for o in engine.maps if o["sample_id"] == sample_id and o["lineage"] == lineage), None)
    if m is None:
        raise ValueError(tr("この集団で学習した FlowSOM のマップがありません。先に FlowSOM を計算してください", "There is no FlowSOM map trained on this population. Compute FlowSOM first"))
    if m.get("prep"):
        from . import guided

        if m.get("blocked"):
            raise ValueError(tr("PCA や Harmony の座標で学習した FlowSOM には、EmbedSOM の地図を作れません", "An EmbedSOM map cannot be made for a FlowSOM trained on PCA or Harmony scores"))
        x, _ = guided.prepare(engine, sample, m["prep"])
    else:
        moved = [c for c, t in (m.get("transforms") or {}).items() if c in engine.transforms and engine.transforms[c].model_dump() != t]
        if moved:
            raise ValueError(tr(f"FlowSOM を計算したあとで、軸の変換が変わっています: {', '.join(moved)}。FlowSOM を計算し直してください",
                                f"The axis transform has changed since FlowSOM was computed: {', '.join(moved)}. Compute FlowSOM again"))
        x = matrix(engine, sample, m["channels"], np.asarray(engine.mask(sample, gate_id), dtype=bool) if gate_id else None)
    mask = np.asarray(engine.mask(sample, gate_id), dtype=bool) if gate_id else None
    if mask is not None and m.get("prep"):
        x = x[mask]
    progress(tr("EmbedSOM: 地図を作っています(R)", "EmbedSOM: making the map (R)"))
    emb, version = rbridge.embedsom(x, np.asarray(m["codes"], dtype=np.float64), int(m["xdim"]), int(m["ydim"]))
    path = add_parameters(engine, sample_id, {"EmbedSOM_1": emb[:, 0], "EmbedSOM_2": emb[:, 1]}, embedding=True, folder=folder, mask=mask)
    note_run(engine, sample, "embedsom", gate_id, ["EmbedSOM_1", "EmbedSOM_2"], int(x.shape[0]),
             conditions={"channels": list(m["channels"]), "settings": {"xdim": m["xdim"], "ydim": m["ydim"]}, "seed": None,
                         "versions": {"EmbedSOM (R)": version}, **({"prep": {k: v for k, v in m["prep"].items() if k != "frozen"}} if m.get("prep") else {})})
    # the map is built on the SOM of this FlowSOM, so the two belong together: the FlowSOM opens on it from now on
    if any(r["parameters"] == ["FlowSOM", "FlowSOM_node"] for r in _runs(sample)):
        link_run(engine, sample_id, ["FlowSOM", "FlowSOM_node"], ["EmbedSOM_1", "EmbedSOM_2"])
    return {"path": str(path), "parameters": ["EmbedSOM_1", "EmbedSOM_2"], "n_events": int(x.shape[0])}


def _phenograph_labels(x: np.ndarray, k: int, seed: int, jobs: int) -> np.ndarray:
    """PhenoGraph's community of every event (-1 = not assigned); runs in the spawned process (see compute)."""
    import phenograph

    return np.asarray(phenograph.cluster(x, k=k, seed=seed, n_jobs=jobs)[0])


def _leiden(x: np.ndarray, p: dict, seed: int) -> dict[str, np.ndarray]:
    """Leiden clustering (Traag 2019) as scanpy does it, with scanpy's settings: sc.pp.neighbors on the values
    themselves (no PCA: a cytometry panel has few parameters) and sc.tl.leiden. Only the number of neighbours
    and the resolution are passed on; everything else is scanpy's default."""
    import anndata
    import scanpy as sc

    n = x.shape[0]
    if n <= int(p["n_neighbors"]):
        raise ValueError(tr("イベントが少なすぎます", "Too few events"))
    adata = anndata.AnnData(x.astype(np.float32))
    progress(tr("Leiden: 近傍グラフを作っています", "Leiden: building the neighbour graph"))
    sc.pp.neighbors(adata, n_neighbors=int(p["n_neighbors"]), use_rep="X", random_state=seed)
    progress(tr("Leiden: クラスタに分けています", "Leiden: clustering"))
    sc.tl.leiden(adata, resolution=float(p["resolution"]), random_state=seed)
    return {"Leiden": adata.obs["leiden"].astype(np.int64).to_numpy() + 1}  # scanpy numbers the clusters from 0


def add_parameters(engine: Engine, sample_id: str, columns: dict[str, np.ndarray], embedding: bool,
                   folder: str | None = None, mask: np.ndarray | None = None, drop: list[str] | None = None) -> Path:
    """Write the sample's events plus new parameters to a derived FCS and make the sample use that file.
    Gates, compensation and group stay. A parameter of the same name from an earlier run is replaced. A result
    file is rewritten only as long as no workspace was saved with it (Engine.unsaved_results); after that the
    next result is a new file, so that a saved workspace always finds the values its gates were drawn on.
    Embedding coordinates are shifted to start just above 0 (their origin is arbitrary; the scale is kept).
    `mask`: the columns hold values for these events only (a computation on one population); the other
    events get 0 = on the axis for an embedding, "not assigned" for a cluster number."""
    sample = engine.samples[sample_id]
    data = sample.data
    n_in = data.n_events if mask is None else int(mask.sum())
    keep = [i for i, c in enumerate(data.channels) if c.name not in columns and c.name not in (drop or [])]  # `drop`: parameters to remove
    names = [data.channels[i].name for i in keep]
    labels = [data.channels[i].label for i in keep]
    ranges = [data.channels[i].range for i in keep]
    cols = [np.asarray(data.events, dtype=np.float32)[keep].T]
    for name, values in columns.items():
        v = np.asarray(values, dtype=np.float64)
        if v.shape != (n_in,):
            raise ValueError("result does not match the number of events")
        if embedding:
            span = float(v.max() - v.min()) or 1.0
            v = v - v.min() + 0.05 * span
            ranges.append(1.1 * span)
        else:
            ranges.append(float(v.max()) + 1.0)
        if mask is not None:
            full = np.zeros(data.n_events, dtype=np.float64)
            full[mask] = v
            v = full
        names.append(name)
        labels.append("")
        cols.append(v.astype(np.float32)[:, None])
    derived = sample.keywords.get(DERIVED_KEY) == "1"
    src = Path(data.path)
    shared = any(s is not sample and s.data.path == data.path for s in engine.samples.values())
    if str(src) in engine.unsaved_results and not shared:
        out = src
    else:  # a saved workspace may refer to this file, with gates drawn on its values: it is never rewritten
        stem = re.sub(r"(_derived)_\d+$", r"\1", src.stem) if derived else src.stem + "_derived"
        out = _free_path(Path(folder) if folder else default_folder(sample), stem)
    meta = {k: v for k, v in sample.keywords.items() if k.startswith(("CYTOWB_SRC_", SOURCE_KEY + "_"))}
    added = sorted({*json.loads(sample.keywords.get(ADDED_KEY, "[]")), *columns} - set(drop or []))
    _write(out, np.hstack(cols), names, labels, ranges, {**meta, **_spill_meta(sample), "FIL": out.name, SOURCE_KEY: source_of(sample)},
           added, channels=data.channels)
    engine.unsaved_results.add(str(out))
    comp, enabled = sample.comp, sample.comp_enabled
    sample.data = load_fcs(str(out), engine.cache_dir)
    sample.comp, sample.comp_enabled = comp, enabled
    sample._comp = None
    sample._unmix = None
    sample._unmix_x = None
    sample._display.clear()
    sample._masks.clear()
    sample._stats.clear()
    for name, r in zip(names[len(keep):], ranges[len(keep):]):
        engine.transforms[name] = default_transform("other", r)
        for other in engine.samples.values():
            other._display.pop(name, None)
    return out


LIBRARIES = {"umap": ["umap-learn"], "tsne": ["openTSNE"], "pacmap": ["pacmap", "faiss-cpu"], "optsne": ["MulticoreTSNE"], "flowsom": ["flowsom"], "phenograph": ["PhenoGraph"],
             "leiden": ["scanpy", "leidenalg"]}  # the packages that did the computation, noted with their versions


def _versions(method: str) -> dict[str, str]:
    from importlib import metadata

    out = {}
    for name in LIBRARIES.get(method, []):
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            pass
    return out


def _runs(sample: Sample) -> list[dict]:
    try:
        runs = json.loads(sample.keywords.get(RUNS_KEY) or "[]")
        return [r for r in runs if isinstance(r, dict) and isinstance(r.get("parameters"), list)]
    except (ValueError, TypeError):
        return []


def note_run(engine: Engine, sample: Sample, method: str, gate_id: str | None, parameters: list[str], n_events: int,
             n_clusters: int | None = None, applied: bool = False, conditions: dict | None = None) -> None:
    """Keep what was computed on which population, with the sample (keyword RUNS_KEY), so that the tree can show
    the result under its population (FlowJo: a derived-parameter node below the gate). A run that wrote the same
    parameters replaces the earlier entry: its values are gone from the file."""
    import datetime

    runs = [r for r in _runs(sample) if not set(r["parameters"]) & set(parameters)]
    gate = sample.gates.get(gate_id) if gate_id else None
    runs.append({"method": method, "gate_id": gate_id if gate else None, "population": gate.name if gate else None,
                 "parameters": list(parameters), "n": int(n_events), "k": n_clusters, "applied": bool(applied),
                 "created": datetime.datetime.now().isoformat(timespec="seconds"), **(conditions or {})})
    engine.set_keyword(sample.id, RUNS_KEY, json.dumps(runs))


def _conditions(method: str, channels: list[str], params: dict, seed: int, prep: dict | None, info: dict | None, auto_k) -> dict:
    """How a result was computed, in a form the screen can spell out: the input parameters, how their values were
    prepared, the settings (the defaults filled in), the seed and the versions of the packages."""
    known = METHODS[method]["params"]
    settings = {**known, **{k: v for k, v in (params or {}).items() if k in known}}
    if auto_k:  # {"k": the number chosen by the automatic choice, ...}
        settings["n_clusters"] = int(auto_k["k"])
    out = {"channels": list(channels), "settings": settings, "seed": int(seed), "versions": _versions(method), "auto_k": bool(auto_k)}
    if prep:
        out["channels"] = [r["name"] for r in prep.get("rows") or []]
        out["prep"] = {"rows": [{"name": r["name"], "transform": r.get("transform"), "cofactor": r.get("cofactor")} for r in prep.get("rows") or []],
                       "scale": (info or {}).get("scale"), "clip": (info or {}).get("clip"), "block": bool(prep.get("block")),
                       "pca": ((info or {}).get("pca") or {}).get("n"), "harmony": ((info or {}).get("harmony") or {}).get("by")}
    return out


def keep_run(engine: Engine, sample_id: str, parameters: list[str], name: str) -> list[str]:
    """Keep a result under a name of its own, so that computing the method again (which writes the same
    parameters) does not replace it: the values are copied to new parameters (UMAP_1 / UMAP_2 -> <name>_1 /
    <name>_2; FlowSOM / FlowSOM_node -> <name> / <name>_node) and listed as a result with the same conditions."""
    sample = engine.samples[sample_id]
    run = next((r for r in _runs(sample) if r["parameters"] == list(parameters)), None)
    if run is None:
        raise ValueError(tr("その結果がありません", "That result does not exist"))
    name = name.strip()
    if not name or any(ch in name for ch in ',|/\\"') or len(name) > 40:
        raise ValueError(tr("名前は 1〜40 文字で、 , | / \\ \" を使わずに付けてください", "Give a name of 1 to 40 characters without , | / \\ \""))
    first = parameters[0]
    base = first[:-2] if run.get("k") is None and first.endswith("_1") else first
    new = [name + p[len(base):] if p.startswith(base) else f"{name}_{p}" for p in parameters]
    taken = {c.name for c in sample.data.channels}
    if any(n in taken for n in new):
        raise ValueError(tr(f"「{name}」という名前のパラメータがすでにあります。別の名前にしてください", f"A parameter named \"{name}\" already exists. Choose another name"))
    columns = {n: np.asarray(engine.values(sample, p), dtype=np.float64) for n, p in zip(new, parameters)}
    spans = {n: engine.transforms[p].model_copy() for n, p in zip(new, parameters) if p in engine.transforms}
    add_parameters(engine, sample_id, columns, embedding=False)
    engine.transforms.update(spans)  # the copy is drawn on the same axis range as the original
    for other in engine.samples.values():
        for n in new:
            other._display.pop(n, None)
    kept = {**run, "parameters": new, "label": name, "kept": True}
    engine.set_keyword(sample_id, RUNS_KEY, json.dumps([r for r in _runs(sample) if not set(r["parameters"]) & set(new)] + [kept]))
    return new


FORMULAS_KEY = "CYTOWB_FORMULAS"  # keyword: {name of a derived parameter: its expression}, see derived_parameter
FORMULA_FUNCS = ("log10", "log", "sqrt", "abs", "exp")  # the functions an expression may call (pandas.eval's own)


def formulas(sample: Sample) -> dict[str, str]:
    try:
        raw = json.loads(sample.keywords.get(FORMULAS_KEY) or "{}")
        return {str(k): str(v) for k, v in raw.items()} if isinstance(raw, dict) else {}
    except (ValueError, TypeError):
        return {}


def derived_parameter(engine: Engine, sample_ids: list[str], name: str, expr: str, folder: str | None = None) -> dict:
    """A new parameter computed from others (FlowJo: Derive Parameters), e.g. a ratio "[FITC-A] / [PE-A]".
    The expression names parameters in square brackets and may use numbers, + - * / **, parentheses and the
    functions of FORMULA_FUNCS; it is evaluated by pandas.eval on the linear values (compensated where the
    parameter is in the active matrix). Events where the result is not a finite number (division by 0, log of
    a value <= 0) get 0 and are counted in the result. The values are stored in the sample's derived file: they
    do NOT follow a later change of the compensation; computing the parameter again (same name) replaces them.
    Returns {"done": [sample names], "skipped": [{"sample", "reason"}], "nonfinite": events set to 0}."""
    import pandas as pd

    name, expr = name.strip(), expr.strip()
    if not name or len(name) > 40 or any(ch in name for ch in ',|/\\"[]'):
        raise ValueError(tr("名前は 1〜40 文字で、 , | / \\ \" [ ] を使わずに付けてください", "Give a name of 1 to 40 characters without , | / \\ \" [ ]"))
    refs = re.findall(r"\[([^\[\]]+)\]", expr)
    if not refs:
        raise ValueError(tr("数式にパラメータがありません。パラメータは [名前] の形で書きます(例: [FITC-A] / [PE-A])", "The expression names no parameter. Write parameters as [name], e.g. [FITC-A] / [PE-A]"))
    order = list(dict.fromkeys(refs))
    plain = expr
    for i, r in enumerate(order):
        plain = plain.replace(f"[{r}]", f" v{i} ")
    if not re.fullmatch(r"[0-9a-z_+\-*/(). ]+", plain) or any(w not in FORMULA_FUNCS and not re.fullmatch(r"v\d+|\d+(\.\d*)?(e\d+)?|e", w) for w in re.findall(r"[a-z_][a-z_0-9]*", plain)):
        raise ValueError(tr(f"数式に使えない文字や関数があります: {expr}(使えるのは数字、+ - * / **、括弧、{', '.join(FORMULA_FUNCS)})",
                            f"The expression contains characters or functions that cannot be used: {expr} (allowed: numbers, + - * / **, parentheses, {', '.join(FORMULA_FUNCS)})"))
    done, skipped, bad = [], [], 0
    for sid in sample_ids:
        sample = engine.samples[sid]
        missing = [r for r in order if not engine.has_channel(sample, r)]
        if name in order:
            raise ValueError(tr("数式の中で、作るパラメータ自身は使えません", "The expression cannot use the parameter it defines"))
        if missing:
            skipped.append({"sample": sample.name, "reason": tr(f"パラメータがありません: {', '.join(missing)}", f"Missing parameters: {', '.join(missing)}")})
            continue
        if engine.has_channel(sample, name) and name not in formulas(sample):
            skipped.append({"sample": sample.name, "reason": tr(f"「{name}」という名前のパラメータがすでにあります", f"A parameter named \"{name}\" already exists")})
            continue
        used = [g.name for g in sample.gates.values() if name in (g.x_channel, g.y_channel)]
        local = {f"v{i}": pd.Series(np.asarray(engine.values(sample, r), dtype=np.float64)) for i, r in enumerate(order)}
        try:
            with np.errstate(all="ignore"):
                v = np.asarray(pd.eval(plain, local_dict=local, global_dict={}), dtype=np.float64)
        except Exception as e:  # pandas raises several types for malformed input
            raise ValueError(tr(f"数式を計算できません: {e}", f"Cannot evaluate the expression: {e}")) from e
        if v.shape != (sample.data.n_events,):
            raise ValueError(tr("数式の結果がイベントごとの値になりません", "The expression does not give one value per event"))
        off = ~np.isfinite(v)
        bad += int(off.sum())
        v = np.where(off, 0.0, v)
        add_parameters(engine, sid, {name: v}, embedding=False, folder=folder)
        engine.set_keyword(sid, FORMULAS_KEY, json.dumps({**formulas(sample), name: expr}))
        done.append(sample.name + (tr(f"(ゲート {', '.join(used[:3])} が使っています)", f" (used by gates {', '.join(used[:3])})") if used else ""))
    return {"done": done, "skipped": skipped, "nonfinite": bad}


def drop_derived_parameter(engine: Engine, sample_id: str, name: str) -> None:
    """Remove a derived parameter from the sample. Refused while a gate is drawn on it."""
    sample = engine.samples[sample_id]
    have = formulas(sample)
    if name not in have:
        raise ValueError(tr("その派生パラメータがありません", "That derived parameter does not exist"))
    used = [g.name for g in sample.gates.values() if name in (g.x_channel, g.y_channel)]
    if used:
        raise ValueError(tr(f"このパラメータを使うゲートがあります: {', '.join(used[:5])}。先にそのゲートを削除してください",
                            f"Gates use this parameter: {', '.join(used[:5])}. Delete those gates first"))
    if engine.has_channel(sample, name):
        add_parameters(engine, sample_id, {}, embedding=False, drop=[name])
    engine.set_keyword(sample_id, FORMULAS_KEY, json.dumps({k: v for k, v in have.items() if k != name}))


NAMES_KEY = "CYTOWB_CLUSTER_NAMES"  # keyword: {cluster parameter: {cluster number: name}}, see set_cluster_names


def cluster_names(sample: Sample, cluster: str | None = None) -> dict:
    """The names given to cluster numbers: {parameter: {number: name}}, or {number: name} of one parameter."""
    try:
        raw = json.loads(sample.keywords.get(NAMES_KEY) or "{}")
        out = {str(p): {int(k): str(v) for k, v in d.items() if str(v).strip()} for p, d in raw.items() if isinstance(d, dict)}
    except (ValueError, TypeError, AttributeError):
        out = {}
    return out if cluster is None else out.get(cluster, {})


def cluster_label(sample: Sample, cluster: str, number: int) -> str:
    """Name of a cluster where one is shown beside its parameter: the name given to it, else "<parameter> <number>"."""
    return cluster_names(sample, cluster).get(int(number)) or f"{cluster} {int(number)}"


def set_cluster_names(engine: Engine, sample_id: str, cluster: str, names: dict[int, str]) -> None:
    """Name clusters (an empty name takes the name away). Kept with the sample (keyword NAMES_KEY). The populations
    made from those clusters follow while they still carry the name the app gave them (the number or the earlier name)."""
    sample = engine.samples[sample_id]
    if not engine.has_channel(sample, cluster):
        raise ValueError(tr(f"パラメータ {cluster} がありません", f"Parameter {cluster} does not exist"))
    every = cluster_names(sample)
    mine = dict(every.get(cluster, {}))
    renames = []
    for number, name in names.items():
        number, name = int(number), str(name).strip()
        if len(name) > 40 or any(ch in name for ch in '|/\\"'):
            raise ValueError(tr("名前は 40 文字までで、 | / \\ \" を使わずに付けてください", "Give a name of at most 40 characters without | / \\ \""))
        before = cluster_label(sample, cluster, number)
        if name:
            mine[number] = name
        else:
            mine.pop(number, None)
        renames.append((number, {before, f"{cluster} {number}"}, name or f"{cluster} {number}"))
    taken = [n for n in mine.values() if list(mine.values()).count(n) > 1]
    if taken:
        raise ValueError(tr(f"同じ名前のクラスタがあります: {taken[0]}", f"Two clusters have the same name: {taken[0]}"))
    every[cluster] = mine
    engine.set_keyword(sample_id, NAMES_KEY, json.dumps({p: {str(k): v for k, v in d.items()} for p, d in every.items() if d}))
    for number, old, new in renames:
        for g in list(sample.gates.values()):
            if g.kind == "range" and g.x_channel == cluster and g.vertices == [[number - 0.5, 0.0], [number + 0.5, 0.0]] and g.name in old and g.name != new:
                engine.update_gate(sample_id, g.id, name=new)


def link_run(engine: Engine, sample_id: str, parameters: list[str], axes: list[str] | None) -> None:
    """Tie a clustering result to the map it is looked at on (`axes`: the two parameters of the map; None unties).
    The clustering is not computed from the map: this only says which plot opens with the result and with the
    populations made from its clusters. Kept in the result's entry ("map"); computing the method again starts anew."""
    sample = engine.samples[sample_id]
    runs = _runs(sample)
    run = next((r for r in runs if r["parameters"] == list(parameters)), None)
    if run is None or not run.get("k"):
        raise ValueError(tr("そのクラスタリングの結果がありません", "That clustering result does not exist"))
    if axes is None:
        run.pop("map", None)
    else:
        names = {c.name for c in sample.data.channels}
        if len(axes) != 2 or axes[0] == axes[1] or any(a not in names for a in axes):
            raise ValueError(tr("対応させる地図の 2 つのパラメータが、このサンプルにありません", "The two parameters of the map are not in this sample"))
        run["map"] = list(axes)
    engine.set_keyword(sample_id, RUNS_KEY, json.dumps(runs))


def drop_run(engine: Engine, sample_id: str, parameters: list[str]) -> None:
    """Remove a result: its parameters leave the sample's file. Refused while a gate is drawn on one of them."""
    sample = engine.samples[sample_id]
    if not any(r["parameters"] == list(parameters) for r in _runs(sample)):
        raise ValueError(tr("その結果がありません", "That result does not exist"))
    used = [g.name for g in sample.gates.values() if g.x_channel in parameters or g.y_channel in parameters]
    if used:
        raise ValueError(tr(f"この結果のパラメータを使うゲートがあります: {', '.join(used[:5])}。先にそのゲートを削除してください",
                            f"Gates use the parameters of this result: {', '.join(used[:5])}. Delete those gates first"))
    add_parameters(engine, sample_id, {}, embedding=False, drop=list(parameters))
    for n in parameters:
        engine.transforms.pop(n, None)
    engine.set_keyword(sample_id, RUNS_KEY, json.dumps([r for r in _runs(sample) if r["parameters"] != list(parameters)]))


def run(engine: Engine, sample_id: str, method: str, channels: list[str], params: dict | None = None,
        seed: int = 0, folder: str | None = None, prep: dict | None = None, auto_k: int = 0,
        gate_id: str | None = None) -> dict:
    """`prep` (see guided.prepare) replaces the default input (display-scale values of `channels`) by the
    guided preparation: per-parameter transform, scaling and optional PCA.
    `gate_id`: compute on the events of this population only (FlowJo: the plugin runs on the selected
    population); the new parameters are 0 for the other events (see add_parameters)."""
    sample = engine.samples[sample_id]
    info = None
    progress(tr("入力を準備しています", "Preparing the input"))
    try:
        return _run(engine, sample, sample_id, method, channels, params, seed, folder, prep, auto_k, gate_id)
    finally:
        progress(None)


def _run(engine, sample, sample_id, method, channels, params, seed, folder, prep, auto_k, gate_id=None) -> dict:
    info = None
    mask = None
    if gate_id is not None:
        if prep:
            raise ValueError("a population cannot be combined with the guided preparation")
        if gate_id not in sample.gates:
            raise ValueError(tr("集団がありません", "The population does not exist"))
        mask = np.asarray(engine.mask(sample, gate_id), dtype=bool)
    if prep:
        from . import guided

        x, info = guided.prepare(engine, sample, prep)
    else:
        x = matrix(engine, sample, channels, mask)
    columns = compute(method, x, params or {}, seed, auto_k=auto_k if method == "flowsom" else 0)
    chosen = columns.pop("_k", None)
    tree = columns.pop("_tree", None)
    som = columns.pop("_map", None)
    progress(tr("結果をファイルに書いています", "Writing the results to a file"))
    path = add_parameters(engine, sample_id, columns, embedding=method in ("umap", "tsne", "pacmap", "optsne"), folder=folder, mask=mask)
    if tree:
        engine.set_keyword(sample_id, TREE_KEY, json.dumps(tree))  # kept with the sample, for the tree view
    kept = keep_map(engine, sample, gate_id, channels, prep, info, som, params or {}, seed) if som else None
    n_clusters = int(len(np.unique(next(iter(columns.values()))))) if method in ("flowsom", "phenograph", "leiden", "flowmeans", "spade") else None
    note_run(engine, sample, method, gate_id, list(columns), int(x.shape[0]), n_clusters,
             conditions=_conditions(method, channels, params or {}, seed, prep, info, chosen))
    return {"path": str(path), "parameters": list(columns), "n_events": int(x.shape[0]), "prep": info, "auto_k": chosen, "tree": tree, "map_id": kept["id"] if kept else None,
            "n_clusters": n_clusters}


def cluster_summary(engine: Engine, sample_id: str, cluster: str, channels: list[str], gate_id: str | None = None) -> dict:
    """Per cluster: events, share, and the median of each parameter (linear, compensated: numpy.median).
    `scaled` is the display-scale median stretched to 0..1 per parameter, for colouring a heat map; `z` is the
    same median as a z-score across the clusters; row_order / col_order put similar clusters / parameters
    next to each other (complete-linkage clustering of the z-scores, Euclidean distance)."""
    sample = engine.samples[sample_id]
    for c in (cluster, *channels):
        if not engine.has_channel(sample, c):
            raise ValueError(tr(f"パラメータ {c} がありません", f"Parameter {c} does not exist"))
    m = engine.mask(sample, gate_id)
    ids = np.rint(np.asarray(engine.values(sample, cluster), dtype=np.float64)).astype(np.int64)
    if m is not None:
        ids = ids[m]
    uniq = np.unique(ids)
    if uniq.size > 200:
        raise ValueError(tr(f"{cluster} は値の種類が多すぎます(クラスタ番号のパラメータを選んでください)", f"{cluster} has too many distinct values (choose the parameter that holds the cluster numbers)"))
    lin = [np.asarray(engine.values(sample, c), dtype=np.float64) for c in channels]
    disp = [np.asarray(engine.display(sample, c), dtype=np.float64) for c in channels]
    if m is not None:
        lin, disp = [v[m] for v in lin], [v[m] for v in disp]
    rows = []
    for u in uniq:
        sel = ids == u
        rows.append({"cluster": int(u), "n": int(sel.sum()), "pct": 100.0 * float(sel.sum()) / max(ids.size, 1),
                     "median": [float(np.median(v[sel])) for v in lin], "display": [float(np.median(v[sel])) for v in disp]})
    d = np.asarray([r["display"] for r in rows]).reshape(len(rows), len(channels))
    lo, hi = (d.min(axis=0), d.max(axis=0)) if rows else (0, 1)
    scaled = (d - lo) / np.where(hi > lo, hi - lo, 1.0)
    # z-score of every parameter across the clusters and a hierarchical ordering, as in SCALA's metacluster
    # heat map (scale() -> hclust(dist(), "complete")): scipy.stats.zscore(ddof=1), scipy.cluster.hierarchy
    z = np.zeros_like(d)
    row_order, col_order = list(range(len(rows))), list(range(len(channels)))
    if len(rows) >= 2 and channels:
        from scipy.cluster.hierarchy import leaves_list, linkage
        from scipy.stats import zscore

        z = np.nan_to_num(zscore(d, axis=0, ddof=1), nan=0.0, posinf=0.0, neginf=0.0)
        if len(rows) >= 3:
            row_order = [int(i) for i in leaves_list(linkage(z, method="complete", metric="euclidean"))]
        if len(channels) >= 3:
            col_order = [int(i) for i in leaves_list(linkage(z.T, method="complete", metric="euclidean"))]
    for r, s, zr in zip(rows, scaled, z):
        r["scaled"] = s.tolist()
        r["z"] = [float(v) for v in zr]
        del r["display"]
    tree = None
    if cluster == "SPADE" and sample.keywords.get(TREE_KEY):
        try:
            tree = json.loads(sample.keywords[TREE_KEY])
            if len(tree["xy"]) < max((r["cluster"] for r in rows), default=0):
                tree = None  # the tree belongs to another run
        except (ValueError, KeyError, TypeError):
            tree = None
    return {"cluster": cluster, "channels": channels, "rows": rows, "row_order": row_order, "col_order": col_order,
            "sources": sources(sample) if cluster == SAMPLE_ID else [], "tree": tree}


def cluster_points(engine: Engine, sample_id: str, x: str, y: str, cluster: str, gate_id: str | None = None) -> np.ndarray:
    """Display coordinates and cluster number of the plot subsample: (k, 3) float32."""
    sample = engine.samples[sample_id]
    pts = engine.points(sample_id, x, y, gate_id)
    idx = sample.sub_idx
    m = engine.mask(sample, gate_id)
    if m is not None:
        idx = idx[m[idx]]
    ids = np.rint(np.asarray(engine.values(sample, cluster))[idx]).astype(np.float32)
    return np.column_stack([pts, ids]).astype(np.float32)


def feature_points(engine: Engine, sample_id: str, x: str, y: str, channels: list[str], gate_id: str | None = None,
                   low: float = 1.0, high: float = 99.0, span: tuple[float, float] | None = None) -> tuple[np.ndarray, list[list[float]]]:
    """For colouring a map by parameters (like Seurat's FeaturePlot): display coordinates of the plot
    subsample and, per channel, its value stretched to 0..1 between the `low` and `high` percentiles
    (numpy.percentile) of the display-scale values of the drawn events; values outside are clamped.
    With `span` (display scale, from feature_range) the values are stretched between its two ends instead, so
    that several samples share one colour range.
    Returns ((k, 2 + n_channels) float32, [[lo, hi] in linear units per channel])."""
    sample = engine.samples[sample_id]
    for c in (x, y, *channels):
        if not engine.has_channel(sample, c):
            raise ValueError(tr(f"パラメータ {c} がありません", f"Parameter {c} does not exist"))
    pts = engine.points(sample_id, x, y, gate_id)
    idx = sample.sub_idx
    m = engine.mask(sample, gate_id)
    if m is not None:
        idx = idx[m[idx]]
    cols, ranges = [], []
    for c in channels:
        d = np.asarray(engine.display(sample, c), dtype=np.float64)[idx]
        lin = np.asarray(engine.values(sample, c), dtype=np.float64)[idx]
        if d.size:
            lo, hi = np.percentile(d, [low, high])
            ranges.append([float(v) for v in np.percentile(lin, [low, high])])
        else:
            lo, hi = 0.0, 1.0
            ranges.append([0.0, 0.0])
        if span is not None:
            lo, hi = span
        cols.append(np.clip((d - lo) / (hi - lo), 0.0, 1.0) if hi > lo else np.zeros(d.size))
    return np.column_stack([pts, *cols]).astype(np.float32), ranges


def feature_range(engine: Engine, items: list[tuple[str, str | None]], channel: str, low: float = 1.0, high: float = 99.0) -> dict:
    """One colour range for several plots coloured by `channel`: every (sample, population) has its own range, the
    `low` and `high` percentiles of its drawn events as in feature_points; the common range runs from the lowest
    of the lower ends to the highest of the upper ends, so that no plot is clipped more than on its own range.
    Returns {"display": [lo, hi], "linear": [lo, hi], "used": number of plots with events and the parameter}."""
    los, his, lin_lo, lin_hi = [], [], [], []
    for sid, gate_id in items:
        sample = engine.samples[sid]
        if not engine.has_channel(sample, channel):
            continue
        idx = sample.sub_idx
        m = engine.mask(sample, gate_id)
        if m is not None:
            idx = idx[m[idx]]
        if not idx.size:
            continue
        lo, hi = np.percentile(np.asarray(engine.display(sample, channel), dtype=np.float64)[idx], [low, high])
        a, b = np.percentile(np.asarray(engine.values(sample, channel), dtype=np.float64)[idx], [low, high])
        los.append(float(lo)); his.append(float(hi)); lin_lo.append(float(a)); lin_hi.append(float(b))
    if not los:
        return {"display": [0.0, 1.0], "linear": [0.0, 0.0], "used": 0}
    return {"display": [min(los), max(his)], "linear": [min(lin_lo), max(lin_hi)], "used": len(los)}


def distributions(engine: Engine, sample_id: str, cluster: str, channel: str, gate_id: str | None = None,
                  points: int = 64, max_events: int = 20_000, seed: int = 0) -> dict:
    """Box and violin of one parameter per cluster, on the display scale (0..1).
    Quartiles: numpy.percentile. Whiskers: the furthest values within 1.5 x IQR of the box (Tukey).
    Violin: scipy.stats.gaussian_kde with its default (Scott) bandwidth, on at most `max_events` events."""
    from scipy.stats import gaussian_kde

    sample = engine.samples[sample_id]
    m = engine.mask(sample, gate_id)
    ids = np.rint(np.asarray(engine.values(sample, cluster), dtype=np.float64)).astype(np.int64)
    v = np.asarray(engine.display(sample, channel), dtype=np.float64)
    if m is not None:
        ids, v = ids[m], v[m]
    uniq = np.unique(ids)
    if uniq.size > 200:
        raise ValueError(tr(f"{cluster} は値の種類が多すぎます", f"{cluster} has too many distinct values"))
    rng = np.random.default_rng(seed)
    grid = np.linspace(0.0, 1.0, points)
    out = []
    for u in uniq:
        x = v[ids == u]
        q1, med, q3 = (float(q) for q in np.percentile(x, [25, 50, 75]))
        iqr = q3 - q1
        inside = x[(x >= q1 - 1.5 * iqr) & (x <= q3 + 1.5 * iqr)]
        dens = None
        if x.size >= 5 and float(np.ptp(x)) > 0:
            sub = x if x.size <= max_events else rng.choice(x, size=max_events, replace=False)
            dens = gaussian_kde(sub)(grid)
            dens = (dens / dens.max()).tolist() if dens.max() > 0 else None
        out.append({"cluster": int(u), "n": int(x.size), "q1": q1, "median": med, "q3": q3,
                    "lo": float(inside.min()), "hi": float(inside.max()), "density": dens})
    return {"channel": channel, "grid": grid.tolist(), "rows": out}


def describe_methods() -> dict:
    return json.loads(json.dumps(METHODS))
