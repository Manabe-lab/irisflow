"""Optional R back end (server installs only).

The desktop / stand-alone app never needs R: every feature here is offered only when an Rscript and the
package are found, and nothing else in the app imports this at start-up cost. Preference order for any
method is Python / Rust first; R is used only where no equivalent implementation exists.

  CYTOWB_RSCRIPT   path of Rscript to use ("" or "none" switches R features off); default: Rscript on PATH
  CYTOWB_R_LIBS    extra R library folder searched first (e.g. a project-local library)

Acquisition quality control, each with the package defaults; the result becomes a 0 / 1 parameter:
  PeacoQC (Emmaneel et al. 2022): compensated values on the current axis transforms plus Time (the authors
          run it after compensation and transformation).
  flowAI  (Monaco et al. 2016): uncompensated values plus Time in seconds (flow rate, signal acquisition and
          dynamic range checks; the authors run it on the raw file).
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np

from . import derive
from .engine import Engine
from .lang import tr

PACKAGES = ["flowCore", "PeacoQC", "flowAI", "autospill", "flowVS", "MEM", "FNN", "fancycut", "CytoNorm", "FlowSOM", "cyCombine", "emdist", "harmony", "data.table", "flowStats", "flowMeans", "spade", "CompensAID", "AutoSpectral", "AutoSpectralRcpp", "EmbedSOM"]
SCRIPTS = Path(__file__).parent / "r"
_cache: dict | None = None


def rscript() -> str | None:
    env = os.environ.get("CYTOWB_RSCRIPT")
    if env is not None:
        return env if env.strip() and env.strip().lower() != "none" and Path(env).is_file() else None
    return shutil.which("Rscript")


def _env() -> dict:
    env = dict(os.environ)
    libs = os.environ.get("CYTOWB_R_LIBS")
    if libs:
        env["R_LIBS"] = libs + (os.pathsep + env["R_LIBS"] if env.get("R_LIBS") else "")
    return env


def capabilities(refresh: bool = False) -> dict:
    """{"available", "rscript", "version", "packages": {name: version or None}}; asked of R once."""
    global _cache
    if _cache is not None and not refresh:
        return _cache
    exe = rscript()
    out = {"available": False, "rscript": exe, "version": None, "packages": {p: None for p in PACKAGES}}
    if exe:
        code = ('cat(R.version.string, "\\n"); for (p in commandArgs(TRUE)) cat(p, "\\t", '
                'if (requireNamespace(p, quietly = TRUE)) as.character(packageVersion(p)) else "", "\\n", sep = "")')
        try:
            r = subprocess.run([exe, "--vanilla", "-e", code, "--args", *PACKAGES], capture_output=True, text=True, timeout=120, env=_env())
            lines = r.stdout.strip().splitlines()
            if r.returncode == 0 and lines:
                out["version"] = lines[0].strip()
                for line in lines[1:]:
                    name, _, ver = line.partition("\t")
                    if name in out["packages"]:
                        out["packages"][name] = ver.strip() or None
                out["available"] = True
        except (OSError, subprocess.TimeoutExpired):
            pass
    _cache = out
    return out


def has(*packages: str) -> bool:
    cap = capabilities()
    return cap["available"] and all(cap["packages"].get(p) for p in packages)


QC = {
    "peacoqc": {"package": "PeacoQC", "parameter": "PeacoQC", "script": "peacoqc.R", "input": "display"},
    "flowai": {"package": "flowAI", "parameter": "flowAI", "script": "flowai.R", "input": "raw"},
}


def qc(engine: Engine, sample_id: str, method: str, channels: list[str], timeout: int = 3600, add: bool = True) -> dict:
    """Run an acquisition QC method with its defaults; adds its parameter (1 = kept, 0 = removed) to the sample
    (add=False: only the numbers are returned and the sample is left as it is)."""
    import flowio

    if method not in QC:
        raise ValueError(f"unknown method: {method}")
    spec = QC[method]
    if not has("flowCore", spec["package"]):
        raise RuntimeError(tr(f"この環境では R の {spec['package']} が使えません", f"R package {spec['package']} is not available in this environment"))
    sample = engine.samples[sample_id]
    time = next((c.name for c in sample.data.channels if c.kind == "time"), None)
    if time is None:
        raise ValueError(tr("Time パラメータが無いため、取得の品質チェックはできません", "There is no Time parameter, so the acquisition quality check cannot be run"))
    t = np.asarray(sample.data.events[sample.data.channel_index(time)], dtype=np.float64)
    if np.any(np.diff(t) < 0):
        raise ValueError(tr("イベントが取得順(Time の昇順)に並んでいません。連結したファイルには使えません", "The events are not in acquisition order (ascending Time). This cannot be used on concatenated files"))
    names = [f"C{i + 1}" for i in range(len(channels))]  # plain names: R mangles nothing, nothing to escape
    # Time is held in seconds here; write it back as ticks of 0.01 s, the usual $TIMESTEP (flowAI needs a
    # timestep no larger than its 0.1 s flow-rate bin)
    meta = {"timestep": "0.01"}
    if spec["input"] == "display":
        x = derive.matrix(engine, sample, channels)
    else:
        derive.matrix(engine, sample, channels)  # same checks
        idx = [sample.data.channel_index(c.removesuffix("@raw")) for c in channels]
        x = np.asarray(sample.data.events, dtype=np.float64)[idx].T
        for i, j in enumerate(idx):  # flowAI's dynamic range check reads the upper limit from $PnR
            meta[f"p{i + 1}r"] = repr(float(sample.data.channels[j].range))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, dst = Path(tmp) / "in.fcs", Path(tmp) / "out.txt"
        with open(src, "wb") as fh:
            flowio.create_fcs(fh, np.column_stack([x, t / 0.01]).astype(np.float32).flatten(), [*names, "Time"], metadata_dict=meta)
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / spec["script"]), str(src), str(dst), "\t".join(names)],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise RuntimeError(tr(f"{spec['package']} が失敗しました: ", f"{spec['package']} failed: ") + next((ln for ln in reversed(r.stderr.strip().splitlines()) if ln.startswith("Error")), "(no message)"))
        good = np.loadtxt(dst, dtype=np.int64, ndmin=1)
        summary = dict(line.split("\t", 1) for line in Path(str(dst) + ".summary").read_text().splitlines())
    if good.shape != (sample.data.n_events,):
        raise RuntimeError(tr(f"{spec['package']} の結果の件数がイベント数と合いません", f"The number of {spec['package']} results does not match the number of events"))
    path = derive.add_parameters(engine, sample_id, {spec["parameter"]: good}, embedding=False) if add else None

    def num(key):
        try:
            return float(summary[key])
        except (KeyError, ValueError):
            return None

    return {"path": str(path) if path else None, "parameters": [spec["parameter"]] if add else [], "n_events": int(good.size), "n_removed": int((good == 0).sum()),
            "removed_pct": 100.0 * float((good == 0).mean()), "version": summary.get("version"), "package": spec["package"],
            "it_pct": num("it_pct"), "mad_pct": num("mad_pct"), "consecutive_pct": num("consecutive_pct")}


def quality(engine: Engine, sample_id: str, timeout: int = 3600) -> dict:
    """The sample quality badge (FlowJo: stability of acquisition over time across all fluorescent parameters).
    FlowJo's rule is not published; here it is PeacoQC with its defaults on every fluorescence parameter
    (unmixed fluorochromes if the file has them, else the raw spectral detectors), and the badge shows the
    percentage of events PeacoQC would remove. Nothing is removed and no parameter is added. The result is
    kept on the sample: {"method", "version", "removed_pct", "it_pct", "mad_pct", "consecutive_pct", "channels"}."""
    sample = engine.samples[sample_id]
    kinds = [c["kind"] for c in engine.channels(sample)]
    use = next((k for k in ("fluoro", "fluoro_ols", "detector") if k in kinds), None)
    if use is None:
        raise ValueError(tr("蛍光のパラメータが無いため、取得の品質チェックはできません", "There are no fluorescence parameters, so the acquisition quality check cannot be run"))
    channels = [c["name"] for c in engine.channels(sample) if c["kind"] == use]
    r = qc(engine, sample_id, "peacoqc", channels, timeout, add=False)
    sample.quality = {"method": "PeacoQC", "version": r["version"], "removed_pct": r["removed_pct"], "it_pct": r["it_pct"],
                      "mad_pct": r["mad_pct"], "consecutive_pct": r["consecutive_pct"], "channels": len(channels)}
    return sample.quality


def peacoqc(engine: Engine, sample_id: str, channels: list[str], timeout: int = 3600) -> dict:
    return qc(engine, sample_id, "peacoqc", channels, timeout)


AUTOSPILL_LARGE = 0.5  # a spillover this large is reported (this app's own choice; nothing is changed)
AUTOSPILL_FEW_EVENTS = 1000  # the paper: "the typical number of gated events in single-color controls is at least in the order of thousands"


def _scatter_pair(sample) -> list[str] | None:
    """The forward and side scatter parameters AutoSpill gates on: the area signals, else the height signals.
    None = the package default (FSC-A, SSC-A) applies."""
    names = [c.name for c in sample.data.channels]
    if "FSC-A" in names and "SSC-A" in names:
        return None
    for suffix in ("-A", "-H"):
        f = next((n for n in names if n.upper().startswith("FSC") and n.endswith(suffix)), None)
        s = next((n for n in names if n.upper().startswith("SSC") and n.endswith(suffix)), None)
        if f and s:
            return [f, s]
    raise ValueError(tr("前方散乱光(FSC)と側方散乱光(SSC)のパラメータが見つかりません。AutoSpill は散乱光で細胞やビーズを自動で囲むため、この 2 つが必要です",
                        "No forward scatter (FSC) and side scatter (SSC) parameters were found. AutoSpill gates the cells or beads automatically on scatter, so it needs these 2"))


def autospill(engine: Engine, controls: list[dict], scope: str = "all", timeout: int = 3600, apply: bool = True) -> dict:
    """Spillover matrix by AutoSpill (Roca et al. 2021) from single-stain controls ([{"sample_id", "detector"}]).

    The procedure and the numeric parameters are those of the paper (see r/autospill.R). The package reads the
    control files itself, gates the cells or beads on scatter and needs no unstained control. Detectors without a
    control are left uncorrected. The matrix is applied like the wizard's own. Besides the matrix: how many events
    the scatter gate kept in every control, how the refinement ended, and warnings worth showing."""
    import csv

    from . import compwizard

    if not has("autospill"):
        raise RuntimeError(tr("この環境では R の autospill が使えません", "R package autospill is not available in this environment"))
    if len(controls) < 2:
        raise ValueError(tr("単染色コントロールが 2 つ以上必要です", "At least 2 single-stain controls are needed"))
    first = engine.samples[controls[0]["sample_id"]]
    detectors = compwizard.detectors_of(engine, first)
    used = [c["detector"] for c in controls]
    if len(set(used)) != len(used) or any(d not in detectors for d in used):
        raise ValueError(tr("主検出器の割り当てが重複しているか、行列に無い検出器があります", "A primary detector is assigned more than once, or a detector is not in the matrix"))
    scatter = _scatter_pair(first)
    for c in controls:
        have = {ch.name for ch in engine.samples[c["sample_id"]].data.channels}
        lacking = [n for n in (scatter or ["FSC-A", "SSC-A"]) + used if n not in have]
        if lacking:
            raise ValueError(tr(f"{engine.samples[c['sample_id']].name}: パラメータ {', '.join(lacking)} がありません(コントロールは同じ設定で取得したファイルにしてください)",
                                f"{engine.samples[c['sample_id']].name}: parameter(s) {', '.join(lacking)} missing (the controls must be files acquired with the same settings)"))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        cdir = Path(tmp) / "controls"
        cdir.mkdir()
        rows = []
        for i, c in enumerate(controls):
            sample = engine.samples[c["sample_id"]]
            name = f"control_{i + 1}.fcs"
            os.symlink(Path(sample.data.path).resolve(), cdir / name)
            rows.append([name, c["detector"], "", ""])
        with open(Path(tmp) / "controls.csv", "w", newline="") as fh:
            csv.writer(fh).writerows([["filename", "dye", "antigen", "wavelength"], *rows])
        if scatter:
            with open(Path(tmp) / "fcs_scatter_parameter.csv", "w", newline="") as fh:  # read by the package from the working directory
                csv.writer(fh).writerows([["parameter"], *[[n] for n in scatter]])
        out = Path(tmp) / "spillover.csv"
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "autospill.R"), str(cdir), str(Path(tmp) / "controls.csv"), str(out)],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not out.exists():
            lines = (r.stdout + "\n" + r.stderr).strip().splitlines()
            msg = next((ln for ln in reversed(lines) if "rror" in ln), "(no message)")
            hint = ""
            if "no convergence" in msg:
                hint = tr("(補正行列の調整が収束しませんでした。主検出器にほとんど信号の無いコントロールがあると起こります)",
                          " (the refinement of the compensation matrix did not converge. This happens when a control has hardly any signal in its primary detector)")
            elif "gate error" in msg:
                hint = tr("(散乱光の自動ゲートで集団が見つかりませんでした)", " (the automatic scatter gate found no population)")
            raise RuntimeError(tr("AutoSpill が失敗しました: ", "AutoSpill failed: ") + msg + hint)
        with open(out, newline="") as fh:
            table = list(csv.reader(fh))
        info = [ln.split("\t") for ln in Path(str(out) + ".summary").read_text().splitlines()]
    cols, names = table[0][1:], [row[0] for row in table[1:]]
    # the package returns the dyes in its own (sorted) order: place every value by name
    if sorted(cols) != sorted(used) or sorted(names) != sorted(used):
        raise RuntimeError(tr("AutoSpill の結果の検出器がコントロールと合いません", "The detectors in the AutoSpill result do not match the controls"))
    matrix = np.eye(len(detectors))
    for name, row in zip(names, table[1:]):
        for col, v in zip(cols, row[1:]):
            matrix[detectors.index(name), detectors.index(col)] = float(v)
    one = {ln[0]: ln[1] for ln in info if len(ln) == 2}
    by_det = {c["detector"]: engine.samples[c["sample_id"]] for c in controls}
    gates = [{"detector": ln[1], "sample": by_det[ln[1]].name, "events": int(ln[2]), "gated": int(ln[3])} for ln in info if ln[0] == "gate"]
    warnings = [tr(f"{g['sample']}: 散乱光の自動ゲートに入ったのは {g['gated']:,} 個({100 * g['gated'] / max(g['events'], 1):.0f} %)です。1,000 個より少ないと、値が安定しないことがあります",
                   f"{g['sample']}: the automatic scatter gate kept {g['gated']:,} events ({100 * g['gated'] / max(g['events'], 1):.0f} %). With fewer than 1,000, the values may be unstable")
                for g in gates if g["gated"] < AUTOSPILL_FEW_EVENTS]
    # a control with hardly any signal in its primary detector gives a row of large values: worth a look, the values stay as computed
    for d in used:
        row = matrix[detectors.index(d)].copy()
        row[detectors.index(d)] = 0.0
        if np.abs(row).max() >= AUTOSPILL_LARGE:
            k = int(np.abs(row).argmax())
            warnings.append(tr(f"{by_det[d].name}: {d} から {detectors[k]} への漏れ込みが {100 * row[k]:.0f} % と大きく出ています。"
                               "主検出器の割り当てと、このコントロールが主検出器で十分に光っているかを確認してください",
                               f"{by_det[d].name}: the spillover from {d} into {detectors[k]} is large ({100 * row[k]:.0f} %). "
                               "Check the primary detector assignment and that this control is bright enough in its primary detector"))
    # apply = False: the matrix is only returned, for the wizard to show before it is used
    done = compwizard.use_matrix(engine, detectors, matrix.tolist(), {g for c in controls for g in engine.samples[c["sample_id"]].groups}, scope) if apply else []
    return {"detectors": detectors, "matrix": matrix.tolist(), "applied": done, "version": one.get("version", ""),
            "missing": [d for d in detectors if d not in used], "scatter": one.get("scatter", "").split(","), "gates": gates,
            "iterations": int(one.get("iterations", 0)), "linear_iterations": int(one.get("linear_iterations", 0)),
            "error_first": float(one.get("error_first", "nan")), "error_last": float(one.get("error_last", "nan")), "warnings": warnings}


AUTOGATE_NAME = "Cells (AutoSpill)"  # the gate autospill_gates adds to every control
# The settings of AutoSpill's scatter gate that can be changed: name -> (package default, lowest, highest, whole number).
# What each does is described in r/autospill_gate.R; the defaults are the values of the paper's Methods.
AUTOGATE_SETTINGS = {
    "density.threshold": (0.33, 0.0, 0.99, False),  # share of the way from the lowest to the highest density of the population's events
    "gate.bound.density.max.target": (1, 1, 10, True),  # which density maximum (1 = the highest) is the population
    "gate.bound.density.max.mad.factor": (3.0, 0.5, 20.0, False),  # region = median +- this x MAD
    "gate.bound.density.max.exclusion.corner": (0.05, 0.0, 0.5, False),  # maxima this near the lower-left corner are skipped
    "gate.bound.density.bw.factor": (3.0, 0.1, 20.0, False),  # bandwidth = factor x MASS::bandwidth.nrd, first density
    "gate.region.density.bw.factor": (2.0, 0.1, 20.0, False),  # second density
    "gate.region.max.density.bw.factor": (1.0, 0.1, 20.0, False),  # third density (the one the threshold is applied to)
    "gate.bound.density.grid.n": (100, 20, 400, True),
    "gate.region.density.grid.n": (100, 20, 400, True),
    "gate.region.max.density.grid.n": (100, 20, 400, True),
    "gate.bound.density.neigh.size": (3, 1, 20, True),  # grid cells around a point that must be lower for a maximum
    "gate.region.density.neigh.size": (2, 1, 20, True),
    "gate.data.trim.factor.x.min": (0.01, 0.0, 0.49, False),  # share of the scatter range cut off at each end
    "gate.data.trim.factor.x.max": (0.99, 0.51, 1.0, False),
    "gate.data.trim.factor.y.min": (0.01, 0.0, 0.49, False),
    "gate.data.trim.factor.y.max": (0.99, 0.51, 1.0, False),
}


def autogate_settings(settings: dict | None) -> dict:
    """The settings that differ from the package defaults, checked."""
    out = {}
    for name, value in (settings or {}).items():
        if name not in AUTOGATE_SETTINGS:
            raise ValueError(tr(f"ゲートの設定 {name} はありません", f"There is no gate setting {name}"))
        default, lo, hi, whole = AUTOGATE_SETTINGS[name]
        v = float(value)
        if not (lo <= v <= hi) or (whole and v != int(v)):
            raise ValueError(tr(f"{name} は {lo}〜{hi} の{'整数' if whole else '数'}で指定してください",
                             f"{name} must be {'a whole number' if whole else 'a number'} from {lo} to {hi}"))
        if v != default:
            out[name] = int(v) if whole else v
    return out


def autospill_gate_events(engine: Engine, controls: list[dict], unstained_id: str | None = None, settings: dict | None = None,
                          scale: str = "linear", timeout: int = 1800) -> dict:
    """AutoSpill's scatter gate (r/autospill_gate.R) for every control and the unstained control, without touching the
    samples. Returns {"pair": the two scatter parameters, "version", "settings", "scale",
    "samples": [{"sample", "key", "events": 0-based numbers of the events kept, "hull": corners in raw values}]}.
    A gate found on the log scale has curved sides on a linear axis: its corners are joined by 16 points per side."""
    import csv

    from . import compwizard

    if not has("autospill"):
        raise RuntimeError(tr("この環境では R の autospill が使えません", "R package autospill is not available in this environment"))
    if not controls:
        raise ValueError(tr("単染色コントロールがありません", "There are no single-stain controls"))
    if scale not in ("linear", "log"):
        raise ValueError(tr("scale は linear か log です", "scale must be linear or log"))
    settings = autogate_settings(settings)
    first = engine.samples[controls[0]["sample_id"]]
    detectors = compwizard.detectors_of(engine, first)
    used = [c["detector"] for c in controls]
    if len(set(used)) != len(used) or any(d not in detectors for d in used):
        raise ValueError(tr("主検出器の割り当てが重複しているか、行列に無い検出器があります", "A primary detector is assigned more than once, or a detector is not in the matrix"))
    scatter = _scatter_pair(first)
    pair = scatter or ["FSC-A", "SSC-A"]
    samples = [engine.samples[c["sample_id"]] for c in controls] + ([engine.samples[unstained_id]] if unstained_id else [])
    for s in samples:
        lacking = [n for n in pair if n not in {ch.name for ch in s.data.channels}]
        if lacking:
            raise ValueError(tr(f"{s.name}: 散乱光のパラメータ {', '.join(lacking)} がありません", f"{s.name}: scatter parameter(s) {', '.join(lacking)} missing"))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        cdir, out = Path(tmp) / "controls", Path(tmp) / "out"
        cdir.mkdir()
        out.mkdir()
        rows = []
        for i, c in enumerate(controls):
            name = f"control_{i + 1}.fcs"
            os.symlink(Path(engine.samples[c["sample_id"]].data.path).resolve(), cdir / name)
            rows.append([name, c["detector"], "", ""])
        with open(Path(tmp) / "controls.csv", "w", newline="") as fh:
            csv.writer(fh).writerows([["filename", "dye", "antigen", "wavelength"], *rows])
        with open(Path(tmp) / "settings.csv", "w", newline="") as fh:
            csv.writer(fh).writerows([["name", "value"], ["scale", scale], *[[k, v] for k, v in settings.items()]])
        if scatter:
            with open(Path(tmp) / "fcs_scatter_parameter.csv", "w", newline="") as fh:
                csv.writer(fh).writerows([["parameter"], *[[n] for n in scatter]])
        cmd = [rscript(), "--vanilla", str(SCRIPTS / "autospill_gate.R"), str(cdir), str(Path(tmp) / "controls.csv"), str(out),
               str(Path(engine.samples[unstained_id].data.path).resolve()) if unstained_id else "-", str(Path(tmp) / "settings.csv")]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (out / "summary.txt").exists():
            err = str(_fail(tr("AutoSpill の散乱光ゲート", "AutoSpill's scatter gate"), r))
            raise RuntimeError(err + (tr("(この設定では集団が見つかりませんでした)", " (no population was found with these settings)") if "gate error" in err else ""))
        info = [ln.split("\t") for ln in (out / "summary.txt").read_text().splitlines()]
        found = {}
        for ln in info:
            if ln[0] == "gate":
                with open(out / f"hull_{ln[1]}.csv", newline="") as fh:
                    hull = np.asarray([[float(v) for v in row] for row in list(csv.reader(fh))[1:]], dtype=np.float64)
                found[ln[1]] = (np.fromfile(out / f"gate_{ln[1]}.bin", dtype=np.int32).astype(np.int64) - 1, hull)
    one = {ln[0]: ln[1] for ln in info if len(ln) == 2}
    result = []
    for key, sample in [(str(i + 1), s) for i, s in enumerate(samples[:len(controls)])] + ([("unstained", samples[-1])] if unstained_id else []):
        idx, hull = found.get(key, (None, None))
        if idx is None or idx.size < 3 or len(hull) < 3:
            raise RuntimeError(tr(f"{sample.name}: 散乱光の自動ゲートに入ったイベントがありません", f"{sample.name}: no events in the automatic scatter gate"))
        if scale == "log":
            closed = np.vstack([hull, hull[:1]])
            hull = 10.0 ** np.vstack([np.linspace(a, b, 16, endpoint=False) for a, b in zip(closed[:-1], closed[1:])])
        result.append({"sample": sample, "key": key, "events": idx, "hull": hull})
    return {"pair": pair, "version": one.get("version", ""), "settings": settings, "scale": scale, "samples": result}


def autospill_gates(engine: Engine, controls: list[dict], unstained_id: str | None = None, settings: dict | None = None,
                    scale: str = "linear", timeout: int = 1800) -> dict:
    """A scatter gate for every single-stain control (and the unstained control), found by AutoSpill's own gating
    (autospill_gate_events) and added to the sample as an ordinary polygon gate named AUTOGATE_NAME.

    AutoSpill's gate is the convex hull of the population it finds on the two scatter parameters, and it keeps the
    events inside or on it. The app's polygon has the same corners; an event exactly on its edge is outside, so the
    count is a few events lower. A gate of that name that is already there is moved.
    Returns {"parent", "gates": [{"sample", "events", "gated", "count"}], "scatter", "version", "settings",
    "scale"}; `gated` = events AutoSpill kept, `count` = events in the gate the app made."""
    from .engine import Gate

    found = autospill_gate_events(engine, controls, unstained_id, settings, scale, timeout)
    pair, gates = found["pair"], []
    for item in found["samples"]:
        sample, hull = item["sample"], item["hull"]
        gate = next((g for g in sample.gates.values() if g.name == AUTOGATE_NAME and g.parent_id is None and g.kind == "polygon"
                     and [g.x_channel, g.y_channel] == pair), None)
        if gate is not None:  # made before: moved, so that what hangs under it stays
            engine.update_gate(sample.id, gate.id, vertices=hull.tolist())
            gate = sample.gates[gate.id]
        else:
            gate = engine.add_gate(sample.id, Gate(name=AUTOGATE_NAME, kind="polygon", x_channel=pair[0], y_channel=pair[1],
                                                   vertices=hull.tolist(), color=engine.next_color(sample.id), detached=True))
        gates.append({"sample": sample.name, "events": int(sample.data.n_events), "gated": int(item["events"].size), "count": engine.count(sample, gate.id)})
    return {"parent": AUTOGATE_NAME, "gates": gates, "scatter": pair, "version": found["version"], "settings": found["settings"], "scale": scale}


COMPENSAID_EVENTS = 200_000  # events given to CompensAID (random, fixed seed) when the population is larger
COMPENSAID_FLAG = -1.0  # a pair is flagged when the SSI of its last segment is below this (package vignette)


def _write_rows(path: Path, x: np.ndarray) -> None:
    """Matrix as float32, one event per row, for readBin() in R."""
    np.ascontiguousarray(x, dtype=np.float32).tofile(path)


def compensaid(engine: Engine, sample_id: str, gate_id: str | None, channels: list[str], segments: int = 4,
               min_events: int = 50, seed: int = 0, timeout: int = 3600) -> dict:
    """Check a compensated / unmixed population for compensation errors with the R package CompensAID (Olsman et al.
    2026, Cytometry A 109:124), following the package vignette (see r/compensaid.R). `channels` are the fluorescence
    parameters to check, in the state shown in the app (compensated if the matrix is in use, or unmixed).
    Returns {"channels", "matrix" (row = secondary, column = primary: SSI of the last segment, None where it could
    not be computed), "flagged": [{"primary", "secondary", "ssi"}], "pairs": {"primary|secondary": {cut-offs on the
    linear scale, "segments": [...], "message"}}, "events", "events_used", "margins", "version"}."""
    if not has("flowCore", "CompensAID", "PeacoQC"):
        raise RuntimeError(tr("この環境では R の CompensAID が使えません(サーバ版のみの機能です)", "R package CompensAID is not available in this environment (a feature of the server version only)"))
    sample = engine.samples[sample_id]
    channels = list(dict.fromkeys(channels))
    if len(channels) < 2:
        raise ValueError(tr("蛍光のパラメータを 2 つ以上選んでください", "Choose at least 2 fluorescence parameters"))
    if not 2 <= int(segments) <= 10 or int(min_events) < 10:
        raise ValueError(tr("区間の数は 2〜10、区間あたりの最小イベント数は 10 以上にしてください",
                       "The number of segments must be 2 to 10, and the minimum events per segment at least 10"))
    known = {c["name"]: c for c in engine.channels(sample)}
    for c in channels:
        if c not in known or known[c]["kind"] not in ("fluoro", "fluoro_ols"):
            raise ValueError(tr(f"蛍光のパラメータではありません: {c}", f"Not a fluorescence parameter: {c}"))
    mask = engine.mask(sample, gate_id)
    idx = np.flatnonzero(mask) if mask is not None else np.arange(sample.data.n_events)
    n_pop = int(idx.size)
    if n_pop > COMPENSAID_EVENTS:
        idx = np.sort(np.random.default_rng(seed).choice(idx, size=COMPENSAID_EVENTS, replace=False))
    if idx.size < 2 * int(min_events):
        raise ValueError(tr("イベントが少なすぎます", "Too few events"))
    x = np.column_stack([np.asarray(engine.values(sample, c), dtype=np.float64)[idx] for c in channels])
    # conventional instrument: the vignette removes the margin events on the values before compensation
    margins = bool(sample.comp and sample.comp_enabled and all(c in sample.comp["detectors"] for c in channels))
    names = [f"C{i + 1}" for i in range(len(channels))]
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        t = Path(tmp)
        _write_rows(t / "values.bin", x)
        (t / "meta.csv").write_text("name,range\n" + "".join(f"{n},{float(known[c]['range'])!r}\n" for n, c in zip(names, channels)))
        cmd = [rscript(), "--vanilla", str(SCRIPTS / "compensaid.R"), str(t / "values.bin"), str(t / "meta.csv"), tmp, str(int(segments)), str(int(min_events))]
        if margins:
            _write_rows(t / "raw.bin", np.column_stack([np.asarray(sample.data.events[sample.data.channel_index(c)], dtype=np.float64)[idx] for c in channels]))
            cmd.append(str(t / "raw.bin"))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (t / "matrix.csv").exists():
            err = str(_fail("CompensAID", r))
            if "Logicle Exception" in err:
                # estimateLogicle cannot fit an axis when a parameter is far below zero for many events
                err += tr("(補正後の値が大きく負になっている検出器があり、logicle 変換を決められませんでした。補正行列に大きすぎる値が無いか確かめてください)",
                          " (a detector has strongly negative values after compensation, so the logicle transform could not be determined. "
                          "Check the compensation matrix for values that are too large)")
            raise RuntimeError(err)
        import csv

        with open(t / "matrix.csv", newline="") as fh:
            rows = list(csv.reader(fh))
        with open(t / "info.csv", newline="") as fh:
            info = list(csv.DictReader(fh))
        summary = dict(line.split("\t", 1) for line in (t / "summary.txt").read_text().splitlines())
    back = dict(zip(names, channels))

    def num(v):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return None
        return f if np.isfinite(f) else None

    order = {n: i for i, n in enumerate(names)}
    matrix: list[list[float | None]] = [[None] * len(names) for _ in names]
    for row in rows[1:]:  # row = secondary, column = primary
        for col, v in zip(rows[0][1:], row[1:]):
            matrix[order[row[0]]][order[col]] = num(v)
    pairs: dict[str, dict] = {}
    for row in info:
        key = f"{back[row['primary']]}|{back[row['secondary']]}"
        p = pairs.setdefault(key, {"primary_neg": num(row["primary_neg"]), "primary_pos": num(row["primary_pos"]),
                                   "secondary_cut": num(row["secondary_cut"]), "segments": [], "message": None})
        p["segments"].append({"segment": int(float(row["segment"])), "events": int(float(row["events"])) if row["events"] else None,
                              "ssi": num(row["ssi"]), "min": num(row["segment_min"]), "max": num(row["segment_max"])})
        if row["message"] and row["message"] != "PASS":
            p["message"] = row["message"]
    flagged = sorted(({"primary": channels[j], "secondary": channels[i], "ssi": matrix[i][j]}
                      for i in range(len(names)) for j in range(len(names)) if matrix[i][j] is not None and matrix[i][j] < COMPENSAID_FLAG),
                     key=lambda f: f["ssi"])
    return {"channels": channels, "matrix": matrix, "flagged": flagged, "pairs": pairs, "threshold": COMPENSAID_FLAG,
            "events": n_pop, "events_sent": int(idx.size), "events_used": int(float(summary["events_used"])), "margins": margins,
            "segments": int(segments), "min_events": int(min_events), "version": summary["version"].strip()}


AUTOSPECTRAL_AF_EVENTS = 1_000_000  # unstained events given to get.af.spectra (random, fixed seed) when there are more
AUTOSPECTRAL_NOTE = "AutoSpectral は査読前のプレプリント(Burton ら 2025, bioRxiv)の手法です"


def _spectra_csv(path: Path, spectra: np.ndarray) -> None:
    np.savetxt(path, np.asarray(spectra, dtype=np.float64), delimiter=",", fmt="%.10g",
               header=",".join(f"D{i + 1}" for i in range(spectra.shape[1])), comments="")


def autospectral_af(raw: np.ndarray, spectra: np.ndarray, timeout: int = 3600) -> dict:
    """Autofluorescence spectra of an unstained population by AutoSpectral::get.af.spectra() with its defaults.
    raw: (n_events, n_detectors) raw detector values; spectra: (n_fluors, n_detectors) reference spectra of the
    fluorochromes (the package uses them to tell autofluorescence from contaminating dye and to pick the cells that
    fit worst). Returns {"spectra": rows scaled to a peak of 1 (the first is the mean), "version", "events"}."""
    if not has("AutoSpectral", "FlowSOM"):
        raise RuntimeError(tr("この環境では R の AutoSpectral が使えません(サーバ版のみの機能です)", "R package AutoSpectral is not available in this environment (a feature of the server version only)"))
    raw = np.asarray(raw)
    if raw.shape[0] < 100:
        raise ValueError(tr("未染色の集団のイベントが少なすぎます(100 以上必要です)", "The unstained population has too few events (at least 100 are needed)"))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        t = Path(tmp)
        _spectra_csv(t / "spectra.csv", spectra)
        _write_rows(t / "raw.bin", raw)
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "autospectral.R"), "af", str(t / "spectra.csv"), str(t / "raw.bin"), str(t / "af.csv")],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (t / "af.csv").exists():
            raise _fail("AutoSpectral", r)
        af = np.loadtxt(t / "af.csv", delimiter=",", skiprows=1, ndmin=2)
        summary = dict(line.split("\t", 1) for line in (t / "af.csv.summary").read_text().splitlines())
    if af.shape[1] != raw.shape[1] or not np.all(np.isfinite(af)):
        raise RuntimeError(tr("AutoSpectral の自家蛍光スペクトルが読めませんでした", "The autofluorescence spectra from AutoSpectral could not be read"))
    if af.shape[0] < 2:
        raise ValueError(tr("自家蛍光のスペクトルが 1 本しか見つかりませんでした。細胞ごとの自家蛍光には 2 本以上必要です",
                       "Only 1 autofluorescence spectrum was found. Per-cell autofluorescence needs at least 2"))
    return {"spectra": af.tolist(), "version": summary["version"].strip(), "events": int(raw.shape[0])}


def autospectral_unmix(events: np.ndarray, rows: list[int], spectra: np.ndarray, method: str, af: np.ndarray | None = None,
                       timeout: int = 7200) -> np.ndarray:
    """Unmix every event of a sample with the AutoSpectral package (see r/autospectral.R). events: the sample's
    (n_channels, n_events) array; rows: the detectors' row numbers, in the order of the spectra's columns.
    method "wls" / "poisson": returns (n_fluors, n_events). method "percell": per-cell autofluorescence with the spectra `af`;
    returns (n_fluors + 2, n_events), the last two rows being the autofluorescence abundance and the number
    (1-based) of the autofluorescence spectrum chosen for the event. float32."""
    need = ("AutoSpectral", "AutoSpectralRcpp") if method == "percell" else ("AutoSpectral",)
    if not has(*need):
        raise RuntimeError(tr(f"この環境では R の {' / '.join(need)} が使えません(サーバ版のみの機能です)",
                           f"R {'packages' if len(need) > 1 else 'package'} {' / '.join(need)} {'are' if len(need) > 1 else 'is'} not available in this environment (a feature of the server version only)"))
    spectra = np.asarray(spectra, dtype=np.float64)
    n = int(events.shape[1])
    cols = spectra.shape[0] + (2 if method == "percell" else 0)
    if n == 0:
        return np.zeros((cols, 0), dtype=np.float32)
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        t = Path(tmp)
        _spectra_csv(t / "spectra.csv", spectra)
        with open(t / "raw.bin", "wb") as fh:
            for start in range(0, n, 200_000):
                np.ascontiguousarray(np.asarray(events[rows, start:start + 200_000], dtype=np.float32).T).tofile(fh)
        cmd = [rscript(), "--vanilla", str(SCRIPTS / "autospectral.R"), method, str(t / "spectra.csv"), str(t / "raw.bin"), str(t / "out.bin")]
        if method == "percell":
            _spectra_csv(t / "af.csv", np.asarray(af, dtype=np.float64))
            cmd.append(str(t / "af.csv"))
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (t / "out.bin").exists():
            raise _fail("AutoSpectral", r)
        out = np.fromfile(t / "out.bin", dtype=np.float32)
    if out.size != n * cols:
        raise RuntimeError(tr("AutoSpectral の結果の件数がイベント数と合いません", "The number of AutoSpectral results does not match the number of events"))
    return np.ascontiguousarray(out.reshape(n, cols).T)


FLOWVS_EVENTS = 10_000  # events per source used for the estimate (random, fixed seed): the search is slow


def _fail(name: str, r) -> RuntimeError:
    lines = (r.stdout + "\n" + r.stderr).strip().splitlines()
    return RuntimeError(tr(f"{name} が失敗しました: ", f"{name} failed: ") + next((ln for ln in reversed(lines) if "rror" in ln), "(no message)"))


def flowvs_cofactors(engine: Engine, sample_id: str, channels: list[str], seed: int = 0, timeout: int = 7200) -> dict:
    """arcsinh cofactor per channel estimated by flowVS from the sample (compensated linear values). A
    concatenated sample is split back into its sources (SampleID), as the method compares samples.
    Returns {channel: cofactor or None when the estimate failed}; stores the found ones in engine.cofactors."""
    import flowio

    if not has("flowCore", "flowVS"):
        raise RuntimeError(tr("この環境では R の flowVS が使えません", "R package flowVS is not available in this environment"))
    sample = engine.samples[sample_id]
    derive.matrix(engine, sample, channels)  # checks
    x = np.column_stack([np.asarray(engine.values(sample, c), dtype=np.float64) for c in channels])
    part = np.zeros(x.shape[0], dtype=np.int64)
    if any(c.name == derive.SAMPLE_ID for c in sample.data.channels):
        part = np.rint(np.asarray(engine.values(sample, derive.SAMPLE_ID))).astype(np.int64)
    rng = np.random.default_rng(seed)
    names = [f"C{i + 1}" for i in range(len(channels))]
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        d = Path(tmp) / "in"
        d.mkdir()
        for k in np.unique(part):
            rows = np.flatnonzero(part == k)
            if rows.size > FLOWVS_EVENTS:
                rows = np.sort(rng.choice(rows, size=FLOWVS_EVENTS, replace=False))
            with open(d / f"s{int(k):04d}.fcs", "wb") as fh:
                flowio.create_fcs(fh, x[rows].astype(np.float32).flatten(), names)
        out = Path(tmp) / "out.txt"
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "flowvs.R"), str(d), str(out), "\t".join(names)],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not out.exists():
            raise _fail("flowVS", r)
        found = dict(line.split("\t", 1) for line in out.read_text().splitlines())
    result = {}
    for name, ch in zip(names, channels):
        try:
            v = float(found.get(name, "NA"))
            result[ch] = v if np.isfinite(v) and v > 0 else None
        except ValueError:
            result[ch] = None
    engine.cofactors.update({derive_base(c): {"value": v, "source": "flowVS"} for c, v in result.items() if v is not None})
    return result


def derive_base(channel: str) -> str:
    return channel.removesuffix("@raw")


def mem(engine: Engine, sample_id: str, cluster: str, channels: list[str], timeout: int = 3600) -> dict:
    """MEM scores (-10 .. +10) per cluster and marker. Input: compensated values, arcsinh(x / cofactor) with the
    cofactor of each channel from engine.cofactors (numpy.arcsinh); reference = all other cells (package default)."""
    import csv

    if not has("MEM"):
        raise RuntimeError(tr("この環境では R の MEM が使えません", "R package MEM is not available in this environment"))
    sample = engine.samples[sample_id]
    derive.matrix(engine, sample, channels)  # checks
    if not engine.has_channel(sample, cluster):
        raise ValueError(tr(f"パラメータ {cluster} がありません", f"There is no parameter {cluster}"))
    missing = [c for c in channels if derive_base(c) not in engine.cofactors]
    if missing:
        raise ValueError(tr("cofactor が決まっていないパラメータがあります: ", "Some parameters have no cofactor: ") + ", ".join(missing))
    cof = [float(engine.cofactors[derive_base(c)]["value"]) for c in channels]
    ids = np.rint(np.asarray(engine.values(sample, cluster), dtype=np.float64)).astype(np.int64)
    uniq = np.unique(ids)
    if uniq.size < 2 or uniq.size > 200:
        raise ValueError(tr(f"{cluster} のクラスタ数が MEM に適しません({uniq.size})", f"The number of clusters in {cluster} is not suitable for MEM ({uniq.size})"))
    cols = [np.arcsinh(np.asarray(engine.values(sample, c), dtype=np.float64) / k) for c, k in zip(channels, cof)]
    names = [f"M{i + 1}" for i in range(len(channels))]
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src = Path(tmp) / "in.csv"
        np.savetxt(src, np.column_stack([*cols, ids]), delimiter=",", header=",".join([*names, "cluster"]), comments="", fmt="%.6g")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "mem.R"), str(src), str(Path(tmp) / "out_")],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (Path(tmp) / "out_MEM_matrix.csv").exists():
            raise _fail("MEM", r)

        def table(key: str) -> dict[int, list[float]]:
            with open(Path(tmp) / f"out_{key}.csv", newline="") as fh:
                rows = list(csv.reader(fh))
            if rows[0][1:] != names:
                raise RuntimeError(tr("MEM の結果の列がパラメータと合いません", "The columns of the MEM result do not match the parameters"))
            return {int(float(row[0])): [float(v) for v in row[1:]] for row in rows[1:]}

        tabs = {k: table(k) for k in ("MEM_matrix", "MAGpop", "MAGref", "IQRpop", "IQRref")}
        version = (Path(tmp) / "out_summary").read_text().split("\t", 1)[1].strip()
    order = sorted(tabs["MEM_matrix"])
    return {"cluster": cluster, "channels": channels, "clusters": order, "cofactors": cof, "version": version,
            "scores": [tabs["MEM_matrix"][k] for k in order],
            "detail": {k: [tabs[k][c] for c in order] for k in ("MAGpop", "MAGref", "IQRpop", "IQRref")}}


def flowsom_k(codes: np.ndarray, max_meta: int = 30, seed: int = 0, timeout: int = 1800) -> dict:
    """Number of metaclusters for SOM codes (n_nodes x n_features), chosen by the R FlowSOM package the way
    FlowSOM(nClus = NULL, maxMeta = max_meta) does. Returns {"k", "version"}."""
    if not has("FlowSOM"):
        raise RuntimeError(tr("この環境では R の FlowSOM が使えません(クラスタ数の自動決定はサーバ版のみの機能です)",
                           "R package FlowSOM is not available in this environment (choosing the number of clusters automatically is a feature of the server version only)"))
    codes = np.asarray(codes, dtype=np.float64)
    max_meta = int(max_meta)
    if not 3 <= max_meta < codes.shape[0]:
        raise ValueError(tr("クラスタ数の上限は 3 以上、SOM の格子点の数より小さい値にしてください",
                       "The maximum number of clusters must be at least 3 and smaller than the number of SOM grid points"))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, dst = Path(tmp) / "codes.csv", Path(tmp) / "out.txt"
        np.savetxt(src, codes, delimiter=",", fmt="%.9g")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "flowsom_k.R"), str(src), str(dst), str(max_meta), str(int(seed))],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise _fail("FlowSOM", r)
        out = dict(line.split("\t", 1) for line in dst.read_text().splitlines())
    return {"k": int(out["k"]), "version": out["version"].strip()}


def embedsom(x: np.ndarray, codes: np.ndarray, xdim: int, ydim: int, timeout: int = 7200) -> tuple[np.ndarray, str]:
    """EmbedSOM coordinates (n x 2) of the rows of x on a trained SOM (codes: nodes x features, in the node order
    of the Python flowsom package), by the R EmbedSOM package with its defaults. Returns (embedding, version)."""
    if not has("EmbedSOM"):
        raise RuntimeError(tr("この環境では R の EmbedSOM が使えません(サーバ版のみの機能です)", "R package EmbedSOM is not available in this environment (a feature of the server version only)"))
    x = np.asarray(x, dtype=np.float64)
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, cod, dst = Path(tmp) / "values.csv", Path(tmp) / "codes.csv", Path(tmp) / "out.csv"
        np.savetxt(src, x, delimiter=",", fmt="%.7g", header=",".join(f"V{i + 1}" for i in range(x.shape[1])), comments="")
        np.savetxt(cod, np.asarray(codes, dtype=np.float64), delimiter=",", fmt="%.9g")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "embedsom.R"), str(src), str(cod), str(int(xdim)), str(int(ydim)), str(dst)],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise _fail("EmbedSOM", r)
        version = dst.read_text().split("\n", 1)[0].split("\t", 1)[-1].strip()
        emb = np.loadtxt(dst, delimiter=",", comments="#", ndmin=2)
    if emb.shape != (x.shape[0], 2):
        raise RuntimeError(tr("EmbedSOM の結果の件数が入力と合いません", "The number of EmbedSOM results does not match the input"))
    return emb, version


def flowmeans(x: np.ndarray, n_clusters: int = 0, seed: int = 0, timeout: int = 7200) -> np.ndarray:
    """Cluster number (1-based) of every row of x by the R flowMeans package with its default settings
    (Aghaeepour 2011). n_clusters 0 = the number flowMeans chooses itself."""
    if not has("flowMeans"):
        raise RuntimeError(tr("この環境では R の flowMeans が使えません(サーバ版のみの機能です)", "R package flowMeans is not available in this environment (a feature of the server version only)"))
    x = np.asarray(x, dtype=np.float64)
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, dst = Path(tmp) / "values.csv", Path(tmp) / "out.txt"
        np.savetxt(src, x, delimiter=",", fmt="%.7g", header=",".join(f"V{i + 1}" for i in range(x.shape[1])), comments="")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "flowmeans.R"), str(src), str(dst), str(int(n_clusters)), str(int(seed))],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise _fail("flowMeans", r)
        lines = dst.read_text().splitlines()
    labels = np.array([int(float(v)) for v in lines[1:]], dtype=np.int64)
    if labels.shape[0] != x.shape[0]:
        raise RuntimeError(tr("flowMeans の結果の件数が入力と合いません", "The number of flowMeans results does not match the input"))
    return labels


def spade(x: np.ndarray, k: int = 200, downsample_pct: float = 10.0, seed: int = 0, timeout: int = 7200) -> tuple[np.ndarray, dict]:
    """SPADE (Qiu 2011) by the R spade package, with the steps and defaults of its SPADE.driver(): cluster number
    (1-based) of every row of x, and the tree: {"edges": pairs of cluster numbers (the minimum spanning tree of the
    clusters), "xy": a place for every cluster (igraph's Kamada-Kawai layout, which SPADE.driver uses)}. The package is no
    longer on Bioconductor; it is built from github.com/nolanlab/spade with r/spade_r4.5.patch (three renamed
    memory macros that R 4.5 removed). The result differs from run to run whatever the seed: the density estimate
    picks its sample with C's rand(), which R seeds from the clock."""
    if not has("spade", "flowCore"):
        raise RuntimeError(tr("この環境では R の spade が使えません(サーバ版のみの機能です)", "R package spade is not available in this environment (a feature of the server version only)"))
    x = np.asarray(x, dtype=np.float64)
    if not 2 <= int(k) or not 0 < float(downsample_pct) <= 100:
        raise ValueError(tr("クラスタ数は 2 以上、間引きの割合は 0 より大きく 100 以下にしてください",
                       "The number of clusters must be at least 2, and the downsampling percentage greater than 0 and at most 100"))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, dst = Path(tmp) / "values.csv", Path(tmp) / "out.txt"
        np.savetxt(src, x, delimiter=",", fmt="%.7g", header=",".join(f"V{i + 1}" for i in range(x.shape[1])), comments="")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "spade.R"), str(src), str(dst), str(int(k)), str(float(downsample_pct) / 100), str(int(seed))],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            if "exceeds number of events" in (r.stderr or ""):
                raise ValueError(tr("間引いたあとのイベントがクラスタ数より少なくなりました。クラスタ数を減らすか、間引きの割合を上げてください",
                               "After downsampling there are fewer events than clusters. Reduce the number of clusters or raise the downsampling percentage"))
            raise _fail("SPADE", r)
        lines = dst.read_text().splitlines()
    edges = [[int(v) for v in e.split("-")] for e in lines[1].split("\t", 1)[1].split(",") if e]
    xy = [[float(v) for v in e.split(":")] for e in lines[2].split("\t", 1)[1].split(",") if e]
    labels = np.array([int(float(v)) for v in lines[3:]], dtype=np.int64)
    if labels.shape[0] != x.shape[0]:
        raise RuntimeError(tr("SPADE の結果の件数が入力と合いません", "The number of SPADE results does not match the input"))
    return labels, {"edges": edges, "xy": xy}


