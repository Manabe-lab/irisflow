"""FCS loading and the on-disk event cache.

FCS preprocessing ($PnE log decoding, $PnG gain, Time) is delegated to
FlowIO (the reader FlowKit's Sample uses); a test checks equality with FlowKit. Events are cached as a float32 array of shape
(n_channels, n_events) so that a single channel is one contiguous read.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import warnings
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .lang import tr


CACHE_VERSION = 11


def default_cache_dir() -> Path:
    base = os.environ.get("CYTOWB_CACHE") or os.path.join(
        os.environ.get("XDG_CACHE_HOME", os.path.expanduser("~/.cache")), "cytowb"
    )
    path = Path(base)
    path.mkdir(parents=True, exist_ok=True)
    return path


@dataclass
class Channel:
    name: str  # $PnN
    label: str  # $PnS
    # "scatter" | "fluoro" (conventional detector or unmixed fluorochrome) | "time" | "other", and for
    # spectral files: "detector" (raw spectral detector, area) | "pulse" (height / width / time-to-peak of a
    # raw detector) | "image" (imaging-derived metric)
    kind: str
    range: float  # $PnR
    log_decades: float = 0.0  # $PnE f1: > 0 when the instrument stored the channel log-amplified (analog data)
    log_zero: float = 0.0  # $PnE f2: linear value of channel 0
    display: str = ""  # display hint written by the instrument: "lin" | "log" | "" ($PnD, or Diva's P#DISPLAY)
    hi: float = 0.0  # upper end of the suggested linear display range ($PnD), 0 if none
    diva_scale: float = 0.0  # FACSDiva's biexponential scale of a parameter it shows on a log axis (_diva_scale), 0 if none
    voltage: str = ""  # $PnV: detector voltage as the instrument wrote it ("" if absent)
    gain: str = ""  # $PnG: amplifier gain as the instrument wrote it ("" if absent)

    def to_dict(self) -> dict:
        return {"name": self.name, "label": self.label, "kind": self.kind, "range": self.range,
                "log_decades": self.log_decades, "log_zero": self.log_zero, "display": self.display, "hi": self.hi, "diva_scale": self.diva_scale,
                "voltage": self.voltage, "gain": self.gain}


@dataclass
class SampleData:
    path: str
    channels: list[Channel]
    n_events: int
    events: np.ndarray  # memmap, float32, shape (n_channels, n_events)
    keywords: dict | None = None  # FCS TEXT keywords except the per-parameter ones ($PnN etc.)
    spectral: dict | None = None  # spectral files: {"method", "detectors", "matrix", "probes"} from the instrument
    spill: dict | None = None  # acquisition matrix from $SPILLOVER / $SPILL: {"detectors": [...], "matrix": [[...]]}

    def channel_index(self, name: str) -> int:
        for i, ch in enumerate(self.channels):
            if ch.name == name:
                return i
        raise KeyError(f"unknown channel: {name}")


def _cache_key(path: Path) -> str:
    st = path.stat()
    raw = f"{path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode()
    return hashlib.sha1(raw).hexdigest()


def load_fcs(path: str | os.PathLike, cache_dir: Path | None = None) -> SampleData:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(str(path))
    cache_dir = cache_dir or default_cache_dir()
    key = _cache_key(path)
    npy = cache_dir / f"{key}.npy"
    meta_path = cache_dir / f"{key}.json"

    meta = None
    if npy.exists() and meta_path.exists():
        meta = json.loads(meta_path.read_text())
        if meta.get("cache_version") != CACHE_VERSION:
            meta = None
    if meta is None:
        (_build_csv_cache if path.suffix.lower() == ".csv" else _build_cache)(path, npy, meta_path)
        meta = json.loads(meta_path.read_text())
    events = np.load(npy, mmap_mode="r")
    channels = [Channel(**c) for c in meta["channels"]]
    return SampleData(
        path=str(path), channels=channels, n_events=int(meta["n_events"]), events=events, spill=meta.get("spill"),
        keywords=_csv_keywords(meta.get("keywords") or {}), spectral=meta.get("spectral"),
    )


_PARAM_KEY = __import__("re").compile(r"^p\d+[a-z]+$")


# Keywords of a sample read from a CSV. The note is shown in the language of the request (shown_keywords); caches
# written before 2026-12 hold the Japanese note and the Japanese name of the second keyword.
CSV_NOTE = ("線形値として読込(補正・増幅の情報なし)", "read as linear values (no compensation or gain information)")
CSV_SKIPPED = "CSV SKIPPED COLUMNS"
_CSV_SKIPPED_OLD = "CSV で読み飛ばした列"


def _csv_keywords(keywords: dict) -> dict:
    if _CSV_SKIPPED_OLD in keywords:
        keywords = {(CSV_SKIPPED if k == _CSV_SKIPPED_OLD else k): v for k, v in keywords.items()}
    return keywords


def shown_keywords(keywords: dict) -> dict:
    """The keywords as the screen shows them: the note of a CSV sample in the language of the request."""
    if keywords.get("CSV") in CSV_NOTE:
        return {**keywords, "CSV": tr(*CSV_NOTE)}
    return keywords


def _keywords(text: dict) -> dict:
    """TEXT keywords for display (upper-case names). Per-parameter keywords, segment offsets and
    very long values (spillover matrices and the like) are left out."""
    skip = {"beginanalysis", "endanalysis", "begindata", "enddata", "beginstext", "endstext", "nextdata",
            "spillover", "spill", "comp", "byteord", "datatype", "mode"}
    out = {}
    for key, value in text.items():
        k = str(key).lower()
        if k in skip or _PARAM_KEY.match(k) or len(str(value)) > 200:
            continue
        out[("$" if k in _STANDARD else "") + k.upper()] = str(value)
    return dict(sorted(out.items()))


# standard FCS keywords carry a "$" prefix in the file; FlowIO strips it
_STANDARD = {"tot", "par", "cyt", "cytsn", "date", "btim", "etim", "fil", "src", "smno", "op", "inst", "proj", "exp",
             "sys", "cells", "com", "timestep", "vol", "tr", "plateid", "platename", "wellid", "originality", "last_modified",
             "last_modifier", "lost", "abrt"}


# Sony spectral analyzers (ID7000, SP6800, SA3800). A "Raw" export names the detectors by laser wavelength and
# channel number ("355CH1-A" ... "637CH35-A"; seen in public ID7000 files); an "unmixed" export is a separate
# file with one parameter per fluorochrome. The files carry no unmixing matrix and no reference spectra.
SONY_SPECTRAL_CYT = re.compile(r"id7000|sp6800|sa3800", re.I)
SONY_DETECTOR = re.compile(r"^\d{3}CH\d+-[AHW]$")


def _chorus_kind(text: dict, n: int) -> str:
    """Parameter class in a BD FACSChorus (FACSDiscover) file, from its P#KIND / P#MEAS / P#TAG / P#FEATURE keywords."""
    if f"p{n}tag" in text:
        return "fluoro"  # unmixed fluorochrome (or autofluorescence) computed by the instrument
    kind, meas = text.get(f"p{n}kind"), text.get(f"p{n}meas")
    if kind == "SCATTER":
        return "scatter" if meas in ("A", "H", "W") else "pulse"
    if kind == "COLOR":
        return "detector" if meas == "A" else "pulse"
    feature = text.get(f"p{n}feature")
    if feature and feature not in ("Area", "Height", "Width", "Time to peak"):
        return "image"
    return "other"


