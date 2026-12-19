"""Gating engine: samples, per-channel transforms, gate tree, masks.

Gate vertices are stored in raw data units. Membership is evaluated in
display space (current axis transforms applied), so a straight edge drawn
on screen is the boundary. Point-in-polygon and point-in-ellipse are the
FlowUtils routines. Rectangle, range and quadrant gates compare raw values
with FlowKit / GatingML semantics: min <= value < max.

Compensation: the acquisition matrix ($SPILLOVER / $SPILL) is applied on
load, as FlowJo does. While it is enabled, the detectors in the matrix
carry compensated values everywhere (plots, gates, statistics).

Statistics are computed with numpy / scipy on the linear (compensated)
values of all events in the population. See transforms.py for how
this relates to FlowJo.

Groups: as in FlowJo, "All Samples" holds every sample and a sample can be in any number of other groups. "Apply to
group" copies a sample's gate tree to the other samples of the group; the
copies share a lineage id with the original. Editing or deleting a gate is
mirrored to every gate of the same lineage, except gates marked detached
(edited individually for that sample).
"""

from __future__ import annotations

import math
import uuid
from pathlib import Path
from typing import Literal

import numpy as np
from flowutils import compensate as _fc
from flowutils import gating as _fg
from scipy import stats as _st
from pydantic import BaseModel, Field, model_validator

from .fcs import SampleData, load_fcs, shown_keywords
from .lang import tr
from .transforms import TransformSpec, default_transform, from_display, shown_range, to_display

SUBSAMPLE = 150_000
OLS_SUFFIX = " (OLS)"  # derived channel: abundance of a fluorochrome recomputed here by least-squares unmixing
RESIDUAL = "Unmixing residual" + OLS_SUFFIX  # derived channel: share of an event's signal the spectra leave unexplained (0-1)
# Derived channels computed by the R package AutoSpectral, next to the OLS ones (unmixing["extra"]["method"]):
# weighted least squares, or per-cell autofluorescence (which also gives the autofluorescence abundance of every
# event and the number of the autofluorescence spectrum chosen for it).
EXTRA = {"wls": " (WLS)", "percell": " (AutoSpectral)", "poisson": " (Poisson)", "nnls": " (NNLS)"}
AF_NAME, AF_INDEX = "AF", "AF Index"
UNMIX_SUFFIXES = (OLS_SUFFIX, *EXTRA.values())


def unmixed_base(channel: str | None) -> str | None:
    """Name without the suffix when the channel is one computed by unmixing in the app, else None."""
    for suffix in UNMIX_SUFFIXES:
        if channel and channel.endswith(suffix):
            return channel[: -len(suffix)]
    return None


UNMIX_CHUNK = 200_000  # events per least-squares call, bounds the working memory
RAW_SUFFIX = "@raw"  # "BV421-A@raw" = the uncompensated values of a detector, selectable next to the compensated ones


def base_channel(name: str | None) -> str | None:
    """Channel name without the uncompensated marker."""
    return name[: -len(RAW_SUFFIX)] if name and name.endswith(RAW_SUFFIX) else name
MODE_BINS = 256  # histogram resolution used for the mode (same as the plots)
BELOW_AXIS = 1e6  # display coordinate (axis = 0 - 1) given to a vertex that a log axis cannot place
DISPLAY_SPACE_KINDS = ("polygon", "ellipse")  # membership depends on the axis transforms
N_VERTICES = {"rect": 2, "range": 2, "ellipse": 3}
QUAD_ARMS = {2: (1, 2), 1: (2, 3), 4: (3, 4), 3: (4, 1)}  # quadrant -> the two arms around it, counter-clockwise
QUAD_FAR = 1.0e3  # arms are extended this far (display units) so the sectors cover every event
PALETTE = ["#0072B2", "#E69F00", "#009E73", "#56B4E9", "#D55E00", "#CC79A7", "#8A9199", "#5B4B8A"]


STAT_KEYS = ("median", "mean", "geomean", "mode", "sd", "cv", "robust_cv", "mad", "rsd", "rcv")


class StatNode(BaseModel):
    """A statistic attached to a population; shown under it in the tree (FlowJo: Add Statistic)."""

    # count and frequencies need no channel. FlowJo's "Freq. of": the population as a percentage of its parent,
    # its grandparent, all events, or any population above it (`of` = the lineage id of that ancestor, so that the
    # node means the same on every sample of the group)
    stat: Literal["median", "mean", "geomean", "mode", "sd", "cv", "robust_cv", "mad", "rsd", "rcv",
                  "count", "freq_parent", "freq_grandparent", "freq_total", "freq_of", "stain_index", "abs_count", "percentile"]
    channel: str = ""
    of: str | None = None
    # percentile: which percentile of the parameter (above 0, below 100).
    # abs_count: what the counting beads stand for - the number of beads added to the tube (the value is then the
    # number of cells in the tube) or their concentration in the sample (the value is then a concentration)
    amount: float | None = None


CHANNEL_FREE_STATS = ("count", "freq_parent", "freq_grandparent", "freq_total", "freq_of")
# statistics of two populations: `of` is the lineage of any other population of the sample (not an ancestor)
PAIR_STATS = ("stain_index", "abs_count")