TREX_PACKAGES = ("FNN", "fancycut", "ggplot2", "gridExtra", "cowplot")


def trex(engine: Engine, sample_id: str, x: str, y: str, group_a: list[int], group_b: list[int],
         by: str = derive.SAMPLE_ID, k: int = 60, seed: int = 0, timeout: int = 3600) -> dict:
    """T-REX on an embedding of a concatenated sample: condition A = the events whose `by` value is in
    group_a, condition B likewise. The method needs the same number of cells from both, so the larger one is
    randomly reduced (fixed seed). Adds the parameter "TREX": per cell the percentage of its k nearest
    neighbours that come from condition B (0 .. 100); -1 for cells that were not used."""
    if not has("FNN", "fancycut"):
        raise RuntimeError(tr("この環境では T-REX に必要な R パッケージが使えません", "The R packages T-REX needs are not available in this environment"))
    sample = engine.samples[sample_id]
    for c in (x, y, by):
        if not engine.has_channel(sample, c):
            raise ValueError(tr(f"パラメータ {c} がありません", f"There is no parameter {c}"))
    if not group_a or not group_b or set(group_a) & set(group_b):
        raise ValueError(tr("条件 A と条件 B に、重ならないサンプルを 1 つ以上ずつ選んでください",
                       "Choose at least 1 sample each for condition A and condition B, with no sample in both"))
    ids = np.rint(np.asarray(engine.values(sample, by), dtype=np.float64)).astype(np.int64)
    rows_a, rows_b = np.flatnonzero(np.isin(ids, group_a)), np.flatnonzero(np.isin(ids, group_b))
    n = int(min(rows_a.size, rows_b.size))
    if n <= k:
        raise ValueError(tr("イベントが少なすぎます", "Too few events"))
    rng = np.random.default_rng(seed)
    rows_a = np.sort(rng.choice(rows_a, size=n, replace=False)) if rows_a.size > n else rows_a
    rows_b = np.sort(rng.choice(rows_b, size=n, replace=False)) if rows_b.size > n else rows_b
    rows = np.concatenate([rows_a, rows_b])
    xv, yv = (np.asarray(engine.values(sample, c), dtype=np.float64)[rows] for c in (x, y))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, dst = Path(tmp) / "in.csv", Path(tmp) / "out.txt"
        with open(src, "w") as fh:
            fh.write("x,y,file_ID\n")
            for i in range(rows.size):
                fh.write(f"{xv[i]:.6g},{yv[i]:.6g},{'A' if i < n else 'B'}\n")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "trex.R"), str(SCRIPTS / "trex"), str(src), str(dst), str(int(k))],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise _fail("T-REX", r)
        pct = np.loadtxt(dst, dtype=np.float64, ndmin=1)
        summary = dict(line.split("\t", 1) for line in Path(str(dst) + ".summary").read_text().splitlines())
    if pct.shape != (rows.size,):
        raise RuntimeError(tr("T-REX の結果の件数が合いません", "The number of T-REX results does not match"))
    out = np.full(sample.data.n_events, -1.0)
    out[rows] = pct
    path = derive.add_parameters(engine, sample_id, {"TREX": out}, embedding=False)
    return {"path": str(path), "parameters": ["TREX"], "n_per_condition": n, "k": int(k),
            "n_ge95": int((pct >= 95).sum()), "n_le5": int((pct <= 5).sum()),
            "degree_of_change": float(summary["degree_of_change"]), "direction_of_change": float(summary["direction_of_change"])}


