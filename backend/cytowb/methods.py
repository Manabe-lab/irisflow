"""A draft of the Methods paragraph for the analysis in the workspace.

Only what the workspace records is written: the version of the app and of the libraries that did the work, how the
samples are compensated, the axis transforms of the parameters the gates use, the gating tree of one sample, the
definitions of the statistics in use, and the conditions of the dimension reductions and clusterings (kept with the
samples by derive.note_run). Nothing is computed here, and no references are added: the text is a draft to edit.
"""

from __future__ import annotations

import numpy as np

from . import __version__
from .engine import Engine, Sample, base_channel

LIBS = ["FlowIO", "FlowUtils", "FlowKit", "numpy", "scipy", "pandas"]
RUN_NAME = {"umap": "UMAP", "tsne": "t-SNE", "optsne": "opt-SNE", "pacmap": "PaCMAP", "embedsom": "EmbedSOM", "flowsom": "FlowSOM",
            "phenograph": "PhenoGraph", "leiden": "Leiden", "flowmeans": "flowMeans", "spade": "SPADE"}
GATE_KIND = {"rect": ("四角形", "rectangle"), "polygon": ("多角形", "polygon"), "ellipse": ("楕円", "ellipse"), "range": ("範囲", "interval"),
             "quad": ("四分割", "quadrant"), "bool": ("組み合わせ", "Boolean")}
# the definitions as the engine computes them (Engine.stats, Engine.stat_node_value, Engine.percentile)
STAT_TEXT = {
    "median": ("中央値", "the median"),
    "mean": ("算術平均", "the arithmetic mean"),
    "geomean": ("幾何平均(対数様の軸では、軸の変換後の値の平均を線形値に戻したもの = FlowJo の定義。線形の軸では scipy.stats.gmean)",
                "the geometric mean (on a log-like axis the mean of the axis-transformed values mapped back to the linear scale, as FlowJo defines it; on a linear axis scipy.stats.gmean)"),
    "mode": ("最頻値(表示中の軸を 256 等分したヒストグラムで最も高い区間の中心)", "the mode (the centre of the fullest of 256 equal bins of the displayed axis)"),
    "sd": ("標準偏差(n − 1 で割る)", "the standard deviation (n − 1 in the denominator)"),
    "cv": ("CV = 100 × SD ÷ 平均", "the CV = 100 × SD / mean"),
    "robust_cv": ("ロバスト CV = 100 × ½ ×(84.13 パーセンタイル − 15.87 パーセンタイル)÷ 中央値(FlowJo の定義)",
                  "the robust CV = 100 × ½ × (84.13th − 15.87th percentile) / median (FlowJo's definition)"),
    "mad": ("中央絶対偏差 MAD(scipy.stats.median_abs_deviation)", "the median absolute deviation, MAD (scipy.stats.median_abs_deviation)"),
    "rsd": ("ロバスト SD = MAD × 1.4826(FACSDiva の定義)", "the robust SD = MAD × 1.4826 (FACSDiva's definition)"),
    "rcv": ("ロバスト CV(rCV)= 100 × rSD ÷ 中央値(FACSDiva の定義)", "the robust CV (rCV) = 100 × rSD / median (FACSDiva's definition)"),
    "percentile": ("パーセンタイル(numpy.percentile、線形補間)", "percentiles (numpy.percentile, linear interpolation)"),
    "stain_index": ("Stain Index =(陽性の集団の中央値 − 陰性の集団の中央値)÷(2 × 陰性の集団の rSD)",
                    "the Stain Index = (median of the positive population − median of the negative population) / (2 × rSD of the negative population)"),
    "abs_count": ("絶対数 = 集団のイベント数 ÷ ビーズの集団のイベント数 × 加えたビーズの数(または濃度)",
                  "absolute counts = events of the population / events of the bead population × number (or concentration) of beads added"),
}
ORDER = list(STAT_TEXT)


def _num(v) -> str:
    return f"{v:g}" if isinstance(v, (int, float)) and not isinstance(v, bool) else str(v)


def _versions() -> list[str]:
    from importlib import metadata

    out = []
    for name in LIBS:
        try:
            out.append(f"{name} {metadata.version(name)}")
        except metadata.PackageNotFoundError:
            pass
    return out