def _display_hint(text: dict, n: int) -> tuple[str, float]:
    """Display recommendation stored by the instrument: FCS $PnD ("Linear,lo,hi" / "Logarithmic,decades,offset")
    or FACSDiva's P#DISPLAY (LIN / LOG)."""
    pnd = text.get(f"p{n}d")
    if pnd:
        parts = [p.strip() for p in pnd.split(",")]
        if parts[0].lower().startswith("lin"):
            try:
                hi = float(parts[2])
            except (IndexError, ValueError):
                hi = 0.0
            return "lin", hi if 0 < hi < 1e12 else 0.0
        if parts[0].lower().startswith("log"):
            return "log", 0.0
    diva = (text.get(f"p{n}display") or "").upper()
    return {"LIN": "lin", "LOG": "log"}.get(diva, ""), 0.0


def _diva_scale(text: dict, n: int) -> float:
    """FACSDiva's biexponential scale of parameter n: P#BS, or the manual value P#MS when AUTOBS is not TRUE (as
    use_auto_biexp_scale chooses between comp_biexp_scale and manual_biexp_scale in the experiment XML).
    0 when the file is not FACSDiva's, the parameter is not shown on a log axis, or no scale was saved
    (FACSDiva writes 0 or -1 then)."""
    if "facsdiva" not in str(text.get("creator", "")).lower() or (text.get(f"p{n}display") or "").upper() != "LOG":
        return 0.0
    auto = str(text.get("autobs", "TRUE")).strip().upper() == "TRUE"
    try:
        v = float(text.get(f"p{n}bs" if auto else f"p{n}ms") or 0)
    except ValueError:
        return 0.0
    return v if 0 < v < 262144 else 0.0