def _batch_of(sample, key: str) -> str:
    v = sample.keywords.get(key, "").strip()
    if not v:
        raise ValueError(tr(f"{sample.name}: キーワード {key} がありません(バッチを入力してください)", f"{sample.name}: there is no keyword {key} (enter the batch)"))
    return v


def _cofactors(engine: Engine, channels: list[str], default: float | None) -> list[float]:
    """Cofactor of each channel: the saved one (flowVS estimate or typed in), else `default`."""
    missing = [c for c in channels if derive_base(c) not in engine.cofactors]
    if missing and not (default and default > 0):
        raise ValueError(tr("cofactor が決まっていないパラメータがあります: ", "Some parameters have no cofactor: ") + ", ".join(missing))
    return [float(engine.cofactors[derive_base(c)]["value"]) if derive_base(c) in engine.cofactors else float(default) for c in channels]


def _same_parameters(engine: Engine, ids: list[str], channels: list[str]) -> list[str]:
    first = engine.samples[ids[0]]
    derive.matrix(engine, first, channels)  # checks
    names = [c.name for c in first.data.channels]
    for sid in ids:
        s = engine.samples[sid]
        if [c.name for c in s.data.channels] != names:
            raise ValueError(tr(f"{s.name}: パラメータの並びが {first.name} と違います", f"{s.name}: the list of parameters differs from that of {first.name}"))
    return names