def _transform(spec, en: bool) -> str:
    if spec.kind == "linear":
        return f"linear ({_num(spec.lo)} – {_num(spec.t)})" if en else f"線形({_num(spec.lo)} 〜 {_num(spec.t)})"
    if spec.kind == "log":
        return f"log (T = {_num(spec.t)}, M = {_num(spec.m)} decades)" if en else f"対数(T = {_num(spec.t)}、M = {_num(spec.m)} 桁)"
    if spec.kind == "biex":
        return (f"FlowJo-type biexponential (width basis {_num(spec.width)}, positive decades {_num(round(spec.pos, 2))}, extra negative decades {_num(spec.neg)}, top of scale {_num(spec.t)})" if en
                else f"FlowJo 型のバイエクスポネンシャル(Width Basis {_num(spec.width)}、正の桁数 {_num(round(spec.pos, 2))}、負の追加桁数 {_num(spec.neg)}、軸の上端 {_num(spec.t)})")
    if spec.kind == "logicle":
        return f"logicle (T = {_num(spec.t)}, W = {_num(spec.w)}, M = {_num(spec.m)}, A = {_num(spec.a)})"
    return f"arcsinh (T = {_num(spec.t)}, M = {_num(spec.m)}, A = {_num(spec.a)})"


def _name(sample: Sample, channel: str | None) -> str:
    base = base_channel(channel) or ""
    label = next((c.label for c in sample.data.channels if c.name == base), "")
    return f"{label} ({base})" if label and label != base else base


def _compensation(engine: Engine, samples: list[Sample], en: bool) -> list[str]:
    kinds = {"file": 0, "other": 0, "off": 0, "none": 0, "unmixed": 0}
    for s in samples:
        if s.comp is None:
            kinds["unmixed" if s.data.spectral else "none"] += 1
        elif not s.comp_enabled:
            kinds["off"] += 1
        else:
            spill = s.data.spill
            same = bool(spill) and list(spill["detectors"]) == list(s.comp["detectors"]) and np.allclose(
                np.asarray(spill["matrix"], dtype=float), np.asarray(s.comp["matrix"], dtype=float), rtol=0, atol=1e-9)
            kinds["file" if same else "other"] += 1
    n = lambda k: (f"{kinds[k]} sample{'s' if kinds[k] != 1 else ''}" if en else f"{kinds[k]} サンプル")  # noqa: E731
    out = []
    if kinds["file"]:
        out.append(f"Fluorescence was compensated with the spillover matrix stored in the FCS file by the acquisition software ({n('file')})." if en
                   else f"蛍光補正には、取得ソフトウェアが FCS ファイルに書き込んだ補正行列($SPILLOVER)を用いた({n('file')})。")
    if kinds["other"]:
        wiz = engine.comp_wizard
        how = ((f"a matrix computed in Irisflow from {len(wiz['controls'])} single-stained controls" if en else f"単染色コントロール {len(wiz['controls'])} 本から Irisflow で計算した行列") if wiz
               else ("a matrix that differs from the one stored in the file (edited or imported in Irisflow)" if en else "ファイルのものとは異なる行列(Irisflow で編集または取り込んだもの)"))
        out.append(f"Fluorescence was compensated with {how} ({n('other')})." if en else f"蛍光補正には、{how}を用いた({n('other')})。")
    if kinds["off"]:
        out.append(f"No compensation was applied to {n('off')} (a matrix is present but switched off)." if en else f"{n('off')}では蛍光補正を適用していない(行列はあるが無効)。")
    if kinds["none"]:
        out.append(f"{n('none').capitalize()} had no compensation matrix and were analysed uncompensated." if en else f"{n('none')}には補正行列がなく、補正なしで解析した。")
    if kinds["unmixed"]:
        out.append(f"{n('unmixed').capitalize()} came from a spectral cytometer and were analysed as unmixed by the instrument software." if en
                   else f"{n('unmixed')}はスペクトル型サイトメーターのデータで、装置のソフトウェアがアンミックスした値を解析した。")
    u = engine.unmixing
    if u:
        extra = u.get("extra") or {}
        tail = ""
        if extra.get("method"):
            tail = (f"; in addition by the method \"{extra['method']}\" ({extra.get('version') or 'version not recorded'})" if en
                    else f"。加えて「{extra['method']}」の方法でも計算した({extra.get('version') or '版の記録なし'})")
        out.append(f"Spectral unmixing was recomputed in Irisflow by ordinary least squares from {len(u['detectors'])} detectors and {len(u['fluors'])} reference spectra{tail}." if en
                   else f"スペクトルのアンミックスを Irisflow で計算し直した(通常の最小二乗法、検出器 {len(u['detectors'])} 個、参照スペクトル {len(u['fluors'])} 個){tail}。")
    return out


