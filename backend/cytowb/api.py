"""HTTP API. Plot data is returned as raw little-endian bytes, everything else as JSON."""

from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import quote

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import compwizard
from . import derive
from . import guided
from . import combos as combos_mod
from . import calibration as calibration_mod
from . import kinetics as kinetics_mod
from . import plotpdf
from . import presets
from . import rbridge
from . import session as session_mod
from . import table as table_mod
from . import workspace
from . import fj11 as fj11_mod
from . import diva as diva_mod
from .lang import LangMiddleware, tr  # noqa: F401
from . import spectra_lib
from . import wsp as wsp_mod
from . import chorus as chorus_mod
from .engine import Engine, Gate, StatNode, base_channel
from .transforms import TransformSpec, from_display, shown_range, ticks, to_display, warm_up

STATIC_DIR = Path(__file__).parent / "static"

# Installers of the standalone version, offered for download by a server: CYTOWB_DOWNLOADS=<folder>.
# Every file in the folder is listed; nothing else on the server can be reached through it.
DOWNLOADS = Path(os.path.expanduser(os.environ["CYTOWB_DOWNLOADS"])) if os.environ.get("CYTOWB_DOWNLOADS") else None
if DOWNLOADS is not None and not DOWNLOADS.is_dir():
    DOWNLOADS = None
_download_sha: dict[str, tuple[float, int, str]] = {}

# The standalone app started in the background (macOS) stops by itself: with CYTOWB_IDLE_EXIT=<seconds> the server
# ends once no page has been in touch for that long. An open page sends /api/ping every 30 s.
IDLE_EXIT = float(os.environ.get("CYTOWB_IDLE_EXIT") or 0)


def _download_files() -> list[dict]:
    """The files of the downloads folder: name, size, SHA-256, platform (windows / macos / other) and kind."""
    if DOWNLOADS is None:
        return []
    files = []
    for f in sorted(DOWNLOADS.iterdir()):
        if not f.is_file() or f.name.startswith("."):
            continue
        st = f.stat()
        cached = _download_sha.get(f.name)
        if cached is None or cached[:2] != (st.st_mtime, st.st_size):
            h = hashlib.sha256()
            with open(f, "rb") as fh:
                for block in iter(lambda: fh.read(1 << 20), b""):
                    h.update(block)
            cached = _download_sha[f.name] = (st.st_mtime, st.st_size, h.hexdigest())
        low = f.name.lower()
        platform = "macos" if "macos" in low or low.endswith(".dmg") else "windows" if low.endswith(".exe") or "windows" in low or "portable" in low else "other"
        kind = "installer" if low.endswith(".exe") else "portable" if "portable" in low else "app"
        files.append({"name": f.name, "size": st.st_size, "sha256": cached[2], "platform": platform, "kind": kind})
    order = {"installer": 0, "portable": 1, "app": 2}
    files.sort(key=lambda f: (f["platform"], order[f["kind"]], f["name"]))
    return files
UNDO_DEPTH = 100
OPEN_END = 3.0e38  # stands for "no limit" in a range gate (beyond any float32 event value)


class AddSample(BaseModel):
    path: str
    csv: bool = False  # folder: add its event CSV files (this folder only) instead of the FCS files below it


class GateIn(BaseModel):
    name: str
    kind: Literal["rect", "polygon", "ellipse", "range", "quad", "curly", "bool", "bisect"]  # "curly", "bisect": creation requests only
    x_channel: str | None = None
    y_channel: str | None = None
    vertices_display: list[list[float]] = []
    op: Literal["and", "or", "not"] | None = None
    operands: list[str] = []
    parent_id: str | None = None


class EmbedSomIn(BaseModel):
    gate_id: str | None = None


class MapApplyIn(BaseModel):
    sample_ids: list[str]


class RunKeepIn(BaseModel):
    parameters: list[str]  # the parameters of the result (as listed in the sample's CYTOWB_RUNS)
    name: str = ""


class DerivedParamIn(BaseModel):
    sample_ids: list[str]
    name: str
    expr: str = ""  # e.g. "[FITC-A] / [PE-A]"; unused when dropping


class ClusterNamesIn(BaseModel):
    cluster: str
    names: dict[int, str]  # cluster number -> name ("" = no name)


class TableClusters(BaseModel):
    """Columns of a statistics table made from a cluster parameter: one per cluster, for every sample that has it."""

    cluster: str
    lineage: str | None = None  # the population the shares are of; None = all events
    count: bool = False
    pct: bool = True


class RunMapIn(BaseModel):
    parameters: list[str]  # the clustering result
    map: list[str] | None = None  # the two axes of the map it goes with; None = no map


class ClusterGatesIn(BaseModel):
    cluster: str  # the cluster-number parameter (FlowSOM, Leiden, ...)
    clusters: list[int]
    parent_id: str | None = None
    union: bool = True  # several clusters: also their OR as one population (False = one population per cluster only)


class CombinationIn(BaseModel):
    gates: list[str]


class GatePatch(BaseModel):
    name: str | None = None
    vertices_display: list[list[float]] | None = None
    vertices: list[list[float]] | None = None  # raw data units, for numeric entry
    color: str | None = None
    detached: bool | None = None
    stat_nodes: list[StatNode] | None = None
    label_offset: list[float] | None = None  # display units, relative to the default label position


class AxisPreviewIn(BaseModel):
    x: str
    pop: str | None = None
    spec: TransformSpec
    bins: int = 256


class TransformIn(BaseModel):
    channel: str
    spec: TransformSpec
    also: list[str] = []  # further channels that receive the same setting (FlowJo: "apply to parameters")


class CompIn(BaseModel):
    enabled: bool | None = None
    matrix: list[list[float]] | None = None
    scope: Literal["sample", "group", "all"] = "sample"
    group: str | None = None  # scope "group": which one (None: the groups the sample is in)


class CompSolveIn(BaseModel):
    matrix: list[list[float]]
    row: int
    col: int
    target_display: float | None = None  # where the bright population was dropped; None = level with the negatives


class PresetIn(BaseModel):
    name: str
    auto: bool = False


class PresetApply(BaseModel):
    sample_id: str
    scope: Literal["sample", "group", "all"] = "all"


class CompCsvIn(BaseModel):
    text: str
    scope: Literal["sample", "group", "all"] = "sample"


class SyncIn(BaseModel):
    group: str
    on: bool


class CriterionIn(BaseModel):
    field: str  # "name" (sample name) or a keyword
    op: Literal["has", "hasnt", "eq", "ne"]
    value: str


class GroupIn(BaseModel):
    criteria: list[CriterionIn] | None = None  # live group: samples meeting all of them join when added (None: leave)
    name: str
    old: str | None = None  # None: create; otherwise the group to modify
    color: str | None = None
    members: list[str] | None = None  # sample ids in the group (None: leave as they are)
    synced: bool | None = None


class GroupDeleteIn(BaseModel):
    name: str


class MembersIn(BaseModel):
    group: str
    sample_ids: list[str]
    on: bool = True


class KeywordIn(BaseModel):
    key: str
    value: str | None = None  # None removes the workspace entry


class LabelIn(BaseModel):
    channel: str  # parameter name ($PnN)
    label: str | None = None  # None: back to the label of the file
    samples: list[str] = []  # sample ids; empty = every sample that has the parameter


class KeywordBulkIn(BaseModel):
    key: str
    values: dict[str, str | None]  # sample id -> value (None removes the workspace entry)


class RenameIn(BaseModel):
    old: str
    new: str


class SortIn(BaseModel):
    by: str = "name"  # name | date | events | keyword:<name>
    descending: bool = False
    group: str | None = None  # None: inside every group


class TemplateIn(BaseModel):
    path: str
    sample_id: str


class Formula(BaseModel):
    name: str
    expr: str


class TableCol(BaseModel):
    """One column of a table built from a list (FlowJo's Table Editor: one row of the editor)."""

    id: str
    lineage: str | None = None  # population; None = all events
    stat: Literal["median", "mean", "geomean", "mode", "sd", "cv", "robust_cv", "mad", "rsd", "rcv",
                  "count", "freq_parent", "freq_grandparent", "freq_total", "freq_of", "stain_index", "abs_count", "percentile"]
    channel: str = ""
    of: str | None = None  # freq_of: lineage of the population above; stain_index: lineage of the negative population; abs_count: of the beads
    amount: float | None = None  # abs_count: number (or concentration) of the beads; percentile: which percentile
    name: str = ""  # column title; "" = made from the population and the statistic
    heat: bool = False
    sd: bool = False  # mark values more than 1 / 2 SD from the column mean
    range: str = ""  # name of an expected range (TableDef.ranges): values outside it are marked
    calib: str = ""  # id of a bead calibration: the value is converted to molecules per cell (MESF, ABC)


class TableRange(BaseModel):
    """FlowJo's Expected Range: a named minimum and maximum."""

    name: str
    min: float
    max: float


class CalibPoint(BaseModel):
    lineage: str  # bead population of the bead sample
    value: float | None = None  # the value assigned to it by the maker; None = not entered yet


class Calibration(BaseModel):
    """Bead calibration, intensity -> molecules per cell (calibration.py)."""

    id: str = ""
    name: str = ""
    unit: str = "MESF"
    sample_id: str = ""
    channel: str = ""
    stat: Literal["median", "geomean", "mean"] = "median"
    points: list[CalibPoint] = []


class TableGraph(BaseModel):
    """The graph of a statistics table: columns against a numeric keyword (titration, dose-response). Drawn by the page."""

    x: str = ""  # keyword along X
    ys: list[str] = []  # titles of the columns drawn, one panel each
    series: str = ""  # keyword (or the group) that splits the lines; "" = one line
    xlog: bool = True
    ylog: bool = False


class PlateStatIn(BaseModel):
    lineage: str | None = None
    stat: str
    channel: str = ""
    of: str | None = None
    samples: list[str] = []  # empty = every sample


class TableDef(BaseModel):
    id: str = ""
    name: str = "Table"
    iterate: str = ""  # keyword: one table per value of it (FlowJo: Iteration); "" = one table
    ranges: list[TableRange] = []
    sdall: bool = False  # automatic table: SD marking on every statistic column
    mode: Literal["auto", "list"] = "auto"  # auto: every population x the chosen statistics; list: the columns of `cols`
    cols: list[TableCol] = []
    stats: list[str] = []
    channels: list[str] = []
    keywords: list[str] = []
    hidden: list[str] = []  # population lineages left out
    group: str = ""
    heat: bool = False
    formulas: list[Formula] = []
    clusters: list[TableClusters] = []  # columns from cluster parameters (count / share of every cluster)
    summary: list[Literal["mean", "sd", "cv", "median", "min", "max"]] = []  # rows under the table: each column over the samples
    control: str = ""  # id of the control sample: formulas refer to its values as k1, k2, ... (FlowJo: Define as Control)
    graph: TableGraph | None = None


class MoveIn(BaseModel):
    before: str | None = None  # sample id to place it before; None = at the end


class LayoutLayer(BaseModel):
    """A population of a chosen sample drawn on top of a layout plot (FlowJo: a population dragged onto a graph)."""

    sid: str  # "" = the sample the plot is drawn for (backgating: the final population on the plots above it)
    lineage: str | None = None


class LayerLook(BaseModel):
    color: str | None = None
    dash: Literal["", "dashed", "dotted"] = ""


class LayoutItem(BaseModel):
    id: str
    lineage: str | None = None  # population (by lineage); None = all events
    x: str
    y: str  # channel, or "__hist__"
    mode: str = "pseudo"
    cdf: bool = False
    smooth: bool = False
    overlay: bool = False  # every sample of the group on one plot
    caption: str = ""
    px: float | None = None  # free placement: left, top and width on the page (page units); None = not placed yet
    py: float | None = None
    pw: float | None = None
    layers: list[LayoutLayer] = []  # further populations on the same plot
    look: dict[str, LayerLook] = {}  # colour and line style of a layer, by its key ("base" or "sample:lineage")
    order: list[str] = []  # layer keys, front to back; layers not listed follow in their own order
    yscale: Literal["auto", "modal", "area"] = "modal"  # overlaid histograms: one count scale, each to its own peak, or each as the share of its events (unit area)
    offset: float = 0  # overlaid histograms: 0 = on top of each other, 100 = each in a band of its own
    weight: float = 1.75  # line weight of overlaid histograms
    fill: bool = False  # overlaid histograms: tinted under the line
    grid: bool = False  # grid lines at the major ticks
    marg: bool = False  # 2-D plot: the histogram of each axis above the plot and at its right
    font: float = 11  # size of the axis text
    fcolor: str = "#1F2328"  # colour of the axis text
    legend: Literal["in", "side"] | None = None  # the legend of an overlay or of clusters: on the plot, or to its right; not chosen = to the right
    dorder: Literal["depth", "level", "all"] = "depth"  # 2-D overlay: which dots are drawn in front (see geometry.ts paintLayers)
    mfi: str | None = None  # 2-D plots: the parameter whose MFI the gate labels show
    cby: str | None = None  # mode "feature": the parameter the dots are coloured by
    clu: str | None = None  # mode "pop": the cluster-number parameter the dots are coloured by (FlowSOM, Leiden, ...)
    of: str | None = None  # an ancestry thumbnail of the plot with this id (FlowJo: Ancestry), drawn to its right


class LayoutNote(BaseModel):
    """Text, line, arrow or frame on a free page. Lines, arrows and frames run from (x, y) to (x2, y2)."""

    id: str
    kind: Literal["text", "line", "arrow", "box"]
    x: float
    y: float
    x2: float = 0
    y2: float = 0
    text: str = ""  # {sample}, {group}, {keyword name} and {population | statistic} are filled in per sample
    table: str = ""  # a text note that shows a statistics table instead: the id of the table definition
    scope: Literal["all", "page"] = "all"  # table: every sample of the table, or only the sample of the page
    size: float = 16
    color: str = "#1F2328"
    width: float = 2
    bold: bool = False


class LayoutDef(BaseModel):
    free: bool = True  # plots, text and lines placed by hand (FlowJo's Layout Editor); False only in files saved while there still was a grid view
    v: int = 1  # 2: the box of a plot has three caption lines (sample, population and count, axes)
    notes: list[LayoutNote] = []
    items: list[LayoutItem] = []
    columns: int = 3
    batch: bool = False  # a batch report: every sample of the group, tiled on the page
    title: str = ""
    tile: int = 1  # batch: how many samples are placed side by side (FlowJo: batch "Columns")
    tileby: Literal["cols", "rows"] = "cols"  # batch: `tile` counts columns or rows
    tiledir: Literal["across", "down"] = "across"  # batch: samples run across the rows or down the columns
    iterby: Literal["sample", "panel", "keyword"] = "sample"  # what one page stands for: a sample, every n samples, or the samples sharing a keyword value
    itern: int = 2
    iterkey: str = ""
    id: str = ""
    name: str = "Layout"


class LayoutNew(BaseModel):
    name: str = ""
    copy_of: str | None = None  # id of the layout to duplicate


class LayoutPage(BaseModel):
    title: str
    image: str  # PNG as a data URL


class LayoutExport(BaseModel):
    format: Literal["pdf", "pptx"]
    pages: list[LayoutPage]


class PlotScene(BaseModel):
    width: float
    height: float
    scale: float = 1 / 3
    items: list[dict]


class SpectrumIn(BaseModel):
    name: str
    sample_id: str
    pos_gate: str | None = None  # positive population (None = all events of the control)
    neg_sample_id: str | None = None  # negative reference; None = no subtraction (autofluorescence from an unstained sample)
    neg_gate: str | None = None
    detectors: list[str] | None = None  # only used when no definition exists yet
    source: Literal["control", "autofluorescence"] = "control"


class SpectraSaveIn(BaseModel):
    name: str
    sample_id: str | None = None  # where the spectra come from (instrument and file name are noted)


class SpectraApplyIn(BaseModel):
    mode: Literal["replace", "add"] = "replace"
    names: list[str] | None = None  # the spectra to take; None = all


class WizardControl(BaseModel):
    sample_id: str
    detector: str
    threshold: float | None = None  # uncompensated value; None = the proposed line
    threshold_display: float | None = None  # the line as dragged on screen (0..1 of the axis); wins over threshold
    upper: float | None = None  # positive = "band": the upper line (uncompensated value); None = the proposed one
    upper_display: float | None = None  # the upper line as dragged on screen; wins over upper