def _write_corrected(engine: Engine, sample, ev: np.ndarray, names: list[str], prefix: str, note: str, folder: str | None) -> Path:
    import json

    dst = derive._free_path(Path(folder) if folder else derive.default_folder(sample), prefix + Path(sample.name).stem)
    derive._write(dst, ev, names, [c.label for c in sample.data.channels], [c.range for c in sample.data.channels],
                  {"FIL": dst.name, "CYTOWB_NORMALIZED": note, derive.SOURCE_KEY: derive.source_of(sample)},
                  json.loads(sample.keywords.get(derive.ADDED_KEY, "[]")), channels=sample.data.channels)
    engine.unsaved_results.add(str(dst))
    return dst


def cytonorm(engine: Engine, references: list[str], targets: list[str], batch_key: str, channels: list[str],
             folder: str | None = None, timeout: int = 7200, aggregate: bool = False, cofactor: float | None = None,
             n_clus: int = 10, cv_only: bool = False) -> dict:
    """Batch normalisation with CytoNorm (package defaults). The batch of a sample is the value of the keyword
    `batch_key`. `references` are the control samples the model is trained on (the same material measured in
    every batch); `targets` are normalised. aggregate=True is the use without controls (CytoNorm 2.0): the
    model is trained on one aggregate of the targets per batch (10,000 cells per file, as in the package
    vignette), which assumes that the batches hold comparable samples. Works on compensated values,
    arcsinh(x / cofactor) per channel: the saved cofactor of the channel, else `cofactor`.
    n_clus is the number of FlowSOM metaclusters of the model (10 = the package default); 0 = no clustering, the
    package's QuantileNorm.train / QuantileNorm.normalize on all cells (the README's alternative for when the
    clusters are affected by the batch). cv_only=True runs only testCV on the training files and adds no files.
    Returns the new files (compensated, normalised values; no $SPILLOVER)."""
    import csv

    import flowio

    if n_clus != 0 and not 3 <= n_clus <= 50:
        raise ValueError(tr("クラスタ数は 3〜50 で指定してください", "The number of clusters must be from 3 to 50"))
    if not has("flowCore", "CytoNorm"):
        raise RuntimeError(tr("この環境では R の CytoNorm が使えません", "R package CytoNorm is not available in this environment"))
    if aggregate:
        references = list(targets)
    if not references or not targets:
        raise ValueError(tr("補正するサンプルを選んでください", "Choose the samples to correct") if aggregate
                         else tr("基準サンプルと補正するサンプルを選んでください", "Choose the reference samples and the samples to correct"))
    names = _same_parameters(engine, list(dict.fromkeys([*targets, *references])), channels)
    cof = _cofactors(engine, channels, cofactor)
    batch = lambda s: _batch_of(s, batch_key)  # noqa: E731
    ref_batches = {batch(engine.samples[sid]) for sid in references}
    if len(ref_batches) < 2:
        raise ValueError(tr("バッチが 2 つ以上必要です", "At least 2 batches are needed") if aggregate
                         else tr("基準サンプルが 2 つ以上のバッチに必要です", "Reference samples are needed in at least 2 batches"))
    lacking = sorted({batch(engine.samples[sid]) for sid in targets} - ref_batches)
    if lacking:
        raise ValueError(tr("基準サンプルの無いバッチがあります: ", "Batches without reference samples: ") + ", ".join(lacking))
    safe = [f"C{i + 1}" for i in range(len(names))]
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        tmp = Path(tmp)
        files = {}
        for sid in dict.fromkeys([*references, *targets]):
            s = engine.samples[sid]
            ev = np.column_stack([np.asarray(engine.values(s, n), dtype=np.float32) for n in names])  # compensated
            files[sid] = f"s{len(files) + 1:04d}.fcs"
            with open(tmp / files[sid], "wb") as fh:
                flowio.create_fcs(fh, ev.flatten(), safe)

        def table(path, ids):
            with open(path, "w", newline="") as fh:
                csv.writer(fh).writerows([["file", "batch"], *[[files[i], batch(engine.samples[i])] for i in ids]])

        table(tmp / "train.csv", references)
        table(tmp / "norm.csv", targets)
        with open(tmp / "channels.csv", "w", newline="") as fh:
            csv.writer(fh).writerows([["channel", "cofactor"], *[[safe[names.index(derive_base(c))], repr(k)] for c, k in zip(channels, cof)]])
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "cytonorm.R"), str(tmp), "train.csv", "norm.csv", "channels.csv", str(tmp / "out"),
                            "aggregate" if aggregate else "reference", str(int(n_clus)), *(["cv"] if cv_only else [])],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (tmp / "out" / "summary.txt").exists():
            raise _fail("CytoNorm", r)
        version = (tmp / "out" / "summary.txt").read_text().split("\t", 1)[1].strip()
        cv = None  # CytoNorm::testCV: is the clustering free of batch effects? (CV of each cluster's share over the training files)
        if (tmp / "out" / "cv.csv").exists():
            import pandas as pd

            t = pd.read_csv(tmp / "out" / "cv.csv")
            cv = [{"n_clus": int(k), "cv": [None if np.isnan(v) else round(float(v), 3) for v in g["cv"]]} for k, g in t.groupby("nClus")]
        out = []
        how = "no clustering (QuantileNorm)" if n_clus == 0 else f"nClus {n_clus}"
        for sid in [] if cv_only else targets:
            s = engine.samples[sid]
            fd = flowio.FlowData(str(tmp / "out" / ("Norm_" + files[sid])))
            ev = np.reshape(np.asarray(fd.events, dtype=np.float32), (-1, fd.channel_count))
            if ev.shape != (s.data.n_events, len(names)) or [str(n) for n in fd.pnn_labels] != safe:
                raise RuntimeError(tr("CytoNorm の出力が入力と合いません", "The CytoNorm output does not match the input"))
            note = f"CytoNorm {version}{' (batch aggregates, no controls)' if aggregate else ''}; {how}; batch {batch_key}={batch(s)}"
            dst = _write_corrected(engine, s, ev, names, "Norm_", note, folder)
            out.append({"source": sid, "path": str(dst), "batch": batch(s)})
    return {"files": out, "version": version, "batches": sorted(ref_batches), "method": "CytoNorm", "aggregate": aggregate,
            "n_clus": n_clus, "test_cv": cv, "training_files": len(ref_batches) if aggregate else len(set(references)),
            "cofactors": dict(zip(channels, cof))}