def _gating(engine: Engine, sample: Sample, en: bool) -> list[str]:
    lines = []

    def walk(parent: str | None, depth: int) -> None:
        for g in sample.children(parent):
            kind = GATE_KIND.get(g.kind, (g.kind, g.kind))[1 if en else 0]
            if g.kind == "bool":
                names = [sample.gates[o].name for o in g.operands if o in sample.gates]
                on = f"{(g.op or '').upper()} ({', '.join(names)})"
            else:
                on = " × ".join(_name(sample, c) for c in (g.x_channel, g.y_channel) if c)
            lines.append(f"{'  ' * depth}- {g.name}: {kind}, {on}")
            walk(g.id, depth + 1)

    walk(None, 0)
    return lines


def _used_stats(engine: Engine, samples: list[Sample]) -> list[str]:
    used = {n.stat for s in samples for g in s.gates.values() for n in g.stat_nodes}
    for d in engine.table_defs or []:
        used |= set(d.get("stats") or []) if d.get("mode", "auto") == "auto" and d.get("channels") else set()
        used |= {c.get("stat") for c in d.get("cols") or []} if d.get("mode") == "list" else set()
    return [k for k in ORDER if k in used]


def _calibrations(engine: Engine, en: bool) -> list[str]:
    """The bead calibrations that columns of the statistics tables use."""
    from . import calibration

    used = {c.get("calib") for d in engine.table_defs or [] if d.get("mode") == "list" for c in d.get("cols") or []} - {"", None}
    out = []
    for c in engine.calibrations:
        if c.get("id") not in used:
            continue
        try:
            f = calibration.fit(engine, c)
        except ValueError:
            continue
        bead = engine.samples[c["sample_id"]].name
        stat = STAT_TEXT[c["stat"]][1 if en else 0].split("(")[0].split(" (")[0]
        out.append(f"- {c['name']}: {c['channel']} intensities were converted to {c['unit']} with a calibration line made from {f['n']} bead populations of {bead} "
                   f"({stat} of each population against its assigned value): log10({c['unit']}) = {f['slope']:.4g} × log10(intensity) + {f['intercept']:.4g}, "
                   f"ordinary least squares (scipy.stats.linregress), R² = {f['r2']:.4f}." if en else
                   f"- {c['name']}: {c['channel']} の蛍光強度は、{bead} のビーズ {f['n']} 集団({stat}と表示値)から作った検量線で {c['unit']} に換算した。"
                   f"log10({c['unit']}) = {f['slope']:.4g} × log10(蛍光強度) + {f['intercept']:.4g}、最小二乗法(scipy.stats.linregress)、R² = {f['r2']:.4f}。")
    return out


def _runs(samples: list[Sample], en: bool) -> list[str]:
    from . import derive

    out, seen = [], set()
    for s in samples:
        for r in derive._runs(s):
            key = (r.get("method"), tuple(r.get("channels") or []), repr(r.get("settings")), r.get("seed"), repr(r.get("prep")), r.get("population"))
            name = RUN_NAME.get(r.get("method"), str(r.get("method")))
            if r.get("applied"):
                out.append(f"- {s.name}: a saved {name} map was applied to {r.get('n', 0):,} events of {r.get('population') or 'all events'}." if en
                           else f"- {s.name}: 保存した {name} のマップを、{r.get('population') or 'すべてのイベント'} の {r.get('n', 0):,} イベントに当てはめた。")
                continue
            if key in seen or not r.get("channels"):
                continue
            seen.add(key)
            bits = []
            prep = r.get("prep") or {}
            if prep.get("rows"):
                kinds = sorted({f"{p.get('transform')}" + (f" (cofactor {_num(p['cofactor'])})" if p.get("cofactor") else "") for p in prep["rows"] if p.get("transform")})
                if kinds:
                    bits.append(("input values transformed by " if en else "入力値の変換 ") + ", ".join(kinds))
                if prep.get("scale"):
                    bits.append(("scaling " if en else "スケーリング ") + str(prep["scale"]))
                if prep.get("pca"):
                    bits.append(f"PCA ({prep['pca']} components)" if en else f"PCA({prep['pca']} 成分)")
                if prep.get("harmony"):
                    bits.append(f"Harmony by {prep['harmony']}" if en else f"Harmony({prep['harmony']} ごと)")
            settings = ", ".join(f"{k} = {_num(v)}" for k, v in (r.get("settings") or {}).items())
            if settings:
                bits.append(("settings " if en else "設定 ") + settings + ((" (number of clusters chosen automatically)" if en else "(クラスタ数は自動で決定)") if r.get("auto_k") else ""))
            if r.get("seed") is not None:
                bits.append(("seed " if en else "乱数の種 ") + str(r["seed"]))
            versions = ", ".join(f"{k} {v}" for k, v in (r.get("versions") or {}).items())
            if versions:
                bits.append(versions)
            chans = ", ".join(_name(s, c) for c in r["channels"])
            out.append((f"- {name} was computed on {r.get('n', 0):,} events of {r.get('population') or 'all events'} (sample {s.name}) from {len(r['channels'])} parameters ({chans})" if en
                        else f"- {name}: {r.get('population') or 'すべてのイベント'} の {r.get('n', 0):,} イベント(サンプル {s.name})、入力は {len(r['channels'])} パラメータ({chans})")
                       + ("; " if en else "、") + ("; " if en else "、").join(bits) + ("." if en else "。"))
    return out