def _read_spectral(text: dict) -> dict | None:
    """Spectral information written by FACSChorus: unmixing method, detector list, the SPILL matrix as stored
    (rows normalised to their peak) and the names of the unmixed parameters. Kept for the unmixing step;
    its exact layout is interpreted there."""
    from flowutils.compensate import get_spill

    out: dict = {"method": text.get("bdspectral unmixing method"),
                 "probes": [p.strip() for p in (text.get("bdspectral unmixed") or "").split(",") if p.strip()]}
    try:
        matrix, detectors = get_spill(text.get("spill") or "")
        out["detectors"], out["matrix"] = list(detectors), matrix.tolist()
    except (ValueError, IndexError):
        out["detectors"], out["matrix"] = [], []
    return out


def _pne(fd_channels: dict, number: int) -> tuple[float, float]:
    """$PnE (decades, value at channel 0) as parsed by FlowIO; (0, 0) means linear."""
    info = fd_channels.get(number) or fd_channels.get(str(number)) or {}
    decades, log0 = info.get("pne", (0.0, 0.0))
    return float(decades), float(log0)


def _read_spill(text: dict, pnn: list[str]) -> dict | None:
    """Acquisition-defined spillover matrix, parsed by FlowUtils. None if absent or unusable."""
    from flowutils.compensate import get_spill

    for key in ("spillover", "spill"):
        value = text.get(key)
        if not value:
            continue
        try:
            matrix, detectors = get_spill(value)
        except (ValueError, IndexError):
            continue
        if all(d in pnn for d in detectors) and np.all(np.isfinite(matrix)):
            return {"detectors": list(detectors), "matrix": matrix.tolist()}
    return None


def _build_cache(path: Path, npy: Path, meta_path: Path) -> None:
    import flowio  # FlowKit's Sample wraps the same reader; importing FlowKit itself costs ~2 s

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        fd = flowio.FlowData(str(path), ignore_offset_error=True)
        raw = fd.as_array(preprocess=True)  # (n_events, n_channels): gain, log and time scaling applied
    fluoro = set(fd.fluoro_indices)
    scatter = set(fd.scatter_indices)
    text = fd.text
    spectral_file = "bdspectral unmixing method" in text  # BD FACSDiscover (FACSChorus)
    sony = bool(SONY_SPECTRAL_CYT.search(str(text.get("cyt", ""))))
    derived = set(json.loads(text.get("cytowb_parameters", "[]")))  # parameters added by this app: plain numbers
    stored = json.loads(text.get("cytowb_kinds", "{}"))  # class / display hint carried over from the source file
    channels = []
    for i, (pnn, pns, pnr) in enumerate(zip(fd.pnn_labels, fd.pns_labels, fd.pnr_values)):
        n = i + 1
        if i == fd.time_index:
            kind = "time"
        elif str(pnn) in derived:
            kind = "other"
        elif spectral_file:
            kind = _chorus_kind(text, n)
        elif sony and SONY_DETECTOR.match(str(pnn)):
            kind = "detector" if str(pnn).endswith("-A") else "pulse"  # raw spectral detector of a Sony analyzer
        elif i in scatter:
            kind = "scatter"
        elif i in fluoro:
            kind = "fluoro"
        else:
            kind = "other"
        decades, log0 = _pne(fd.channels, n)
        display, hi = _display_hint(text, n)
        if str(pnn) in stored:
            kind, display, hi = stored[str(pnn)][0], stored[str(pnn)][1], float(stored[str(pnn)][2])
        label = str(pns or "")
        if label == str(pnn):
            label = ""
        channels.append(Channel(name=str(pnn), label=label, kind=kind, range=float(pnr),
                                log_decades=decades, log_zero=log0, display=display, hi=hi,
                                diva_scale=0.0 if str(pnn) in stored else _diva_scale(text, n),
                                voltage=str(text.get(f"p{i + 1}v") or "").strip(), gain=str(text.get(f"p{i + 1}g") or "").strip()))
    keywords = _keywords(fd.text)
    wells = index_sort_locations(text)
    have = {c.name for c in channels}
    if wells is not None and not {INDEX_ROW, INDEX_COLUMN} & have:
        if wells.shape[0] == raw.shape[0]:
            # index sort (BD FACSDiva): the i-th location belongs to the i-th event; stored as two parameters
            raw = np.column_stack([raw, wells[:, 0] + 1.0, wells[:, 1] + 1.0])
            n_rows, n_cols = index_plate_size(text, wells)
            channels.append(Channel(name=INDEX_ROW, label="", kind="other", range=float(n_rows + 1), display="lin", hi=float(n_rows + 1)))
            channels.append(Channel(name=INDEX_COLUMN, label="", kind="other", range=float(n_cols + 1), display="lin", hi=float(n_cols + 1)))
            keywords["INDEX SORT"] = f"{wells.shape[0]} events, plate {n_rows} x {n_cols} (parameters {INDEX_ROW} / {INDEX_COLUMN}, 1 = A / 1)"
        else:
            keywords["INDEX SORT"] = f"not used: {wells.shape[0]} locations for {raw.shape[0]} events"
    tmp = npy.with_suffix(".tmp.npy")
    np.save(tmp, np.ascontiguousarray(raw.T, dtype=np.float32))
    os.replace(tmp, npy)
    meta_path.write_text(
        json.dumps(
            {
                "cache_version": CACHE_VERSION,
                "n_events": int(raw.shape[0]),
                "channels": [c.to_dict() for c in channels],
                # a spectral file's SPILL holds reference spectra, not a compensation matrix: never auto-apply it
                "spill": None if spectral_file else _read_spill(fd.text, [str(n) for n in fd.pnn_labels]),
                "spectral": _read_spectral(text) if spectral_file else None,
                "keywords": keywords,
            }
        )
    )