def gaussnorm(engine: Engine, targets: list[str], channels: list[str], population: str | None = None,
              cofactor: float | None = None, folder: str | None = None, timeout: int = 7200, max_lms: int = 2) -> dict:
    """Per-channel normalisation with flowStats::gaussNorm (Hahne et al. 2010), package defaults: the density
    peaks (landmarks, at most 2 per channel) of every sample are moved to common positions, the medians over
    the samples. No batches and no controls. Works on compensated values, arcsinh(x / cofactor) per channel
    (numpy), transformed back afterwards. `population`: name of a gate that every sample has; the method then
    sees only that population and the new files hold only its events (the authors normalise after gating out
    debris and doublets). `max_lms` is the package's max.lms, the number of peaks per channel (default 2:
    negative and positive; the package stops on a channel where no sample shows that many peaks, so 1 is for
    populations with a single peak per channel, which are then only shifted). The method treats the absolute intensity as irrelevant: not for comparing MFI.
    Returns the new files plus, per sample, the channels whose landmarks were incomplete or outlying
    (the package's confidence below 1) and the channels the method could not handle at all."""
    import csv

    import flowio

    if not has("flowCore", "flowStats"):
        raise RuntimeError(tr("この環境では R の flowStats が使えません", "R package flowStats is not available in this environment"))
    targets = list(dict.fromkeys(targets))
    if len(targets) < 2:
        raise ValueError(tr("サンプルを 2 つ以上選んでください", "Choose at least 2 samples"))
    if max_lms not in (1, 2, 3):
        raise ValueError(tr("山の数の上限は 1〜3 です", "The maximum number of peaks must be 1 to 3"))
    names = _same_parameters(engine, targets, channels)
    cof = np.asarray(_cofactors(engine, channels, cofactor))
    samples = [engine.samples[sid] for sid in targets]
    masks = []
    for s in samples:
        if population:
            gid = next((g.id for g in s.gates.values() if g.name == population), None)
            if gid is None:
                raise ValueError(tr(f"{s.name}: 集団「{population}」がありません", f"{s.name}: there is no population \"{population}\""))
            m = engine.mask(s, gid)
            if int(m.sum()) < 100:
                raise ValueError(tr(f"{s.name}: 集団「{population}」のイベントが 100 未満です", f"{s.name}: population \"{population}\" has fewer than 100 events"))
            masks.append(m)
        else:
            masks.append(None)
    idx = [names.index(derive_base(c)) for c in channels]
    safe = [f"C{i + 1}" for i in range(len(channels))]
    full = []
    for s, m in zip(samples, masks):
        ev = np.column_stack([np.asarray(engine.values(s, n), dtype=np.float64) for n in names])  # compensated
        full.append(ev if m is None else ev[m])
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        tmp = Path(tmp)
        files = [f"s{i + 1:04d}.fcs" for i in range(len(samples))]
        for f, ev in zip(files, full):
            with open(tmp / f, "wb") as fh:
                flowio.create_fcs(fh, np.arcsinh(ev[:, idx] / cof).astype(np.float32).flatten(), safe)
        (tmp / "files.txt").write_text("\n".join(files) + "\n")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "gaussnorm.R"), str(tmp), "files.txt", "\t".join(safe), str(tmp / "out"), str(int(max_lms))],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (tmp / "out" / "summary.txt").exists():
            raise _fail("gaussNorm", r)
        version = (tmp / "out" / "summary.txt").read_text().split("\t", 1)[1].strip()
        failed = {}
        for line in (tmp / "out" / "failed.txt").read_text().splitlines():
            ch, _, msg = line.partition("\t")
            if ch in safe:
                failed[channels[safe.index(ch)]] = msg
        with open(tmp / "out" / "confidence.csv", newline="") as fh:
            conf = {row[0]: row[1:] for row in list(csv.reader(fh))[1:]}
        out = []
        for s, f, ev in zip(samples, files, full):
            fd = flowio.FlowData(str(tmp / "out" / f))
            t = np.reshape(np.asarray(fd.events, dtype=np.float64), (-1, fd.channel_count))
            if t.shape != (ev.shape[0], len(channels)) or [str(n) for n in fd.pnn_labels] != safe:
                raise RuntimeError(tr("gaussNorm の出力が入力と合いません", "The gaussNorm output does not match the input"))
            ev = ev.copy()
            ev[:, idx] = np.sinh(t) * cof
            low = [c for c, v in zip(channels, conf.get(f, [])) if v not in ("", "NA") and float(v) < 1]
            note = f"gaussNorm (flowStats {version}); max.lms={max_lms}; population={population or 'all events'}"
            path = _write_corrected(engine, s, ev.astype(np.float32), names, "gaussNorm_", note, folder)
            out.append({"source": s.id, "path": str(path), "batch": "", "low_confidence": low})
    done = [c for c in channels if c not in failed]
    if not done:
        raise ValueError(tr(f"どのパラメータも正規化できませんでした(どのサンプルにも密度の山が {max_lms} つ見つかりません): ",
                         f"No parameter could be normalised (no sample shows {max_lms} density peaks): ") + ", ".join(channels))
    return {"files": out, "version": version, "batches": [], "method": "gaussNorm", "population": population or None, "max_lms": max_lms,
            "failed": failed, "cofactors": dict(zip(channels, cof.tolist()))}