def build(engine: Engine, group: str | None = None, sample_id: str | None = None, lang: str = "en") -> dict:
    """{"sections": [{"title", "text"}], "text"}: the draft for the samples of `group` (None = all). The gating
    tree is that of `sample_id` (default: the first sample that has gates)."""
    en = lang == "en"
    samples = engine.members(group)
    sections: list[tuple[str, str]] = []
    libs = ", ".join(_versions())
    sections.append(("Software" if en else "ソフトウェア",
                     (f"Flow cytometry data ({len(samples)} FCS file{'s' if len(samples) != 1 else ''}) were analysed with Irisflow {__version__} ({libs})."
                      if en else f"フローサイトメトリーのデータ(FCS ファイル {len(samples)} 個)は Irisflow {__version__} で解析した({libs})。")))
    cyts = sorted({(s.keywords.get("$CYT") or "").strip() for s in samples} - {""})
    if cyts:
        sections.append(("Acquisition" if en else "取得", ("Instrument recorded in the files ($CYT): " if en else "ファイルに記録された機種($CYT): ") + ", ".join(cyts) + ("." if en else "。")))
    comp = _compensation(engine, samples, en)
    if comp:
        sections.append(("Compensation" if en else "蛍光補正", " ".join(comp) if en else "".join(comp)))
    ref = engine.samples.get(sample_id) if sample_id else None
    ref = ref if ref is not None and ref.gates else next((s for s in samples if s.gates), None)
    used = sorted({base_channel(c) for s in samples for g in s.gates.values() for c in (g.x_channel, g.y_channel) if c})
    if used and ref is not None:
        by_spec: dict[str, list[str]] = {}
        for c in used:
            if c in engine.transforms:
                by_spec.setdefault(_transform(engine.transforms[c], en), []).append(_name(ref, c))
        lines = [f"- {spec}: {', '.join(names)}" for spec, names in by_spec.items()]
        sections.append(("Axis transforms" if en else "軸の変換",
                         ("Gates were drawn on axes with the following transforms; statistics were computed on the compensated linear values of all events of a population.\n"
                          if en else "ゲートは次の変換の軸の上で描いた。統計量は、集団の全イベントの補正後の線形値で計算した。\n") + "\n".join(lines)))
    if ref is not None:
        tree = _gating(engine, ref, en)
        sections.append(("Gating" if en else "ゲーティング",
                         (f"Gating tree of sample {ref.name} ({len(tree)} populations):\n" if en else f"サンプル {ref.name} のゲーティングの木({len(tree)} 集団):\n") + "\n".join(tree)))
    stats = _used_stats(engine, samples)
    if stats:
        sections.append(("Statistics" if en else "統計量",
                         ("Reported statistics: " if en else "用いた統計量: ") + ("; " if en else "、").join(STAT_TEXT[k][1 if en else 0] for k in stats) + ("." if en else "。")))
    cal = _calibrations(engine, en)
    if cal:
        sections.append(("Calibration to molecules per cell" if en else "分子数への換算", "\n".join(cal)))
    runs = _runs(samples, en)
    if runs:
        sections.append(("Dimension reduction and clustering" if en else "次元圧縮とクラスタリング", "\n".join(runs)))
    out = [{"title": t, "text": x} for t, x in sections]
    return {"sections": out, "text": "\n\n".join(f"{s['title']}\n{s['text']}" for s in out)}