# --- index sorting (BD FACSDiva: FACSAria II / III / Fusion, FACSymphony S6) -------------------------------
# The wells are in the keywords "INDEX SORTING LOCATIONS_1" .. "_n" (one long value split over numbered
# keywords): "row,column;row,column;..." counted from 0, the i-th pair for the i-th event of the file. This is
# how flowCore (getIndexSort) and FlowJo's IndexSort plugin read them; BD does not publish the layout.
INDEX_ROW, INDEX_COLUMN = "Index Row", "Index Column"
PLATES = ((2, 3), (3, 4), (4, 6), (6, 8), (8, 12), (16, 24), (32, 48))  # 6 .. 1536 wells


def index_sort_locations(text: dict) -> np.ndarray | None:
    """(n, 2) integer array of 0-based (row, column), or None when the file has no index-sort keywords."""
    parts = {}
    for key, value in text.items():
        m = re.match(r"^index sorting locations_(\d+)$", str(key).lower())
        if m:
            parts[int(m.group(1))] = str(value)
    if not parts:
        return None
    pairs = [p for p in "".join(parts[k] for k in sorted(parts)).split(";") if p.strip()]
    try:
        out = np.asarray([[int(v) for v in p.split(",")] for p in pairs], dtype=np.int64)
    except ValueError:
        return None
    return out if out.ndim == 2 and out.shape[1] == 2 and out.size and out.min() >= 0 else None


def index_plate_size(text: dict, wells: np.ndarray) -> tuple[int, int]:
    """Rows and columns of the plate: the smallest standard plate that holds every sorted well."""
    need = (int(wells[:, 0].max()) + 1, int(wells[:, 1].max()) + 1)
    return next((p for p in PLATES if p[0] >= need[0] and p[1] >= need[1]), need)


# --- CSV (FlowJo "channel values" export and the same layout from this app) -------------------------------
# A CSV carries no $PnR / $PnE / parameter classes, so the class of a column is guessed from its name and
# the axis ranges come from the values. Both only decide the default display; the values are read as they are.
_CSV_SCATTER = re.compile(r"^(FSC|SSC|FS|SS|LightLoss)\b", re.I)
_CSV_DETECTOR = re.compile(r"^(UV|V|B|YG|R|ImgB)\d+ \(\d+\)$")  # raw spectral detector of a FACSDiscover
_CSV_IMAGE = re.compile(r"^(Size|Max Intensity|Total Intensity|Long Axis Moment|Short Axis Moment|Radial Moment|"
                        r"Center of Mass|Delta CoM|Eccentricity|Diffusivity|Correlation) ?\(")