def cycombine(engine: Engine, targets: list[str], batch_key: str, channels: list[str], condition_key: str | None = None,
              norm_method: str = "scale", xdim: int = 8, ydim: int = 8, seed: int = 473, cofactor: float | None = None,
              folder: str | None = None, timeout: int = 14400) -> dict:
    """Batch correction with cyCombine::batch_correct (package defaults: norm_method "scale", 8 x 8 SOM,
    seed 473, parametric ComBat). No controls needed. `condition_key`: keyword of the biological condition,
    passed as `covar` so that ComBat keeps the differences between conditions (the package drops it in a SOM
    node where it is confounded with the batch). The marker values are arcsinh(x / cofactor) for the
    correction (numpy; no de-randomisation, which the package reserves for CyTOF) and transformed back.
    Returns the new files (compensated, corrected values; no $SPILLOVER)."""
    if not has("cyCombine", "data.table"):
        raise RuntimeError(tr("この環境では R の cyCombine が使えません", "R package cyCombine is not available in this environment"))
    if norm_method not in ("scale", "rank"):
        raise ValueError(f"unknown norm_method: {norm_method}")
    if not targets:
        raise ValueError(tr("補正するサンプルを選んでください", "Choose the samples to correct"))
    targets = list(dict.fromkeys(targets))
    names = _same_parameters(engine, targets, channels)
    cof = _cofactors(engine, channels, cofactor)
    samples = [engine.samples[sid] for sid in targets]
    batches = [_batch_of(s, batch_key) for s in samples]
    if len(set(batches)) < 2:
        raise ValueError(tr("バッチが 2 つ以上必要です", "At least 2 batches are needed"))
    conds = None
    if condition_key:
        conds = [s.keywords.get(condition_key, "").strip() for s in samples]
        if not all(conds):
            raise ValueError(tr(f"キーワード {condition_key}(条件)が無いサンプルがあります: ", f"Samples without the keyword {condition_key} (condition): ") + ", ".join(s.name for s, c in zip(samples, conds) if not c))
        if len(set(conds)) < 2:
            conds = None  # one condition: nothing to protect (the package ignores such a covariate too)
        elif len(set(zip(batches, conds))) == len(set(batches)):  # the condition is a function of the batch
            raise ValueError(tr("どのバッチも 1 つの条件だけからできています。この配置では、バッチの差と条件の差を区別できません(条件の指定を外すと補正はできますが、条件の差も一緒に消えるおそれがあります)",
                           "Every batch holds a single condition. With this design the differences between batches cannot be told apart from the differences between conditions "
                           "(without the condition the correction can be run, but the differences between conditions may be removed along with the batch differences)"))
    idx = [names.index(derive_base(c)) for c in channels]
    full = [np.column_stack([np.asarray(engine.values(s, n), dtype=np.float64) for n in names]) for s in samples]
    cofv = np.asarray(cof)
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, dst = Path(tmp) / "in.csv", Path(tmp) / "out.csv"
        with open(src, "w") as fh:
            fh.write(",".join([*(f"M{i + 1}" for i in range(len(channels))), "batch", "sample", *(["condition"] if conds else [])]) + "\n")
            for k, ev in enumerate(full):
                t = np.arcsinh(ev[:, idx] / cofv)
                tail = f",b{sorted(set(batches)).index(batches[k]) + 1},s{k + 1}" + (f",c{sorted(set(conds)).index(conds[k]) + 1}" if conds else "")
                for row in t:
                    fh.write(",".join(f"{v:.9g}" for v in row) + tail + "\n")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "cycombine.R"), str(src), str(dst), norm_method, str(int(xdim)), str(int(ydim)),
                            str(int(seed)), "1" if conds else "0"], capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise _fail("cyCombine", r)
        corrected = np.loadtxt(dst, delimiter=",", skiprows=1, ndmin=2)
        summary = dict(line.split("\t", 1) for line in Path(str(dst) + ".summary").read_text().splitlines())
    if corrected.shape != (sum(ev.shape[0] for ev in full), len(channels)):
        raise RuntimeError(tr("cyCombine の出力が入力と合いません", "The cyCombine output does not match the input"))
    out, at = [], 0
    for s, ev, b in zip(samples, full, batches):
        ev = ev.copy()
        ev[:, idx] = np.sinh(corrected[at: at + ev.shape[0]]) * cofv
        at += ev.shape[0]
        note = f"cyCombine {summary['version']}; norm_method={norm_method}; SOM {xdim}x{ydim}; covar={condition_key if conds else 'none'}; batch {batch_key}={b}"
        path = _write_corrected(engine, s, ev.astype(np.float32), names, "cyCombine_", note, folder)
        out.append({"source": s.id, "path": str(path), "batch": b})
    return {"files": out, "version": summary["version"], "batches": sorted(set(batches)), "method": "cyCombine",
            "covar": condition_key if conds else None, "covar_ignored_nodes": int(summary["covar_ignored"]),
            "single_batch_nodes": int(summary["single_batch_nodes"]), "nodes": int(summary["nodes"]),
            "cofactors": dict(zip(channels, cof))}