class Gate(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    name: str
    kind: Literal["rect", "polygon", "ellipse", "range", "quad", "bool"]
    x_channel: str | None = None  # None for boolean gates
    y_channel: str | None = None  # None for range gates (1-D, drawn on a histogram)
    # raw units. rect: [[x0, y0], [x1, y1]]; polygon: vertices; range: [[x0, 0], [x1, 0]];
    # ellipse: [centre, end of one semi-axis, end of the other semi-axis]; quad: [[x, y]] (the crossing point),
    # or with tilted arms [crossing point, a point on the +x arm, on the +y arm, on the -x arm, on the -y arm]
    vertices: list[list[float]] = []
    op: Literal["and", "or", "not"] | None = None  # bool only
    operands: list[str] = []  # bool only: ids of sibling gates (same parent); "not" takes exactly one
    quadrant: int | None = None  # quad only: 1 = x-,y+  2 = x+,y+  3 = x+,y-  4 = x-,y-  (FlowJo numbering)
    curly: bool = False  # quad only: FlowJo's Curly Quad; the arms to the right and upwards are curved (curly_masks)
    link_id: str | None = None  # quad only: the four gates of one crosshair share this and move together
    lineage_id: str | None = None  # shared by the copies of one gate across samples; defaults to the gate id
    detached: bool = False  # True: this sample's copy no longer follows edits made in other samples
    stat_nodes: list[StatNode] = []
    label_offset: list[float] = [0.0, 0.0]  # where the user dragged the label, relative to its default place (display units)

    @model_validator(mode="after")
    def _default_lineage(self):
        if self.lineage_id is None:
            self.lineage_id = self.id
        return self
    parent_id: str | None = None
    color: str = "#0072B2"


def ellipse_covariance(v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Centre and covariance matrix (for flowutils points_in_ellipsoid with distance_square = 1)
    of an ellipse given in display space as [centre, end of semi-axis a, end of semi-axis b].
    Semi-axis b is taken perpendicular to a with length |b - centre|."""
    centre = v[0]
    a = v[1] - centre
    la = float(np.hypot(*a))
    lb = float(np.hypot(*(v[2] - centre)))
    if la <= 0 or lb <= 0:
        raise ValueError("ellipse has zero size")
    u = a / la
    rot = np.array([[u[0], -u[1]], [u[1], u[0]]])
    return centre, rot @ np.diag([la**2, lb**2]) @ rot.T


def quad_sectors(v: np.ndarray) -> dict[int, np.ndarray]:
    """Quadrant with tilted arms (display space): the region of each quadrant as a polygon.

    `v` = [centre, +x arm, +y arm, -x arm, -y arm]. Each region is the parallelogram spanned by its two
    arms, extended far beyond the plot. Arms must go round counter-clockwise with less than 180
    degrees between neighbours, otherwise the regions would overlap.
    """
    c = v[0]
    arms = v[1:] - c
    length = np.hypot(arms[:, 0], arms[:, 1])
    if np.any(length < 1e-9):
        raise ValueError("a quadrant arm has no length")
    unit = arms / length[:, None]
    nxt = np.roll(unit, -1, axis=0)
    if np.any(unit[:, 0] * nxt[:, 1] - unit[:, 1] * nxt[:, 0] <= 1e-6):
        raise ValueError("quadrant arms must stay in order (right, up, left, down) with less than 180 degrees between neighbours")
    far = unit * QUAD_FAR
    return {q: np.array([c, c + far[a - 1], c + far[a - 1] + far[b - 1], c + far[b - 1]]) for q, (a, b) in QUAD_ARMS.items()}


# Curly quadrant: how fast an arm bends, in display units (the 0 - 1 axis). cytolib, which reads FlowJo workspaces
# (FlowJo saves only the crossing point of a Curly Quad), builds the arms on the axis scaled to 0 - 255 as
# offset = 0.001 * distance^2; on a 0 - 1 axis that is 0.001 * 255 * distance^2.
CURLY_K = 0.001 * 255


def curly_masks(u: np.ndarray, v: np.ndarray, u0: float, v0: float) -> dict[int, np.ndarray]:
    """The four populations of a curly quadrant (display coordinates), as cytolib's CurlyQuadGate defines them.

    Left of and below the crossing point (u0, v0) the arms are straight. The arm to the right bends upwards,
    v = v0 + k (u - u0)^2, and the arm upwards bends to the right, u = u0 + k (v - v0)^2. Q4 is the rectangle
    below-left, Q1 the part left of the upward arm, Q3 the part below the rightward arm, Q2 the rest, so the
    four always add up to the parent. (cytolib joins 40 points along each arm with straight pieces and stops
    them one step short of the edge of the plot; here the curve itself is used, up to the edge.)
    """
    arm_up = u0 + CURLY_K * np.maximum(v - v0, 0.0) ** 2      # u of the upward arm at each event's v
    arm_right = v0 + CURLY_K * np.maximum(u - u0, 0.0) ** 2   # v of the rightward arm at each event's u
    q4 = (u < u0) & (v < v0)
    q1 = ~q4 & (v >= v0) & (u < arm_up)
    q3 = ~q4 & ~q1 & (v < arm_right)
    return {1: q1, 2: ~(q4 | q1 | q3), 3: q3, 4: q4}


def spreading(pos: np.ndarray, neg: np.ndarray, primary: int) -> tuple[np.ndarray, float]:
    """One row of the spillover spreading matrix (Nguyen, Perfetto, Mahnke, Chattopadhyay & Roederer 2013,
    Cytometry A 83:306, doi:10.1002/cyto.a.22251, Eq. 1-4) from the compensated (or unmixed) values of the positive
    and the negative population of one control, each (n_parameters, n_events):
        sigma   = 84th percentile - 50th percentile
        d_sigma = sqrt(sigma_pos^2 - sigma_neg^2)       (0 when the positive population is not wider)
        dF      = median_pos(primary) - median_neg(primary)
        SS      = d_sigma / sqrt(dF)
    Returns (SS for every parameter, dF). Raises ValueError when a population is too small or dF is not positive."""
    if pos.shape[1] < 2 or neg.shape[1] < 2:
        raise ValueError(tr("集団のイベントが足りません", "Not enough events in the population"))
    delta = float(np.median(pos[primary]) - np.median(neg[primary]))
    if not delta > 0:
        raise ValueError(tr("陽性が陰性より明るくありません", "The positive population is not brighter than the negative one"))
    sp = np.percentile(pos, 84, axis=1) - np.median(pos, axis=1)
    sn = np.percentile(neg, 84, axis=1) - np.median(neg, axis=1)
    return np.sqrt(np.clip(sp**2 - sn**2, 0.0, None)) / np.sqrt(delta), delta


def nnls_unmix(events: np.ndarray, rows: list[int], spectra: np.ndarray) -> np.ndarray:
    """Non-negative least squares unmixing: for every event the abundances >= 0 that minimise |raw - abundances x
    spectra| (scipy.optimize.nnls, the Lawson-Hanson algorithm). events: (n_channels, n_events); returns
    (n_fluors, n_events) float32. One call per event, in blocks so that a large file is not copied at once."""
    from scipy.optimize import nnls

    a = np.ascontiguousarray(np.asarray(spectra, dtype=np.float64).T)  # detectors x fluorochromes
    n = int(events.shape[1])
    out = np.empty((a.shape[1], n), dtype=np.float32)
    for start in range(0, n, 200_000):
        block = np.asarray(events[rows, start:start + 200_000], dtype=np.float64).T
        for i, y in enumerate(block):
            out[:, start + i] = nnls(a, y)[0]
    return out


ALL_SAMPLES = "All Samples"  # FlowJo's group that always exists and holds every sample


class Sample:
    def __init__(self, sample_id: str, data: SampleData, group: str | None = None):
        self.id = sample_id
        self.data = data
        self.groups: list[str] = [group] if group else []  # groups it was put in; every sample is also in ALL_SAMPLES
        self.gates: dict[str, Gate] = {}
        self._display: dict[str, np.ndarray] = {}
        self._masks: dict[str, np.ndarray] = {}
        self._pts = None  # reusable (n, 2) buffer for point-in-polygon
        # compensation: starts as a copy of the acquisition matrix and is applied by default
        self.comp: dict | None = (
            {"detectors": list(data.spill["detectors"]), "matrix": [list(r) for r in data.spill["matrix"]]}
            if data.spill
            else None
        )
        self.comp_enabled = self.comp is not None
        self._comp: np.ndarray | None = None  # compensated detectors, float32 (n_detectors, n_events)
        self.quality: dict | None = None  # result of the last acquisition quality check (the circle badge)
        self.user_keywords: dict[str, str] = {}  # keywords added or overridden in the workspace (the FCS file is not touched)
        # labels ($PnS) rewritten in the workspace: parameter name -> label. They replace the label of the Channel
        # objects of this sample (so everything that shows or writes a label uses them); the file is not touched.
        self.user_labels: dict[str, str] = {}
        self.file_labels: dict[str, str] = {c.name: c.label for c in data.channels}
        self._unmix: np.ndarray | None = None  # recomputed abundances, float32 (n_fluors, n_events)
        self._unmix_x: np.ndarray | None = None  # the same by the extra method (WLS / per-cell autofluorescence)
        self._stats: dict = {}  # (gate id, channel) -> (state it was computed for, statistics row)
        rng = np.random.default_rng(0)
        n = data.n_events
        k = min(n, SUBSAMPLE)
        self.sub_idx = np.sort(rng.choice(n, size=k, replace=False)) if k < n else np.arange(n)

    @property
    def group(self) -> str:
        """Label for tables and layouts: the groups the sample is in, or "All Samples" when in none."""
        return ", ".join(self.groups) or ALL_SAMPLES

    @property
    def keywords(self) -> dict[str, str]:
        return {**(self.data.keywords or {}), **self.user_keywords}

    @property
    def name(self) -> str:
        return Path(self.data.path).name

    # --- gate tree helpers -------------------------------------------------
    def children(self, gate_id: str | None) -> list[Gate]:
        return [g for g in self.gates.values() if g.parent_id == gate_id]

    def descendants(self, gate_id: str) -> list[str]:
        out, stack = [], [gate_id]
        while stack:
            gid = stack.pop()
            for child in self.children(gid):
                out.append(child.id)
                stack.append(child.id)
        return out

    def dependents(self, gate_id: str) -> list[str]:
        """Boolean gates built (directly or through other boolean gates) on this gate."""
        out, stack = [], [gate_id]
        while stack:
            gid = stack.pop()
            for g in self.gates.values():
                if gid in g.operands and g.id not in out:
                    out.append(g.id)
                    stack.append(g.id)
        return out

    def affected(self, gate_id: str) -> list[str]:
        """The gate, its descendants, and everything depending on any of them through boolean gates."""
        out, stack = [], [gate_id]
        while stack:
            gid = stack.pop()
            if gid in out:
                continue
            out.append(gid)
            stack.extend(self.descendants(gid))
            stack.extend(self.dependents(gid))
        return out

    def invalidate(self, gate_id: str) -> None:
        for gid in self.affected(gate_id):
            self._masks.pop(gid, None)


def quality_warnings(q: dict) -> list[str]:
    """The warnings of Engine.control_quality, worded in the language of the request from the numbers of the
    check. A workspace keeps the numbers; the texts are written again whenever they are shown."""
    w = []
    if q["n_pos"] < 200:
        w.append(tr(f"陽性のイベントが {q['n_pos']} 個しかありません(200 個以上が目安)",
                    f"Only {q['n_pos']} positive events (200 or more are recommended)"))
    if q["separation"] is not None and q["separation"] < 10:
        w.append(tr(f"コントロールが暗い: 最大の検出器での信号が、陰性の広がりの {q['separation']:.1f} 倍(10 倍以上が目安)",
                    f"Dim control: the signal in the peak detector is {q['separation']:.1f} times the spread of the negative (10 times or more is recommended)"))
    if q["negative_detectors"]:
        names = ", ".join(d.removesuffix("-A") for d in q["negative_detectors"][:5])
        more = len(q["negative_detectors"]) > 5
        w.append(tr(f"陰性のほうが明るい検出器があります({names}{' ほか' if more else ''})。陰性と陽性で自家蛍光が違う可能性があります",
                    f"The negative is brighter in some detectors ({names}{' and others' if more else ''}). The autofluorescence of the negative and the positive may differ"))
    if q["saturated"] > 0.01:
        peak = q["peak"].removesuffix("-A")
        w.append(tr(f"陽性の {q['saturated'] * 100:.1f} % が {peak} の上限に達しています。振り切れたイベントはスペクトルを歪めます",
                    f"{q['saturated'] * 100:.1f} % of the positive events are at the upper limit of {peak}. Off-scale events distort the spectrum"))
    if q["similarity"] is not None and q["similarity"] < 0.98:
        w.append(tr(f"陽性の暗い側と明るい側でスペクトルが違います(類似度 {q['similarity']:.3f})。"
                    "タンデム色素の分解、自家蛍光の強い細胞、別の色素の混入の可能性があります",
                    f"The spectrum differs between the dim and the bright positive events (similarity {q['similarity']:.3f}). "
                    "Possible causes: a degraded tandem dye, highly autofluorescent cells, or a second dye"))
    return w


class Engine:
    def __init__(self, cache_dir: Path | None = None):
        self.cache_dir = cache_dir
        self.samples: dict[str, Sample] = {}
        self.transforms: dict[str, TransformSpec] = {}
        # Spectral unmixing recomputed in the app (optional; the instrument's own unmixed parameters are the default):
        # {"detectors": [...], "fluors": [{"name", "spectrum" (peak = 1, one value per detector), "source"}], "enabled": bool}
        self.unmixing: dict | None = None
        self.table_defs: list[dict] = []  # statistics table definitions, each with "id" and "name" (kept in the workspace file)
        # bead calibrations (calibration.py): {"id", "name", "unit", "sample_id", "channel", "stat", "points": [{"lineage", "value"}]}
        self.calibrations: list[dict] = []
        self.layouts: list[dict] = []  # layout editor definitions, each with "id" and "name" (kept in the workspace file)
        self.maps: list[dict] = []  # trained FlowSOM maps (derive.keep_map), to assign further samples to the same clusters
        self.cofactors: dict[str, dict] = {}  # arcsinh cofactor per channel for MEM: {"value", "source": "flowVS" | "manual"}
        self.comp_wizard: dict | None = None  # controls / detectors / thresholds last used to compute a matrix
        self.unsaved_results: set[str] = set()  # result files (derive.py) no saved workspace refers to yet: only these may be rewritten
        self.path_guard = None  # optional callable(path) checked before a file is opened
        self.synced: set[str] = set()  # groups whose group-owned gates follow an edit made on one sample
        self.groups: dict[str, dict] = {}  # groups made by the user, in order: name -> {"color"}; ALL_SAMPLES is implicit

    # --- samples -----------------------------------------------------------
    def add_sample(self, path: str, sample_id: str | None = None, group: str | None = None) -> Sample:
        if self.path_guard is not None:
            self.path_guard(path)  # multi-user server mode: raises PermissionError outside the allowed folders
        data = load_fcs(path, self.cache_dir)
        group = (group or "").strip()
        sample = Sample(sample_id or uuid.uuid4().hex[:12], data, group if group and group != ALL_SAMPLES else None)
        self.samples[sample.id] = sample
        for name in sample.groups:
            self._ensure_group(name)
        for i, ch in enumerate(data.channels):
            if ch.name in self.transforms:
                continue
            spec = default_transform(ch.kind, ch.range, ch.log_decades, ch.log_zero, ch.display, ch.hi, ch.diva_scale)
            if data.spectral is not None and spec.kind == "linear" and sample.sub_idx.size:
                # FACSDiscover files declare linear ranges far wider than the data (e.g. FSC-A to 1.3e8 with a
                # median near 2e6), which would squeeze everything into a corner. Display only: fit the upper
                # limit to this first sample (99th percentile with 25 % headroom, rounded up to a round number).
                top = float(np.percentile(np.asarray(data.events[i][sample.sub_idx], dtype=np.float64), 99.0)) * 1.25
                if np.isfinite(top) and 0 < top < spec.t:
                    mag = 10.0 ** np.floor(np.log10(top))
                    spec = spec.model_copy(update={"t": float(next(m * mag for m in (1, 1.5, 2, 3, 4, 5, 6, 8, 10) if m * mag >= top))})
            self.transforms[ch.name] = spec
        self._join_live(sample)
        return sample

    def remove_sample(self, sample_id: str) -> None:
        self.samples.pop(sample_id)

    # --- compensation ------------------------------------------------------
    def spec(self, channel: str) -> TransformSpec:
        """Axis transform of a channel; the uncompensated view shares the transform of its detector."""
        return self.transforms[base_channel(channel)]

    # --- spectral unmixing -------------------------------------------------
    def unmixed_names(self, sample: Sample) -> list[str]:
        """Names of the recomputed (OLS) channels available for a sample: one per fluorochrome, when unmixing
        is enabled and the sample has every detector of the definition."""
        u = self.unmixing
        if not u or not u["enabled"] or not u["fluors"]:
            return []
        have = {c.name for c in sample.data.channels}
        if not set(u["detectors"]) <= have:
            return []
        return [f["name"] + OLS_SUFFIX for f in u["fluors"]]

    def ols_names(self, sample: Sample) -> list[str]:
        """Every channel computed by the unmixing: the fluorochromes, then the residual of the fit."""
        names = self.unmixed_names(sample)
        return names + [RESIDUAL] if names else []

    def extra_fluors(self) -> list[dict]:
        """Fluorochromes unmixed by the extra method. Per-cell autofluorescence replaces the autofluorescence
        spectra of the definition, so those are left out of it."""
        x = (self.unmixing or {}).get("extra")
        if not x:
            return []
        return [f for f in self.unmixing["fluors"] if x["method"] != "percell" or f["source"] != "autofluorescence"]

    def extra_names(self, sample: Sample) -> list[str]:
        """Channels of the extra method (rows of _unmixed_extra): the fluorochromes, then for per-cell
        autofluorescence the autofluorescence abundance and the number of the spectrum chosen."""
        x = (self.unmixing or {}).get("extra")
        if not x or not self.unmixed_names(sample):
            return []
        suffix = EXTRA[x["method"]]
        names = [f["name"] + suffix for f in self.extra_fluors()]
        return names + [AF_NAME + suffix, AF_INDEX + suffix] if x["method"] == "percell" else names

    def unmix_channels(self, sample: Sample) -> list[str]:
        return self.ols_names(sample) + self.extra_names(sample)

    def channels(self, sample: Sample) -> list[dict]:
        """Channels of a sample as shown to the user: the file's parameters plus the recomputed ones."""
        out = [c.to_dict() for c in sample.data.channels]
        names = self.unmixed_names(sample)
        if names:
            rng = max(sample.data.channels[sample.data.channel_index(d)].range for d in self.unmixing["detectors"])
            out += [{"name": n, "label": "", "kind": "fluoro_ols", "range": rng, "log_decades": 0.0, "log_zero": 0.0,
                     "display": "log", "hi": 0.0} for n in names]
            out.append({"name": RESIDUAL, "label": "", "kind": "other", "range": 1.0, "log_decades": 0.0, "log_zero": 0.0,
                        "display": "", "hi": 0.0})
            for n in self.extra_names(sample):
                index = unmixed_base(n) == AF_INDEX
                out.append({"name": n, "label": "", "kind": "other" if index else "fluoro_ols",
                            "range": float(len(self.unmixing["extra"]["af"]) + 1) if index else rng, "log_decades": 0.0,
                            "log_zero": 0.0, "display": "" if index else "log", "hi": 0.0})
        return out

    def has_channel(self, sample: Sample, channel: str | None) -> bool:
        if channel is None:
            return False
        if unmixed_base(channel) is not None:
            return channel in self.unmix_channels(sample)
        return any(c.name == base_channel(channel) for c in sample.data.channels)

    def _unmixed(self, sample: Sample) -> np.ndarray:
        """Ordinary least-squares unmixing of the raw detector values, all events. The last row is the relative
        residual of the fit, |r - fit| / |r| (Euclidean norms over the detectors; 0 where the event has no signal):
        the share of the event's signal the reference spectra do not explain."""
        if sample._unmix is None:
            u = self.unmixing
            det = [sample.data.channel_index(d) for d in u["detectors"]]
            spectra = np.asarray([f["spectrum"] for f in u["fluors"]], dtype=np.float64)  # (n_fluors, n_detectors)
            k, n = spectra.shape[0], sample.data.n_events
            # The least-squares solution for every event is one matrix product with the pseudo-inverse of the
            # spectra (numpy.linalg.pinv). Same numbers as numpy.linalg.lstsq / flowutils' compensate_spectral_ols
            # (checked in the tests), about ten times faster on millions of events.
            weights = np.linalg.pinv(spectra.T)  # (n_fluors, n_detectors)
            out = np.empty((k + 1, n), dtype=np.float32)
            for start in range(0, n, UNMIX_CHUNK):
                raw = np.asarray(sample.data.events[det, start:start + UNMIX_CHUNK], dtype=np.float64)  # (n_detectors, chunk)
                fit = weights @ raw
                out[:k, start:start + raw.shape[1]] = fit
                norm = np.linalg.norm(raw, axis=0)
                out[k, start:start + raw.shape[1]] = np.divide(np.linalg.norm(raw - spectra.T @ fit, axis=0), norm,
                                                               out=np.zeros_like(norm), where=norm > 0)
            sample._unmix = out
        return sample._unmix

    def _unmixed_extra(self, sample: Sample) -> np.ndarray:
        """Abundances by the extra method, all events (rows: extra_names). Computed by the R package AutoSpectral
        (non-negative least squares: by scipy, nnls_unmix) the first time a sample needs them, and kept in the cache folder: the same file, definition and package
        version give the same numbers."""
        if sample._unmix_x is None:
            import hashlib
            import json
            import os

            from . import rbridge
            from .fcs import _cache_key, default_cache_dir

            u, x = self.unmixing, self.unmixing["extra"]
            spectra = np.asarray([f["spectrum"] for f in self.extra_fluors()], dtype=np.float64)
            rows = [sample.data.channel_index(d) for d in u["detectors"]]
            af = np.asarray(x["af"], dtype=np.float64) if x["method"] == "percell" else None
            packages = rbridge.capabilities()["packages"]
            key = hashlib.sha1(json.dumps([_cache_key(Path(sample.data.path)), x["method"], u["detectors"], spectra.tolist(),
                                           af.tolist() if af is not None else None, packages.get("AutoSpectral"),
                                           packages.get("AutoSpectralRcpp")]).encode()).hexdigest()
            folder = self.cache_dir or default_cache_dir()
            npy = folder / f"unmix_{key}.npy"
            n_rows = spectra.shape[0] + (2 if af is not None else 0)
            out = None
            if npy.exists():
                try:
                    out = np.load(npy, mmap_mode="r")
                except (OSError, ValueError):
                    out = None
                if out is not None and out.shape != (n_rows, sample.data.n_events):
                    out = None
            if out is None:
                if x["method"] == "nnls":
                    out = nnls_unmix(sample.data.events, rows, spectra)
                else:
                    out = rbridge.autospectral_unmix(sample.data.events, rows, spectra, x["method"], af)
                tmp = folder / f"unmix_{key}.{os.getpid()}.tmp.npy"
                np.save(tmp, out)
                os.replace(tmp, npy)
            sample._unmix_x = out
        return sample._unmix_x

    @staticmethod
    def af_basis(unmixing: dict) -> list:
        """What the autofluorescence spectra were extracted with: the detectors and the fluorochromes' spectra.
        They are only valid for that set (the package uses the spectra to tell autofluorescence from dye)."""
        return [list(unmixing["detectors"]), [[f["name"], [round(float(v), 9) for v in f["spectrum"]]]
                                              for f in unmixing["fluors"] if f["source"] != "autofluorescence"]]

    def default_detectors(self, sample: Sample) -> list[str]:
        """Detectors used for spectra when none are given: the raw spectral detectors (without the imaging
        ones), or for a conventional instrument the fluorescence area parameters."""
        raw = [c.name for c in sample.data.channels if c.kind == "detector" and not c.name.startswith("Img")]
        if raw:
            return raw
        return [c.name for c in sample.data.channels if c.kind == "fluoro" and c.name.endswith("-A")]

    def control_spectrum(self, sample_id: str, pos_gate: str | None, detectors: list[str],
                         neg_sample_id: str | None = None, neg_gate: str | None = None) -> list[float]:
        """Reference spectrum from a single-stain control: per detector, the median of the positive population
        minus the median of the negative population (uncompensated values), scaled so the largest detector is 1.
        Without a negative population the positive medians are used as they are (autofluorescence from an
        unstained sample)."""
        def medians(sid: str, gate: str | None) -> np.ndarray:
            s = self.samples[sid]
            m = self.mask(s, gate)
            idx = [s.data.channel_index(d) for d in detectors]
            if m is not None and not m.any():
                raise ValueError("population is empty")
            rows = np.flatnonzero(m) if m is not None else slice(None)
            return np.asarray([np.median(np.asarray(s.data.events[i])[rows]) for i in idx], dtype=np.float64)

        diff = medians(sample_id, pos_gate)
        if neg_sample_id is not None:
            diff = diff - medians(neg_sample_id, neg_gate)
        peak = float(diff.max())
        if not np.isfinite(peak) or peak <= 0:
            raise ValueError("the positive population is not brighter than the negative one in any detector")
        return (diff / peak).tolist()

    def control_quality(self, sample_id: str, pos_gate: str | None, detectors: list[str],
                        neg_sample_id: str, neg_gate: str | None = None) -> dict:
        """Checks on a single-stain control, for information only (the spectrum is not changed by them).
        The checks and their limits are the ones CytoWeave applies to its reference controls (its own rules
        of thumb, not taken from a paper):
          * fewer than 200 positive events;
          * separation: (median positive - median negative) in the peak detector, in units of the negative's
            spread there, below 10. Spread = 84th percentile - median, the robust SD of Nguyen et al. 2013;
          * detectors where the negative is brighter than the positive by more than 5 % of the peak;
          * more than 1 % of the positive events at 98 % or more of the range of the peak detector;
          * heterogeneity: cosine similarity between the spectrum of the dimmest third and of the brightest third
            of the positive events (ranked on the peak detector) below 0.98, which points to a mixture
            (a degraded tandem, autofluorescent cells, a second dye)."""
        pos_s, neg_s = self.samples[sample_id], self.samples[neg_sample_id]

        def rows(s: Sample, gate: str | None) -> np.ndarray:
            idx = [s.data.channel_index(d) for d in detectors]
            m = self.mask(s, gate)
            ev = np.asarray(s.data.events[idx], dtype=np.float64)
            return ev if m is None else ev[:, m]

        pos, neg = rows(pos_s, pos_gate), rows(neg_s, neg_gate)
        neg_med = np.median(neg, axis=1)
        diff = np.median(pos, axis=1) - neg_med
        p = int(diff.argmax())
        spread = float(np.percentile(neg[p], 84) - neg_med[p])
        out: dict = {"n_pos": int(pos.shape[1]), "n_neg": int(neg.shape[1]), "peak": detectors[p],
                     "separation": float(diff[p] / spread) if spread > 0 else None,
                     "negative_detectors": [d for d, v in zip(detectors, diff / diff[p]) if v < -0.05],
                     "saturated": float(np.mean(pos[p] >= 0.98 * pos_s.data.channels[pos_s.data.channel_index(detectors[p])].range)),
                     "similarity": None}
        if pos.shape[1] >= 60:
            order = np.argsort(pos[p], kind="stable")
            third = pos.shape[1] // 3
            low = np.median(pos[:, order[:third]], axis=1) - neg_med
            high = np.median(pos[:, order[-third:]], axis=1) - neg_med
            den = float(np.linalg.norm(low) * np.linalg.norm(high))
            out["similarity"] = float(low @ high / den) if den > 0 else None
        out["warnings"] = quality_warnings(out)
        return out

    def unmixing_residuals(self, sample_id: str, gate_id: str | None = None, max_events: int = 200_000, bins: int = 12) -> dict:
        """What the reference spectra leave unexplained in a population, per detector: residual = raw value -
        (abundances x spectra), with the abundances of the least-squares fit. With a complete and correct set of
        spectra the residuals scatter around zero in every detector; a median residual with a spectral shape points
        to a missing or wrong reference (or autofluorescence that is not in the model).

        "median": median residual per detector; "percent": the same as a percentage of the median signal norm
        (Euclidean norm of the raw detector values of an event); "bins": events sorted by signal norm and cut
        into bins of equal count (dim to bright), each bin's median residual per detector as a percentage of the
        bin's median norm. Populations larger than `max_events` are thinned evenly (every k-th event)."""
        u = self.unmixing
        sample = self.samples[sample_id]
        if not u or not u["fluors"]:
            raise ValueError(tr("参照スペクトルが定義されていません", "No reference spectra are defined"))
        if not set(u["detectors"]) <= {c.name for c in sample.data.channels}:
            raise ValueError(tr("このサンプルには、参照スペクトルの検出器がそろっていません", "This sample does not have all the detectors of the reference spectra"))
        m = self.mask(sample, gate_id)
        rows = np.arange(sample.data.n_events) if m is None else np.flatnonzero(m)
        total = int(rows.size)
        if total == 0:
            raise ValueError(tr("集団にイベントがありません", "The population has no events"))
        if total > max_events:
            rows = rows[np.linspace(0, total - 1, max_events).astype(np.int64)]
        det = [sample.data.channel_index(d) for d in u["detectors"]]
        spectra = np.asarray([f["spectrum"] for f in u["fluors"]], dtype=np.float64)
        raw = np.asarray(sample.data.events[det], dtype=np.float64)[:, rows]
        resid = raw - spectra.T @ (np.linalg.pinv(spectra.T) @ raw)
        norm = np.linalg.norm(raw, axis=0)
        scale = float(np.median(norm))
        median = np.median(resid, axis=1)
        order = np.argsort(norm, kind="stable")
        table, norms = [], []
        for part in np.array_split(order, max(1, min(bins, rows.size // 50))):
            n = float(np.median(norm[part]))
            norms.append(n)
            table.append((np.median(resid[:, part], axis=1) / n * 100.0 if n > 0 else np.zeros(len(det))).tolist())
        rel = np.divide(np.linalg.norm(resid, axis=0), norm, out=np.zeros_like(norm), where=norm > 0)
        return {"detectors": list(u["detectors"]), "n": int(rows.size), "total": total, "median_norm": scale,
                "median": median.tolist(), "percent": (median / scale * 100.0 if scale > 0 else np.zeros(len(det))).tolist(),
                "bins": table, "bin_norm": norms, "median_relative": float(np.median(rel))}

    def unmixing_spread(self) -> dict:
        """Spillover spreading matrix of the unmixed single-stain controls (Nguyen, Perfetto, Mahnke, Chattopadhyay
        & Roederer 2013, Cytometry A 83:306, doi:10.1002/cyto.a.22251, Eq. 1-4), computed on the recomputed (OLS)
        abundances. For the control of fluorochrome P and every other fluorochrome C:
            sigma   = 84th percentile - 50th percentile (stained S: the positive population; reference R: the negative)
            d_sigma = sqrt(sigma_S(C)^2 - sigma_R(C)^2)       (0 when the stained population is not wider)
            dF      = median_S(P) - median_R(P)
            SS      = d_sigma / sqrt(dF)
        One row per fluorochrome that was measured from a control here (the positive and negative populations
        chosen then are used again); a row is left out with the reason when they are not available any more."""
        u = self.unmixing
        if not u or not u["fluors"]:
            return {"names": [], "rows": []}
        names = [f["name"] for f in u["fluors"]]

        def abundances(sid: str | None, gate: str | None) -> np.ndarray:
            s = self.samples.get(sid) if sid else None
            if s is None:
                raise ValueError(tr("コントロールのサンプルが開かれていません", "The control sample is not open"))
            if not set(u["detectors"]) <= {c.name for c in s.data.channels}:
                raise ValueError(tr("コントロールに検出器がそろっていません", "The control does not have all the detectors"))
            if gate is not None and gate not in s.gates:
                raise ValueError(tr("コントロールの集団(ゲート)がなくなっています", "The population (gate) of the control no longer exists"))
            m = self.mask(s, gate)
            a = self._unmixed(s)[:len(names)]
            return np.asarray(a if m is None else a[:, m], dtype=np.float64)

        rows = []
        for i, f in enumerate(u["fluors"]):
            c = f.get("control")
            if not c or f.get("source") != "control":
                continue
            row: dict = {"name": f["name"], "values": None, "reason": None}
            try:
                pos, neg = abundances(c.get("sample_id"), c.get("pos_gate")), abundances(c.get("neg_sample_id"), c.get("neg_gate"))
                ss, delta = spreading(pos, neg, i)
                row.update(values=[None if j == i else float(v) for j, v in enumerate(ss)], delta=delta,
                           n_pos=int(pos.shape[1]), n_neg=int(neg.shape[1]))
            except ValueError as e:
                row["reason"] = str(e)
            rows.append(row)
        return {"names": names, "rows": rows}

    def set_unmixing(self, unmixing: dict | None) -> None:
        """Replace the unmixing definition and drop everything computed from the old one."""
        if unmixing is not None:
            d = len(unmixing["detectors"])
            names = [f["name"] for f in unmixing["fluors"]]
            if len(set(names)) != len(names) or any(not n.strip() for n in names):
                raise ValueError("fluorochrome names must be unique and not empty")
            if any(n + OLS_SUFFIX == RESIDUAL for n in names):
                raise ValueError("this name is used for the residual of the unmixing")
            if len(set(unmixing["detectors"])) != d or d == 0:
                raise ValueError("detectors must be unique and not empty")
            spectra = np.asarray([f["spectrum"] for f in unmixing["fluors"]], dtype=np.float64).reshape(len(names), d)
            if not np.all(np.isfinite(spectra)):
                raise ValueError("spectra contain invalid values")
            if len(names) > d:
                raise ValueError("more fluorochromes than detectors")
            if len(names) and np.linalg.matrix_rank(spectra) < len(names):
                raise ValueError("two or more spectra are linearly dependent")
            x = unmixing.get("extra")
            if x is not None:
                if x.get("method") not in EXTRA:
                    raise ValueError("unknown unmixing method")
                if x["method"] == "percell":
                    if x.get("basis") != self.af_basis(unmixing):
                        # the fluorochromes changed since the autofluorescence spectra were extracted
                        unmixing = {k: v for k, v in unmixing.items() if k != "extra"}
                    else:
                        af = np.asarray(x.get("af"), dtype=np.float64)
                        if af.ndim != 2 or af.shape[0] < 2 or af.shape[1] != d or not np.all(np.isfinite(af)):
                            raise ValueError("autofluorescence spectra are missing or invalid")
                        if {AF_NAME, AF_INDEX} & set(names):
                            raise ValueError("this name is used for the autofluorescence of the per-cell method")
                        if not any(f["source"] != "autofluorescence" for f in unmixing["fluors"]):
                            raise ValueError("per-cell autofluorescence needs at least one fluorochrome")
        old = {n for s in self.samples.values() for n in self.unmix_channels(s)}
        self.unmixing = unmixing
        for sample in self.samples.values():
            sample._unmix = None
            sample._unmix_x = None
            sample._stats.clear()
            names = self.unmix_channels(sample)
            for n in old | set(names):
                sample._display.pop(n, None)
            for gate in sample.gates.values():
                if unmixed_base(gate.x_channel) is not None or unmixed_base(gate.y_channel) is not None:
                    sample.invalidate(gate.id)
            for ch in self.channels(sample):
                if ch["kind"] == "fluoro_ols":
                    self.transforms.setdefault(ch["name"], default_transform("fluoro", ch["range"]))
                elif ch["name"] == RESIDUAL:
                    self.transforms.setdefault(RESIDUAL, TransformSpec(kind="linear", t=1.0))
                elif unmixed_base(ch["name"]) == AF_INDEX:
                    self.transforms[ch["name"]] = TransformSpec(kind="linear", t=ch["range"])

    def unmixing_from_file(self, sample_id: str) -> dict:
        """Definition from the reference spectra stored by the instrument in a FACSDiscover file: the first
        rows of the SPILL matrix, one per unmixed parameter, each already scaled to a peak of 1."""
        sp = self.samples[sample_id].data.spectral
        if not sp or not sp.get("matrix") or not sp.get("probes"):
            raise ValueError("this file carries no reference spectra")
        k = len(sp["probes"])
        return {"detectors": list(sp["detectors"]), "enabled": True,
                "fluors": [{"name": name, "spectrum": list(sp["matrix"][i]), "source": "file"} for i, name in enumerate(sp["probes"][:k])]}

    def index_plate(self, sample_id: str, channel: str | None = None, gate_id: str | None = None) -> dict:
        """Index-sort plate: per well the number of events, how many of them are in the population, and the
        median of `channel` (linear value, and 0..1 on its axis scale for colouring)."""
        from .fcs import INDEX_COLUMN, INDEX_ROW, PLATES

        sample = self.samples[sample_id]
        if not (self.has_channel(sample, INDEX_ROW) and self.has_channel(sample, INDEX_COLUMN)):
            raise ValueError(tr("このサンプルにはインデックスソートの情報がありません", "This sample has no index sort information"))
        if channel and not self.has_channel(sample, channel):
            raise ValueError(tr(f"パラメータ {channel} がありません", f"Parameter {channel} does not exist"))
        r = np.rint(np.asarray(self.values(sample, INDEX_ROW), dtype=np.float64)).astype(np.int64)
        c = np.rint(np.asarray(self.values(sample, INDEX_COLUMN), dtype=np.float64)).astype(np.int64)
        m = self.mask(sample, gate_id)
        inside = np.asarray(m, dtype=bool) if m is not None else np.ones(r.size, dtype=bool)
        lin = np.asarray(self.values(sample, channel), dtype=np.float64) if channel else None
        disp = np.asarray(self.display(sample, channel), dtype=np.float64) if channel else None
        need = (int(r.max()), int(c.max())) if r.size else (0, 0)
        rows, cols = next((p for p in PLATES if p[0] >= need[0] and p[1] >= need[1]), need)
        wells = []
        for key in sorted(set(zip(r.tolist(), c.tolist()))):
            sel = (r == key[0]) & (c == key[1])
            wells.append({"row": key[0], "column": key[1], "n": int(sel.sum()), "n_in": int((sel & inside).sum()),
                          "value": float(np.median(lin[sel])) if lin is not None else None,
                          "display": float(np.median(disp[sel])) if disp is not None else None})
        return {"rows": rows, "columns": cols, "wells": wells, "channel": channel, "n_events": int(r.size)}

    def unmixing_qc(self) -> dict:
        """Cosine similarity between the reference spectra and the condition number of the spectra matrix."""
        u = self.unmixing
        if not u or not u["fluors"]:
            return {"similarity": [], "condition": None}
        s = np.asarray([f["spectrum"] for f in u["fluors"]], dtype=np.float64)
        unit = s / np.linalg.norm(s, axis=1, keepdims=True)
        return {"similarity": (unit @ unit.T).tolist(), "condition": float(np.linalg.cond(s))}

    def unmixing_to_compensation(self) -> list[str]:
        """Conventional instruments: when there is one fluorochrome per detector, use the spectra as the
        compensation (spillover) matrix of every sample that has these detectors. Returns the sample names."""
        u = self.unmixing
        if not u or len(u["fluors"]) != len(u["detectors"]):
            raise ValueError("a compensation matrix needs exactly one fluorochrome per detector")
        s = np.asarray([f["spectrum"] for f in u["fluors"]], dtype=np.float64)
        peaks = s.argmax(axis=1)
        if len(set(peaks.tolist())) != len(peaks):
            raise ValueError("two fluorochromes have their peak in the same detector")
        matrix = s[np.argsort(peaks)].tolist()  # row i = the fluorochrome whose primary detector is detector i
        done = []
        for sample in self.samples.values():
            if set(u["detectors"]) <= {c.name for c in sample.data.channels}:
                sample.comp = {"detectors": list(u["detectors"]), "matrix": matrix}
                sample._display.clear()  # the set of compensated detectors may have changed
                self.set_compensation(sample.id, enabled=True, matrix=matrix)
                done.append(sample.name)
        return done

    def values(self, sample: Sample, channel: str) -> np.ndarray:
        """Linear values of one channel: compensated if the channel is in the active matrix,
        unless the uncompensated view ("name@raw") is asked for."""
        if channel.endswith(OLS_SUFFIX):
            names = self.ols_names(sample)
            if channel not in names:
                raise KeyError(f"unknown channel: {channel}")
            return self._unmixed(sample)[names.index(channel)]
        if unmixed_base(channel) is not None:
            names = self.extra_names(sample)
            if channel not in names:
                raise KeyError(f"unknown channel: {channel}")
            return self._unmixed_extra(sample)[names.index(channel)]
        idx = sample.data.channel_index(base_channel(channel))
        if channel.endswith(RAW_SUFFIX):
            return sample.data.events[idx]
        if sample.comp_enabled and sample.comp and channel in sample.comp["detectors"]:
            if sample._comp is None:
                det = [sample.data.channel_index(d) for d in sample.comp["detectors"]]
                raw = np.asarray(sample.data.events[det], dtype=np.float64).T
                out = _fc.compensate(raw, np.asarray(sample.comp["matrix"], dtype=np.float64))
                sample._comp = np.ascontiguousarray(out.T, dtype=np.float32)
            return sample._comp[sample.comp["detectors"].index(channel)]
        return sample.data.events[idx]

    def set_compensation(self, sample_id: str, enabled: bool | None = None, matrix: list[list[float]] | None = None,
                         scope: str = "sample", group: str | None = None) -> list[str]:
        """Change the matrix / its use for one sample, or (scope "group" / "all") for every sample of
        that scope that has the same detectors (FlowJo applies an edited matrix to the whole workspace).
        Returns the names of the samples changed."""
        source = self.samples[sample_id]
        if source.comp is None:
            raise ValueError("sample has no compensation matrix")
        targets = [source] + [
            t for t in self.samples.values()
            if t is not source and scope != "sample" and t.comp is not None
            and t.comp["detectors"] == source.comp["detectors"] and (scope == "all" or self._together(source, t, group))
        ]
        for t in targets:
            self._set_compensation(t, enabled, matrix)
        return [t.name for t in targets]

    @staticmethod
    def _acquisition(sample: Sample) -> list[list[float]]:
        """The file's own matrix in the order of the detectors of the matrix in use (they differ after an import
        from FlowJo or a matrix made from controls; the editor compares and resets cell by cell). Where the file
        has no matrix, or not for these detectors, the matrix in use stands in."""
        spill, det = sample.data.spill, sample.comp["detectors"]
        if not spill or not set(det) <= set(spill["detectors"]):
            return sample.comp["matrix"]
        idx = [spill["detectors"].index(d) for d in det]
        return [[spill["matrix"][i][j] for j in idx] for i in idx]

    def _set_compensation(self, sample: Sample, enabled: bool | None, matrix: list[list[float]] | None) -> None:
        if matrix is not None:
            m = np.asarray(matrix, dtype=np.float64)
            k = len(sample.comp["detectors"])
            if m.shape != (k, k) or not np.all(np.isfinite(m)):
                raise ValueError("matrix shape does not match the detectors")
            if np.linalg.matrix_rank(m) < k:
                raise ValueError("matrix is singular")
            sample.comp["matrix"] = m.tolist()
        if enabled is not None:
            sample.comp_enabled = bool(enabled)
        sample._comp = None
        for d in sample.comp["detectors"]:
            sample._display.pop(d, None)
        sample._masks.clear()

    # --- transforms --------------------------------------------------------
    def set_transforms(self, channels: list[str], spec: TransformSpec) -> None:
        for c in channels:
            if base_channel(c) not in self.transforms:
                raise KeyError(f"unknown channel: {c}")
        for c in channels:
            self.set_transform(c, spec)

    def set_transform(self, channel: str, spec: TransformSpec) -> None:
        channel = base_channel(channel)
        self.transforms[channel] = spec
        for sample in self.samples.values():
            sample._display.pop(channel, None)
            sample._display.pop(channel + RAW_SUFFIX, None)
            for gate in sample.gates.values():
                if (gate.kind in DISPLAY_SPACE_KINDS or (gate.kind == "quad" and (gate.curly or len(gate.vertices) == 5))) and channel in (base_channel(gate.x_channel), base_channel(gate.y_channel)):
                    sample.invalidate(gate.id)

    def display(self, sample: Sample, channel: str) -> np.ndarray:
        cached = sample._display.get(channel)
        if cached is None:
            cached = to_display(self.spec(channel), self.values(sample, channel))
            sample._display[channel] = cached
        return cached

    def time_medians(self, sample: Sample, bins: int = 100) -> dict:
        """Medians of the parameters along the acquisition (FlowJo's "Medians of Parameters vs. Time" in the sample
        properties): the events are cut, in the order they were acquired, into bins of equal event count, and the
        median of each parameter is taken per bin on the axis scale shown in the plots (0–1 of the display axis,
        compensation applied). Descriptive only: no test and no thresholds."""
        n = sample.data.n_events
        bins = max(0, min(bins, n // 50))
        shown = [c for c in self.channels(sample) if c["kind"] in ("scatter", "fluoro", "fluoro_ols")]
        if not any(c["kind"] != "scatter" for c in shown):
            shown += [c for c in self.channels(sample) if c["kind"] == "detector"]
        time = next((c.name for c in sample.data.channels if c.kind == "time"), None)
        out = {"bins": bins, "n_events": n, "time": time, "x": [], "channels": []}
        if bins < 2:
            return out
        edges = np.linspace(0, n, bins + 1).astype(np.int64)
        if time is not None:
            t = np.asarray(sample.data.events[sample.data.channel_index(time)], dtype=np.float64)
            if np.all(np.diff(t) >= 0):
                out["x"] = [float(np.median(t[a:b])) for a, b in zip(edges[:-1], edges[1:])]
            else:
                out["time"] = None  # not in acquisition order (e.g. concatenated): only the event order is meaningful
        for c in shown:
            d = self.display(sample, c["name"])
            out["channels"].append({"name": c["name"], "label": c["label"], "kind": c["kind"], "overall": float(np.median(d)),
                                    "medians": [float(np.median(d[a:b])) for a, b in zip(edges[:-1], edges[1:])]})
        return out

    def vertices_display(self, gate: Gate) -> list[list[float]]:
        if gate.kind == "bool":
            return []
        v = np.asarray(gate.vertices, dtype=np.float64)
        # a vertex at zero or below has no place on a log axis (-inf / NaN): it lies far below the lower end,
        # where the open side of a gate is drawn on the other axes too
        below = {"nan": -BELOW_AXIS, "neginf": -BELOW_AXIS, "posinf": BELOW_AXIS}
        x = np.nan_to_num(to_display(self.spec(gate.x_channel), v[:, 0]), **below)
        y = np.nan_to_num(to_display(self.spec(gate.y_channel), v[:, 1]), **below) if gate.y_channel else v[:, 1]
        return np.column_stack([x, y]).tolist()

    def vertices_raw(self, x_channel: str, y_channel: str | None, display: list[list[float]]) -> list[list[float]]:
        v = np.asarray(display, dtype=np.float64)
        x = from_display(self.spec(x_channel), v[:, 0])
        y = from_display(self.spec(y_channel), v[:, 1]) if y_channel else v[:, 1]
        return np.column_stack([x, y]).tolist()

    # --- masks -------------------------------------------------------------
    def _own_mask(self, sample: Sample, gate: Gate) -> np.ndarray:
        # a gate drawn on a channel that is not available any more (e.g. recomputed unmixing switched off)
        # selects nothing instead of failing
        if not self.has_channel(sample, gate.x_channel) or (gate.y_channel and not self.has_channel(sample, gate.y_channel)):
            return np.zeros(sample.data.n_events, dtype=bool)
        if gate.kind == "rect":
            (x0, y0), (x1, y1) = gate.vertices
            x0, x1 = sorted((x0, x1))
            y0, y1 = sorted((y0, y1))
            x = self.values(sample, gate.x_channel)
            y = self.values(sample, gate.y_channel)
            return (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
        if gate.kind == "range":
            x0, x1 = sorted((gate.vertices[0][0], gate.vertices[1][0]))
            x = self.values(sample, gate.x_channel)
            return (x >= x0) & (x < x1)
        if gate.kind == "quad" and gate.curly:
            u0, v0 = self.vertices_display(gate)[0]
            # a negative value has no place on a log axis (NaN): it lies below the lower end, as zero does
            u, v = (np.nan_to_num(self.display(sample, c).astype(np.float64), nan=-np.inf, posinf=np.inf, neginf=-np.inf) for c in (gate.x_channel, gate.y_channel))
            return curly_masks(u, v, float(u0), float(v0))[gate.quadrant]
        if gate.kind == "quad" and len(gate.vertices) == 5:
            # tilted arms: polygon membership in display space. An event exactly on an arm belongs to one
            # quadrant only (order 2, 1, 3, then 4 = the rest), so the four always add up to the parent.
            pts = np.column_stack([self.display(sample, gate.x_channel), self.display(sample, gate.y_channel)]).astype(np.float64)
            sectors = quad_sectors(np.asarray(self.vertices_display(gate), dtype=np.float64))
            taken = np.zeros(len(pts), dtype=bool)
            for q in (2, 1, 3):
                own = np.asarray(_fg.points_in_polygon(sectors[q], pts), dtype=bool) & ~taken
                if q == gate.quadrant:
                    return own
                taken |= own
            return ~taken
        if gate.kind == "quad":
            cx, cy = gate.vertices[0]
            right = self.values(sample, gate.x_channel) >= cx
            upper = self.values(sample, gate.y_channel) >= cy
            return {1: ~right & upper, 2: right & upper, 3: right & ~upper, 4: ~right & ~upper}[gate.quadrant]
        if sample._pts is None:
            sample._pts = np.empty((sample.data.n_events, 2), dtype=np.float64)
        pts = sample._pts
        pts[:, 0] = self.display(sample, gate.x_channel)
        pts[:, 1] = self.display(sample, gate.y_channel)
        poly = np.asarray(self.vertices_display(gate), dtype=np.float64)
        if gate.kind == "ellipse":
            centre, cov = ellipse_covariance(poly)
            return np.asarray(_fg.points_in_ellipsoid(cov, centre, 1.0, pts), dtype=bool)
        return np.asarray(_fg.points_in_polygon(poly, pts), dtype=bool)

    def mask(self, sample: Sample, gate_id: str | None) -> np.ndarray | None:
        """Boolean membership over all events; None means all events."""
        if gate_id is None:
            return None
        cached = sample._masks.get(gate_id)
        if cached is None:
            gate = sample.gates[gate_id]
            parent = self.mask(sample, gate.parent_id)
            if gate.kind == "bool":  # operands are siblings, so their masks already include the parent
                parts = [self.mask(sample, o) for o in gate.operands]
                if gate.op == "not":
                    cached = ~parts[0]
                elif gate.op == "and":
                    cached = np.logical_and.reduce(parts)
                else:
                    cached = np.logical_or.reduce(parts)
            else:
                cached = self._own_mask(sample, gate)
            if parent is not None:
                cached &= parent
            sample._masks[gate_id] = cached
        return cached

    def count(self, sample: Sample, gate_id: str | None) -> int:
        m = self.mask(sample, gate_id)
        return sample.data.n_events if m is None else int(np.count_nonzero(m))

    # --- gates -------------------------------------------------------------
    def add_gate(self, sample_id: str, gate: Gate) -> Gate:
        sample = self.samples[sample_id]
        if gate.parent_id is not None and gate.parent_id not in sample.gates:
            raise KeyError(f"unknown parent gate: {gate.parent_id}")
        if gate.kind == "bool":
            if gate.op is None or len(gate.operands) < (1 if gate.op == "not" else 2) or (gate.op == "not" and len(gate.operands) != 1):
                raise ValueError("boolean gate needs an operator and operands (one for NOT, two or more for AND / OR)")
            if len(set(gate.operands)) != len(gate.operands):
                raise ValueError("boolean gate operands must be distinct")
            for o in gate.operands:
                if o not in sample.gates or sample.gates[o].parent_id != gate.parent_id:
                    raise ValueError("boolean gate operands must be populations with the same parent")
            sample.gates[gate.id] = gate
            return gate
        if gate.x_channel is None:
            raise ValueError(f"{gate.kind} gate needs a channel")
        if not self.has_channel(sample, gate.x_channel):
            raise KeyError(f"unknown channel: {gate.x_channel}")
        if gate.kind == "range":
            if gate.y_channel is not None:
                raise ValueError("range gate has a single channel")
        else:
            if gate.y_channel is None:
                raise ValueError(f"{gate.kind} gate needs two channels")
            if not self.has_channel(sample, gate.y_channel):
                raise KeyError(f"unknown channel: {gate.y_channel}")
        want = N_VERTICES.get(gate.kind)
        if want is not None and len(gate.vertices) != want:
            raise ValueError(f"{gate.kind} gate needs {want} vertices")
        if gate.kind == "polygon" and len(gate.vertices) < 3:
            raise ValueError("polygon gate needs at least 3 vertices")
        if gate.kind == "quad" and gate.quadrant not in (1, 2, 3, 4):
            raise ValueError("quad gate needs quadrant 1-4")
        if gate.kind == "quad":
            self._check_quad(gate)
        if gate.kind == "ellipse":
            ellipse_covariance(np.asarray(self.vertices_display(gate), dtype=np.float64))
        sample.gates[gate.id] = gate
        return gate

    def add_quadrants(self, sample_id: str, x_channel: str, y_channel: str, centre: list[float],
                      parent_id: str | None, names: list[str], curly: bool = False,
                      arms: list[list[float]] | None = None) -> list[Gate]:
        """Four linked gates around one crossing point (raw units), FlowJo numbering Q1..Q4.
        `arms`: a point on the +x, +y, -x and -y arm (FlowJo's Spider: the arms can be tilted); without them the
        arms are straight and at right angles (FlowJo's Quad)."""
        link = uuid.uuid4().hex[:12]
        out = []
        for q in (1, 2, 3, 4):
            gate = Gate(name=names[q - 1], kind="quad", x_channel=x_channel, y_channel=y_channel,
                        vertices=[list(centre), *([list(a) for a in arms] if arms else [])], parent_id=parent_id, quadrant=q, link_id=link, curly=curly,
                        color=self.next_color(sample_id))
            out.append(self.add_gate(sample_id, gate))
        return out

    def _check_quad(self, gate: Gate) -> None:
        if len(gate.vertices) not in (1, 5):
            raise ValueError("quad gate needs the crossing point, or the crossing point and four arm points")
        if gate.curly and len(gate.vertices) != 1:
            raise ValueError("a curly quadrant has only its crossing point")
        if len(gate.vertices) == 5:
            quad_sectors(np.asarray(self.vertices_display(gate), dtype=np.float64))

    def _linked(self, sample: Sample, gate: Gate) -> list[tuple[Sample, Gate]]:
        """Copies of this gate in other samples that follow its edits."""
        if gate.detached:
            return []
        return [(t, g) for t in self.samples.values() if t is not sample
                for g in t.gates.values() if g.lineage_id == gate.lineage_id and not g.detached]

    def set_sync(self, group: str, on: bool) -> None:
        (self.synced.add if on else self.synced.discard)(group)

    def _mirrors(self, sample: Sample, gate: Gate) -> list[tuple[Sample, Gate]]:
        """Copies that follow an edit of this gate: those in samples that share a synchronised group with it.
        A synchronised group allows no sample variation (FlowJo: "All the gates will be the same as the last
        adjusted gate on any sample in the group"), so gates that were edited on a single sample before
        (detached) follow as well, and an edit of such a gate is mirrored too."""
        mine = self._synced_groups(sample)
        if not mine:
            return []
        return [(t, g) for t in self.samples.values() if t is not sample and mine & self._synced_groups(t)
                for g in t.gates.values() if g.lineage_id == gate.lineage_id]

    def share_new_gates(self, sample_id: str, known: set[str]) -> dict:
        """Synchronised groups keep every sample the same, so a gate drawn on one sample is created on the others
        too (Irisflow's choice; FlowJo's documents do not say what it does here). `known`: the ids of the gates the
        sample had before. A sample is skipped when it lacks the parent population, an operand or a channel."""
        sample = self.samples[sample_id]
        mine = self._synced_groups(sample)
        new = [g for g in sample.gates.values() if g.id not in known]  # insertion order: parents and operands first
        shared, skipped = [], []
        if not mine or not new:
            return {"shared": shared, "skipped": skipped}
        for target in self.samples.values():
            if target is sample or not mine & self._synced_groups(target):
                continue
            by_lineage = {g.lineage_id: g for g in target.gates.values()}
            made = []
            for g in new:
                needs = [sample.gates[i].lineage_id for i in ([g.parent_id] if g.parent_id else []) + list(g.operands)]
                if g.lineage_id in by_lineage or any(n not in by_lineage for n in needs) \
                        or not all(self.has_channel(target, c) for c in (g.x_channel, g.y_channel) if c):
                    continue
                copy = g.model_copy(update={"id": uuid.uuid4().hex[:12], "detached": False,
                                            "parent_id": by_lineage[sample.gates[g.parent_id].lineage_id].id if g.parent_id else None,
                                            "operands": [by_lineage[sample.gates[o].lineage_id].id for o in g.operands]})
                target.gates[copy.id] = copy
                by_lineage[g.lineage_id] = copy
                made.append(copy)
            (shared if len(made) == len(new) else skipped).append(target.name)
        return {"shared": shared, "skipped": skipped}

    def group_differs(self, group: str) -> bool:
        """Whether the samples of a group have different gating trees (asked when the group is synchronised)."""
        def tree(t: Sample):
            return sorted((g.lineage_id, t.gates[g.parent_id].lineage_id if g.parent_id else "", g.kind, g.name,
                           repr(g.vertices), g.x_channel or "", g.y_channel or "") for g in t.gates.values())
        trees = [tree(t) for t in self.members(group)]
        return any(t != trees[0] for t in trees[1:])

    def update_gate(self, sample_id: str, gate_id: str, **changes) -> Gate:
        """Update a gate.

        FlowJo behaviour: a group-owned gate edited on one sample becomes specific to that sample
        (detached) unless its group is synchronised, in which case the edit is mirrored to the copies.
        """
        sample = self.samples[sample_id]
        shared = {k: v for k, v in changes.items() if k in ("vertices", "name", "color", "stat_nodes")}
        if changes.keys() == {"color"}:
            # the colour is how the population is drawn, not what it is: every copy of the gate takes it, and
            # the gate stays the group's gate (this app's choice; FlowJo's behaviour was not checked)
            lineage = sample.gates[gate_id].lineage_id
            for t in self.samples.values():
                for g in list(t.gates.values()):
                    if g.lineage_id == lineage and (t is not sample or g.id != gate_id):
                        self._update_local(t, g.id, color=changes["color"])
            return self._update_local(sample, gate_id, **changes)
        if "stat_nodes" in changes:
            for node in changes["stat_nodes"]:
                self._check_stat(sample, sample.gates[gate_id], StatNode.model_validate(node))
        if "vertices" in changes and sample.gates[gate_id].kind == "quad":
            self._check_quad(sample.gates[gate_id].model_copy(update={"vertices": changes["vertices"]}))
        if changes.get("detached") is False and sample.gates[gate_id].detached:
            # re-joining the group: take the group's current definition (FlowJo: reset to the group gate)
            mine = sample.gates[gate_id]
            model = next((g for t in self.samples.values() if t is not sample for g in t.gates.values()
                          if g.lineage_id == mine.lineage_id and not g.detached), None)
            if model is not None:
                changes = {**changes, "vertices": model.vertices, "name": model.name, "color": model.color,
                           "stat_nodes": model.stat_nodes}
            return self._update_local(sample, gate_id, **changes)
        if shared and "detached" not in changes:
            gate = sample.gates[gate_id]
            if self._synced_groups(sample):
                for other, copy in self._mirrors(sample, gate):
                    self._update_local(other, copy.id, **shared, detached=False)
                if gate.detached:
                    changes = {**changes, "detached": False}  # the group's gate again: every copy is now the same
            elif shared.keys() - {"stat_nodes"} and self._linked(sample, gate):
                changes = {**changes, "detached": True}
        return self._update_local(sample, gate_id, **changes)

    def add_combinations(self, sample_id: str, gate_ids: list[str]) -> list[Gate]:
        """FlowJo's Combination Gates: from 2 - 6 populations with the same parent (one per marker), every combination
        of inside / outside as a boolean gate, e.g. "CD4+ CD8−". A NOT gate is made for each population first (the
        combinations are AND gates of the populations and these). Gates whose name already exists there are kept."""
        sample = self.samples[sample_id]
        gates = [sample.gates[i] for i in dict.fromkeys(gate_ids)]
        if not 2 <= len(gates) <= 6:
            raise ValueError(tr("組み合わせゲートは 2〜6 個の集団から作ります", "Combination gates are made from 2 to 6 populations"))
        parent = gates[0].parent_id
        if any(g.parent_id != parent for g in gates):
            raise ValueError(tr("組み合わせゲートは、同じ親の集団どうしで作ります", "Combination gates are made from populations with the same parent"))
        siblings = lambda: {g.name: g for g in sample.gates.values() if g.parent_id == parent}  # noqa: E731
        base = [g.name[:-1].rstrip() if g.name.endswith("+") and len(g.name) > 1 else g.name for g in gates]
        made: list[Gate] = []

        def ensure(name: str, op: str, operands: list[str]) -> Gate:
            same = next((g for g in siblings().values() if g.kind == "bool" and g.op == op and set(g.operands) == set(operands)), None)
            if same is not None:
                return same  # this very gate is there already (made before, or by hand)
            base_name, n = name, 1
            while name in siblings():  # the name belongs to another gate
                n += 1
                name = f"{base_name} ({n})"
            have = None
            if have is None:
                have = self.add_gate(sample_id, Gate(name=name, kind="bool", op=op, operands=operands, parent_id=parent, color=self.next_color(sample_id)))
                made.append(have)
            return have

        nots = [ensure(f"{b}−", "not", [g.id]) for b, g in zip(base, gates)]
        for bits in range(2 ** len(gates) - 1, -1, -1):  # all positive first
            on = [bool(bits >> (len(gates) - 1 - i) & 1) for i in range(len(gates))]
            ensure(" ".join(f"{b}{'+' if o else '−'}" for b, o in zip(base, on)), "and", [(g if o else n).id for g, n, o in zip(gates, nots, on)])
        return made

    def unify_lineages(self) -> int:
        """Give the same lineage to populations that have the same path of names in different samples, so that the
        graph gallery, the tables and the layouts treat them as one population. FlowJo matches populations across
        samples by their path too. Used after an import that creates each sample's gates separately (FlowJo 10
        workspace, FACSDiva experiment) and when a workspace saved before this existed is opened. Only gates whose
        lineage no other gate has are touched: gates already tied together keep their lineage. Within a path, the
        gates with the most common shape count as the group's gate and the others as changed on their sample
        (detached). Returns the number of gates whose lineage changed."""
        used: dict[str, int] = {}
        for s in self.samples.values():
            for g in s.gates.values():
                used[g.lineage_id] = used.get(g.lineage_id, 0) + 1
        paths: dict[tuple, list[tuple[Sample, Gate]]] = {}
        dup: set[tuple] = set()  # two populations of one sample with the same path: ambiguous, left alone
        for s in self.samples.values():
            seen = set()
            for g in s.gates.values():
                key = (g.name, *(a.name for a in self._ancestors(s, g)))
                if key in seen:
                    dup.add(key)
                seen.add(key)
                if used[g.lineage_id] == 1:
                    paths.setdefault(key, []).append((s, g))
        remap: dict[str, str] = {}
        for key, members in paths.items():
            if key in dup or len(members) < 2:
                continue
            shapes: dict[tuple, int] = {}
            def shape(g: Gate) -> tuple:
                return (g.kind, g.x_channel, g.y_channel, repr(g.vertices), g.op, g.quadrant, g.curly)
            for _, g in members:
                shapes[shape(g)] = shapes.get(shape(g), 0) + 1
            common = max(shapes, key=shapes.get)
            lineage = members[0][1].lineage_id
            for s, g in members:
                if g.lineage_id != lineage:
                    remap[g.lineage_id] = lineage
                s.gates[g.id] = g.model_copy(update={"lineage_id": lineage, "detached": shape(g) != common})
        if not remap:
            return 0
        for s in self.samples.values():
            for g in list(s.gates.values()):
                if any(n.of in remap for n in g.stat_nodes):
                    s.gates[g.id] = g.model_copy(update={"stat_nodes": [n.model_copy(update={"of": remap.get(n.of, n.of)}) for n in g.stat_nodes]})

        def renamed(v):  # tables and layouts name populations by lineage, alone or as "<sample>:<lineage>"
            if isinstance(v, str):
                head, sep, tail = v.rpartition(":")
                return head + sep + remap[tail] if tail in remap else v
            if isinstance(v, list):
                return [renamed(o) for o in v]
            if isinstance(v, dict):
                return {renamed(k): renamed(o) for k, o in v.items()}
            return v
        self.table_defs = renamed(self.table_defs)
        self.calibrations = renamed(self.calibrations)
        self.layouts = renamed(self.layouts)
        return len(remap)

    def _ancestors(self, sample: Sample, gate: Gate) -> list[Gate]:
        """Parent, grandparent, ... of a gate (nearest first)."""
        out = []
        while gate.parent_id is not None:
            gate = sample.gates[gate.parent_id]
            out.append(gate)
        return out

    def _check_stat(self, sample: Sample, gate: Gate, node: StatNode) -> None:
        if node.stat == "abs_count":
            if not any(g.lineage_id == node.of and g.id != gate.id for g in sample.gates.values()):
                raise ValueError(tr("絶対数のビーズの集団を、この集団とは別の集団から選んでください", "For the absolute count, choose the bead population (another population than this one)"))
            if node.amount is None or not math.isfinite(node.amount) or node.amount <= 0:
                raise ValueError(tr("ビーズの数(または濃度)は 0 より大きい数で入れてください", "Enter the number (or concentration) of beads as a number above 0"))
            return
        if node.stat == "stain_index":
            if not self.has_channel(sample, node.channel):
                raise ValueError("unknown channel in statistic")
            if not any(g.lineage_id == node.of and g.id != gate.id for g in sample.gates.values()):
                raise ValueError(tr("Stain Index の陰性の集団を、この集団とは別の集団から選んでください", "For the Stain Index, choose the negative population (another population than this one)"))
            return
        if node.stat == "percentile" and (node.amount is None or not math.isfinite(node.amount) or not 0 < node.amount < 100):
            raise ValueError(tr("パーセンタイルは 0 より大きく 100 より小さい数で入れてください", "Enter the percentile as a number above 0 and below 100"))
        if node.stat not in CHANNEL_FREE_STATS:
            if not self.has_channel(sample, node.channel):
                raise ValueError("unknown channel in statistic")
        elif node.stat == "freq_of" and not any(a.lineage_id == node.of for a in self._ancestors(sample, gate)):
            raise ValueError(tr("「Freq. of」の相手は、この集団より上の集団から選んでください", "For \"Freq. of\", choose a population above this one"))

    def percentile(self, sample: Sample, gate_id: str | None, channel: str, p: float | None) -> float | None:
        """The p-th percentile of a parameter in a population: numpy.percentile (its default, linear interpolation
        between the two nearest events) on the linear (compensated) values of all events of the population."""
        if p is None or not 0 < p < 100 or not self.has_channel(sample, channel):
            return None
        m = self.mask(sample, gate_id)
        v = self.values(sample, channel)
        # cached like the rows of stats(): until the population, the axis transform or the compensation changes
        state, key = (m, self.spec(channel), sample.comp_enabled, sample._comp), (gate_id, channel, "percentile", float(p))
        hit = sample._stats.get(key)
        if hit is not None and hit[0][0] is state[0] and hit[0][1] == state[1] and hit[0][2] == state[2] and hit[0][3] is state[3]:
            return hit[1]
        v = np.asarray(v if m is None else v[m], dtype=np.float64)
        out = float(np.percentile(v, p)) if v.size else None
        sample._stats[key] = (state, out)
        return out

    def stat_node_value(self, sample: Sample, gate: Gate, node: StatNode) -> float | None:
        """Value of a statistic node. Frequencies are percentages: events of the population / events of the
        reference population x 100 (None when the reference does not exist here or is empty)."""
        if node.stat == "abs_count":
            # absolute count with counting beads: events of this population / events of the bead population x the
            # number of beads that was added (or their concentration). None when no bead was recorded.
            beads = next((g for g in sample.gates.values() if g.lineage_id == node.of and g.id != gate.id), None)
            n_beads = self.count(sample, beads.id) if beads is not None else 0
            if not n_beads or not node.amount:
                return None
            return self.count(sample, gate.id) / n_beads * node.amount
        if node.stat == "stain_index":
            # Stain Index (Maecker et al. 2004, with the robust SD): (median of this, the positive population - median
            # of the negative population) / (2 x rSD of the negative population), on the linear values of one parameter.
            # rSD = scipy's median_abs_deviation(scale="normal"), the same as the statistic "rSD".
            neg = next((g for g in sample.gates.values() if g.lineage_id == node.of and g.id != gate.id), None)
            if neg is None or not self.has_channel(sample, node.channel):
                return None
            pos_s, neg_s = self.stats(sample.id, gate.id, [node.channel])[0], self.stats(sample.id, neg.id, [node.channel])[0]
            if pos_s["median"] is None or neg_s["median"] is None or not neg_s["rsd"]:
                return None
            return (pos_s["median"] - neg_s["median"]) / (2.0 * neg_s["rsd"])
        if node.stat == "percentile":
            return self.percentile(sample, gate.id, node.channel, node.amount)
        if node.stat not in CHANNEL_FREE_STATS:
            return self.stats(sample.id, gate.id, [node.channel])[0][node.stat] if self.has_channel(sample, node.channel) else None
        count = self.count(sample, gate.id)
        if node.stat == "count":
            return float(count)
        up = self._ancestors(sample, gate)
        if node.stat == "freq_total":
            base = sample.data.n_events
        elif node.stat == "freq_parent":
            base = self.count(sample, gate.parent_id)
        elif node.stat == "freq_grandparent":
            if not up:
                return None  # a population gated on all events has no grandparent
            base = self.count(sample, up[0].parent_id)
        else:
            ref = next((a for a in up if a.lineage_id == node.of), None)
            if ref is None:
                return None
            base = self.count(sample, ref.id)
        return 100.0 * count / base if base else None

    def copy_stat_to_group(self, sample_id: str, gate_id: str, index: int, everywhere: bool = False, group: str | None = None) -> dict:
        """FlowJo: select a statistic node, "Copy analysis to group". The node is added to the same population of
        the other samples; the gates themselves are not touched. Samples without that population, or without the
        channel (or the reference population) of the statistic, are skipped."""
        source = self.samples[sample_id]
        gate = source.gates[gate_id]
        node = gate.stat_nodes[index]
        applied, skipped = [], []
        for target in self.samples.values():
            if target is source or (not everywhere and not self._together(source, target, group)):
                continue
            mine = next((g for g in target.gates.values() if g.lineage_id == gate.lineage_id), None)
            try:
                if mine is None:
                    raise ValueError("no such population")
                self._check_stat(target, mine, node)
            except ValueError:
                skipped.append(target.name)
                continue
            if node not in mine.stat_nodes:
                target.gates[mine.id] = mine.model_copy(update={"stat_nodes": [*mine.stat_nodes, node.model_copy()]})
            applied.append(target.name)
        return {"applied": applied, "skipped": skipped}

    def _update_local(self, sample: Sample, gate_id: str, **changes) -> Gate:
        gate = sample.gates[gate_id].model_copy(update=changes)
        sample.gates[gate_id] = Gate.model_validate(gate.model_dump())
        if changes.keys() & {"vertices", "x_channel", "y_channel", "parent_id", "kind"}:
            sample.invalidate(gate_id)
        updated = sample.gates[gate_id]
        if updated.kind == "quad" and "vertices" in changes:  # the crosshair moves all four quadrants
            for other in list(sample.gates.values()):
                if other.id != gate_id and other.link_id == updated.link_id:
                    sample.gates[other.id] = other.model_copy(update={"vertices": updated.vertices, "detached": updated.detached})
                    sample.invalidate(other.id)
        return updated

    def delete_gate(self, sample_id: str, gate_id: str) -> None:
        """Delete a gate and its descendants, in this sample and (synchronised groups) in its linked copies."""
        sample = self.samples[sample_id]
        targets = [(sample, gate_id), *((t, g.id) for t, g in self._mirrors(sample, sample.gates[gate_id]))]
        for owner, top in targets:
            for gid in owner.affected(top):  # includes boolean gates that would lose an operand
                owner.gates.pop(gid, None)
                owner._masks.pop(gid, None)

    # --- groups (FlowJo: "All Samples" holds every sample; a sample can be in any number of other groups) -------
    def _ensure_group(self, name: str) -> None:
        if name != ALL_SAMPLES and name not in self.groups:
            self.groups[name] = {"color": PALETTE[(len(self.groups) + 1) % len(PALETTE)]}

    def members(self, group: str | None) -> list[Sample]:
        return [t for t in self.samples.values() if group in (None, ALL_SAMPLES) or group in t.groups]

    def _synced_groups(self, sample: Sample) -> set[str]:
        return ({ALL_SAMPLES} | set(sample.groups)) & self.synced

    def _together(self, source: Sample, target: Sample, group: str | None = None) -> bool:
        """Is the target in the scope "group" of an action started on the source? With a group named: its
        members. Without: the samples sharing a group with the source (every sample when the source is only in
        "All Samples")."""
        if group is not None:
            return group == ALL_SAMPLES or group in target.groups
        return not source.groups or bool(set(source.groups) & set(target.groups))

    @staticmethod
    def _meets(sample: Sample, criteria: list[dict]) -> bool:
        """Does the sample meet every condition? field "name" is the sample name, anything else a keyword.
        Text comparison without case, as in the group dialog."""
        for c in criteria:
            have = str(sample.name if c["field"] == "name" else sample.keywords.get(c["field"], "")).strip().lower()
            want = str(c["value"]).strip().lower()
            ok = {"has": want in have, "hasnt": want not in have, "eq": have == want, "ne": have != want}[c["op"]]
            if not ok:
                return False
        return True

    def _join_live(self, sample: Sample) -> None:
        """Live groups (FlowJo): a sample that meets the group's conditions joins it, when it is added to the
        workspace or when its keywords change. A sample is never taken out automatically."""
        for name, info in self.groups.items():
            if info.get("criteria") and name not in sample.groups and self._meets(sample, info["criteria"]):
                sample.groups.append(name)

    def save_group(self, name: str, old: str | None = None, color: str | None = None, members: list[str] | None = None,
                   synced: bool | None = None, criteria: list[dict] | None = None) -> None:
        """Create a group (old is None) or modify one: new name, colour, the samples in it, synchronised or not,
        and the conditions of a live group (criteria: None leaves them, an empty list makes it an ordinary group).
        "All Samples" can only have its synchronisation changed."""
        name = name.strip()
        if not name:
            raise ValueError("group name is empty")
        if ALL_SAMPLES in (name, old):
            if not (name == ALL_SAMPLES and old == ALL_SAMPLES):
                raise ValueError(tr(f"{ALL_SAMPLES} は名前を変えたり作り直したりできません", f"{ALL_SAMPLES} cannot be renamed or re-created"))
        elif old is None:
            if name in self.groups:
                raise ValueError(tr(f"グループ「{name}」は既にあります", f"The group \"{name}\" already exists"))
            self._ensure_group(name)
        else:
            if old not in self.groups:
                raise KeyError(f"unknown group: {old}")
            if name != old:
                if name in self.groups:
                    raise ValueError(tr(f"グループ「{name}」は既にあります", f"The group \"{name}\" already exists"))
                self.groups = {(name if k == old else k): v for k, v in self.groups.items()}
                for t in self.samples.values():
                    t.groups = [name if g == old else g for g in t.groups]
                if old in self.synced:
                    self.synced.discard(old)
                    self.synced.add(name)
        if name != ALL_SAMPLES:
            if color:
                self.groups[name]["color"] = color
            if members is not None:
                if any(m not in self.samples for m in members):
                    raise KeyError("unknown sample")
                for t in self.samples.values():
                    if t.id in members and name not in t.groups:
                        t.groups.append(name)
                    elif t.id not in members and name in t.groups:
                        t.groups.remove(name)
            if criteria is not None:
                clean = [{"field": str(c["field"]).strip(), "op": c["op"], "value": str(c["value"]).strip()} for c in criteria]
                if any(not c["field"] or not c["value"] or c["op"] not in ("has", "hasnt", "eq", "ne") for c in clean):
                    raise ValueError(tr("条件の項目・比べ方・値を確認してください", "Check the field, comparison and value of the conditions"))
                self.groups[name] = {k: v for k, v in self.groups[name].items() if k != "criteria"}
                if clean:
                    self.groups[name]["criteria"] = clean
                    for t in self.samples.values():  # the samples that meet them now join as well
                        self._join_live(t)
        if synced is not None:
            self.set_sync(name, synced)

    def delete_group(self, name: str) -> None:
        """Remove a group; its samples (and their gates) stay in the workspace."""
        if name not in self.groups:
            raise KeyError(f"unknown group: {name}")
        del self.groups[name]
        self.synced.discard(name)
        for t in self.samples.values():
            if name in t.groups:
                t.groups.remove(name)

    def set_membership(self, group: str, sample_ids: list[str], on: bool = True) -> None:
        """Put samples in a group (created if new) or take them out of it."""
        group = group.strip()
        if not group or group == ALL_SAMPLES:
            raise ValueError(tr(f"{ALL_SAMPLES} には全サンプルが常に入っています", f"{ALL_SAMPLES} always contains every sample"))
        if any(m not in self.samples for m in sample_ids):
            raise KeyError("unknown sample")
        if on:
            self._ensure_group(group)
        for m in sample_ids:
            t = self.samples[m]
            if on and group not in t.groups:
                t.groups.append(group)
            elif not on and group in t.groups:
                t.groups.remove(group)

    def move_sample(self, sample_id: str, before_id: str | None) -> None:
        """Place a sample just before another one (None: at the end) in the list."""
        if sample_id not in self.samples or (before_id is not None and before_id not in self.samples):
            raise KeyError("unknown sample")
        if before_id == sample_id:
            return
        moved = self.samples.pop(sample_id)
        ordered: dict[str, Sample] = {}
        for sid, sample in self.samples.items():
            if sid == before_id:
                ordered[sample_id] = moved
            ordered[sid] = sample
        ordered.setdefault(sample_id, moved)
        self.samples.clear()
        self.samples.update(ordered)

    def sort_samples(self, by: str = "name", descending: bool = False, group: str | None = None) -> None:
        """Sort all samples, or only the samples of one group (they keep the places the group had in the list).

        by: "name" (digits compare as numbers: A2 before A10), "date" ($DATE + $BTIM of the file), "events",
        or "keyword:<name>". Samples without the value come last whichever the direction; ties keep their order.
        """
        import re
        from datetime import datetime

        def natural(text: str):
            return [(0, int(t), "") if t.isdigit() else (1, 0, t.casefold()) for t in re.split(r"(\d+)", text) if t]

        def kw(sample: Sample, name: str) -> str:
            found = sample.keywords.get(name)
            if found is None:
                low = name.casefold().lstrip("$")
                found = next((v for k, v in sample.keywords.items() if k.casefold().lstrip("$") == low), "")
            return str(found).strip()

        def acquired(sample: Sample):
            day, time = kw(sample, "$DATE"), kw(sample, "$BTIM")
            for date_fmt in ("%d-%b-%Y", "%Y-%b-%d", "%Y-%m-%d", "%d-%m-%Y", "%Y/%m/%d", "%m/%d/%Y"):
                for time_fmt in ("%H:%M:%S", "%H:%M:%S.%f", "%H:%M:%S:%f", "%H:%M"):
                    try:
                        return datetime.strptime(f"{day} {time}", f"{date_fmt} {time_fmt}")
                    except ValueError:
                        pass
                try:
                    return datetime.strptime(day, date_fmt)
                except ValueError:
                    pass
            return None

        if by == "name":
            value = lambda t: natural(t.name)
        elif by == "events":
            value = lambda t: t.data.n_events
        elif by == "date":
            value = acquired
        elif by.startswith("keyword:") and by[8:].strip():
            value = lambda t: natural(kw(t, by[8:].strip())) or None
        else:
            raise ValueError(f"unknown sort key: {by}")
        order = list(self.samples.values())
        for name in [group]:
            slots = [i for i, t in enumerate(order) if name in (None, ALL_SAMPLES) or name in t.groups]
            keyed = [(value(order[i]), order[i]) for i in slots]
            have = sorted((k for k in keyed if k[0] is not None), key=lambda k: k[0], reverse=descending)  # stable
            for i, (_, t) in zip(slots, have + [k for k in keyed if k[0] is None]):
                order[i] = t
        self.samples.clear()
        self.samples.update({t.id: t for t in order})

    def set_keyword(self, sample_id: str, key: str, value: str | None) -> None:
        """Add or override a keyword for one sample; None removes the workspace entry (a keyword from
        the FCS file then shows its original value again)."""
        key = key.strip()
        if not key:
            raise ValueError("keyword name is empty")
        sample = self.samples[sample_id]
        if value is None:
            sample.user_keywords.pop(key, None)
        else:
            sample.user_keywords[key] = str(value)
        self._join_live(sample)

    def set_label(self, sample_id: str, channel: str, label: str | None) -> bool:
        """Rewrite the label ($PnS) of one parameter of a sample; None or the label of the file takes the change
        back. Returns False when the sample has no such parameter. Labels are names only: no value changes."""
        sample = self.samples[sample_id]
        ch = next((c for c in sample.data.channels if c.name == channel), None)
        if ch is None:
            return False
        original = sample.file_labels.get(channel, "")
        label = None if label is None else " ".join(str(label).split())
        if label is None or label == original:
            sample.user_labels.pop(channel, None)
            ch.label = original
        else:
            sample.user_labels[channel] = label
            ch.label = label
        return True

    def apply_labels(self, sample: Sample, labels: dict[str, str]) -> None:
        """Put a whole set of rewritten labels on a sample (opening a workspace, undo)."""
        for c in sample.data.channels:
            c.label = sample.file_labels.get(c.name, "")
        sample.user_labels = {}
        for name, label in (labels or {}).items():
            self.set_label(sample.id, name, label)

    def group_by_keyword(self, key: str) -> dict[str, int]:
        """Make a group for each value of a keyword and put the samples with that value in it (other groups are
        left as they are; a sample without the keyword joins none). Returns group sizes."""
        sizes: dict[str, int] = {}
        for t in self.samples.values():
            value = (t.keywords.get(key) or "").strip()
            if value and value != ALL_SAMPLES:
                self._ensure_group(value)
                if value not in t.groups:
                    t.groups.append(value)
                sizes[value] = sizes.get(value, 0) + 1
        return sizes

    def rename_group(self, old: str, new: str) -> int:
        self.save_group(new, old=old)
        return len(self.members(new.strip()))

    def import_gates(self, sample_id: str, gates: list[Gate]) -> None:
        """Merge a gate tree (e.g. from a template) into a sample. `gates` reference each other by id
        (parents and boolean operands first). A gate whose lineage already exists in the sample replaces
        it unless that one is detached; the others are added with fresh ids."""
        target = self.samples[sample_id]
        missing = {c for g in gates for c in (g.x_channel, g.y_channel) if c and not self.has_channel(target, c)}
        if missing:
            raise ValueError(f"sample lacks channels: {', '.join(sorted(missing))}")
        by_lineage = {g.lineage_id: g for g in target.gates.values()}
        lineage_of = {g.id: g.lineage_id for g in gates}
        for g in gates:
            existing = by_lineage.get(g.lineage_id)
            if existing is not None and existing.detached:
                continue
            copy = g.model_copy(update={
                "id": existing.id if existing else uuid.uuid4().hex[:12],
                "parent_id": by_lineage[lineage_of[g.parent_id]].id if g.parent_id else None,
                "operands": [by_lineage[lineage_of[o]].id for o in g.operands],
                "detached": False,
            })
            target.gates[copy.id] = copy
            by_lineage[g.lineage_id] = copy
        target._masks.clear()

    def apply_to_group(self, sample_id: str, everywhere: bool = False, group: str | None = None,
                       gate_id: str | None = None) -> dict:
        """Copy the sample's gate tree to the other samples of a group (or to all samples). Without a group
        named, the targets are the samples that share a group with it.

        Gates of the same lineage are overwritten, including the ones edited on a single sample
        (FlowJo: "Copy analysis to group" replaces them); missing ones are created. Afterwards every
        copy is group-owned again. Samples lacking a channel used by the tree are skipped and reported.

        With `gate_id` only that gate and the populations below it are copied (FlowJo: select the gate that
        differs, "Copy analysis to group"); the other gates of the targets are left as they are. A quadrant goes
        with the other three of its crosshair. A target that lacks the parent population (or an operand of a
        boolean gate) is skipped.
        """
        source = self.samples[sample_id]
        order: list[Gate] = []
        stack = list(reversed(source.children(None)))
        while stack:
            g = stack.pop()
            order.append(g)
            stack.extend(reversed(source.children(g.id)))
        if gate_id is not None:
            top = source.gates[gate_id]
            roots = [g.id for g in source.gates.values() if top.link_id is not None and g.link_id == top.link_id] or [gate_id]
            keep = {i for r in roots for i in (r, *source.descendants(r))}
            order = [g for g in order if g.id in keep]
        for g in order:
            if g.detached:
                source.gates[g.id] = g.model_copy(update={"detached": False})
        order = [source.gates[g.id] for g in order]
        copied = {g.id for g in order}
        needed = {c for g in order for c in (g.x_channel, g.y_channel) if c}
        applied, skipped = [], []
        for target in self.samples.values():
            if target is source or (not everywhere and not self._together(source, target, group)):
                continue
            if not all(self.has_channel(target, c) for c in needed):
                skipped.append(target.name)
                continue
            by_lineage = {g.lineage_id: g for g in target.gates.values()}
            outside = {i for g in order for i in ([g.parent_id] if g.parent_id else []) + list(g.operands) if i not in copied}
            if any(source.gates[i].lineage_id not in by_lineage for i in outside):
                skipped.append(target.name)  # the parent population (or an operand) does not exist there
                continue
            for g in order:
                parent = by_lineage[source.gates[g.parent_id].lineage_id].id if g.parent_id else None
                existing = by_lineage.get(g.lineage_id)
                operands = [by_lineage[source.gates[o].lineage_id].id for o in g.operands]  # operands precede the gate
                copy = g.model_copy(update={"id": existing.id if existing else uuid.uuid4().hex[:12],
                                            "parent_id": parent, "detached": False, "operands": operands})
                target.gates[copy.id] = copy
                by_lineage[g.lineage_id] = copy
            target._masks.clear()
            applied.append(target.name)
        return {"applied": applied, "skipped": skipped}

    # --- plot data ---------------------------------------------------------
    def _both(self, sample: Sample, gate_id: str | None, also: str | None) -> np.ndarray | None:
        """Events that are in both populations (backgating: a marked population within the one on display)."""
        m = self.mask(sample, gate_id)
        if also is None:
            return m
        other = self.mask(sample, also)
        return other if m is None else m if other is None else m & other

    def grid(self, sample_id: str, x: str, y: str, gate_id: str | None, bins: int = 256, also: str | None = None) -> np.ndarray:
        """2-D event counts over the [0, 1] display range, shape (bins, bins), row = y bin.
        `also`: only the events that are in this second population too."""
        sample = self.samples[sample_id]
        xd = self.display(sample, x)
        yd = self.display(sample, y)
        m = self._both(sample, gate_id, also)
        if m is not None:
            xd = xd[m]
            yd = yd[m]
        ix = np.clip((xd * bins).astype(np.int64), 0, bins - 1)
        iy = np.clip((yd * bins).astype(np.int64), 0, bins - 1)
        iy *= bins
        iy += ix
        return np.bincount(iy, minlength=bins * bins).astype(np.uint32).reshape(bins, bins)

    def layer_grid(self, layers: list[tuple[str, str | None, int]], x: str, y: str, bins: int = 256, order: str = "depth") -> np.ndarray:
        """Which layer of an overlay each pixel shows: shape (bins, bins) uint8, row = y bin, 0 = no event, k = layer k
        (1-based, in the order given: front to back). All events are counted. `layers`: (sample, population, gating depth).

        order "depth": the first layer of the list that has an event in the pixel.
        order "all": every cell counts once, for the deepest layer of its sample that holds it; the pixel takes a layer
        with a probability proportional to its cells there (what drawing all dots in random order gives).
        order "level": as "all", but only among the layers of the deepest gating level present in the pixel.
        The random choice uses a fixed seed: the same request gives the same picture."""
        if not 1 <= len(layers) <= 255:
            raise ValueError("an overlay has 1 to 255 layers")
        exclusive = order in ("all", "level")
        counts = np.zeros((len(layers), bins * bins), dtype=np.int64)
        taken: dict[str, np.ndarray] = {}  # per sample: the cells that already count for a deeper layer
        by_depth = sorted(range(len(layers)), key=lambda i: (-layers[i][2], i))
        for i in by_depth if exclusive else range(len(layers)):
            sid, pop, _ = layers[i]
            sample = self.samples[sid]
            m = self.mask(sample, pop)
            if exclusive:
                done = taken.setdefault(sid, np.zeros(sample.data.n_events, dtype=bool))
                m = ~done if m is None else m & ~done
                done |= m
            xd, yd = self.display(sample, x), self.display(sample, y)
            if m is not None:
                xd, yd = xd[m], yd[m]
            idx = np.clip((yd * bins).astype(np.int64), 0, bins - 1) * bins + np.clip((xd * bins).astype(np.int64), 0, bins - 1)
            counts[i] = np.bincount(idx, minlength=bins * bins)
        if order == "level":
            depth = np.array([l[2] for l in layers], dtype=np.int64)[:, None]
            deepest = np.where(counts > 0, depth, -1).max(axis=0)
            counts = np.where(depth == deepest, counts, 0)
        if exclusive:
            cum = np.cumsum(counts, axis=0)
            pick = np.random.default_rng(20261204).random(bins * bins) * cum[-1]
            label = (cum > pick).argmax(axis=0)
            label = np.where(cum[-1] > 0, label + 1, 0)
        else:
            has = counts > 0
            label = np.where(has.any(axis=0), has.argmax(axis=0) + 1, 0)
        return label.astype(np.uint8).reshape(bins, bins)

    def hist(self, sample_id: str, x: str, gate_id: str | None, bins: int = 256, also: str | None = None) -> np.ndarray:
        """1-D event counts over the [0, 1] display range, shape (bins,). `also`: as for grid."""
        sample = self.samples[sample_id]
        xd = self.display(sample, x)
        m = self._both(sample, gate_id, also)
        if m is not None:
            xd = xd[m]
        ix = np.clip((xd * bins).astype(np.int64), 0, bins - 1)
        return np.bincount(ix, minlength=bins).astype(np.uint32)

    def points(self, sample_id: str, x: str, y: str, gate_id: str | None) -> np.ndarray:
        """Display coordinates of the fixed subsample restricted to a population, shape (k, 2) float32."""
        sample = self.samples[sample_id]
        idx = sample.sub_idx
        m = self.mask(sample, gate_id)
        if m is not None:
            idx = idx[m[idx]]
        out = np.empty((idx.size, 2), dtype=np.float32)
        out[:, 0] = self.display(sample, x)[idx]
        out[:, 1] = self.display(sample, y)[idx]
        return out

    # --- statistics --------------------------------------------------------
    def stats(self, sample_id: str, gate_id: str | None, channels: list[str]) -> list[dict]:
        """Per-channel statistics of a population on linear (compensated) values, all events.
        Results are cached until the population, the axis transform or the compensation changes."""
        sample = self.samples[sample_id]
        m = self.mask(sample, gate_id)
        out = []
        for ch in channels:
            self.values(sample, ch)  # builds the compensated array if needed, so its identity is stable below
            state = (m, self.spec(ch), sample.comp_enabled, sample._comp)
            hit = sample._stats.get((gate_id, ch))
            if hit is not None and hit[0][0] is state[0] and hit[0][1] == state[1] and hit[0][2] == state[2] and hit[0][3] is state[3]:
                out.append(hit[1])
                continue
            v = self.values(sample, ch)
            v = np.asarray(v if m is None else v[m], dtype=np.float64)
            row = {"channel": ch, "n": int(v.size), "mean": None, "median": None, "geomean": None,
                   "sd": None, "cv": None, "robust_cv": None, "mad": None, "rsd": None, "rcv": None, "mode": None, "n_nonpositive": 0}
            if v.size:
                p16, med, p84 = np.percentile(v, [15.87, 50.0, 84.13])
                mean = float(np.mean(v))
                sd = float(np.std(v, ddof=1)) if v.size > 1 else None
                row.update(
                    mean=mean,
                    median=float(med),
                    sd=sd,
                    cv=(100.0 * sd / mean) if sd is not None and mean != 0 else None,
                    # FlowJo's definition: 100 * 1/2 (p84.13 - p15.87) / median
                    robust_cv=float(100.0 * 0.5 * (p84 - p16) / med) if med != 0 else None,
                    mad=float(_st.median_abs_deviation(v)),
                    # FACSDiva's definitions (Reference Manual): rSD = MAD x 1.4826 (SciPy's scale="normal"),
                    # %rCV = 100 x rSD / median. Next to FlowJo's robust CV above, which is a different statistic.
                    rsd=(rsd := float(_st.median_abs_deviation(v, scale="normal"))),
                    rcv=float(100.0 * rsd / med) if med != 0 else None,
                    n_nonpositive=int(np.count_nonzero(v <= 0)),
                    geomean=self._geomean(sample, ch, v, m),
                    mode=self._mode(sample, ch, m),
                )
            sample._stats[(gate_id, ch)] = (state, row)
            out.append(row)
        return out

    def _mode(self, sample: Sample, channel: str, m: np.ndarray | None) -> float | None:
        """Mode: the linear value at the centre of the fullest histogram bin on the current axis
        (MODE_BINS equal bins over the plotted range, no smoothing; out-of-range events fall into
        the end bins, as on the plot). Depends on the axis transform by construction."""
        d = self.display(sample, channel)
        d = d if m is None else d[m]
        d = d[np.isfinite(d)]
        if not d.size:
            return None
        counts, edges = np.histogram(np.clip(d, 0.0, 1.0), bins=MODE_BINS, range=(0.0, 1.0))
        i = int(np.argmax(counts))
        return float(from_display(self.spec(channel), np.array([(edges[i] + edges[i + 1]) / 2.0]))[0])

    def _geomean(self, sample: Sample, channel: str, v: np.ndarray, m: np.ndarray | None) -> float | None:
        """Geometric mean following FlowJo ("the geometric mean of the graph space").

        On a log-like axis (log, biex, logicle, arcsinh) it is the mean of the axis-transformed
        values mapped back to the linear scale; on a pure log axis this is the textbook geometric
        mean. On a linear axis it is scipy.stats.gmean, undefined when any value is <= 0.
        """
        spec = self.spec(channel)
        if spec.kind == "linear":
            return float(_st.gmean(v)) if np.all(v > 0) else None
        d = self.display(sample, channel)
        d = d if m is None else d[m]
        d = d[np.isfinite(d)]
        if not d.size:
            return None
        return float(from_display(spec, np.array([np.mean(d)]))[0])

    # --- undo support ------------------------------------------------------
    def snapshot(self) -> dict:
        """Definitions only (gates, transforms, compensation); used for undo / redo."""
        return {
            "transforms": {k: v.model_dump() for k, v in self.transforms.items()},
            "unmixing": __import__("copy").deepcopy(self.unmixing),
            "synced": sorted(self.synced),
            "groups": {k: dict(v) for k, v in self.groups.items()},
            "order": list(self.samples),
            "comp_wizard": __import__("copy").deepcopy(self.comp_wizard),
            "cofactors": __import__("copy").deepcopy(self.cofactors),
            "samples": {
                s.id: {
                    "groups": list(s.groups),
                    "keywords": dict(s.user_keywords),
                    "labels": dict(s.user_labels),
                    "gates": [g.model_dump() for g in s.gates.values()],
                    "comp": {"enabled": s.comp_enabled, "matrix": [list(r) for r in s.comp["matrix"]],
                             "detectors": list(s.comp["detectors"])} if s.comp else None,
                }
                for s in self.samples.values()
            },
        }

    def restore(self, snap: dict) -> None:
        """Return to a snapshot taken with the same set of samples; only what differs is recomputed."""
        if snap.get("unmixing") != self.unmixing:
            self.set_unmixing(__import__("copy").deepcopy(snap.get("unmixing")))
        self.synced = set(snap.get("synced", self.synced))
        if "groups" in snap:
            self.groups = {k: dict(v) for k, v in snap["groups"].items()}
        self.comp_wizard = __import__("copy").deepcopy(snap.get("comp_wizard"))
        self.cofactors = __import__("copy").deepcopy(snap.get("cofactors", self.cofactors))
        order = snap.get("order")
        if order and set(order) == set(self.samples) and order != list(self.samples):
            kept = dict(self.samples)
            self.samples.clear()
            self.samples.update({sid: kept[sid] for sid in order})
        for sid, entry in snap["samples"].items():
            sample = self.samples.get(sid)
            if sample is None:
                continue
            sample.groups = list(entry.get("groups", sample.groups))
            sample.user_keywords = dict(entry.get("keywords", sample.user_keywords))
            if entry.get("labels", sample.user_labels) != sample.user_labels:
                self.apply_labels(sample, entry["labels"])
            sample.gates = {g["id"]: Gate.model_validate(g) for g in entry["gates"]}
            sample._masks.clear()
            comp = entry["comp"]
            if comp and (sample.comp is None or comp["enabled"] != sample.comp_enabled or comp["matrix"] != sample.comp["matrix"]
                         or comp.get("detectors", sample.comp["detectors"]) != sample.comp["detectors"]):
                sample.comp = {"detectors": list(comp.get("detectors") or sample.comp["detectors"]), "matrix": comp["matrix"]}
                sample._display.clear()
                self.set_compensation(sid, enabled=comp["enabled"], matrix=comp["matrix"])
            elif comp is None and sample.comp is not None:  # a matrix created from controls is undone
                self.set_compensation(sid, enabled=False)
                sample._display.clear()
                sample.comp = None
        for name, spec in snap["transforms"].items():
            new = TransformSpec.model_validate(spec)
            if name in self.transforms and self.transforms[name] != new:
                self.set_transform(name, new)

    # --- description -------------------------------------------------------
    def describe_gate(self, sample: Sample, gate: Gate) -> dict:
        linked = sum(1 for t in self.samples.values() if t is not sample
                     for g in t.gates.values() if g.lineage_id == gate.lineage_id and not g.detached)
        count = self.count(sample, gate.id)
        parent = self.count(sample, gate.parent_id)
        total = sample.data.n_events
        return {
            **gate.model_dump(),
            "vertices_display": self.vertices_display(gate),
            "linked": 0 if gate.detached else linked,
            "stat_values": [
                {"stat": n.stat, "channel": n.channel, "of": n.of, "amount": n.amount,
                 "of_name": next((a.name for a in (sample.gates.values() if n.stat in PAIR_STATS else self._ancestors(sample, gate)) if a.lineage_id == n.of), None) if n.of else None,
                 "value": self.stat_node_value(sample, gate, n),
                 # how many other samples carry the same node on this population (0: it is this sample's own)
                 "shared": sum(1 for t in self.samples.values() if t is not sample
                               for g in t.gates.values() if g.lineage_id == gate.lineage_id and n in g.stat_nodes)}
                for n in gate.stat_nodes
            ],
            "count": count,
            "pct_parent": (100.0 * count / parent) if parent else None,
            "pct_total": (100.0 * count / total) if total else None,
        }

    def describe_sample(self, sample: Sample) -> dict:
        return {
            "id": sample.id,
            "name": sample.name,
            "path": sample.data.path,
            "group": sample.group,
            "groups": list(sample.groups),
            "quality": sample.quality,
            "keywords": shown_keywords(sample.keywords),
            "spectral": ({"method": sample.data.spectral.get("method"), "probes": sample.data.spectral.get("probes", []),
                          "detectors": len(sample.data.spectral.get("detectors", []))} if sample.data.spectral else None),
            "user_keywords": sorted(sample.user_keywords),
            "file_labels": {k: sample.file_labels.get(k, "") for k in sample.user_labels},  # the labels of the file, for the rewritten ones
            "n_events": sample.data.n_events,
            "channels": self.channels(sample),
            "gates": [self.describe_gate(sample, g) for g in sample.gates.values()],
            "compensation": (
                {"enabled": sample.comp_enabled, "detectors": sample.comp["detectors"], "matrix": sample.comp["matrix"],
                 "acquisition": self._acquisition(sample)}
                if sample.comp
                else None
            ),
        }

    def describe(self) -> dict:
        return {
            "samples": [self.describe_sample(s) for s in self.samples.values()],
            # "shown": the raw values at the two ends of the axis, for display (not part of the definition)
            "transforms": {k: {**v.model_dump(), "shown": list(shown_range(v))} for k, v in self.transforms.items()},
            "synced": sorted(self.synced),
            "groups": [{"name": ALL_SAMPLES, "color": None, "count": len(self.samples)},
                       *({"name": k, "color": v.get("color"), "count": len(self.members(k)), "criteria": v.get("criteria") or []}
                         for k, v in self.groups.items())],
            # data files that were not found when the workspace was opened (their analysis is kept in the workspace)
            "unresolved": [e["path"] for e in getattr(self, "unresolved", [])],
        }

    def next_color(self, sample_id: str) -> str:
        return PALETTE[len(self.samples[sample_id].gates) % len(PALETTE)]