def _csv_kind(name: str) -> str:
    if name.strip().lower() == "time":
        return "time"
    m = re.match(r"^(.*)-([AHWT])$", name)
    if m:
        base, meas = m.group(1), m.group(2)
        if base.startswith("Comp-"):
            base = base[5:]
        if _CSV_SCATTER.match(base):
            return "scatter" if meas != "T" else "pulse"
        if _CSV_DETECTOR.match(base):
            return "detector" if meas == "A" else "pulse"
        return "fluoro" if meas != "T" else "pulse"
    if _CSV_IMAGE.match(name):
        return "image"
    return "other"


def _round_up(value: float) -> float:
    """Smallest of 1 / 1.5 / 2 / 3 / 4 / 5 / 6 / 8 / 10 x 10^k that is >= value."""
    if not np.isfinite(value) or value <= 0:
        return 0.0
    mag = 10.0 ** np.floor(np.log10(value))
    return float(next(m * mag for m in (1, 1.5, 2, 3, 4, 5, 6, 8, 10) if m * mag >= value * (1 - 1e-12)))


def _build_csv_cache(path: Path, npy: Path, meta_path: Path) -> None:
    import pandas as pd

    try:
        df = pd.read_csv(path, encoding="utf-8-sig", low_memory=False)
    except Exception as exc:  # not a table pandas can parse
        raise ValueError(tr(f"CSV を読めません: {exc}", f"Cannot read the CSV: {exc}")) from exc
    numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
    skipped = [str(c) for c in df.columns if c not in numeric]
    if not numeric or not len(df):
        raise ValueError(tr("CSV に数値の列がありません(1 行目が列名、2 行目以降が 1 行 = 1 イベントの数値の表を読みます)",
                            "The CSV has no numeric columns (a table is read with the column names in row 1 and, from row 2 on, the numbers of one event per row)"))
    raw = df[numeric].to_numpy(dtype=np.float32)
    bad = int((~np.isfinite(raw)).any(axis=1).sum())
    if bad:
        raise ValueError(tr(f"CSV に空欄または数値でない値を含む行が {bad} 行あります", f"The CSV has {bad} rows with empty or non-numeric values"))
    channels, seen = [], set()
    names = [str(c).partition(" :: ")[0].strip() for c in numeric]
    # one Biex top per class (fluorochromes / raw spectral detectors), as the detectors of an instrument share
    # $PnR: FlowJo's 262144 unless the data go beyond it
    biex_top = {}
    for k in ("fluoro", "detector"):
        cols = [i for i, n in enumerate(names) if _csv_kind(n) == k]
        biex_top[k] = max(262144.0, _round_up(float(raw[:, cols].max()))) if cols else 262144.0
    for i, col in enumerate(numeric):
        name, _, label = str(col).partition(" :: ")  # FlowJo writes "parameter :: stain" when both are exported
        name, label = name.strip(), label.strip()
        if name in seen:
            raise ValueError(tr(f"CSV に同じ名前の列があります: {name}", f"The CSV has more than one column with the same name: {name}"))
        seen.add(name)
        kind = _csv_kind(name)
        top = float(raw[:, i].max())
        if kind in ("fluoro", "detector"):
            channels.append(Channel(name=name, label=label, kind=kind, range=biex_top[kind]))
        else:
            # linear axis fitted to the data, as for FACSDiscover files: 99th percentile with 25 % headroom
            hi = _round_up(float(np.percentile(raw[:, i], 99.0)) * 1.25)
            channels.append(Channel(name=name, label=label, kind=kind, range=max(_round_up(top), hi, 1.0), display="lin", hi=hi))
    tmp = npy.with_suffix(".tmp.npy")
    np.save(tmp, np.ascontiguousarray(raw.T, dtype=np.float32))
    os.replace(tmp, npy)
    keywords = {"$FIL": path.name, "$TOT": str(raw.shape[0]), "CSV": CSV_NOTE[1]}
    if skipped:
        keywords[CSV_SKIPPED] = ", ".join(skipped)[:200]
    meta_path.write_text(json.dumps({"cache_version": CACHE_VERSION, "n_events": int(raw.shape[0]),
                                     "channels": [c.to_dict() for c in channels], "spill": None, "spectral": None,
                                     "keywords": keywords}))