def batch_evaluate(engine: Engine, pairs: list[tuple[str, str]], batch_key: str, channels: list[str],
                   cofactor: float | None = None, timeout: int = 7200) -> dict:
    """How well did a batch correction work? cyCombine's two measures, package defaults (r/batch_eval.R):
    the reduction of the Earth Mover's Distance between batches (1 = the batch differences are gone, 0 = no
    change, negative = larger than before) and the MAD score (change of the spread within a cluster and batch;
    near 0 = the biological variation is kept). `pairs`: (source sample id, corrected sample id), the same
    events in the same order. Values are arcsinh(x / cofactor), as for the corrections. Any method's result
    can be evaluated (the cyCombine paper compares several tools this way)."""
    import pandas as pd

    if not has("cyCombine", "data.table", "emdist"):
        raise RuntimeError(tr("この環境では R の cyCombine / emdist が使えません", "R packages cyCombine / emdist are not available in this environment"))
    cof = np.asarray(_cofactors(engine, channels, cofactor))
    cols = [f"M{i + 1}" for i in range(len(channels))]
    frames = {"unc": [], "cor": []}
    for src, new in pairs:
        a, b = engine.samples[src], engine.samples[new]
        if a.data.n_events != b.data.n_events:
            raise ValueError(tr(f"{a.name} と {b.name} のイベント数が違います", f"{a.name} and {b.name} have different numbers of events"))
        batch = _batch_of(a, batch_key)
        for key, s in (("unc", a), ("cor", b)):
            ev = np.column_stack([np.asarray(engine.values(s, derive_base(c)), dtype=np.float64) for c in channels])
            df = pd.DataFrame(np.arcsinh(ev / cof), columns=cols)
            df["batch"] = batch
            frames[key].append(df)
    batches = sorted({_batch_of(engine.samples[src], batch_key) for src, _ in pairs})
    if len(batches) < 2:
        raise ValueError(tr("バッチが 2 つ以上必要です", "At least 2 batches are needed"))
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        tmp = Path(tmp)
        for key, parts in frames.items():
            pd.concat(parts, ignore_index=True).to_csv(tmp / f"{key}.csv", index=False, float_format="%.9g")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "batch_eval.R"), str(tmp / "unc.csv"), str(tmp / "cor.csv"), str(tmp / "out")],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not (tmp / "out" / "summary.txt").exists():
            raise _fail("cyCombine (evaluate)", r)
        summary = dict(line.split("\t", 1) for line in (tmp / "out" / "summary.txt").read_text().splitlines())
        emd = pd.read_csv(tmp / "out" / "emd.csv")
        mad = pd.read_csv(tmp / "out" / "mad.csv")

    def num(v):
        return None if v in ("NA", "NaN", "") else float(v)

    return {"emd_reduction": num(summary["emd_reduction"]), "mad_score": num(summary["mad_score"]), "version": summary["version"],
            "clusters": int(summary["clusters"]), "batches": batches, "events": int(sum(len(f) for f in frames["unc"])),
            "emd_comparisons": int(len(emd)), "mad_values": int(len(mad))}