class WizardIn(BaseModel):
    controls: list[WizardControl]
    unstained_id: str | None = None
    parent: str | None = None  # name of the parent population in every control; None = all events
    negative: Literal["unstained", "internal"] = "unstained"
    positive: Literal["above", "band"] = "above"  # the positive population: everything above the line, or a band
    detectors: list[str] | None = None  # with matrix: a matrix computed another way (AutoSpill), to use or to compute spreading with
    matrix: list[list[float]] | None = None
    gate_settings: dict[str, float] = {}  # autogate: settings of AutoSpill's scatter gate that differ from its defaults
    gate_scale: Literal["linear", "log"] = "linear"  # autogate: the scale the gate is found on
    scope: Literal["group", "all"] = "all"


class ConcatItem(BaseModel):
    sample_id: str
    gate_id: str | None = None


class ConcatIn(BaseModel):
    items: list[ConcatItem]
    name: str = "concatenated"
    max_per_sample: int | None = None  # random downsampling of each source to at most this many events
    seed: int = 0
    keywords: list[str] = []  # numeric keywords written as parameters
    group: str = "Concatenated"


class GuidedRow(BaseModel):
    model_config = {"extra": "allow"}  # the statistics columns travel with the row
    name: str
    category: str
    transform: Literal["none", "arcsinh", "log"] = "none"
    cofactor: float = 150.0
    include: bool = True
    flags: list[str] = []


class BundleIn(BaseModel):
    client: dict[str, str] = {}  # browser-side settings to carry along (localStorage entries)


class H5adIn(BaseModel):
    rows: list[GuidedRow] = []  # the table of the guided preparation; empty = its defaults
    pop: str | None = None


class GuidedPrep(BaseModel):
    rows: list[GuidedRow]  # the selected features only
    scale: Literal["robust_mad", "robust_iqr", "standard"] = "robust_mad"
    clip: float = 5.0
    block: bool = False
    pca: int = 0  # number of PCs, 0 = use the features directly
    harmony: str | None = None  # "sample" or a keyword: integrate the PCs with Harmony by this batch
    seed: int = 0


class GuidedIn(BaseModel):
    sample_id: str
    rows: list[GuidedRow] = []
    cofactor: float | None = None  # None = the recommended value for the kind of instrument
    seed: int = 0
    metric: Literal["dip", "cv", "mad", "var"] = "dip"
    n: int = 20
    balance: bool = True
    skip_flagged: bool = True
    prep: GuidedPrep | None = None


class DeriveIn(BaseModel):
    sample_id: str
    method: Literal["umap", "tsne", "optsne", "pacmap", "flowsom", "phenograph", "leiden", "flowmeans", "spade"]
    channels: list[str] = []
    params: dict[str, float] = {}
    seed: int = 0
    prep: GuidedPrep | None = None  # guided preparation (SCALA workflow) instead of display-scale values
    auto_k: int = 0  # FlowSOM: > 0 = number of metaclusters chosen by the R FlowSOM package, at most this many
    gate_id: str | None = None  # compute on this population only (the other events get 0)


class QcIn(BaseModel):
    sample_id: str
    channels: list[str]
    gate: bool = True  # also add a population of the events that were kept


class CofactorIn(BaseModel):
    sample_id: str
    channels: list[str]


class CofactorSet(BaseModel):
    cofactors: dict[str, float]


class MemIn(BaseModel):
    sample_id: str
    cluster: str
    channels: list[str]


class TrexIn(BaseModel):
    sample_id: str
    x: str
    y: str
    group_a: list[int]
    group_b: list[int]
    k: int = 60


class CytoNormIn(BaseModel):
    method: Literal["cytonorm", "cytonorm_aggregate", "cycombine", "gaussnorm"] = "cytonorm"
    references: list[str] = []  # cytonorm only: the control samples
    targets: list[str]
    batch_key: str = ""  # not used by gaussnorm
    population: str | None = None  # gaussnorm: name of a gate every sample has; None = all events
    max_lms: Literal[1, 2, 3] = 2  # gaussnorm: the package's max.lms (peaks per channel)
    channels: list[str]
    group: str = "Normalized"
    cofactor: float | None = None  # for channels without a saved cofactor; None = recommended for the instrument
    condition_key: str | None = None  # cycombine: covariate to keep
    norm_method: Literal["scale", "rank"] = "scale"  # cycombine
    clusters: int = 10  # cytonorm: FlowSOM metaclusters of the model (package default 10); 0 = no clustering (QuantileNorm)
    evaluate: bool = True  # cyCombine's EMD reduction and MAD score of the result (any method; needs batch_key)


class UnmixPatch(BaseModel):
    enabled: bool


class ReportIn(BaseModel):
    sample_ids: list[str]
    format: Literal["pdf", "pptx", "png", "jpeg"] = "pdf"
    tree: bool = True  # the gating tree with counts (and the statistics next to it)
    plots: bool = True  # a plot of every gate on its parent population
    stats: bool = True  # the statistics added to the populations


class UnmixExtraIn(BaseModel):
    method: Literal["none", "wls", "poisson", "nnls", "percell"]
    sample_id: str | None = None  # percell: the unstained sample the autofluorescence spectra are extracted from
    gate_id: str | None = None  # and its population (None = all events)


class CompCheckIn(BaseModel):
    sample_id: str
    gate_id: str | None = None
    channels: list[str]
    segments: int = 4  # CompensAID defaults
    min_events: int = 50


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class PathIn(BaseModel):
    path: str


class WspIn(BaseModel):
    path: str
    sample_id: str | None = None  # a Gating-ML document names no data file: the sample its gates are added to


class FlowJoSaveIn(BaseModel):
    path: str
    sample_id: str | None = None  # .wspt: the sample whose gates become the template


class GateRefOpt(BaseModel):
    sid: str
    pop: str | None = None


class GateRef(BaseModel):
    sample_id: str
    gate_id: str


class OverlayLayerIn(BaseModel):
    sid: str
    pop: str | None = None
    depth: int = 0  # gating depth of the population (0 = all events)


class OverlayGridIn(BaseModel):
    x: str
    y: str
    bins: int = 256
    order: Literal["depth", "level", "all"] = "depth"
    layers: list[OverlayLayerIn]  # front to back


class FeatureRangeIn(BaseModel):
    items: list[GateRefOpt]
    channel: str


class SheetIn(BaseModel):
    columns: list[str]
    rows: list[list[str | float | None]]


class GatesDeleteIn(BaseModel):
    items: list[GateRef]


class ChorusIn(BaseModel):
    sample_ids: list[str] | None = None  # None = every open sample


UPLOAD_TYPES = (".fcs", ".csv", ".cwb", ".cwt", ".wsp", ".wspt", ".flowjo", ".acs", ".zip", ".xml")  # .xml: a FACSDiva experiment or a Gating-ML document
UPLOAD_MAX = int(os.environ.get("CYTOWB_UPLOAD_MAX_GB", "8")) * 2**30