def harmony(pcs: np.ndarray, batch: list[str], seed: int = 0, timeout: int = 7200) -> dict:
    """Harmony on a PCA embedding (cells x PCs) with the package defaults; `batch` = one label per cell.
    Returns {"embedding", "version"}. Only the embedding changes: marker values are never touched."""
    if not has("harmony", "data.table"):
        raise RuntimeError(tr("この環境では R の harmony が使えません(サーバ版のみの機能です)", "R package harmony is not available in this environment (a feature of the server version only)"))
    pcs = np.asarray(pcs, dtype=np.float64)
    if len(batch) != pcs.shape[0]:
        raise ValueError(tr("バッチのラベルの数がイベント数と合いません", "The number of batch labels does not match the number of events"))
    if len(set(batch)) < 2:
        raise ValueError(tr("Harmony にはバッチが 2 つ以上必要です", "Harmony needs at least 2 batches"))
    levels = {b: f"b{i + 1}" for i, b in enumerate(sorted(set(batch)))}
    with tempfile.TemporaryDirectory(prefix="cytowb_r_") as tmp:
        src, lab, dst = Path(tmp) / "pcs.csv", Path(tmp) / "batch.txt", Path(tmp) / "out.csv"
        np.savetxt(src, pcs, delimiter=",", fmt="%.9g")
        lab.write_text("\n".join(levels[b] for b in batch) + "\n")
        r = subprocess.run([rscript(), "--vanilla", str(SCRIPTS / "harmony.R"), str(src), str(lab), str(dst), str(int(seed))],
                           capture_output=True, text=True, timeout=timeout, env=_env(), cwd=tmp)
        if r.returncode != 0 or not dst.exists():
            raise _fail("Harmony", r)
        out = np.loadtxt(dst, delimiter=",", ndmin=2)
        version = Path(str(dst) + ".summary").read_text().split("\t", 1)[1].strip()
    if out.shape != pcs.shape:
        raise RuntimeError(tr("Harmony の出力が入力と合いません", "The Harmony output does not match the input"))
    return {"embedding": out, "version": version}