def create_app(engine: Engine | None = None, sess: session_mod.Session | None = None) -> FastAPI:
    """`sess`: the browser session this instance belongs to in multi-user server mode (see session.py)."""
    engine = engine or Engine()
    app = FastAPI(title="IrisFlow")
    app.state.engine = engine
    # plot data is binary and mostly sparse (a 256 x 256 grid is 262 kB, a few kB compressed): matters over a slow link
    from starlette.middleware.gzip import GZipMiddleware
    app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)
    app.add_middleware(LangMiddleware)  # the language of the messages (cookie irisflow_lang)

    def user_path(path: str, write: bool = False) -> str:
        """The path a user gave, checked against what the session may read or write (multi-user mode only)."""
        if sess is None:
            return os.path.expanduser(path)
        full = sess.resolve(path)
        if not (sess.can_write(full) if write else sess.can_read(full)):
            raise HTTPException(403, tr("自分のフォルダの外には保存できません", "Cannot save outside your own folder") if write else tr("このフォルダは開けません(自分のフォルダと共有フォルダだけを開けます)", "This folder cannot be opened (only your own folder and the shared folders can be opened)"))
        return str(full)

    if sess is not None:
        def guard(path):
            if not sess.can_read(path):
                raise PermissionError(path)

        engine.path_guard = guard
    threading.Thread(target=warm_up, daemon=True).start()  # FlowKit import + default biex table
    lock = threading.RLock()

    def locked(fn):
        """Endpoints run in a thread pool; the engine is single-threaded state, so serialise access."""

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with lock:
                return fn(*args, **kwargs)

        return wrapper

    current = {"path": None}  # workspace file last saved or loaded; changes are auto-saved next to it
    if sess is not None:  # the session's own automatic save: restored when the browser comes back
        current["path"] = str(sess.root / "workspace.cwb")
        saved = sess.root / "workspace.autosave.cwb"
        if saved.is_file():
            try:
                workspace.load(engine, saved)
            except Exception:  # a broken save must not lock the user out
                pass

    def autosave():
        # a session's save also records an emptied workspace, or closed samples would come back
        if current["path"] and (engine.samples or sess is not None):
            p = Path(current["path"])
            try:
                # an opened auto-save file keeps saving onto itself rather than nesting names
                target = p if p.stem.endswith(".autosave") else p.with_name(p.stem + ".autosave.cwb")
                workspace.save(engine, target)
            except OSError:
                pass  # e.g. read-only folder: auto-save is best effort

    undo_stack: list[dict] = []
    redo_stack: list[dict] = []

    def undoable(fn):
        """Record the definitions before a change so it can be undone. Use inside @locked."""

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            before = engine.snapshot()
            result = fn(*args, **kwargs)  # an HTTPException leaves the history untouched
            if engine.snapshot() != before:
                undo_stack.append(before)
                del undo_stack[:-UNDO_DEPTH]
                redo_stack.clear()
                autosave()
            return result

        return wrapper

    def reset_history(fn):
        """Adding / removing samples or loading a workspace starts a new history."""

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            result = fn(*args, **kwargs)
            undo_stack.clear()
            redo_stack.clear()
            if sess is not None:  # the session must survive a restart of the server from here on
                autosave()
            return result

        return wrapper

    def sample_or_404(sid: str):
        try:
            return engine.samples[sid]
        except KeyError:
            raise HTTPException(404, "unknown sample")

    @app.get("/api/state")
    @locked
    def state():
        return engine.describe()

    @app.post("/api/samples")
    @locked
    @reset_history
    def add_sample(body: AddSample):
        path = user_path(body.path)
        added, skipped = [], []
        try:
            folder_csv = os.path.isdir(path) and body.csv
            if folder_csv:
                files = sorted(str(p) for p in Path(path).iterdir() if p.is_file() and p.suffix.lower() == ".csv")
                if not files:
                    raise HTTPException(400, "no .csv files in folder")
            elif os.path.isdir(path):
                files = sorted(str(p) for p in Path(path).rglob("*.fcs"))
                if not files:
                    raise HTTPException(400, "no .fcs files in folder")
            else:
                files = [path]
            used = {}
            for f in files:
                try:
                    # a folder (FlowJo: dragging a folder in makes a group named after it); sub-folders name their own
                    sample = engine.add_sample(f, group=Path(f).parent.name if len(files) > 1 or os.path.isdir(path) else None)
                except ValueError as exc:
                    if not folder_csv:
                        raise
                    skipped.append({"name": Path(f).name, "reason": str(exc)})  # e.g. a statistics table
                    continue
                name = presets.apply_automatic(engine, sample)  # the instrument's automatic compensation preset
                if name:
                    used[name] = used.get(name, 0) + 1
                added.append(engine.describe_sample(sample))
        except FileNotFoundError:
            raise HTTPException(404, f"file not found: {body.path}")
        except PermissionError:
            raise HTTPException(403, tr("このファイルは開けません(自分のフォルダと共有フォルダだけを開けます)", "This file cannot be opened (only files in your own folder and the shared folders can be opened)"))
        except ValueError as exc:  # a CSV that is not an event table
            raise HTTPException(400, str(exc))
        return {"added": added, "presets": used, "skipped": skipped}

    @app.delete("/api/samples/{sid}")
    @locked
    @reset_history
    def remove_sample(sid: str):
        sample_or_404(sid)
        engine.remove_sample(sid)
        return {"ok": True}

    @app.get("/api/samples/{sid}/grid")
    @locked
    def grid(sid: str, x: str, y: str, pop: str | None = None, bins: int = 256, also: str | None = None):
        sample_or_404(sid)
        if not 16 <= bins <= 1024:
            raise HTTPException(400, "bins out of range")
        try:
            g = engine.grid(sid, x, y, pop or None, bins, also or None)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return Response(g.astype("<u4").tobytes(), media_type="application/octet-stream")

    @app.post("/api/overlay-grid")
    @locked
    def overlay_grid(body: OverlayGridIn):
        """A 2-D overlay as one picture: for every pixel the layer it shows (0 = none), counted over all events."""
        if not 16 <= body.bins <= 1024:
            raise HTTPException(400, "bins out of range")
        for l in body.layers:
            sample_or_404(l.sid)
        try:
            g = engine.layer_grid([(l.sid, l.pop or None, l.depth) for l in body.layers], body.x, body.y, body.bins, body.order)
        except (KeyError, ValueError) as e:
            raise HTTPException(404 if isinstance(e, KeyError) else 400, str(e))
        return Response(g.tobytes(), media_type="application/octet-stream")

    @app.get("/api/samples/{sid}/hist")
    @locked
    def hist(sid: str, x: str, pop: str | None = None, bins: int = 256, also: str | None = None):
        sample_or_404(sid)
        if not 16 <= bins <= 4096:
            raise HTTPException(400, "bins out of range")
        try:
            h = engine.hist(sid, x, pop or None, bins, also or None)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return Response(h.astype("<u4").tobytes(), media_type="application/octet-stream")

    @app.get("/api/samples/{sid}/points")
    @locked
    def points(sid: str, x: str, y: str, pop: str | None = None):
        sample_or_404(sid)
        try:
            p = engine.points(sid, x, y, pop or None)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return Response(p.astype("<f4").tobytes(), media_type="application/octet-stream")

    @app.get("/api/axis")
    @locked
    def axis(channel: str):
        spec = engine.transforms.get(base_channel(channel))
        if spec is None:
            raise HTTPException(404, "unknown channel")
        return {"transform": spec.model_dump(), "ticks": ticks(spec)}

    @app.post("/api/samples/{sid}/axis-preview")
    @locked
    def axis_preview(sid: str, body: AxisPreviewIn):
        """Histogram of a channel on a scale that is being edited (nothing is changed): counts per bin, the tick
        marks and the raw values at the ends of the axis, as FlowJo's Customize Axis dialog previews them."""
        sample = sample_or_404(sid)
        if not engine.has_channel(sample, body.x):
            raise HTTPException(404, "unknown channel")
        if body.pop is not None and body.pop not in sample.gates:
            raise HTTPException(404, "unknown gate")
        bins = max(16, min(body.bins, 1024))
        v = np.asarray(engine.values(sample, body.x), dtype=np.float64)
        m = engine.mask(sample, body.pop)
        d = to_display(body.spec, v if m is None else v[m])
        d = d[np.isfinite(d)]
        counts = np.bincount(np.clip((d * bins).astype(np.int64), 0, bins - 1), minlength=bins)
        return {"counts": counts.tolist(), "ticks": ticks(body.spec), "shown": list(shown_range(body.spec)),
                "below": int((d < 0).sum()), "above": int((d > 1).sum()), "n": int(d.size)}

    @app.post("/api/transforms")
    @locked
    @undoable
    def set_transform(body: TransformIn):
        if body.channel not in engine.transforms:
            raise HTTPException(404, "unknown channel")
        try:
            engine.set_transforms([body.channel, *body.also], body.spec)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return engine.describe()

    @app.post("/api/samples/{sid}/compensation")
    @locked
    @undoable
    def set_compensation(sid: str, body: CompIn):
        sample = sample_or_404(sid)
        try:
            changed = engine.set_compensation(sid, enabled=body.enabled, matrix=body.matrix, scope=body.scope, group=body.group or None)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**engine.describe_sample(sample), "changed": changed}

    @app.post("/api/samples/{sid}/compensation/solve")
    @locked
    def solve_compensation(sid: str, body: CompSolveIn):
        sample_or_404(sid)
        try:
            return compwizard.solve_coefficient(engine, sid, body.matrix, body.row, body.col, body.target_display)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/samples/{sid}/comp-presets")
    @locked
    def list_presets(sid: str):
        sample = sample_or_404(sid)
        return {"fingerprint": presets.fingerprint(sample), "presets": presets.matching(sample)}

    @app.post("/api/samples/{sid}/comp-presets")
    @locked
    def save_preset(sid: str, body: PresetIn):
        sample = sample_or_404(sid)
        try:
            presets.save(sample, body.name, body.auto)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"fingerprint": presets.fingerprint(sample), "presets": presets.matching(sample)}

    @app.post("/api/comp-presets/{pid}/apply")
    @locked
    @undoable
    def apply_preset(pid: str, body: PresetApply):
        sample = sample_or_404(body.sample_id)
        try:
            changed = presets.apply(engine, pid, body.sample_id, body.scope)
        except KeyError:
            raise HTTPException(404, "unknown preset")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**engine.describe_sample(sample), "changed": changed}

    @app.delete("/api/comp-presets/{pid}")
    @locked
    def delete_preset(pid: str):
        try:
            presets.delete(pid)
        except KeyError:
            raise HTTPException(404, "unknown preset")
        return {"ok": True}

    @app.get("/api/samples/{sid}/compensation.csv")
    @locked
    def export_compensation(sid: str):
        sample = sample_or_404(sid)
        if sample.comp is None:
            raise HTTPException(404, "sample has no compensation matrix")
        text = table_mod.matrix_to_csv(sample.comp["detectors"], sample.comp["matrix"])
        name = Path(sample.name).stem + "_compensation.csv"
        return Response(text, media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    @app.post("/api/samples/{sid}/compensation/import")
    @locked
    @undoable
    def import_compensation(sid: str, body: CompCsvIn):
        sample = sample_or_404(sid)
        if sample.comp is None:
            raise HTTPException(400, "sample has no compensation matrix")
        try:
            matrix = table_mod.matrix_from_csv(body.text, sample.comp["detectors"])
            changed = engine.set_compensation(sid, matrix=matrix, scope=body.scope)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**engine.describe_sample(sample), "changed": changed}

    @app.post("/api/groups/sync")
    @locked
    @undoable
    def sync_group(body: SyncIn):
        engine.set_sync(body.group, body.on)
        return {**engine.describe(), "differs": body.on and engine.group_differs(body.group)}

    @app.get("/api/samples/{sid}/stats")
    @locked
    def stats(sid: str, channel: list[str] = Query(), pop: str | None = None):
        sample_or_404(sid)
        try:
            return {"stats": engine.stats(sid, pop or None, channel)}
        except KeyError as e:
            raise HTTPException(404, str(e))

    @app.post("/api/groups/save")
    @locked
    @undoable
    def save_group(body: GroupIn):
        """Create a group, or modify one (name, colour, samples in it, synchronised)."""
        try:
            engine.save_group(body.name, old=body.old, color=body.color, members=body.members, synced=body.synced,
                              criteria=None if body.criteria is None else [c.model_dump() for c in body.criteria])
        except ValueError as e:
            raise HTTPException(400, str(e))
        except KeyError as e:
            raise HTTPException(404, str(e))
        return engine.describe()

    @app.post("/api/groups/delete")
    @locked
    @undoable
    def delete_group(body: GroupDeleteIn):
        """Remove a group; the samples stay in the workspace."""
        try:
            engine.delete_group(body.name)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return engine.describe()

    @app.post("/api/groups/members")
    @locked
    @undoable
    def set_membership(body: MembersIn):
        """Put samples in a group or take them out of it."""
        try:
            engine.set_membership(body.group, body.sample_ids, body.on)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except KeyError as e:
            raise HTTPException(404, str(e))
        return engine.describe()

    @app.post("/api/samples/{sid}/move")
    @locked
    @undoable
    def move_sample(sid: str, body: MoveIn):
        """Reorder the sample list: place the sample before another one."""
        sample_or_404(sid)
        try:
            engine.move_sample(sid, body.before)
        except KeyError as e:
            raise HTTPException(404, str(e))
        return engine.describe()

    @app.post("/api/samples/{sid}/keywords")
    @locked
    @undoable
    def set_keyword(sid: str, body: KeywordIn):
        sample_or_404(sid)
        try:
            engine.set_keyword(sid, body.key, body.value)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return engine.describe()

    @app.post("/api/labels")
    @locked
    @undoable
    def set_label(body: LabelIn):
        """Rewrite the label ($PnS) of a parameter (FlowJo 11: Edit Parameter Labels). The files are not touched."""
        for sid in body.samples:
            sample_or_404(sid)
        done = [sid for sid in (body.samples or list(engine.samples)) if engine.set_label(sid, body.channel, body.label)]
        if not done:
            raise HTTPException(404, tr(f"パラメータ {body.channel} がありません", f"There is no parameter {body.channel}"))
        return engine.describe()

    @app.post("/api/keywords/bulk")
    @locked
    @undoable
    def set_keywords(body: KeywordBulkIn):
        """One keyword on several samples at once (FlowJo: copy value to group, Create Keyword Value Series)."""
        for sid in body.values:
            sample_or_404(sid)
        try:
            for sid, value in body.values.items():
                engine.set_keyword(sid, body.key, value)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return engine.describe()

    @app.post("/api/groups/by-keyword")
    @locked
    @undoable
    def group_by_keyword(body: KeywordIn):
        sizes = engine.group_by_keyword(body.key)
        return {**engine.describe(), "made": sizes}

    @app.post("/api/samples/sort")
    @locked
    @undoable
    def sort_samples(body: SortIn):
        """Sort all samples, or the samples of one group, by name, acquisition time, event count or a keyword."""
        try:
            engine.sort_samples(body.by, body.descending, body.group)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return engine.describe()

    @app.post("/api/groups/rename")
    @locked
    @undoable
    def rename_group(body: RenameIn):
        try:
            engine.rename_group(body.old, body.new)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return engine.describe()

    @app.post("/api/template/save")
    @locked
    def save_template(body: TemplateIn):
        sample_or_404(body.sample_id)
        path = user_path(body.path, write=True)
        if not path.endswith(".cwt"):
            path += ".cwt"
        workspace.save_template(engine, body.sample_id, path)
        return {"path": path}

    @app.post("/api/template/load")
    @locked
    @undoable
    def load_template(body: TemplateIn):
        sample_or_404(body.sample_id)
        path = user_path(body.path)
        if not os.path.isfile(path):
            raise HTTPException(404, "file not found")
        try:
            n = workspace.load_template(engine, body.sample_id, path)
        except (ValueError, KeyError) as e:
            raise HTTPException(400, str(e))
        return {"gates": n, **engine.describe()}

    @app.post("/api/samples/{sid}/apply-group")
    @locked
    @undoable
    def apply_group(sid: str, scope: Literal["group", "all"] = "group", group: str | None = None, gate: str | None = None):
        """`gate`: copy only this gate and what hangs below it (FlowJo: Copy analysis to group on one gate)."""
        sample = sample_or_404(sid)
        if gate is not None and gate not in sample.gates:
            raise HTTPException(404, "unknown gate")
        result = engine.apply_to_group(sid, everywhere=scope == "all", group=group or None, gate_id=gate)
        return {**result, **engine.describe()}

    @app.post("/api/samples/{sid}/gates/combinations")
    @locked
    @undoable
    def add_combinations(sid: str, body: CombinationIn):
        sample = sample_or_404(sid)
        known = set(sample.gates)
        try:
            made = engine.add_combinations(sid, body.gates)
        except KeyError:
            raise HTTPException(404, "gate not found")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**engine.describe(), **engine.share_new_gates(sid, known), "made": len(made)}

    @app.post("/api/samples/{sid}/gates")
    @locked
    @undoable
    def add_gate(sid: str, body: GateIn):
        sample = sample_or_404(sid)
        known = set(sample.gates)

        def made():
            # a synchronised group: the new gate goes to its other samples as well
            return {**engine.describe_sample(sample), **engine.share_new_gates(sid, known)}
        try:
            if body.kind == "bool":
                engine.add_gate(sid, Gate(name=body.name, kind="bool", op=body.op, operands=body.operands,
                                          parent_id=body.parent_id, color=engine.next_color(sid)))
                return made()
            if body.x_channel is None:
                raise ValueError("channel required")
            raw = engine.vertices_raw(body.x_channel, body.y_channel, body.vertices_display)
            if body.kind == "bisect":
                # FlowJo's Bisector: two adjacent, non-overlapping range gates that together cover everything
                if body.y_channel is not None or len(raw) != 1:
                    raise ValueError("bisector needs one channel and one point")
                label = next((c.label or c.name for c in sample.data.channels if c.name == base_channel(body.x_channel)), body.x_channel)
                cut = raw[0][0]
                for name, lo, hi in ((f"{label}−", -OPEN_END, cut), (f"{label}+", cut, OPEN_END)):
                    engine.add_gate(sid, Gate(name=name, kind="range", x_channel=body.x_channel, vertices=[[lo, 0.0], [hi, 0.0]],
                                              parent_id=body.parent_id, color=engine.next_color(sid)))
                return made()
            if body.kind in ("quad", "curly"):
                # one point: FlowJo's Quad (the arms stay straight and at right angles). Five points (crossing point
                # and one point on each arm): FlowJo's Spider, whose arms can be tilted one by one
                if body.y_channel is None or len(raw) not in (1, 5) or (body.kind == "curly" and len(raw) != 1):
                    raise ValueError("quad gate needs two channels and one point (spider: the crossing point and four arm points)")
                if body.kind == "curly":  # FlowJo: "both parameters must be fluorescent"
                    kinds = {c["name"]: c["kind"] for c in engine.describe_sample(sample)["channels"]}
                    if any(not kinds.get(base_channel(ch), "").startswith("fluoro") for ch in (body.x_channel, body.y_channel)):
                        raise ValueError(tr("カーリー四分割は、両方の軸が蛍光のパラメータのときに使えます", "A curly quad can be used only when both axes are fluorescence parameters"))
                labels = {c.name: (c.label or c.name) for c in sample.data.channels}
                # recomputed (OLS) channels are not in the file's parameter list: use their own name
                lx = labels.get(base_channel(body.x_channel), body.x_channel)
                ly = labels.get(base_channel(body.y_channel), body.y_channel)
                names = [f"Q1: {lx}− , {ly}+", f"Q2: {lx}+ , {ly}+", f"Q3: {lx}+ , {ly}−", f"Q4: {lx}− , {ly}−"]
                engine.add_quadrants(sid, body.x_channel, body.y_channel, raw[0], body.parent_id, names, curly=body.kind == "curly",
                                     arms=raw[1:] if len(raw) == 5 else None)
                return made()
            gate = Gate(
                name=body.name,
                kind=body.kind,
                x_channel=body.x_channel,
                y_channel=body.y_channel,
                vertices=raw,
                parent_id=body.parent_id,
                color=engine.next_color(sid),
            )
            engine.add_gate(sid, gate)
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
        return made()

    @app.post("/api/samples/{sid}/cluster-gates")
    @locked
    @undoable
    def add_cluster_gates(sid: str, body: ClusterGatesIn):
        """Clusters as populations: a range gate on the cluster-number parameter for every chosen cluster
        (number - 0.5 .. number + 0.5) and, for several clusters, a Boolean OR gate of them - the subset that the
        ordinary plots, statistics and layouts then work on. A cluster that already has its gate under the same
        parent is not made twice."""
        sample = sample_or_404(sid)
        known = set(sample.gates)
        ids = sorted({int(i) for i in body.clusters})
        if not ids or any(i < 1 for i in ids):
            raise HTTPException(400, tr("クラスタを 1 つ以上選んでください", "Choose at least one cluster"))
        if not engine.has_channel(sample, body.cluster):
            raise HTTPException(404, "unknown channel")
        if body.parent_id is not None and body.parent_id not in sample.gates:
            raise HTTPException(404, "unknown gate")
        try:
            parts = []
            for i in ids:
                name = derive.cluster_label(sample, body.cluster, i)
                old = next((g for g in sample.gates.values() if g.parent_id == body.parent_id and g.kind == "range"
                            and g.x_channel == body.cluster and g.vertices == [[i - 0.5, 0.0], [i + 0.5, 0.0]]), None)
                if old is None:
                    old = engine.add_gate(sid, Gate(name=name, kind="range", x_channel=body.cluster, vertices=[[i - 0.5, 0.0], [i + 0.5, 0.0]],
                                                    parent_id=body.parent_id, color=engine.next_color(sid)))
                parts.append(old)
            made_id = parts[0].id
            if len(parts) > 1 and body.union:
                want = {g.id for g in parts}
                union = next((g for g in sample.gates.values() if g.parent_id == body.parent_id and g.kind == "bool" and g.op == "or"
                              and set(g.operands) == want), None)  # the same clusters merged before: not made twice
                union = union or engine.add_gate(sid, Gate(name=f"{body.cluster} {'+'.join(str(i) for i in ids)}", kind="bool", op="or",
                                                  operands=[g.id for g in parts], parent_id=body.parent_id, color=engine.next_color(sid)))
                made_id = union.id
        except (KeyError, ValueError) as e:
            raise HTTPException(400, str(e))
        return {**engine.describe_sample(sample), **engine.share_new_gates(sid, known), "gate_id": made_id}

    @app.patch("/api/samples/{sid}/gates/{gid}")
    @locked
    @undoable
    def patch_gate(sid: str, gid: str, body: GatePatch):
        sample = sample_or_404(sid)
        gate = sample.gates.get(gid)
        if gate is None:
            raise HTTPException(404, "unknown gate")
        changes = {}
        if body.name is not None:
            changes["name"] = body.name
        if body.color is not None:
            changes["color"] = body.color
        if body.detached is not None:
            changes["detached"] = body.detached
        if body.label_offset is not None:
            if len(body.label_offset) != 2 or not all(abs(v) <= 2 for v in body.label_offset):
                raise HTTPException(400, "label offset must be two numbers in display units")
            changes["label_offset"] = body.label_offset
        if body.stat_nodes is not None:
            seen, nodes = set(), []
            for n in body.stat_nodes:  # no duplicates
                key = (n.stat, n.channel, n.of, n.amount if n.stat == "percentile" else None)
                if key not in seen:
                    seen.add(key)
                    nodes.append(n)
            changes["stat_nodes"] = nodes
        if body.vertices is not None:
            if gate.kind == "bool" or (len(body.vertices) != len(gate.vertices) and gate.kind != "quad") or any(len(v) != 2 for v in body.vertices):
                raise HTTPException(400, "wrong number of vertices")
            changes["vertices"] = body.vertices
        if body.vertices_display is not None and gate.kind == "bool":
            raise HTTPException(400, "boolean gates have no geometry")
        if body.vertices_display is not None:
            changes["vertices"] = engine.vertices_raw(gate.x_channel, gate.y_channel, body.vertices_display)
            want = len(gate.vertices) if gate.kind not in ("polygon", "quad") else None  # a quadrant may gain or lose its arm points
            if (want is not None and len(changes["vertices"]) != want) or len(changes["vertices"]) < (3 if gate.kind == "polygon" else 1):
                raise HTTPException(400, "wrong number of vertices")
        try:
            engine.update_gate(sid, gid, **changes)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return engine.describe_sample(sample)

    @app.delete("/api/samples/{sid}/gates/{gid}")
    @locked
    @undoable
    def delete_gate(sid: str, gid: str, linked: bool = False):
        """`linked`: a quadrant is deleted together with the other quadrants of its crosshair (one undo step)."""
        sample = sample_or_404(sid)
        if gid not in sample.gates:
            raise HTTPException(404, "unknown gate")
        link = sample.gates[gid].link_id if linked else None
        for g in [g.id for g in sample.gates.values() if link is not None and g.link_id == link] or [gid]:
            if g in sample.gates:
                engine.delete_gate(sid, g)
        return engine.describe_sample(sample)

    @app.post("/api/samples/{sid}/gates/{gid}/stat-to-group")
    @locked
    @undoable
    def stat_to_group(sid: str, gid: str, index: int, scope: Literal["group", "all"] = "group", group: str | None = None):
        """One statistic node of a population to the same population of the group's other samples."""
        sample = sample_or_404(sid)
        if gid not in sample.gates or not 0 <= index < len(sample.gates[gid].stat_nodes):
            raise HTTPException(404, "unknown statistic")
        result = engine.copy_stat_to_group(sid, gid, index, everywhere=scope == "all", group=group or None)
        return {**result, **engine.describe()}

    @app.post("/api/gates/delete")
    @locked
    @undoable
    def delete_gates(body: GatesDeleteIn):
        """Several gates (of one or more samples) in one undo step. A gate that went with its parent is skipped."""
        for it in body.items:
            sample_or_404(it.sample_id)
        n = 0
        for it in body.items:
            if it.gate_id in engine.samples[it.sample_id].gates:
                engine.delete_gate(it.sample_id, it.gate_id)
                n += 1
        return {"deleted": n, **engine.describe()}

    @app.post("/api/samples/{sid}/export-h5ad")
    @locked
    def export_h5ad(sid: str, body: H5adIn):
        """The sample or one population as an AnnData file: X = transformed, raw = linear values (as SCALA)."""
        from urllib.parse import quote

        from . import h5ad

        sample = sample_or_404(sid)
        if body.pop and body.pop not in sample.gates:
            raise HTTPException(404, "unknown gate")
        try:
            data = h5ad.export(engine, sid, [r.model_dump() for r in body.rows] or None, body.pop or None)
        except ImportError as e:
            raise HTTPException(501, tr(f"h5ad の書き出しに必要なライブラリが入っていません: {e.name}", f"A library needed for the h5ad export is not installed: {e.name}"))
        except ValueError as e:
            raise HTTPException(400, str(e))
        stem = Path(sample.name).stem + (f"_{sample.gates[body.pop].name}" if body.pop else "")
        stem = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in stem)
        return Response(data, media_type="application/octet-stream",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(stem)}.h5ad"})

    @app.get("/api/samples/{sid}/export")
    @locked
    def export_population(sid: str, pop: str | None = None, format: Literal["fcs", "csv"] = "fcs", compact: bool = False, name: str | None = None,
                          membership: bool = False):
        """`name`: the file name without its extension (FlowJo: naming the exported files from keywords).
        `membership`: add a 0 / 1 column for every population of the sample."""
        sample = sample_or_404(sid)
        if pop and pop not in sample.gates:
            raise HTTPException(404, "unknown gate")
        data = table_mod.export_population(engine, sid, pop or None, format, compact, membership)
        stem = Path(sample.name).stem + (f"_{sample.gates[pop].name}" if pop else "")
        if format == "csv":
            stem = "export_" + stem  # FlowJo's naming; SCALA takes the sample id from the part after "export_"
        if name and name.strip():
            stem = name.strip()
        stem = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in stem)
        from urllib.parse import quote

        return Response(data, media_type="application/octet-stream" if format == "fcs" else "text/csv",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(stem)}.{format}"})

    def describe_unmix():
        u = engine.unmixing
        if u:
            # texts are written here in the language of the request; the workspace keeps the numbers behind them
            from .engine import quality_warnings
            every = [tr("すべてのイベント", "All events"), "すべてのイベント", "All events"]
            fluors = [{**f, "quality": {**f["quality"], "warnings": quality_warnings(f["quality"])}} if f.get("quality") else f for f in u["fluors"]]
            u = {**u, "fluors": fluors}
            src = (u.get("extra") or {}).get("af_source")
            for name in every[1:]:
                if src and src.endswith(f" › {name}"):
                    u["extra"] = {**u["extra"], "af_source": src[:-len(name)] + every[0]}
        return {"unmixing": u, **engine.unmixing_qc(),
                "applies_to": [s.id for s in engine.samples.values() if engine.unmixed_names(s)] if u else []}

    @app.get("/api/unmix")
    @locked
    def get_unmix():
        return describe_unmix()

    @app.post("/api/unmix/from-file")
    @locked
    @undoable
    def unmix_from_file(body: PathIn):
        """`path` carries the sample id whose embedded reference spectra are used."""
        sample_or_404(body.path)
        try:
            engine.set_unmixing(engine.unmixing_from_file(body.path))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**describe_unmix(), **engine.describe()}

    @app.post("/api/unmix/spectrum")
    @locked
    @undoable
    def unmix_spectrum(body: SpectrumIn):
        sample = sample_or_404(body.sample_id)
        if body.neg_sample_id is not None:
            sample_or_404(body.neg_sample_id)
        cur = engine.unmixing
        detectors = cur["detectors"] if cur else (body.detectors or engine.default_detectors(sample))
        try:
            spectrum = engine.control_spectrum(body.sample_id, body.pos_gate, detectors, body.neg_sample_id, body.neg_gate)
            entry = {"name": body.name.strip(), "spectrum": spectrum, "source": body.source}
            if body.source == "control" and body.neg_sample_id is not None:
                # kept with the spectrum: the populations (used again for the spreading matrix) and the checks on them
                entry["control"] = {"sample_id": body.sample_id, "pos_gate": body.pos_gate,
                                    "neg_sample_id": body.neg_sample_id, "neg_gate": body.neg_gate}
                entry["quality"] = engine.control_quality(body.sample_id, body.pos_gate, detectors, body.neg_sample_id, body.neg_gate)
            fluors = list(cur["fluors"]) if cur else []
            at = next((i for i, f in enumerate(fluors) if f["name"] == entry["name"]), None)
            if at is None:
                fluors.append(entry)
            else:
                fluors[at] = entry  # re-measuring a fluorochrome keeps its position
            engine.set_unmixing({"detectors": list(detectors), "fluors": fluors, "enabled": cur["enabled"] if cur else True,
                                 **({"extra": cur["extra"]} if cur and cur.get("extra") else {})})
        except (ValueError, KeyError) as e:
            raise HTTPException(400, str(e))
        return {**describe_unmix(), **engine.describe()}

    @app.delete("/api/unmix/spectrum")
    @locked
    @undoable
    def unmix_remove(name: str):
        cur = engine.unmixing
        if not cur or all(f["name"] != name for f in cur["fluors"]):
            raise HTTPException(404, "unknown fluorochrome")
        engine.set_unmixing({**cur, "fluors": [f for f in cur["fluors"] if f["name"] != name]})
        return {**describe_unmix(), **engine.describe()}

    @app.patch("/api/unmix")
    @locked
    @undoable
    def unmix_enable(body: UnmixPatch):
        if not engine.unmixing:
            raise HTTPException(404, "no unmixing defined")
        engine.set_unmixing({**engine.unmixing, "enabled": body.enabled})
        return {**describe_unmix(), **engine.describe()}

    @app.delete("/api/unmix")
    @locked
    @undoable
    def unmix_clear():
        engine.set_unmixing(None)
        return {**describe_unmix(), **engine.describe()}

    @app.get("/api/unmix/catalog")
    @locked
    def spectra_catalog():
        """Saved sets of reference spectra (per user, outside the workspace)."""
        return {"sets": spectra_lib.listing(engine)}

    @app.post("/api/unmix/catalog")
    @locked
    def spectra_save(body: SpectraSaveIn):
        try:
            spectra_lib.save(engine, body.name, body.sample_id)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"sets": spectra_lib.listing(engine)}

    @app.delete("/api/unmix/catalog/{set_id}")
    @locked
    def spectra_delete(set_id: str):
        try:
            spectra_lib.delete(set_id)
        except KeyError:
            raise HTTPException(404, "unknown set")
        return {"sets": spectra_lib.listing(engine)}

    @app.post("/api/unmix/catalog/{set_id}/apply")
    @locked
    @undoable
    def spectra_apply(set_id: str, body: SpectraApplyIn):
        try:
            taken = spectra_lib.apply(engine, set_id, body.mode, body.names)
        except KeyError:
            raise HTTPException(404, "unknown set")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**describe_unmix(), **engine.describe(), "taken": taken, "sets": spectra_lib.listing(engine)}

    @app.post("/api/unmix/extra")
    @locked
    @undoable
    def unmix_extra(body: UnmixExtraIn):
        """A second set of unmixed channels computed by the R package AutoSpectral, next to the OLS ones: weighted
        least squares, or per-cell autofluorescence with spectra extracted here from an unstained population."""
        cur = engine.unmixing
        if not cur or not cur["fluors"]:
            raise HTTPException(404, "no unmixing defined")
        base = {k: v for k, v in cur.items() if k != "extra"}
        try:
            if body.method == "none":
                engine.set_unmixing(base)
            elif body.method == "nnls":  # scipy, no R
                import scipy

                engine.set_unmixing({**base, "extra": {"method": "nnls", "version": f"scipy {scipy.__version__}"}})
            elif body.method in ("wls", "poisson"):
                if not rbridge.has("AutoSpectral"):
                    raise HTTPException(501, tr("この環境では R の AutoSpectral が使えません(サーバ版のみの機能です)", "The R package AutoSpectral is not available in this environment (available only in the server version)"))
                engine.set_unmixing({**base, "extra": {"method": body.method, "version": rbridge.capabilities()["packages"]["AutoSpectral"]}})
            else:
                if not rbridge.has("AutoSpectral", "AutoSpectralRcpp", "FlowSOM"):
                    raise HTTPException(501, tr("この環境では R の AutoSpectral / AutoSpectralRcpp が使えません(サーバ版のみの機能です)", "The R packages AutoSpectral / AutoSpectralRcpp are not available in this environment (available only in the server version)"))
                sample = sample_or_404(body.sample_id or "")
                if body.gate_id is not None and body.gate_id not in sample.gates:
                    raise HTTPException(404, "unknown gate")
                if not set(cur["detectors"]) <= {c.name for c in sample.data.channels}:
                    raise HTTPException(400, tr("このサンプルには定義の検出器がそろっていません", "This sample does not have all the detectors of the definition"))
                fluors = [f for f in cur["fluors"] if f["source"] != "autofluorescence"]
                if not fluors:
                    raise HTTPException(400, tr("色素のスペクトルが 1 本以上必要です", "At least one fluorochrome spectrum is needed"))
                mask = engine.mask(sample, body.gate_id)
                idx = np.flatnonzero(mask) if mask is not None else np.arange(sample.data.n_events)
                n_pop = int(idx.size)
                if n_pop > rbridge.AUTOSPECTRAL_AF_EVENTS:
                    idx = np.sort(np.random.default_rng(0).choice(idx, size=rbridge.AUTOSPECTRAL_AF_EVENTS, replace=False))
                rows = [sample.data.channel_index(d) for d in cur["detectors"]]
                raw = np.asarray(sample.data.events[rows], dtype=np.float32)[:, idx].T
                af = rbridge.autospectral_af(raw, np.asarray([f["spectrum"] for f in fluors], dtype=np.float64))
                gate = sample.gates[body.gate_id].name if body.gate_id else tr("すべてのイベント", "All events")
                engine.set_unmixing({**base, "extra": {
                    "method": "percell", "af": af["spectra"], "basis": engine.af_basis(base), "version": af["version"],
                    "af_source": f"{sample.name} › {gate}", "af_events": af["events"], "af_population": n_pop}})
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        return {**describe_unmix(), **engine.describe()}

    @app.post("/api/compcheck")
    @locked
    def comp_check(body: CompCheckIn):
        """CompensAID on a compensated / unmixed population; nothing is changed."""
        sample = sample_or_404(body.sample_id)
        if body.gate_id is not None and body.gate_id not in sample.gates:
            raise HTTPException(404, "unknown gate")
        if not rbridge.has("flowCore", "CompensAID", "PeacoQC"):
            raise HTTPException(501, tr("この環境では R の CompensAID が使えません(サーバ版のみの機能です)", "The R package CompensAID is not available in this environment (available only in the server version)"))
        try:
            return rbridge.compensaid(engine, body.sample_id, body.gate_id, body.channels, body.segments, body.min_events)
        except (ValueError, KeyError) as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))

    @app.get("/api/unmix/residuals")
    @locked
    def unmix_residuals(sample_id: str, gate_id: str | None = None):
        sample = sample_or_404(sample_id)
        if gate_id is not None and gate_id not in sample.gates:
            raise HTTPException(404, "unknown gate")
        try:
            return engine.unmixing_residuals(sample_id, gate_id)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/unmix/spread")
    @locked
    def unmix_spread():
        return engine.unmixing_spread()

    @app.post("/api/unmix/to-compensation")
    @locked
    @undoable
    def unmix_to_compensation():
        try:
            done = engine.unmixing_to_compensation()
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"applied": done, **engine.describe()}

    def wizard_args(body: WizardIn):
        for sid in [c.sample_id for c in body.controls] + ([body.unstained_id] if body.unstained_id else []):
            sample_or_404(sid)
        controls = []
        for c in body.controls:
            thr = c.threshold
            if c.threshold_display is not None:
                if base_channel(c.detector) not in engine.transforms:
                    raise HTTPException(404, "unknown channel")
                thr = float(from_display(engine.spec(c.detector), np.array([min(max(c.threshold_display, 0.0), 1.0)]))[0])
            upper = c.upper
            if c.upper_display is not None:
                upper = float(from_display(engine.spec(c.detector), np.array([min(max(c.upper_display, 0.0), 1.0)]))[0])
            controls.append({"sample_id": c.sample_id, "detector": c.detector, "threshold": thr, "upper": upper})
        return controls, body.unstained_id, body.parent or None, body.negative, body.positive

    @app.get("/api/compwizard")
    @locked
    def wizard_suggest(parent: str | None = None):
        return compwizard.suggest(engine, parent or None)

    @app.post("/api/compwizard/preview")
    @locked
    def wizard_preview(body: WizardIn):
        try:
            return compwizard.compute(engine, *wizard_args(body))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/compwizard/spread")
    @locked
    def wizard_spread(body: WizardIn):
        """Spillover spreading matrix (Nguyen et al. 2013) of the controls, compensated with the wizard's matrix."""
        try:
            given = (body.detectors, body.matrix) if body.detectors and body.matrix else None
            return compwizard.compute(engine, *wizard_args(body), spread=True, spread_matrix=given)["spread"]
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/compwizard/autogate/settings")
    def wizard_autogate_settings():
        """The settings of AutoSpill's scatter gate: package default, lowest, highest, whole number."""
        return {k: {"default": v[0], "min": v[1], "max": v[2], "whole": v[3]} for k, v in rbridge.AUTOGATE_SETTINGS.items()}

    @app.post("/api/compwizard/autogate")
    @locked
    @undoable
    def wizard_autogate(body: WizardIn):
        """A scatter gate for every control (and the unstained control), found by AutoSpill's own gating and added
        as an ordinary polygon gate, to be used as the parent population of the wizard."""
        if not rbridge.has("autospill"):
            raise HTTPException(501, tr("この環境では R の autospill が使えません(サーバ版のみの機能です)", "The R package autospill is not available in this environment (available only in the server version)"))
        controls, unstained_id, *_ = wizard_args(body)
        try:
            return {**rbridge.autospill_gates(engine, controls, unstained_id, body.gate_settings, body.gate_scale), **engine.describe()}
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))

    @app.post("/api/compwizard/apply")
    @locked
    @undoable
    def wizard_apply(body: WizardIn):
        try:
            result = compwizard.apply(engine, *wizard_args(body), scope=body.scope)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {"applied": result["applied"], "missing": result["missing"], **engine.describe()}

    @app.get("/api/derive/methods")
    def derive_methods():
        return derive.describe_methods()

    @app.get("/api/samples/{sid}/unusable")
    @locked
    def unusable_parameters(sid: str, pop: str | None = None):
        """Fluorescence and scatter parameters the algorithms cannot take for this population (see derive.unusable)."""
        sample = sample_or_404(sid)
        if pop and pop not in sample.gates:
            raise HTTPException(404, "unknown gate")
        names = [c["name"] for c in engine.channels(sample) if c["kind"] in ("fluoro", "fluoro_ols", "scatter")]
        return {"unusable": derive.unusable(engine, sample, names, engine.mask(sample, pop) if pop else None)}

    @app.post("/api/derive/concatenate")
    @locked
    @reset_history
    def derive_concatenate(body: ConcatIn):
        for it in body.items:
            s = sample_or_404(it.sample_id)
            if it.gate_id and it.gate_id not in s.gates:
                raise HTTPException(404, "unknown gate")
        if body.max_per_sample is not None and body.max_per_sample < 1:
            raise HTTPException(400, "max_per_sample must be positive")
        try:
            path = derive.concatenate(engine, [it.model_dump() for it in body.items], body.name.strip() or "concatenated",
                                      max_per_sample=body.max_per_sample, seed=body.seed, keywords=body.keywords)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        sample = engine.add_sample(str(path), group=body.group.strip() or "Concatenated")
        autosave()
        return {"path": str(path), "sample_id": sample.id, "sources": derive.sources(sample), **engine.describe()}

    @app.get("/api/progress")
    def derive_progress():
        """Stage and fraction of the running reduction / clustering (not locked: asked while it runs)."""
        import time

        p = dict(derive.progress_state())
        return {"stage": p["stage"], "fraction": p.get("fraction"), "elapsed": time.time() - p["started"]} if p.get("stage") else {}

    @app.post("/api/samples/{sid}/runs/keep")
    @locked
    @reset_history
    def keep_run(sid: str, body: RunKeepIn):
        """Keep a result under its own name (computing the method again replaces only the unnamed one)."""
        sample_or_404(sid)
        try:
            new = derive.keep_run(engine, sid, body.parameters, body.name)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        autosave()
        return {"parameters": new, **engine.describe()}

    @app.get("/api/samples/{sid}/kinetics")
    @locked
    def kinetics(sid: str, channel: str, pop: str | None = None, bins: int = 100, window: int = 1,
                 b0: float | None = None, b1: float | None = None, format: Literal["json", "csv"] = "json"):
        """A parameter along the acquisition time of a population: interval medians, moving average, baseline, peak, area."""
        sample = sample_or_404(sid)
        if pop is not None and pop not in sample.gates:
            raise HTTPException(404, "unknown gate")
        try:
            result = kinetics_mod.run(engine, sid, channel, pop, bins, window, b0, b1)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if format == "csv":
            return Response(kinetics_mod.to_csv(result), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="kinetics.csv"'})
        return result

    @app.get("/api/samples/{sid}/combinations")
    @locked
    def combinations_figure(sid: str, key: str | None = None, group: str | None = None, keyword: str | None = None,
                            format: Literal["json", "csv"] = "json"):
        """Shares of a population over every combination of its combination gates, for the samples of a group."""
        sample_or_404(sid)
        try:
            result = combos_mod.run(engine, sid, key, group, keyword)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if format == "csv":
            return Response(combos_mod.to_csv(result), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="combinations.csv"'})
        return result

    @app.post("/api/derived-parameter")
    @locked
    @reset_history
    def derived_parameter(body: DerivedParamIn):
        """Add a parameter computed from others (a ratio, a difference, ...) to the samples."""
        for sid in body.sample_ids:
            sample_or_404(sid)
        try:
            result = derive.derived_parameter(engine, body.sample_ids, body.name, body.expr)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        autosave()
        return {**result, **engine.describe()}

    @app.post("/api/derived-parameter/drop")
    @locked
    @reset_history
    def drop_derived_parameter(body: DerivedParamIn):
        try:
            for sid in body.sample_ids:
                sample_or_404(sid)
                derive.drop_derived_parameter(engine, sid, body.name)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        autosave()
        return engine.describe()

    @app.post("/api/samples/{sid}/cluster-names")
    @locked
    @undoable
    def set_cluster_names(sid: str, body: ClusterNamesIn):
        """Name clusters of a cluster parameter (shown in legends, tables and on the populations made from them)."""
        sample_or_404(sid)
        try:
            derive.set_cluster_names(engine, sid, body.cluster, body.names)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return engine.describe()

    @app.post("/api/samples/{sid}/runs/map")
    @locked
    def link_run(sid: str, body: RunMapIn):
        """Tie a clustering result to the map it opens on (or untie it)."""
        sample_or_404(sid)
        try:
            derive.link_run(engine, sid, body.parameters, body.map)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        autosave()
        return engine.describe()

    @app.post("/api/samples/{sid}/runs/drop")
    @locked
    @reset_history
    def drop_run(sid: str, body: RunKeepIn):
        sample_or_404(sid)
        try:
            derive.drop_run(engine, sid, body.parameters)
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        autosave()
        return engine.describe()

    @app.post("/api/derive/run")
    @locked
    @reset_history
    def derive_run(body: DeriveIn):
        sample_or_404(body.sample_id)
        try:
            result = derive.run(engine, body.sample_id, body.method, body.channels, body.params, body.seed,
                                prep=body.prep.model_dump() if body.prep else None, auto_k=body.auto_k, gate_id=body.gate_id)
        except RuntimeError as e:  # the R side of the automatic FlowSOM cluster number
            raise HTTPException(501 if "使えません" in str(e) or "not available" in str(e) else 500, str(e))
        except ImportError as e:
            raise HTTPException(501, tr(f"この解析に必要なライブラリが入っていません: {e.name}(requirements-advanced.txt を参照)", f"A library needed for this analysis is not installed: {e.name} (see requirements-advanced.txt)"))
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        autosave()
        return {**result, **engine.describe()}

    @app.get("/api/derive/maps")
    @locked
    def derive_maps():
        """Trained FlowSOM maps kept with the workspace (without their numbers)."""
        return {"maps": [derive.describe_map(m) for m in engine.maps]}

    @app.post("/api/derive/maps/{mid}/apply")
    @locked
    @reset_history
    def derive_map_apply(mid: str, body: MapApplyIn):
        """Assign the cells of other samples to a trained FlowSOM map (same nodes and metaclusters)."""
        for sid in body.sample_ids:
            sample_or_404(sid)
        try:
            result = derive.apply_map(engine, mid, body.sample_ids)
        except KeyError:
            raise HTTPException(404, "unknown map")
        except ImportError as e:
            raise HTTPException(501, tr(f"この解析に必要なライブラリが入っていません: {e.name}", f"A library needed for this analysis is not installed: {e.name}"))
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        finally:
            derive.progress(None)
        autosave()
        return {**result, **engine.describe()}

    @app.post("/api/samples/{sid}/embedsom")
    @locked
    @reset_history
    def derive_embedsom(sid: str, body: EmbedSomIn):
        """EmbedSOM map on the FlowSOM map of this sample and population (R package EmbedSOM)."""
        sample = sample_or_404(sid)
        if body.gate_id is not None and body.gate_id not in sample.gates:
            raise HTTPException(404, "unknown gate")
        try:
            result = derive.embedsom(engine, sid, body.gate_id)
        except RuntimeError as e:
            raise HTTPException(501, str(e))
        except (ValueError, OSError) as e:
            raise HTTPException(400, str(e))
        finally:
            derive.progress(None)
        autosave()
        return {**result, **engine.describe()}

    @app.delete("/api/derive/maps/{mid}")
    @locked
    def derive_map_delete(mid: str):
        engine.maps = [m for m in engine.maps if m["id"] != mid]
        autosave()
        return {"maps": [derive.describe_map(m) for m in engine.maps]}

    @app.post("/api/guided/{step}")
    @locked
    def guided_step(step: Literal["classify", "analyze", "select", "prepare", "distributions"], body: GuidedIn):
        """Steps of the guided preparation; nothing is stored, the browser keeps the table."""
        sample = sample_or_404(body.sample_id)
        rows = [r.model_dump() for r in body.rows]
        try:
            if step == "classify":
                kind = guided.scale_type(engine, sample)
                inst = guided.instrument(engine, sample)
                cofactor = body.cofactor if body.cofactor and body.cofactor > 0 else guided.COFACTORS[inst]
                rows = guided.classify(engine, sample, cofactor)
                if kind == "scale":  # FlowJo scale values are already transformed
                    rows = [{**r, "transform": "none"} for r in rows]
                return {"rows": rows, "scale_type": kind, "instrument": inst, "cofactor": cofactor, "cofactors": guided.COFACTORS}
            if step == "analyze":
                return {"rows": guided.analyze(engine, sample, rows, body.seed)}
            if step == "select":
                return guided.select(engine, sample, rows, body.metric, body.n, body.balance, body.skip_flagged, body.seed)
            if not body.prep:
                raise HTTPException(400, "prep is required")
            if step == "distributions":
                return guided.distributions(engine, sample, body.prep.model_dump())
            x, info = guided.prepare(engine, sample, body.prep.model_dump())
            return {**info, "n_events": int(x.shape[0]), "n_columns": int(x.shape[1])}
        except ImportError as e:
            raise HTTPException(501, tr(f"この解析に必要なライブラリが入っていません: {e.name}", f"A library needed for this analysis is not installed: {e.name}"))
        except ValueError as e:
            raise HTTPException(400, str(e))
        except RuntimeError as e:  # the R side of Harmony
            raise HTTPException(501 if "使えません" in str(e) or "not available" in str(e) else 500, str(e))

    @app.get("/api/auth/me")
    def auth_me():
        """Without accounts (this computer's own app, or a server run with CYTOWB_AUTH=0) nobody logs in. On a server
        with accounts this path is answered before it gets here (session.MultiUser)."""
        return {"enabled": False, "user": None, "admin": False, "must_change": False}

    @app.get("/api/capabilities")
    def capabilities():
        """What optional back ends this installation has. R is never required: without it the R features are hidden."""
        import importlib.util

        from . import __version__

        return {"multiuser": sess is not None, "roots": sess.roots() if sess is not None else [],
                "version": __version__, "downloads": DOWNLOADS is not None, "idle_exit": IDLE_EXIT > 0,
                "r": rbridge.capabilities(),
                "python": {m: importlib.util.find_spec(m) is not None for m in ("umap", "openTSNE", "flowsom", "phenograph", "pacmap", "MulticoreTSNE")}}

    @app.get("/api/downloads")
    def downloads():
        """The standalone versions this server offers (none unless CYTOWB_DOWNLOADS is set)."""
        return {"files": _download_files()}

    @app.get("/api/downloads/{name}")
    def download_file(name: str):
        from starlette.responses import FileResponse

        if DOWNLOADS is None or name not in {f["name"] for f in _download_files()}:  # only the listed names: no paths
            raise HTTPException(404, tr("そのファイルはありません", "No such file"))
        return FileResponse(DOWNLOADS / name, media_type="application/octet-stream", filename=name)

    last_seen = {"t": time.monotonic()}

    @app.get("/api/ping")
    def ping():
        """An open page says it is still there (see IDLE_EXIT)."""
        return {"ok": True}

    if IDLE_EXIT > 0:
        @app.middleware("http")
        async def touch(request: Request, call_next):  # any request counts, the page's ping every 30 s included
            last_seen["t"] = time.monotonic()
            return await call_next(request)

    if IDLE_EXIT > 0 and sess is None:
        def idle_watch():
            while True:
                time.sleep(10)
                if time.monotonic() - last_seen["t"] > IDLE_EXIT:
                    # nobody is looking any more: keep what is open, then stop
                    try:
                        with lock:
                            if engine.samples:
                                if current["path"]:
                                    autosave()
                                else:
                                    folder = Path(os.path.expanduser("~/Irisflow/workspaces"))
                                    folder.mkdir(parents=True, exist_ok=True)
                                    workspace.save(engine, folder / f"closed_{time.strftime('%Y%m%d_%H%M%S')}.autosave.cwb")
                    finally:
                        os._exit(0)

        threading.Thread(target=idle_watch, daemon=True).start()

    @app.get("/api/samples/{sid}/time-medians")
    @locked
    def sample_time_medians(sid: str, bins: int = 100):
        """Medians of the parameters along the acquisition, for the sample properties window (no R needed)."""
        return engine.time_medians(sample_or_404(sid), max(2, min(bins, 500)))

    @app.post("/api/samples/{sid}/quality")
    @locked
    def sample_quality(sid: str):
        """The sample quality badge: PeacoQC (package defaults) on all fluorescence parameters; nothing is removed."""
        sample = sample_or_404(sid)
        if not rbridge.has("flowCore", "PeacoQC"):
            raise HTTPException(501, tr("この環境では R の PeacoQC が使えません(取得の品質チェックはサーバ版のみの機能です)", "The R package PeacoQC is not available in this environment (the acquisition quality check is available only in the server version)"))
        try:
            rbridge.quality(engine, sid)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        autosave()
        return engine.describe_sample(sample)

    @app.post("/api/derive/qc/{method}")
    @locked
    @reset_history
    def derive_qc(method: Literal["peacoqc", "flowai"], body: QcIn):
        sample = sample_or_404(body.sample_id)
        spec = rbridge.QC[method]
        if not rbridge.has("flowCore", spec["package"]):
            raise HTTPException(501, tr(f"この環境では R の {spec['package']} が使えません(サーバ版のみの機能です)", f"The R package {spec['package']} is not available in this environment (available only in the server version)"))
        try:
            result = rbridge.qc(engine, body.sample_id, method, body.channels)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        par = spec["parameter"]
        if body.gate and not any(g.x_channel == par for g in sample.gates.values()):
            engine.add_gate(sample.id, Gate(name=f"{par} good", kind="range", x_channel=par, vertices=[[0.5, 0.0], [1.5, 0.0]],
                                            color=engine.next_color(sample.id)))
        autosave()
        return {**result, **engine.describe()}

    @app.get("/api/derive/cofactors")
    @locked
    def get_cofactors():
        return {"cofactors": engine.cofactors}

    @app.post("/api/derive/cofactors/estimate")
    @locked
    @undoable
    def estimate_cofactors(body: CofactorIn):
        sample_or_404(body.sample_id)
        if not rbridge.has("flowCore", "flowVS"):
            raise HTTPException(501, tr("この環境では R の flowVS が使えません(サーバ版のみの機能です)", "The R package flowVS is not available in this environment (available only in the server version)"))
        try:
            found = rbridge.flowvs_cofactors(engine, body.sample_id, body.channels)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        return {"estimated": found, "cofactors": engine.cofactors}

    @app.put("/api/derive/cofactors")
    @locked
    @undoable
    def set_cofactors(body: CofactorSet):
        for ch, v in body.cofactors.items():
            if not (v > 0) or v != v or v == float("inf"):
                raise HTTPException(400, tr(f"{ch}: cofactor は正の数で指定してください", f"{ch}: the cofactor must be a positive number"))
            if engine.cofactors.get(ch, {}).get("value") != v:
                engine.cofactors[ch] = {"value": float(v), "source": "manual"}
        return {"cofactors": engine.cofactors}

    @app.post("/api/derive/mem")
    @locked
    def run_mem(body: MemIn):
        sample_or_404(body.sample_id)
        if not rbridge.has("MEM"):
            raise HTTPException(501, tr("この環境では R の MEM が使えません(サーバ版のみの機能です)", "The R package MEM is not available in this environment (available only in the server version)"))
        try:
            return rbridge.mem(engine, body.sample_id, body.cluster, body.channels)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))

    @app.post("/api/derive/trex")
    @locked
    @reset_history
    def run_trex(body: TrexIn):
        sample_or_404(body.sample_id)
        if not rbridge.has("FNN", "fancycut"):
            raise HTTPException(501, tr("この環境では T-REX に必要な R パッケージが使えません(サーバ版のみの機能です)", "The R packages needed for T-REX are not available in this environment (available only in the server version)"))
        try:
            result = rbridge.trex(engine, body.sample_id, body.x, body.y, body.group_a, body.group_b, k=body.k)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        autosave()
        return {**result, **engine.describe()}

    @app.post("/api/derive/batch/cv")
    @locked
    def cytonorm_cv(body: CytoNormIn):
        """CytoNorm::testCV on the training files, before any correction: is the clustering free of batch effects?
        Nothing is added or changed."""
        if body.method not in ("cytonorm", "cytonorm_aggregate"):
            raise HTTPException(400, tr("CytoNorm の方法でだけ使えます", "Available only with the CytoNorm method"))
        for sid in [*body.references, *body.targets]:
            sample_or_404(sid)
        if not rbridge.has("CytoNorm", "flowCore"):
            raise HTTPException(501, tr("この環境では R の CytoNorm が使えません(サーバ版のみの機能です)", "The R package CytoNorm is not available in this environment (available only in the server version)"))
        if not body.targets:
            raise HTTPException(400, tr("補正するサンプルを選んでください", "Choose the samples to correct"))
        cofactor = body.cofactor if body.cofactor and body.cofactor > 0 else guided.COFACTORS[guided.instrument(engine, engine.samples[body.targets[0]])]
        try:
            derive.progress(tr("CytoNorm の testCV を実行しています", "Running CytoNorm testCV"), None)
            result = rbridge.cytonorm(engine, body.references, body.targets, body.batch_key, body.channels,
                                      aggregate=body.method == "cytonorm_aggregate", cofactor=cofactor, n_clus=body.clusters, cv_only=True)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        finally:
            derive.progress(None)
        return result

    @app.post("/api/derive/batch")
    @app.post("/api/derive/cytonorm")
    @locked
    @reset_history
    def run_cytonorm(body: CytoNormIn):
        """Batch correction of marker values: new, corrected samples are added; the sources stay as they are."""
        for sid in [*body.references, *body.targets]:
            sample_or_404(sid)
        need = {"cycombine": ("cyCombine", "data.table"), "gaussnorm": ("flowStats", "flowCore")}.get(body.method, ("CytoNorm", "flowCore"))
        label = {"cycombine": "cyCombine", "gaussnorm": "flowStats(gaussNorm)"}.get(body.method, "CytoNorm")
        if not rbridge.has(*need):
            raise HTTPException(501, tr(f"この環境では R の {label} が使えません(サーバ版のみの機能です)", f"The R package {label} is not available in this environment (available only in the server version)"))
        if not body.targets:
            raise HTTPException(400, tr("補正するサンプルを選んでください", "Choose the samples to correct"))
        cofactor = body.cofactor if body.cofactor and body.cofactor > 0 else guided.COFACTORS[guided.instrument(engine, engine.samples[body.targets[0]])]
        try:
            derive.progress(tr(f"R の {label} を実行しています", f"Running R {label}"), None)
            if body.method == "gaussnorm":
                result = rbridge.gaussnorm(engine, body.targets, body.channels, population=body.population or None, cofactor=cofactor, max_lms=body.max_lms)
            elif body.method == "cycombine":
                result = rbridge.cycombine(engine, body.targets, body.batch_key, body.channels, condition_key=body.condition_key or None,
                                           norm_method=body.norm_method, cofactor=cofactor)
            else:
                result = rbridge.cytonorm(engine, body.references, body.targets, body.batch_key, body.channels,
                                          aggregate=body.method == "cytonorm_aggregate", cofactor=cofactor, n_clus=body.clusters)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        finally:
            derive.progress(None)
        added = []
        for f in result["files"]:
            src = engine.samples[f["source"]]
            new = engine.add_sample(f["path"], group=body.group.strip() or "Normalized")
            new.user_keywords = dict(src.user_keywords)
            engine.apply_labels(new, {k: v for k, v in src.user_labels.items()})
            added.append(new.id)
        autosave()
        evaluation = None
        if body.evaluate and body.batch_key and rbridge.has("cyCombine", "data.table", "emdist"):
            # never fails the correction: the corrected samples are already there
            try:
                derive.progress(tr("補正の結果を評価しています(cyCombine の EMD / MAD)", "Evaluating the correction (cyCombine EMD / MAD)"), None)
                evaluation = rbridge.batch_evaluate(engine, [(f["source"], i) for f, i in zip(result["files"], added)],
                                                    body.batch_key, body.channels, cofactor)
            except (ValueError, RuntimeError, OSError, subprocess.SubprocessError) as e:
                evaluation = {"error": str(e)}
            finally:
                derive.progress(None)
        return {**result, "evaluation": evaluation, "added": added, **engine.describe()}

    def cluster_args(sid: str, pop: str | None):
        sample = sample_or_404(sid)
        if pop and pop not in sample.gates:
            raise HTTPException(404, "unknown gate")
        return pop or None

    @app.get("/api/samples/{sid}/clusters")
    @locked
    def clusters(sid: str, cluster: str, channel: list[str] = Query(default=[]), pop: str | None = None):
        try:
            return derive.cluster_summary(engine, sid, cluster, channel, cluster_args(sid, pop))
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/samples/{sid}/cluster-points")
    @locked
    def cluster_points(sid: str, x: str, y: str, cluster: str, pop: str | None = None):
        gate = cluster_args(sid, pop)
        sample = engine.samples[sid]
        if not all(engine.has_channel(sample, c) for c in (x, y, cluster)):
            raise HTTPException(404, "unknown channel")
        return Response(derive.cluster_points(engine, sid, x, y, cluster, gate).tobytes(), media_type="application/octet-stream")

    @app.get("/api/samples/{sid}/distributions-all")
    @locked
    def distributions_all(sid: str, cluster: str, channel: list[str] = Query(default=[]), pop: str | None = None):
        """The per-cluster violins of several parameters at once (stacked violin plot)."""
        gate = cluster_args(sid, pop)
        sample = engine.samples[sid]
        if not all(engine.has_channel(sample, c) for c in (cluster, *channel)):
            raise HTTPException(404, "unknown channel")
        try:
            return {"cluster": cluster, "items": [derive.distributions(engine, sid, cluster, c, gate) for c in channel]}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/samples/{sid}/compare")
    @locked
    def compare_groups(sid: str, cluster: str, channel: list[str] = Query(default=[]),
                       table: Literal["", "counts", "percent", "medians", "samples"] = ""):
        """Clusters x samples of a merged sample: counts, percentages and medians, as JSON or (table=...) as a
        CSV laid out for the metis comparison apps. No test is computed here."""
        from . import compare

        sample = sample_or_404(sid)
        try:
            result = compare.build(engine, sid, cluster, channel)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not table:
            return result
        stem = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in Path(sample.name).stem)
        return Response(compare.table(result, table), media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(stem)}_{cluster}_{table}.csv"})

    @app.get("/api/compare/gates")
    @locked
    def compare_gates(group: str | None = None, key: str = "Condition", measure: str = "freq_parent", channel: str = "",
                      table: Literal["", "values", "samples"] = ""):
        """Gated populations x samples of a group: percentage, count or a statistic of one parameter, as JSON or
        (table=...) as a CSV laid out for the metis comparison apps. No test is computed here."""
        from . import compare

        try:
            result = compare.gates(engine, group or None, key, measure, channel)
        except (ValueError, KeyError) as e:
            raise HTTPException(400, str(e))
        if not table:
            return result
        what = measure if not result["channel"] else f"{measure}_{result['channel']}"
        stem = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in f"gates_{what}")
        return Response(compare.gates_table(result, table), media_type="text/csv",
                        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(stem)}{'_samples' if table == 'samples' else ''}.csv"})

    @app.get("/api/samples/{sid}/index-plate")
    @locked
    def index_plate(sid: str, channel: str | None = None, pop: str | None = None):
        """The plate of an index sort: events per well and the value of one parameter in each well."""
        gate = cluster_args(sid, pop)
        try:
            return engine.index_plate(sid, channel or None, gate)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.get("/api/samples/{sid}/feature-points")
    @locked
    def feature_points(sid: str, x: str, y: str, channel: list[str] = Query(default=[]), pop: str | None = None,
                       dlo: float | None = None, dhi: float | None = None):
        """Binary (k, 2 + n) float32: map coordinates and each channel as 0..1; the linear value range of the
        colour scale of each channel is in the X-Ranges header (JSON). dlo / dhi: a colour range shared with other
        plots (display scale, from /api/feature-range) instead of this plot's own."""
        import json

        gate = cluster_args(sid, pop)
        span = (dlo, dhi) if dlo is not None and dhi is not None else None
        try:
            pts, ranges = derive.feature_points(engine, sid, x, y, channel, gate, span=span)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return Response(pts.tobytes(), media_type="application/octet-stream", headers={"X-Ranges": json.dumps(ranges)})

    @app.post("/api/sheet.xlsx")
    def sheet_xlsx(body: SheetIn):
        """A table the page already shows (the graph gallery's numbers), as an Excel file."""
        import pandas as pd

        if any(len(r) != len(body.columns) for r in body.rows):
            raise HTTPException(400, "rows and columns differ in length")
        df = pd.DataFrame(body.rows, columns=body.columns)
        return Response(table_mod.to_xlsx(df), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="gallery.xlsx"'})

    @app.post("/api/feature-range")
    @locked
    def feature_range(body: FeatureRangeIn):
        """One colour range for several plots coloured by a parameter (the graph gallery)."""
        return derive.feature_range(engine, [(i.sid, cluster_args(i.sid, i.pop)) for i in body.items], body.channel)

    @app.get("/api/samples/{sid}/distributions")
    @locked
    def distributions(sid: str, cluster: str, channel: str, pop: str | None = None):
        gate = cluster_args(sid, pop)
        sample = engine.samples[sid]
        if not all(engine.has_channel(sample, c) for c in (cluster, channel)):
            raise HTTPException(404, "unknown channel")
        try:
            return derive.distributions(engine, sid, cluster, channel, gate)
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.post("/api/compwizard/autospill/preview")
    @locked
    def wizard_autospill_preview(body: WizardIn):
        """The matrix AutoSpill finds for the controls, without using it (the wizard shows it first)."""
        if not rbridge.has("autospill"):
            raise HTTPException(501, tr("この環境では R の autospill が使えません(サーバ版のみの機能です)", "The R package autospill is not available in this environment (available only in the server version)"))
        controls, *_ = wizard_args(body)
        try:
            result = rbridge.autospill(engine, controls, body.scope, apply=False)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        return {k: result[k] for k in ("detectors", "matrix", "missing", "version", "scatter", "gates", "iterations", "linear_iterations", "error_first", "error_last", "warnings")}

    @app.post("/api/compwizard/use")
    @locked
    @undoable
    def wizard_use_matrix(body: WizardIn):
        """Use a matrix the wizard was shown (AutoSpill's) for the samples of the scope that have these detectors."""
        controls, *_ = wizard_args(body)
        if not body.detectors or not body.matrix or not controls:
            raise HTTPException(400, tr("行列がありません", "There is no matrix"))
        m = np.asarray(body.matrix, dtype=np.float64)
        expected = compwizard.detectors_of(engine, engine.samples[controls[0]["sample_id"]])
        if list(body.detectors) != expected or m.shape != (len(expected), len(expected)) or not np.all(np.isfinite(m)):
            raise HTTPException(400, tr("行列の検出器がコントロールと合いません", "The detectors of the matrix do not match the controls"))
        if np.linalg.matrix_rank(m) < len(expected):
            raise HTTPException(400, tr("行列が特異です", "The matrix is singular"))
        done = compwizard.use_matrix(engine, expected, m.tolist(), {g for c in controls for g in engine.samples[c["sample_id"]].groups}, body.scope)
        return {"applied": done, **engine.describe()}

    @app.post("/api/compwizard/autospill")
    @locked
    @undoable
    def wizard_autospill(body: WizardIn):
        if not rbridge.has("autospill"):
            raise HTTPException(501, tr("この環境では R の autospill が使えません(サーバ版のみの機能です)", "The R package autospill is not available in this environment (available only in the server version)"))
        controls, *_ = wizard_args(body)
        try:
            result = rbridge.autospill(engine, controls, body.scope)
        except ValueError as e:
            raise HTTPException(400, str(e))
        except (RuntimeError, OSError) as e:
            raise HTTPException(500, str(e))
        return {**{k: result[k] for k in ("applied", "missing", "version", "scatter", "gates", "iterations", "linear_iterations", "error_first", "error_last", "warnings")},
                **engine.describe()}

    @undoable
    def apply_wsp(path: str) -> dict:
        if diva_mod.is_diva(path):  # FACSDiva experiment (.xml)
            try:
                return diva_mod.import_diva(engine, path)
            except Exception as e:  # an unpublished format: whatever goes wrong is reported, not raised
                raise HTTPException(400, tr(f"FACSDiva の実験(XML)を読めませんでした: {e}", f"Could not read the FACSDiva experiment (XML): {e}"))
        if fj11_mod.is_workbench(path):  # FlowJo 11 (.flowjo)
            try:
                return fj11_mod.import_flowjo(engine, path)
            except Exception as e:  # an undocumented format: whatever goes wrong is reported, not raised
                raise HTTPException(400, tr(f".flowjo を読めませんでした: {e}", f"Could not read the .flowjo: {e}"))
        try:
            return wsp_mod.import_wsp(engine, path)
        except Exception as e:  # FlowKit raises many kinds of errors on unusual workspaces
            raise HTTPException(400, tr(f".wsp を読めませんでした: {e}", f"Could not read the .wsp: {e}"))

    @undoable
    def apply_gatingml(path: str, sample_id: str | None) -> dict:
        """The gates of a Gating-ML 2.0 document, added to one open sample (gatingml_import.py)."""
        from . import gatingml_import

        if not engine.samples:
            raise HTTPException(400, tr("Gating-ML のゲートを取り込むサンプルがありません。FCS を先に開いてください", "There is no sample to import the Gating-ML gates into. Open an FCS file first"))
        if sample_id is None or sample_id not in engine.samples:
            raise HTTPException(400, tr("Gating-ML のゲートを取り込むサンプルを先に表示してください", "Display the sample to import the Gating-ML gates into first"))
        before = engine.snapshot()
        try:
            result = gatingml_import.import_gatingml(engine, path, sample_id)
        except Exception as e:  # FlowKit raises many kinds of errors on unusual documents
            engine.restore(before)
            raise HTTPException(400, tr(f"Gating-ML の文書を読めませんでした: {e}", f"Could not read the Gating-ML document: {e}"))
        if not result["gates"]:
            engine.restore(before)  # an axis or the matrix may have been set for a gate that was then left out
            raise HTTPException(400, tr("この Gating-ML の文書から取り込めるゲートがありませんでした: ", "No gate of this Gating-ML document could be imported: ") + " / ".join(result["skipped"][:5]))
        return {"source": "gatingml", "imported": [{"name": result["sample"], "gates": result["gates"]}], "replaced": result["replaced"], "skipped": result["skipped"], "unmatched": [],
                "approximated": result["approximated"], "differing": result["differing"], "axes": result["axes"], "compensation": result["compensation"],
                "opened": [], "absent": [], "hint": None, **engine.describe()}

    @app.post("/api/wsp/import")
    @locked
    def import_wsp(body: WspIn):
        """Gates, axis transforms and compensation from a FlowJo workspace (.wsp of FlowJo 10, .flowjo of FlowJo 11),
        for the samples that are open. A Gating-ML 2.0 document (.xml) gives its gates to the sample `sample_id`."""
        path = user_path(body.path)
        if not os.path.isfile(path):
            raise HTTPException(404, "file not found")
        from . import gatingml_import

        if gatingml_import.is_gatingml(path):
            return apply_gatingml(path, body.sample_id)
        flowjo11 = fj11_mod.is_workbench(path)  # FlowJo 11 (.flowjo); otherwise the XML workspace of FlowJo 10
        diva = not flowjo11 and diva_mod.is_diva(path)  # the XML of a FACSDiva experiment
        label = ".flowjo" if flowjo11 else tr("FACSDiva の XML", "FACSDiva XML") if diva else ".wsp"
        from urllib.parse import unquote

        if flowjo11:
            try:
                wanted = [u for u in fj11_mod.data_uris(path) if u]
            except (ValueError, KeyError, OSError) as e:
                raise HTTPException(400, tr(f"この .flowjo を読めませんでした: {e}", f"Could not read this .flowjo: {e}"))
            locate = lambda: wsp_mod.locate_files(wanted, path)  # noqa: E731
        elif diva:
            try:
                wanted = diva_mod.data_files(path)
            except Exception as e:
                raise HTTPException(400, tr(f"FACSDiva の実験(XML)を読めませんでした: {e}", f"Could not read the FACSDiva experiment (XML): {e}"))
            locate = lambda: wsp_mod.locate_files(wanted, path)  # noqa: E731
        else:
            # a workspace that FlowJo left empty, or saved before any sample was added, has nothing to give
            try:
                from lxml import etree

                samples = etree.parse(path).getroot().find("SampleList")
            except (etree.XMLSyntaxError, OSError):
                raise HTTPException(400, tr("この .wsp は空か、壊れています(中身を XML として読めません)", "This .wsp is empty or damaged (its content cannot be read as XML)"))
            wanted = [unquote((s.find("DataSet").get("uri") or "") if s.find("DataSet") is not None else "") for s in (samples if samples is not None else [])]
            locate = lambda: wsp_mod.referenced_files(path)  # noqa: E731
            if samples is None or len(samples) == 0:
                wanted = []
        if not wanted:
            raise HTTPException(400, tr(f"この {label} にはサンプルが 1 つも入っていません(ゲートもありません)。別の {label} を選んでください", f"This {label} contains no samples (and no gates). Choose another {label}"))
        # the data files the workspace points at are opened first, when they are on this computer (or next to it)
        opened, unreadable = [], []
        try:
            have = {s.name for s in engine.samples.values()}
            for f in locate():
                if f.name in have:
                    continue
                try:
                    full = user_path(str(f))
                    sample = engine.add_sample(full)
                    presets.apply_automatic(engine, sample)
                    opened.append(sample.name)
                    have.add(sample.name)
                except (HTTPException, PermissionError, ValueError, OSError) as e:
                    unreadable.append(f"{f.name}: {e.detail if isinstance(e, HTTPException) else e}")
                    continue  # not readable here: the workspace is still applied to what is open
        except Exception as e:  # an unusual file: the import below reports it, unless there is nothing to apply it to
            logging.getLogger(__name__).exception("looking for the data files of %s", path)
            if not engine.samples:
                raise HTTPException(500, tr(f"この {label} が指している FCS を探している途中でエラーになりました: {e}", f"An error occurred while looking for the FCS files this {label} points at: {e}"))
        # what the workspace names and is still not open: say where it was looked for and what to do
        have = {s.name for s in engine.samples.values()} | {Path(s.name).stem for s in engine.samples.values()}
        absent = [u for u in wanted if u and u.replace("\\", "/").rsplit("/", 1)[-1] not in have and Path(u.replace("\\", "/").rsplit("/", 1)[-1]).stem not in have]
        hint = None
        if diva:
            absent = []  # exported FCS files are rarely named as in the XML: tubes are matched by keywords as well
        if absent:
            try:
                dropped = Path(path).resolve().is_relative_to(upload_dir().resolve())
            except OSError:
                dropped = False
            names = [u.replace("\\", "/").rsplit("/", 1)[-1] for u in absent]
            hint = tr(
                f"この {label} が指している FCS のうち {len(absent)} 個が見つかりません: "
                + "、".join(names[:20]) + (f" ほか {len(names) - 20} 個" if len(names) > 20 else "")
                + f"({label} に書かれた場所の例: {absent[0]})。"
                + (f"ドロップした {label} は写しを別の場所に作るので、元のフォルダの FCS を探せません。" if dropped else
                   f"書かれた場所と、{label} のあるフォルダとその下のフォルダを探しました。")
                + "次のどれかで開けます: "
                + f"(1)「ファイル」→「開く / 追加」から {label} を選ぶ(FCS が {label} と同じフォルダか、その下のフォルダにあれば自動で開きます)。"
                + f"(2) FCS と {label} を一緒にドロップする(同じ名前の FCS が複数のフォルダにあるときは、その実験のフォルダの分だけ)。"
                + f"(3) 先に FCS を開いてから、{label} を開く。"
                + f"(4) FCS と {label} を 1 つの ZIP にまとめてドロップする。"
                + "ゲートは、ファイル名が同じサンプルに対応づけます。",
                f"{len(absent)} of the FCS files this {label} points to were not found: "
                + ", ".join(names[:20]) + (f" and {len(names) - 20} more" if len(names) > 20 else "")
                + f" (example of a location written in the {label}: {absent[0]}). "
                + (f"A dropped {label} is copied to another place, so the FCS files in its original folder cannot be searched. " if dropped else
                   f"The written locations, and the folder of the {label} and its subfolders, were searched. ")
                + "Any of the following opens them: "
                + f"(1) Choose the {label} with File > Open / Add (the FCS files open automatically when they are in the folder of the {label} or in its subfolders). "
                + f"(2) Drop the FCS files together with the {label} (when FCS files of the same name are in several folders, only those of the folder of that experiment). "
                + f"(3) Open the FCS files first, then open the {label}. "
                + f"(4) Drop the FCS files and the {label} together in one ZIP. "
                + "Gates are matched to the samples with the same file name.",
            )
        if not engine.samples and unreadable:
            raise HTTPException(400, tr(f"FCS は見つかりましたが、{len(unreadable)} 個を開けませんでした: ", f"The FCS files were found, but {len(unreadable)} could not be opened: ") + " / ".join(unreadable[:5]))
        if not engine.samples:
            raise HTTPException(400, hint or tr(f"この {label} が指している FCS が、この PC で見つかりません。FCS を先に開いてから {label} を開いてください", f"The FCS files this {label} points to were not found on this computer. Open the FCS files first, then open the {label}"))
        if opened:  # new samples start a new history; undoing the import then takes the gates back, not the samples
            undo_stack.clear()
            redo_stack.clear()
        result = apply_wsp(path)
        if diva and not result["imported"]:
            hint = tr("開いているサンプルの中に、この FACSDiva の実験のチューブに当たるものがありません。チューブは、ファイル名か、"
                      "FCS のキーワード(TUBE NAME と $SRC = Specimen の名前)で対応づけます。この実験から書き出した FCS を先に開いてください",
                      "None of the open samples corresponds to a tube of this FACSDiva experiment. Tubes are matched by file name or by "
                      "FCS keywords (TUBE NAME and $SRC = the specimen name). Open the FCS files exported from this experiment first")
        if opened:
            autosave()
        return {**result, "opened": opened, "absent": absent, "hint": hint, **engine.describe()}

    @app.post("/api/wsp/template")
    @locked
    @undoable
    def import_wsp_template(body: TemplateIn):
        """Gates of a FlowJo template (.wspt), or of a group of a workspace, copied onto one open sample."""
        sample_or_404(body.sample_id)
        path = user_path(body.path)
        if not os.path.isfile(path):
            raise HTTPException(404, "file not found")
        try:
            result = wsp_mod.import_template(engine, path, body.sample_id)
        except Exception as e:  # FlowKit raises many kinds of errors on unusual files
            raise HTTPException(400, tr(f"FlowJo のテンプレートを読めませんでした: {e}", f"Could not read the FlowJo template: {e}"))
        return {**result, **engine.describe()}

    @app.post("/api/flowjo/save")
    @locked
    def save_flowjo(body: FlowJoSaveIn):
        """Write FlowJo's own formats, chosen by the file name: .wsp (workspace, pointing at the data files),
        .wspt (template: the gates of one sample, no data) or .acs (workspace and data files in one container).
        .xml: the gates of one sample as a Gating-ML 2.0 document (gatingml.py)."""
        from . import gatingml, wsp_export

        path = user_path(body.path, write=True)
        ext = Path(path).suffix.lower()
        if ext not in (".wsp", ".wspt", ".acs", ".xml"):
            raise HTTPException(400, tr("ファイル名の終わりを .wsp / .wspt / .acs / .xml にしてください", "The file name must end in .wsp / .wspt / .acs / .xml"))
        if not engine.samples:
            raise HTTPException(400, tr("書き出すサンプルがありません", "There are no samples to export"))
        try:
            if ext in (".wspt", ".xml"):
                if body.sample_id is None:
                    raise HTTPException(400, tr("ゲートを書き出すサンプルを表示してください", "Display the sample whose gates are to be exported"))
                sample_or_404(body.sample_id)
                info = gatingml.save_gatingml(engine, body.sample_id, path) if ext == ".xml" else wsp_export.save_wspt(engine, body.sample_id, path)
            elif ext == ".acs":
                info = wsp_export.save_acs(engine, path)
            else:
                info = wsp_export.save_wsp(engine, path)
        except (ValueError, OSError) as e:
            raise HTTPException(400, tr(f"書き出せませんでした: {e}", f"Could not export: {e}"))
        return {"path": path, **info}

    @app.post("/api/chorus/import")
    @locked
    @undoable
    def import_chorus(body: ChorusIn):
        """Gates BD FACSChorus recorded in the FCS files of the open samples (all of them, or the ones named)."""
        for sid in body.sample_ids or []:
            sample_or_404(sid)
        result = chorus_mod.import_chorus(engine, body.sample_ids)
        if not result["imported"]:
            raise HTTPException(400, tr("FACSChorus が記録したゲートを持つサンプルがありません(BD FACSDiscover / FACSMelody の FCS が対象です)", "No sample has gates recorded by FACSChorus (this applies to FCS files from BD FACSDiscover / FACSMelody)"))
        return {**result, **engine.describe()}

    def layouts() -> list[dict]:
        """The layouts of the workspace, each a complete definition with an id; there is always at least one."""
        if not engine.layouts:
            engine.layouts = [{}]
        for i, d in enumerate(engine.layouts):
            d = LayoutDef.model_validate(d).model_dump()
            d["id"] = d["id"] or uuid.uuid4().hex[:12]
            engine.layouts[i] = d
        return engine.layouts

    def layout_at(lid: str | None) -> int:
        all_ = layouts()
        if not lid:
            return 0
        for i, d in enumerate(all_):
            if d["id"] == lid:
                return i
        raise HTTPException(404, "layout not found")

    @app.get("/api/layouts")
    @locked
    def get_layouts():
        return layouts()

    @app.post("/api/layouts")
    @locked
    def new_layout(body: LayoutNew):
        """A new, empty layout, or a copy of one (FlowJo: New Layout / Duplicate)."""
        all_ = layouts()
        src = dict(all_[layout_at(body.copy_of)]) if body.copy_of else LayoutDef().model_dump()
        names = {d["name"] for d in all_}
        name = body.name.strip() or (f"{src['name']}-Copy" if body.copy_of else "Layout")
        base, n = name, 1
        while name in names:
            n += 1
            name = f"{base} {n}"
        new = {**json.loads(json.dumps(src)), "id": uuid.uuid4().hex[:12], "name": name}
        engine.layouts.append(new)
        autosave()
        return {"id": new["id"], "layouts": engine.layouts}

    @app.delete("/api/layouts/{lid}")
    @locked
    def delete_layout(lid: str):
        del engine.layouts[layout_at(lid)]
        autosave()
        return layouts()

    @app.get("/api/layout")
    @locked
    def get_layout(id: str | None = None):
        return layouts()[layout_at(id)]

    @app.put("/api/layout")
    @locked
    def put_layout(body: LayoutDef, id: str | None = None):
        if not 1 <= body.columns <= 8 or not 1 <= body.tile <= 8:
            raise HTTPException(400, "columns out of range")
        i = layout_at(id)
        engine.layouts[i] = {**body.model_dump(), "id": layouts()[i]["id"], "name": body.name.strip() or "Layout"}
        autosave()
        return engine.layouts[i]

    @app.post("/api/report")
    @locked
    def workspace_report(body: ReportIn):
        """The report of the workspace (gating tree, a plot of every gate, statistics) as PDF, PowerPoint, PNG or JPEG."""
        from . import report

        for sid in body.sample_ids:
            sample_or_404(sid)
        try:
            data, media, ext = report.build(engine, body.sample_ids, body.format, body.tree, body.plots, body.stats)
        except ValueError as e:
            raise HTTPException(400, str(e))
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="report.{ext}"', "X-Extension": ext})

    @app.get("/api/methods")
    @locked
    def methods_text(group: str | None = None, sample: str | None = None, lang: Literal["en", "ja"] = "en"):
        """A draft of the Methods paragraph, written from what the workspace records (methods.build)."""
        from . import methods

        return methods.build(engine, group if group and group in engine.groups else None, sample if sample in engine.samples else None, lang)

    @app.post("/api/layout/export")
    def export_layout(body: LayoutExport):
        """Bundle rendered layout pages (one image per page) into a PDF or a PowerPoint file."""
        try:
            data = table_mod.bundle_pages([(p.title, p.image) for p in body.pages], body.format)
        except ValueError as e:
            raise HTTPException(400, str(e))
        media = "application/pdf" if body.format == "pdf" else "application/vnd.openxmlformats-officedocument.presentationml.presentation"
        return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="layout.{body.format}"'})

    @app.post("/api/plot/pdf")
    def plot_pdf(body: PlotScene):
        """One plot as a PDF page: text and outlines as vector, the dots or density as an image."""
        try:
            data = plotpdf.render_pdf(body.model_dump())
        except (ValueError, KeyError, TypeError) as e:
            raise HTTPException(400, tr(f"PDF を作れませんでした: {e}", f"Could not make the PDF: {e}"))
        return Response(data, media_type="application/pdf", headers={"Content-Disposition": 'attachment; filename="plot.pdf"'})

    def tables() -> list[dict]:
        """The statistics tables of the workspace, each a complete definition with an id; there is always at least one."""
        if not engine.table_defs:
            engine.table_defs = [{}]
        for i, d in enumerate(engine.table_defs):
            d = TableDef.model_validate(d).model_dump()
            d["id"] = d["id"] or uuid.uuid4().hex[:12]
            engine.table_defs[i] = d
        return engine.table_defs

    def table_at(tid: str | None) -> int:
        all_ = tables()
        if not tid:
            return 0
        for i, d in enumerate(all_):
            if d["id"] == tid:
                return i
        raise HTTPException(404, "table not found")

    @app.post("/api/plate/values")
    @locked
    def plate_values(body: PlateStatIn):
        """One statistic of one population for many samples (the plate heat map): {sample id: value or null}."""
        try:
            col = TableCol(id="p", lineage=body.lineage, stat=body.stat, channel=body.channel, of=body.of).model_dump()
        except ValueError as e:
            raise HTTPException(422, str(e))
        df = table_mod.build_list(engine, [col], None, None, None)
        ids = [smp.id for smp in engine.members(None)]
        vals = df.iloc[:, 2].astype(object).where(df.iloc[:, 2].notna(), None).tolist() if len(df) else []
        want = set(body.samples)
        return {"values": {i: v for i, v in zip(ids, vals) if not want or i in want}}

    @app.get("/api/calibrations")
    @locked
    def get_calibrations():
        """The bead calibrations of the workspace, each with its line ("fit") or the reason there is none ("error")."""
        return calibration_mod.describe(engine)

    @app.put("/api/calibrations")
    @locked
    def put_calibrations(body: list[Calibration]):
        seen: set[str] = set()
        out = []
        for c in body:
            d = c.model_dump()
            d["id"] = d["id"] if d["id"] and d["id"] not in seen else uuid.uuid4().hex[:12]
            d["name"] = d["name"].strip() or "Calibration"
            d["unit"] = d["unit"].strip() or "MESF"
            seen.add(d["id"])
            out.append(d)
        engine.calibrations = out
        autosave()
        return calibration_mod.describe(engine)

    @app.get("/api/tabledefs")
    @locked
    def get_table_defs():
        return tables()

    @app.post("/api/tabledefs")
    @locked
    def new_table_def(body: LayoutNew):
        """A new, empty table, or a copy of one (FlowJo: Add / Duplicate table)."""
        all_ = tables()
        src = dict(all_[table_at(body.copy_of)]) if body.copy_of else TableDef().model_dump()
        name = body.name.strip() or (f"{src['name']}-Copy" if body.copy_of else "Table")
        base, n = name, 1
        while name in {d["name"] for d in all_}:
            n += 1
            name = f"{base} {n}"
        new = {**json.loads(json.dumps(src)), "id": uuid.uuid4().hex[:12], "name": name}
        engine.table_defs.append(new)
        autosave()
        return {"id": new["id"], "tables": engine.table_defs}

    @app.delete("/api/tabledefs/{tid}")
    @locked
    def delete_table_def(tid: str):
        del engine.table_defs[table_at(tid)]
        autosave()
        return tables()

    @app.get("/api/tabledef")
    @locked
    def get_table_def(id: str | None = None):
        return tables()[table_at(id)]

    @app.put("/api/tabledef")
    @locked
    def put_table_def(body: TableDef, id: str | None = None):
        i = table_at(id)
        engine.table_defs[i] = {**body.model_dump(), "id": tables()[i]["id"], "name": body.name.strip() or "Table"}
        autosave()
        return engine.table_defs[i]

    @app.get("/api/table")
    @locked
    def stats_table(stat: list[str] = Query(default=[]), channel: list[str] = Query(default=[]),
                    keyword: list[str] = Query(default=[]), population: list[str] = Query(default=[]),
                    group: str | None = None, format: Literal["json", "csv", "xlsx", "txt"] = "json", saved: bool = False, id: str | None = None):
        """`saved=true` builds the table from a stored definition (including formulas); `id` picks it (default: the first).
        A definition with `iterate` (a keyword) gives one table per value of that keyword: the JSON carries them as
        "parts", an Excel file gets one sheet each, and text / CSV get the keyword as a column, sorted by it."""
        parts: list[tuple[str, list[int]]] = []
        try:
            if saved:
                d = TableDef.model_validate(tables()[table_at(id)])
            if saved and d.mode == "list":
                df = table_mod.build_list(engine, [c.model_dump() for c in d.cols], d.group or None, d.keywords, [f.model_dump() for f in d.formulas], d.control or None)
            elif saved:
                lineages = []
                for smp in engine.samples.values():
                    for g in smp.gates.values():
                        if g.lineage_id not in lineages and g.lineage_id not in d.hidden:
                            lineages.append(g.lineage_id)
                df = table_mod.build(engine, d.stats, d.channels, d.group or None, d.keywords,
                                     lineages if d.hidden else None, [f.model_dump() for f in d.formulas], d.control or None)
            else:
                df = table_mod.build(engine, stat, channel, group or None, keyword, population or None)
            if saved and d.clusters:
                keep = dict(df.attrs)
                df = table_mod.add_clusters(engine, df, [c.model_dump() for c in d.clusters], d.group or None)
                df.attrs.update(keep)
            if saved:
                # formatting of single columns (FlowJo: Visualize): SD from the column mean, or an expected range
                fmt: dict[str, dict] = {}
                if d.mode == "list":
                    known = {r.name: r for r in d.ranges}
                    for c, t in zip(d.cols, df.attrs.get("titles", [])):
                        if c.sd:
                            got = table_mod.column_sd(df, t)
                            if got:
                                fmt[t] = got
                        elif c.range in known:
                            fmt[t] = {"kind": "range", "name": c.range, "min": known[c.range].min, "max": known[c.range].max}
                elif d.sdall:
                    fixed = {*table_mod.fixed_titles(), *d.keywords}
                    for t in df.columns:
                        got = None if t in fixed else table_mod.column_sd(df, t)
                        if got:
                            fmt[t] = got
                df.attrs["format"] = fmt
            control = df.attrs.get("control")
            kinds = list(d.summary) if saved else []
            skip = {*d.keywords, d.iterate} if saved else set()
            finish = lambda part: table_mod.with_summary(part, kinds, skip)  # noqa: E731
            if saved and d.iterate:
                fmt = df.attrs.get("format", {})
                # the rows are the samples of the group, in their order
                values = [str(smp.keywords.get(d.iterate) or "") for smp in engine.members(d.group or None)]
                seen: dict[str, list[int]] = {}
                for i, v in enumerate(values[:len(df)]):
                    seen.setdefault(v, []).append(i)
                none = tr("(なし)", "(none)")
                parts = [(f"{d.iterate}: {v or none}", rows) for v, rows in seen.items()]
                heat = df.attrs.get("heat", [])
                if format in ("csv", "txt"):
                    if d.iterate not in df.columns:
                        df.insert(2, d.iterate, values[:len(df)])
                    pieces = []
                    for v, rows in seen.items():  # every part with its own summary rows under it
                        piece = finish(df.iloc[rows])
                        if len(piece) > len(rows):
                            piece.loc[piece.index[len(rows):], d.iterate] = v
                        pieces.append(piece)
                    df = table_mod.pd.concat(pieces, ignore_index=True) if pieces else df
                df.attrs["heat"] = heat
                df.attrs["format"] = fmt
            elif format in ("csv", "txt"):
                df = finish(df)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if format == "csv":
            return Response(table_mod.to_csv(df), media_type="text/csv",
                            headers={"Content-Disposition": 'attachment; filename="statistics.csv"'})
        if format == "txt":
            return Response(table_mod.to_text(df), media_type="text/plain; charset=utf-8",
                            headers={"Content-Disposition": 'attachment; filename="statistics.txt"'})
        if format == "xlsx":
            return Response(table_mod.to_xlsx(df, parts, finish),
                            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            headers={"Content-Disposition": 'attachment; filename="statistics.xlsx"'})

        def summary(part) -> list[dict]:
            return [{"label": label, "values": vals} for label, vals in table_mod.summary_rows(part, kinds, skip)]

        clean = df.astype(object).where(df.notna(), None)
        rows = clean.values.tolist()
        return {"columns": list(df.columns), "rows": rows, "heat": df.attrs.get("heat", []), "format": df.attrs.get("format", {}),
                "calib": df.attrs.get("calib", {}),
                "control": control, "summary": summary(df),
                "ids": [smp.id for smp in engine.members((d.group or None) if saved else (group or None))][:len(rows)],  # the sample of every row
                "parts": [{"title": t, "rows": [rows[i] for i in idx], "summary": summary(df.iloc[idx]),
                           "control": idx.index(control) if control in idx else None} for t, idx in parts]}

    @app.post("/api/undo")
    @locked
    def undo():
        if not undo_stack:
            raise HTTPException(409, tr("取り消す操作がありません", "Nothing to undo"))
        redo_stack.append(engine.snapshot())
        engine.restore(undo_stack.pop())
        return engine.describe()

    @app.post("/api/redo")
    @locked
    def redo():
        if not redo_stack:
            raise HTTPException(409, tr("やり直す操作がありません", "Nothing to redo"))
        undo_stack.append(engine.snapshot())
        engine.restore(redo_stack.pop())
        return engine.describe()

    @app.post("/api/workspace/save")
    @locked
    def save_ws(body: PathIn):
        path = user_path(body.path, write=True)
        if not path.endswith(".cwb"):
            path += ".cwb"
        workspace.save(engine, path)
        current["path"] = path
        return {"path": path}

    @app.get("/api/workspace/download")
    @locked
    def download_ws(format: str = "cwb", sample_id: str | None = None):
        """What "save" writes, sent to the user's own computer instead: the workspace (.cwb), a template of one
        sample (.cwt), or FlowJo's formats (.wsp / .wspt / .acs). Neither the file the workspace is saved in nor
        the automatic save is touched. What a FlowJo format could not carry is listed in the X-Irisflow-Info header."""
        import tempfile
        from datetime import datetime

        from starlette.background import BackgroundTask
        from starlette.responses import FileResponse

        from . import gatingml, wsp_export

        ext = "." + format.lower().lstrip(".")
        if ext not in (".cwb", ".cwt", ".wsp", ".wspt", ".acs", ".xml"):
            raise HTTPException(400, tr("形式は cwb / cwt / wsp / wspt / acs / xml のどれかにしてください", "The format must be one of cwb / cwt / wsp / wspt / acs / xml"))
        if ext != ".cwb" and not engine.samples:
            raise HTTPException(400, tr("書き出すサンプルがありません", "There are no samples to export"))
        if ext in (".cwt", ".wspt", ".xml"):
            if sample_id is None:
                raise HTTPException(400, tr("テンプレートにするサンプルを表示してください", "Display the sample to make the template from"))
            sample_or_404(sample_id)
        fd, tmp = tempfile.mkstemp(suffix=ext, prefix="cytowb_ws_")
        os.close(fd)
        info: dict = {}
        try:
            if ext == ".cwb":
                workspace.save(engine, tmp)
            elif ext == ".cwt":
                workspace.save_template(engine, sample_id, tmp)
            elif ext == ".wspt":
                info = wsp_export.save_wspt(engine, sample_id, tmp)
            elif ext == ".xml":
                info = gatingml.save_gatingml(engine, sample_id, tmp)
            elif ext == ".acs":
                info = wsp_export.save_acs(engine, tmp)
            else:
                info = wsp_export.save_wsp(engine, tmp)
        except (ValueError, OSError) as e:
            os.unlink(tmp)
            raise HTTPException(400, tr(f"書き出せませんでした: {e}", f"Could not export: {e}"))
        if ext in (".cwt", ".wspt", ".xml"):
            stem = Path(engine.samples[sample_id].name).stem + ("_gatingml" if ext == ".xml" else "")
        else:
            stem = Path(current["path"]).stem.replace(".autosave", "") if current["path"] else "irisflow"
        name = f"{stem}_{datetime.now():%Y%m%d_%H%M}{ext}"
        media = {".cwb": "application/json", ".cwt": "application/json", ".acs": "application/zip"}.get(ext, "application/xml")
        return FileResponse(tmp, media_type=media, background=BackgroundTask(os.unlink, tmp), headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}",
            "X-Irisflow-Info": quote(json.dumps({k: info.get(k) for k in ("samples", "gates", "skipped", "axes", "approximated", "differing", "renamed") if k in info}, ensure_ascii=False))})

    @app.post("/api/workspace/bundle")
    @locked
    def save_bundle(body: BundleIn):
        """Everything in one ZIP for download: the workspace, every data file it uses, the browser settings."""
        import tempfile
        from datetime import datetime

        from starlette.background import BackgroundTask
        from starlette.responses import FileResponse

        from . import bundle

        fd, tmp = tempfile.mkstemp(suffix=".zip", prefix="cytowb_bundle_")
        os.close(fd)
        try:
            bundle.write(engine, Path(tmp), body.client)
        except (ValueError, OSError) as e:
            os.unlink(tmp)
            raise HTTPException(400, str(e))
        stem = Path(current["path"]).stem.replace(".autosave", "") if current["path"] else "irisflow"
        name = f"{stem}_{datetime.now():%Y%m%d_%H%M}.irisflow.zip"
        return FileResponse(tmp, media_type="application/zip", background=BackgroundTask(os.unlink, tmp),
                            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"})

    def upload_dir() -> Path:
        if sess is not None:
            return sess.root / "uploads"
        return Path(os.path.expanduser(os.environ.get("CYTOWB_UPLOAD_DIR") or "~/Irisflow/uploads"))

    @app.post("/api/workspace/bundle/open")
    @locked
    @reset_history
    def open_bundle(body: PathIn):
        """A ZIP: either a bundle made by "save everything" (unpacked into a new folder, next to the ZIP or in
        the user's own folder, and its workspace is continued), or any ZIP of FCS / CSV files (its data files
        are unpacked next to it and added to what is open)."""
        import zipfile

        from . import bundle

        path = Path(user_path(body.path))
        if not path.is_file():
            raise HTTPException(404, "file not found")
        try:
            with zipfile.ZipFile(path) as z:
                members = z.namelist()
        except (zipfile.BadZipFile, OSError) as e:
            raise HTTPException(400, tr(f"ZIP を開けませんでした: {e}", f"Could not open the ZIP: {e}"))
        if bundle.WORKSPACE not in members:
            return open_data_zip(path, members)
        stem = path.name.removesuffix(".zip").removesuffix(".acs").removesuffix(".irisflow")
        parent = (sess.root / "bundles") if sess is not None else path.parent
        parent.mkdir(parents=True, exist_ok=True)
        into, n = parent / stem, 1
        while into.exists():
            n += 1
            into = parent / f"{stem}_{n}"
        try:
            cwb, client = bundle.extract(path, into)
            missing = workspace.load(engine, cwb)
        except (ValueError, zipfile.BadZipFile, OSError) as e:
            raise HTTPException(400, tr(f"開けませんでした: {e}", f"Could not open: {e}"))
        current["path"] = str(sess.root / "workspace.cwb") if sess is not None else str(cwb)
        return {"missing": missing, "comp_order": list(getattr(engine, "comp_suspect", [])), "data_changed": list(getattr(engine, "data_changed", [])), "client": client, "folder": str(into), "added": [], "skipped": [], "bundle": True, **engine.describe()}

    def open_data_zip(path: Path, members: list[str]) -> dict:
        """FCS / CSV files inside an ordinary ZIP (in any sub-folder): unpacked flat into a new folder beside the
        ZIP and added as samples. Files that are not event tables (e.g. a statistics CSV) are reported as skipped."""
        import zipfile

        wanted = [m for m in members if not m.endswith("/") and Path(m).suffix.lower() in (".fcs", ".csv") and not Path(m).name.startswith((".", "__"))]
        if not wanted:
            raise HTTPException(400, tr("この ZIP には FCS も CSV も入っていません", "This ZIP contains neither FCS nor CSV files"))
        parent = path.parent if (sess is None or sess.can_write(path.parent)) else upload_dir()
        into, n = parent / path.stem, 1
        while into.exists():
            n += 1
            into = parent / f"{path.stem}_{n}"
        into.mkdir(parents=True)
        added, skipped = [], []
        with zipfile.ZipFile(path) as z:
            for m in wanted:
                name = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in Path(m).name)
                dst, k = into / name, 1
                while dst.exists():
                    k += 1
                    dst = into / f"{Path(name).stem}_{k}{Path(name).suffix}"
                with z.open(m) as fin, open(dst, "wb") as fout:
                    while chunk := fin.read(1 << 20):
                        fout.write(chunk)
                try:
                    # a ZIP of a folder: the samples of each sub-folder form a group named after it
                    sub = Path(m).parent.name
                    sample = engine.add_sample(str(dst), group=sub if sub not in ("", ".", "..") else path.stem)
                    presets.apply_automatic(engine, sample)
                    added.append(sample.id)
                except (ValueError, OSError) as exc:
                    skipped.append({"name": Path(m).name, "reason": str(exc)})
        if not added:
            raise HTTPException(400, tr("読み込めるファイルがありませんでした: ", "No file could be read: ") + "; ".join(f"{s['name']}: {s['reason']}" for s in skipped[:3]))
        # an ACS container (or any ZIP that carries a FlowJo workspace): its newest .wsp gives the gates
        flowjo = None
        wsps = [i for i in zipfile.ZipFile(path).infolist() if i.filename.lower().endswith(".wsp") and not Path(i.filename).name.startswith((".", "__"))]
        if wsps:
            newest = max(wsps, key=lambda i: i.date_time)
            dst = into / ("".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in Path(newest.filename).name))
            with zipfile.ZipFile(path) as z:
                dst.write_bytes(z.read(newest))
            try:
                res = wsp_mod.import_wsp(engine, str(dst))
                flowjo = {"file": Path(newest.filename).name, "gates": sum(s["gates"] for s in res["imported"]), "samples": len(res["imported"]),
                          "skipped": res["skipped"], "unmatched": res["unmatched"]}
            except Exception as e:  # FlowKit raises many kinds of errors on unusual workspaces
                flowjo = {"file": Path(newest.filename).name, "error": str(e)}
        autosave()
        return {"missing": [], "client": {}, "folder": str(into), "added": added, "skipped": skipped, "bundle": False, "flowjo": flowjo, **engine.describe()}

    @app.post("/api/workspace/load")
    @locked
    @reset_history
    def load_ws(body: PathIn):
        path = user_path(body.path)
        if not os.path.isfile(path):
            raise HTTPException(404, "file not found")
        try:
            missing = workspace.load(engine, path)
        except ValueError as e:
            raise HTTPException(400, str(e))
        current["path"] = path
        return {"missing": missing, "comp_order": list(getattr(engine, "comp_suspect", [])), "data_changed": list(getattr(engine, "data_changed", [])), **engine.describe()}

    @app.post("/api/workspace/relink")
    @locked
    def relink_ws(body: PathIn):
        """Search a folder (and the folders below it) for the data files the opened workspace could not find."""
        folder = user_path(body.path)
        if not os.path.isdir(folder):
            raise HTTPException(404, "folder not found")
        before = len(getattr(engine, "data_changed", []))
        found, missing = workspace.relink(engine, folder)
        if found:
            autosave()
        # files found by name alone: say which are not the files the workspace was saved with
        return {"found": found, "missing": missing, "data_changed": list(getattr(engine, "data_changed", []))[before:], **engine.describe()}

    @app.post("/api/workspace/close")
    @locked
    @reset_history
    def close_ws():
        """Close the workspace: take every sample out and start empty. Neither the data files nor a saved
        workspace file are changed (the automatic save of a named workspace keeps its last state)."""
        workspace.clear(engine)
        if sess is None:
            current["path"] = None  # later changes must not be auto-saved over the workspace that was closed
        return engine.describe()

    @app.get("/api/fs")
    def list_dir(dir: str = "~"):
        """Folder listing for the file picker: sub-folders plus .fcs / .cwb files. In multi-user mode only the
        session's own folder and the shared folders can be listed, and "parent" stops at their top."""
        root = Path(user_path(dir)).resolve()
        if not root.is_dir():
            raise HTTPException(404, "not a folder")
        folders, files = [], []
        try:
            for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
                if entry.name.startswith("."):
                    continue
                if entry.is_dir():
                    folders.append(entry.name)
                elif entry.suffix.lower() in UPLOAD_TYPES:
                    files.append(entry.name)
        except PermissionError:
            raise HTTPException(403, "permission denied")
        parent = str(root.parent)
        out = {"dir": str(root), "parent": parent, "folders": folders, "files": files}
        if sess is not None:
            out.update(parent=parent if sess.can_read(root.parent) else str(root), roots=sess.roots(), writable=sess.can_write(root))
        else:
            out["upload_dir"] = str(upload_dir())  # single user: where dropped files are copied to
        return out

    @app.put("/api/upload")
    async def upload(request: Request, name: str):
        """A file sent as the request body (the browser cannot tell the server where a dropped file lives, so
        its content is copied): stored in the session's uploads folder, or for a single user in the folder
        $CYTOWB_UPLOAD_DIR (default ~/Irisflow/uploads). The same name with the same content is the same file; another content gets a numbered name."""
        safe = "".join(ch if ch.isalnum() or ch in "-_+ ." else "_" for ch in Path(name).name).strip(". ")
        if not safe or Path(safe).suffix.lower() not in UPLOAD_TYPES:
            raise HTTPException(400, tr("FCS・CSV・ワークスペース(.cwb)・テンプレート(.cwt)・.wsp・.flowjo・FACSDiva の実験(.xml)・Gating-ML(.xml)だけをアップロードできます", "Only FCS, CSV, workspaces (.cwb), templates (.cwt), .wsp, .flowjo, FACSDiva experiments (.xml) and Gating-ML (.xml) can be uploaded"))
        folder = upload_dir()
        folder.mkdir(parents=True, exist_ok=True)
        size = int(request.headers.get("content-length") or -1)
        # the content decides whether it is the same file: two files of one name and one size (e.g. controls of
        # two experiments recorded to the same event count) are different files and must not stand in for each other
        tmp, written, digest = folder / f".{uuid.uuid4().hex}.part", 0, hashlib.sha256()
        try:
            with open(tmp, "wb") as fh:
                async for chunk in request.stream():
                    written += len(chunk)
                    if written > UPLOAD_MAX:
                        raise HTTPException(413, tr(f"ファイルが大きすぎます(上限 {UPLOAD_MAX // 2**30} GB)", f"The file is too large (limit {UPLOAD_MAX // 2**30} GB)"))
                    fh.write(chunk)
                    digest.update(chunk)
            dst, n = folder / safe, 1
            while dst.exists():
                if dst.stat().st_size == written and _sha256(dst) == digest.hexdigest():
                    return {"path": str(dst), "name": dst.name, "size": written, "existing": True}
                n += 1
                dst = folder / f"{Path(safe).stem}_{n}{Path(safe).suffix}"
            tmp.replace(dst)
        finally:
            if tmp.exists():
                tmp.unlink()
        return {"path": str(dst), "name": dst.name, "size": written, "existing": False}

    if STATIC_DIR.is_dir():
        app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
