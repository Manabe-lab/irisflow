"""Statistics table: one row per sample, columns per population (count, % of parent, chosen statistics).

Populations are matched across samples by gate lineage, so a group-applied gate tree lines up
even when the gate was renamed or edited individually in one sample.
"""

from __future__ import annotations

import io

import numpy as np
import pandas as pd

from .engine import Engine, Sample
from .lang import tr

# Column titles are written in the language of the request. Nothing refers to a column by its title afterwards
# (formulas use the position, c1, c2, ...; a workspace stores statistics and lineages, not titles).
STAT_LABELS = {
    "median": "中央値", "mean": "平均", "geomean": "幾何平均", "mode": "最頻値",
    "sd": "SD", "cv": "CV(%)", "robust_cv": "ロバストCV(%)", "mad": "MAD", "rsd": "rSD", "rcv": "rCV(%)",
}
STAT_LABELS_EN = {
    "median": "Median", "mean": "Mean", "geomean": "Geometric mean", "mode": "Mode",
    "sd": "SD", "cv": "CV (%)", "robust_cv": "Robust CV (%)", "mad": "MAD", "rsd": "rSD", "rcv": "rCV (%)",
}
FREE_LABELS = {"count": "件数", "freq_parent": "親比(%)", "freq_grandparent": "祖父母比(%)", "freq_total": "全体比(%)"}
FREE_LABELS_EN = {"count": "Count", "freq_parent": "% of parent", "freq_grandparent": "% of grandparent", "freq_total": "% of total"}


def stat_label(stat: str) -> str:
    return tr(STAT_LABELS[stat], STAT_LABELS_EN[stat])


def _percentile(p) -> str:
    return tr(f"{p:g} パーセンタイル", f"{p:g}th percentile") if p is not None else tr("パーセンタイル", "Percentile")


def free_label(stat: str) -> str | None:
    return tr(FREE_LABELS[stat], FREE_LABELS_EN[stat]) if stat in FREE_LABELS else None


def _abs_count(ref: str) -> str:
    return tr(f"絶対数(ビーズ {ref})", f"Absolute count (beads {ref})")


def _stain_index(channel: str, ref: str) -> str:
    return f"{channel} | Stain Index (" + tr(f"陰性 {ref}", f"negative {ref}") + ")"


def _group() -> str:
    return tr("グループ", "Group")


def _sample() -> str:
    return tr("サンプル", "Sample")


def _total() -> str:
    return tr("全イベント数", "Total events")


def _freq_of(ref: str) -> str:
    return tr(f"{ref} に対する割合(%)", f"% of {ref}")


def fixed_titles() -> set[str]:
    """The columns that are not statistics of a population."""
    return {_group(), _sample(), _total()}


def _ordered(sample: Sample) -> list:
    out, stack = [], list(reversed(sample.children(None)))
    while stack:
        g = stack.pop()
        out.append(g)
        stack.extend(reversed(sample.children(g.id)))
    return out


def _path(sample: Sample, gate) -> str:
    names = [gate.name]
    while gate.parent_id is not None:
        gate = sample.gates[gate.parent_id]
        names.append(gate.name)
    return "/".join(reversed(names))


def build(engine: Engine, stats: list[str] | None = None, channels: list[str] | None = None,
          group: str | None = None, keywords: list[str] | None = None,
          populations: list[str] | None = None, formulas: list[dict] | None = None, control: str | None = None) -> pd.DataFrame:
    """`populations`: lineage ids to include, in that order (None = every population, tree order).
    `formulas`: [{"name", "expr"}] appended as columns; see add_formulas. `control`: id of the control sample,
    whose values the formulas may refer to."""
    stats = [s for s in (stats or []) if s in STAT_LABELS]
    channels = channels or []
    samples = engine.members(group)  # None or "All Samples": every sample
    # population columns: lineages in order of first appearance, labelled by the path in the first sample that has them
    columns: dict[str, str] = {}
    # statistics attached to each population (tree nodes): (stat, channel, reference lineage, column title).
    # Count and frequency of parent nodes add nothing: every population has those two columns anyway.
    nodes: dict[str, list[tuple]] = {}
    for s in samples:
        for g in _ordered(s):
            columns.setdefault(g.lineage_id, _path(s, g))
            have = nodes.setdefault(g.lineage_id, [])
            for n in g.stat_nodes:
                if n.stat in ("count", "freq_parent") or any(h[:4] == (n.stat, n.channel, n.of, n.amount) for h in have):
                    continue
                if n.stat == "freq_of":
                    ref = next((a.name for a in engine._ancestors(s, g) if a.lineage_id == n.of), "?")
                    title = _freq_of(ref)
                elif n.stat == "abs_count":
                    title = _abs_count(next((o.name for o in s.gates.values() if o.lineage_id == n.of), "?"))
                elif n.stat == "stain_index":
                    title = _stain_index(n.channel, next((o.name for o in s.gates.values() if o.lineage_id == n.of), "?"))
                elif n.stat == "percentile":
                    title = f"{n.channel} | {_percentile(n.amount)}"
                else:
                    title = (free_label(n.stat) if n.stat in ("freq_grandparent", "freq_total") else None) or f"{n.channel} | {stat_label(n.stat)}"
                have.append((n.stat, n.channel, n.of, n.amount, title))
    if populations:
        columns = {lin: columns[lin] for lin in populations if lin in columns}
    count, parent = free_label("count"), free_label("freq_parent")
    rows = []
    for s in samples:
        row: dict = {_group(): group if group and group in s.groups else s.group, _sample(): s.name}
        for k in keywords or []:
            row[k] = s.keywords.get(k)
        row[_total()] = s.data.n_events
        by_lineage = {g.lineage_id: g for g in s.gates.values()}
        have = {c["name"] for c in engine.channels(s)}
        for lineage, label in columns.items():
            g = by_lineage.get(lineage)
            if g is None:
                row[f"{label} | {count}"] = None
                row[f"{label} | {parent}"] = None
            else:
                d = engine.describe_gate(s, g)
                row[f"{label} | {count}"] = d["count"]
                row[f"{label} | {parent}"] = d["pct_parent"]
            if nodes[lineage]:
                d = engine.describe_gate(s, g) if g is not None else {"stat_values": []}
                got = {(v["stat"], v["channel"], v["of"], v["amount"]): v["value"] for v in d["stat_values"]}
                for st, c, of, amount, title in nodes[lineage]:
                    if not (st in stats and c in channels):  # avoid a duplicate of a column requested below
                        row[f"{label} | {title}"] = got.get((st, c, of, amount))
            if stats and channels:
                use = [c for c in channels if c in have]
                values = {r["channel"]: r for r in engine.stats(s.id, g.id, use)} if g is not None and use else {}
                for c in channels:
                    for st in stats:
                        row[f"{label} | {c} | {stat_label(st)}"] = values.get(c, {}).get(st)
        rows.append(row)
    at = _control_row(samples, control)
    df = add_formulas(pd.DataFrame(rows), formulas or [], at)
    df.attrs["control"] = at
    return df


def _control_row(samples: list, control: str | None) -> int | None:
    """Row of the control sample in a table of these samples; None when there is none or it is not among them."""
    return next((i for i, s in enumerate(samples) if s.id == control), None) if control else None



def build_list(engine: Engine, cols: list[dict], group: str | None = None, keywords: list[str] | None = None,
               formulas: list[dict] | None = None, control: str | None = None) -> pd.DataFrame:
    """FlowJo's Table Editor: every entry of `cols` (a population and one statistic) becomes a column, every sample
    of the group a row. An entry is {"lineage" (None = all events), "stat", "channel", "of", "name", "heat"}; `name`
    replaces the default column title. The values are those of the statistic nodes (engine.stat_node_value).
    The titles of the columns marked for the heat map are left in df.attrs["heat"]."""
    from . import calibration
    from .engine import CHANNEL_FREE_STATS, PAIR_STATS, StatNode

    samples = engine.members(group)
    titles: list[str] = []
    # columns converted with a bead calibration (MESF, ABC): the column has to be the statistic the line was made with
    lines: dict[str, tuple[dict, dict]] = {}
    for c in cols:
        if c.get("calib") and c["calib"] not in lines:
            cal = calibration.find(engine, c["calib"])
            lines[c["calib"]] = (cal, calibration.fit(engine, cal))
        if c.get("calib"):
            cal = lines[c["calib"]][0]
            if c["stat"] != cal.get("stat") or (c.get("channel") or "") != cal.get("channel"):
                raise ValueError(tr(f"検量線「{cal.get('name')}」は {cal.get('channel')} の{stat_label(cal.get('stat'))}で作られています。同じパラメータ・同じ統計量の列にだけ使えます",
                                    f"Calibration \"{cal.get('name')}\" was made with the {stat_label(cal.get('stat'))} of {cal.get('channel')}. It applies only to columns of the same parameter and statistic"))
    for c in cols:
        title = str(c.get("name") or "").strip()
        if not title:
            path, ref = tr("すべてのイベント", "All events"), "?"
            for s in samples:
                g = next((o for o in s.gates.values() if o.lineage_id == c.get("lineage")), None)
                if g is not None:
                    path = _path(s, g)
                    ref = next((a.name for a in (s.gates.values() if c["stat"] in PAIR_STATS else engine._ancestors(s, g)) if a.lineage_id == c.get("of")), "?")
                    break
            st = c["stat"]
            what = _abs_count(ref) if st == "abs_count" else _stain_index(c.get("channel", ""), ref) if st == "stain_index" else _freq_of(ref) if st == "freq_of" else f"{c.get('channel', '')} | {_percentile(c.get('amount'))}" if st == "percentile" else free_label(st) or f"{c.get('channel', '')} | {stat_label(st)}"
            title = f"{path} | {what}" + (f" → {lines[c['calib']][0].get('unit') or 'MESF'}" if c.get("calib") else "")
        base, n = title, 1
        while title in titles or title in (_group(), _sample()) or title in (keywords or []):
            n += 1
            title = f"{base} ({n})"
        titles.append(title)
    count, parent = free_label("count"), free_label("freq_parent")
    rows = []
    for s in samples:
        row: dict = {_group(): group if group and group in s.groups else s.group, _sample(): s.name}
        for k in keywords or []:
            row[k] = s.keywords.get(k)
        by_lineage = {g.lineage_id: g for g in s.gates.values()}
        for c, title in zip(cols, titles):
            node = StatNode(stat=c["stat"], channel=c.get("channel") or "", of=c.get("of"), amount=c.get("amount"))
            if c.get("lineage") is None:  # all events: the count, or a statistic of a parameter
                if node.stat == "count":
                    row[title] = float(s.data.n_events)
                elif node.stat == "percentile":
                    row[title] = engine.percentile(s, None, node.channel, node.amount)
                elif node.stat not in CHANNEL_FREE_STATS and engine.has_channel(s, node.channel):
                    row[title] = engine.stats(s.id, None, [node.channel])[0][node.stat]
                else:
                    row[title] = None
            else:
                g = by_lineage.get(c["lineage"])
                row[title] = engine.stat_node_value(s, g, node) if g is not None else None
            if c.get("calib"):
                row[title] = calibration.convert(lines[c["calib"]][1], row[title])
        rows.append(row)
    at = _control_row(samples, control)
    df = add_formulas(pd.DataFrame(rows, columns=[_group(), _sample(), *(keywords or []), *titles]), formulas or [], at)
    df.attrs["control"] = at
    df.attrs["heat"] = [t for c, t in zip(cols, titles) if c.get("heat")]
    df.attrs["titles"] = titles
    # the span of the beads, in the converted unit: values outside it are extrapolated
    df.attrs["calib"] = {t: {"name": lines[c["calib"]][0].get("name"), "unit": lines[c["calib"]][0].get("unit"),
                             "lo": lines[c["calib"]][1]["value_lo"], "hi": lines[c["calib"]][1]["value_hi"]} for c, t in zip(cols, titles) if c.get("calib")}
    return df


def add_clusters(engine: Engine, df: pd.DataFrame, specs: list[dict], group: str | None = None) -> pd.DataFrame:
    """Columns from cluster parameters (FlowSOM, Leiden, ...): for every cluster number found in the samples of the
    group, its events within a population (`lineage`; None = all events) as a count and / or as a share of that
    population's events (%). The clusters carry their names (derive.cluster_names). A sample without the parameter
    or the population gets empty cells. `specs`: [{"cluster", "lineage", "count", "pct"}]."""
    from . import derive

    samples = engine.members(group)
    extra: dict[str, list] = {}
    for spec in specs:
        cluster, lineage = spec["cluster"], spec.get("lineage")
        per, path = [], tr("すべてのイベント", "All events")
        for s in samples:
            g = next((o for o in s.gates.values() if o.lineage_id == lineage), None) if lineage else None
            if not engine.has_channel(s, cluster) or (lineage and g is None):
                per.append(None)
                continue
            if g is not None:
                path = _path(s, g)
            ids = np.rint(np.asarray(engine.values(s, cluster), dtype=np.float64)).astype(np.int64)
            m = engine.mask(s, g.id) if g is not None else None
            if m is not None:
                ids = ids[np.asarray(m, dtype=bool)]
            numbers, counts = np.unique(ids[ids >= 1], return_counts=True)
            per.append((int(ids.size), dict(zip(numbers.tolist(), counts.tolist())), derive.cluster_names(s, cluster)))
        numbers = sorted({n for p in per if p for n in p[1]})
        if len(numbers) > 200:
            raise ValueError(tr(f"{cluster} は値の種類が多すぎます", f"{cluster} has too many distinct values"))
        for n in numbers:
            name = next((p[2][n] for p in per if p and n in p[2]), None)
            label = f"{path} | {cluster} {n}" + (f" {name}" if name else "")
            if spec.get("count"):
                extra[f"{label} | {free_label('count')}"] = [None if p is None else int(p[1].get(n, 0)) for p in per]
            if spec.get("pct", True):
                extra[f"{label} | %"] = [None if p is None or not p[0] else 100.0 * p[1].get(n, 0) / p[0] for p in per]
    for title, values in extra.items():
        if title not in df.columns:
            df[title] = values[:len(df)]
    return df


def column_sd(df: pd.DataFrame, title: str) -> dict | None:
    """Mean and sample standard deviation (pandas: n - 1 in the denominator) of a column, for marking values more
    than 1 or 2 SD from the mean; None when fewer than two numbers or no spread."""
    v = pd.to_numeric(df[title], errors="coerce").dropna()
    if len(v) < 2:
        return None
    sd = float(v.std())
    return {"kind": "sd", "mean": float(v.mean()), "sd": sd} if sd > 0 else None


def add_formulas(df: pd.DataFrame, formulas: list[dict], control: int | None = None) -> pd.DataFrame:
    """Append computed columns. An expression refers to existing columns as c1, c2, ... (1-based position,
    earlier formulas included) and may use + - * / ** and parentheses, e.g. "c6 / c4 * 100".
    k1, k2, ... are the same columns in the row of the control sample (`control`: its row; FlowJo: Define as
    Control), one number for the whole column, e.g. "c6 / k6" = the value relative to the control.
    Evaluated by pandas.eval, which accepts arithmetic expressions only (no attribute access or calls
    other than its math functions)."""
    import re

    for f in formulas:
        name, expr = str(f.get("name", "")).strip(), str(f.get("expr", "")).strip()
        if not name or not expr:
            continue
        if name in df.columns:
            raise ValueError(tr(f"列名が重複しています: {name}", f"Duplicate column name: {name}"))
        if not re.fullmatch(r"[0-9ck+\-*/(). ]+", expr):
            raise ValueError(tr(f"数式に使えない文字があります: {expr}", f"The formula contains characters that cannot be used: {expr}"))
        if control is None and re.search(r"k\d", expr):
            raise ValueError(tr(f"数式「{name}」の k1, k2, … は対照のサンプルの値です。対照のサンプルを、表に出ているサンプルから選んでください",
                                f"k1, k2, … in the formula \"{name}\" are the values of the control sample. Choose the control sample among the samples of the table"))
        cols = {f"c{i + 1}": pd.to_numeric(df.iloc[:, i], errors="coerce") for i in range(df.shape[1])}
        if control is not None and control < len(df):
            cols.update({f"k{i + 1}": float(cols[f"c{i + 1}"].iloc[control]) for i in range(df.shape[1])})
        try:
            df[name] = pd.eval(expr, local_dict=cols, global_dict={}) if len(df) else pd.Series(dtype=float)
        except Exception as e:  # pandas raises several types for malformed input
            raise ValueError(tr(f"数式を計算できません({name}): {e}", f"Cannot evaluate the formula ({name}): {e}")) from e
    return df


SUMMARY = ("mean", "sd", "cv", "median", "min", "max")
SUMMARY_LABELS = {"mean": ("平均", "Mean"), "sd": ("SD", "SD"), "cv": ("CV(%)", "CV (%)"), "median": ("中央値", "Median"),
                  "min": ("最小", "Min"), "max": ("最大", "Max")}


def summary_rows(df: pd.DataFrame, kinds: list[str], skip: set[str] | None = None) -> list[tuple[str, list]]:
    """Rows summarising the columns of a table over its samples (FlowJo: the Mean and SD rows under a table):
    (label, one value per column; None where the column is not numeric or has no numbers). Computed by pandas on
    the numbers of each column (empty cells left out): mean, sample standard deviation (n - 1 in the denominator,
    as for the SD marking; None with fewer than two numbers), CV = 100 * SD / mean, median, minimum, maximum."""
    skip = {_group(), _sample(), *(skip or ())}
    numeric = {t: pd.to_numeric(df[t], errors="coerce").dropna() for t in df.columns if t not in skip}
    out = []
    for kind in [k for k in SUMMARY if k in kinds]:
        values: list = []
        for t in df.columns:
            v = numeric.get(t)
            if v is None or not len(v):
                values.append(None)
                continue
            sd = float(v.std()) if len(v) > 1 else None
            mean = float(v.mean())
            got = {"mean": mean, "sd": sd, "cv": 100.0 * sd / mean if sd is not None and mean != 0 else None,
                   "median": float(v.median()), "min": float(v.min()), "max": float(v.max())}[kind]
            values.append(got if got is None or np.isfinite(got) else None)
        out.append((tr(*SUMMARY_LABELS[kind]), values))
    return out


def with_summary(df: pd.DataFrame, kinds: list[str], skip: set[str] | None = None) -> pd.DataFrame:
    """The table with its summary rows appended (for the files); the label of a row goes in the sample column."""
    rows = summary_rows(df, kinds, skip) if _sample() in df.columns else []
    if not rows:
        return df
    at = list(df.columns).index(_sample())
    tail = pd.DataFrame([[label if j == at else v for j, v in enumerate(values)] for label, values in rows], columns=df.columns)
    return pd.concat([df.astype(object), tail.astype(object)], ignore_index=True)


# parameter classes left out of the compact CSV: pulse shape (-H / -W / -T of each detector), raw spectral
# detectors and instrument bookkeeping columns. Downstream tools such as SCALA drop these by name anyway.
COMPACT_SKIP = ("pulse", "detector", "other")


def membership_columns(engine: Engine, sample: Sample, taken: list[str]) -> list[tuple[str, np.ndarray]]:
    """One column per population of the sample, in tree order: (title, True where the event is in the population),
    over all events. The title is the name of the population, or its path when the name occurs twice or is the
    name of a parameter (`taken`); always unique."""
    gates = _ordered(sample)
    names = [g.name for g in gates]
    used, out = set(taken), []
    for g in gates:
        title = g.name if names.count(g.name) == 1 and g.name not in used else _path(sample, g)
        base, n = title, 1
        while title in used:
            n += 1
            title = f"{base} ({n})"
        used.add(title)
        out.append((title, np.asarray(engine.mask(sample, g.id), dtype=bool)))
    return out


def export_population(engine: Engine, sample_id: str, gate_id: str | None, fmt: str, compact: bool = False,
                      membership: bool = False) -> bytes:
    """Events of one population as a file.

    fcs: the values as stored in the source file (uncompensated), written by FlowIO, with the
         acquisition $SPILLOVER carried over, so the file behaves like the original when re-opened.
    csv: the linear values the app works with (compensated where compensation is enabled), one column per
         parameter named by $PnN, no row index: the layout of a FlowJo "channel values" CSV export, which is
         what SCALA's cytometry import reads. `compact` leaves out the COMPACT_SKIP parameter classes.
    `membership`: one more column (FCS: parameter) for every population of the sample, 1 where the event is in it
    and 0 where not (membership_columns), so that the populations can be told apart in R or Python.
    """
    import flowio
    import numpy as np

    sample = engine.samples[sample_id]
    m = engine.mask(sample, gate_id)
    names = [c.name for c in sample.data.channels]
    if fmt == "fcs":
        ev = np.asarray(sample.data.events, dtype=np.float32).T
        labels = [c.label for c in sample.data.channels]
        if membership:
            extra = membership_columns(engine, sample, names)
            if extra:
                ev = np.hstack([ev, np.column_stack([v for _, v in extra]).astype(np.float32)])
                names = names + [t.replace(",", "_") for t, _ in extra]  # a comma would break the keywords that list parameters
                labels = labels + [""] * len(extra)
        if m is not None:
            ev = ev[m]
        meta = None
        if sample.data.spill:
            sp = sample.data.spill
            items = [str(len(sp["detectors"])), *sp["detectors"], *(repr(float(v)) for row in sp["matrix"] for v in row)]
            meta = {"SPILLOVER": ",".join(items)}
        buf = io.BytesIO()
        flowio.create_fcs(buf, ev.flatten(), names, opt_channel_names=labels, metadata_dict=meta)
        return buf.getvalue()
    import csv

    cols = {}
    for c in engine.channels(sample):  # includes the recomputed (OLS) channels when unmixing is enabled
        if compact and c["kind"] in COMPACT_SKIP:
            continue
        v = np.asarray(engine.values(sample, c["name"]))
        cols[c["name"]] = v if m is None else v[m]
    if membership:
        for title, v in membership_columns(engine, sample, list(cols)):
            cols[title] = (v if m is None else v[m]).astype(np.int8)
    # %.9g reproduces float32 values exactly; header quoted as FlowJo writes it
    return pd.DataFrame(cols).to_csv(index=False, float_format="%.9g", quoting=csv.QUOTE_NONNUMERIC).encode("utf-8")


def to_csv(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8-sig")  # BOM so Excel opens Japanese headers correctly


def to_text(df: pd.DataFrame) -> bytes:
    """Tab-separated text (FlowJo: "To File", Text)."""
    return df.to_csv(index=False, sep="\t").encode("utf-8-sig")


def to_xlsx(df: pd.DataFrame, parts: list[tuple[str, list[int]]] | None = None, finish=None) -> bytes:
    """`parts`: (title, row positions) - one sheet for each instead of a single sheet. `finish`: applied to the
    rows of every sheet before it is written (the summary rows)."""
    finish = finish or (lambda d: d)
    import re

    buf = io.BytesIO()
    with pd.ExcelWriter(buf) as xw:
        if not parts:
            finish(df).to_excel(xw, index=False, sheet_name="statistics")
        used: set[str] = set()
        for title, rows in parts or []:
            name = re.sub(r"[\[\]:*?/\\]", "_", title)[:31] or "sheet"  # Excel: 31 characters, none of [ ] : * ? / \
            base, n = name, 1
            while name.lower() in used:
                n += 1
                name = f"{base[:28]}_{n}"
            used.add(name.lower())
            finish(df.iloc[rows]).to_excel(xw, index=False, sheet_name=name)
    return buf.getvalue()


def bundle_pages(pages: list[tuple[str, str]], fmt: str) -> bytes:
    """Pages rendered by the layout editor (title, PNG data URL) -> one PDF (Pillow) or PPTX (python-pptx).
    The images are raster; one page or slide per image."""
    import base64

    from PIL import Image

    if not pages:
        raise ValueError("no pages")
    images = []
    for _, url in pages:
        head, _, b64 = url.partition(",")
        if not head.startswith("data:image/png"):
            raise ValueError("pages must be PNG data URLs")
        try:
            img = Image.open(io.BytesIO(base64.b64decode(b64)))
            img.load()
        except Exception as e:
            raise ValueError(f"invalid image: {e}") from e
        images.append(img)
    buf = io.BytesIO()
    if fmt == "pdf":
        rgb = [im.convert("RGB") for im in images]
        rgb[0].save(buf, format="PDF", save_all=True, append_images=rgb[1:], resolution=150.0)
        return buf.getvalue()
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    for (title, _), im in zip(pages, images):
        slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
        box_w, box_h = prs.slide_width - Inches(0.6), prs.slide_height - Inches(0.6)
        scale = min(box_w / im.width, box_h / im.height)
        w, h = int(im.width * scale), int(im.height * scale)
        png = io.BytesIO()
        im.save(png, format="PNG")
        png.seek(0)
        pic = slide.shapes.add_picture(png, int((prs.slide_width - w) / 2), int((prs.slide_height - h) / 2), w, h)
        pic.name = title
    prs.save(buf)
    return buf.getvalue()


def matrix_to_csv(detectors: list[str], matrix: list[list[float]]) -> str:
    """Spillover matrix as CSV: header and first column = detector names, values as fractions (diagonal 1)."""
    return pd.DataFrame(matrix, index=detectors, columns=detectors).to_csv(float_format="%.9g")


def matrix_from_csv(text: str, detectors: list[str]) -> list[list[float]]:
    """Read a matrix written by `matrix_to_csv` (or the same layout in percent) for these detectors.
    Rows and columns are matched by name, so the order in the file does not matter."""
    try:
        df = pd.read_csv(io.StringIO(text), index_col=0)
    except Exception as e:  # noqa: BLE001 - any parse failure is reported the same way
        raise ValueError(f"could not read the matrix file: {e}") from None
    df.index = df.index.map(lambda v: str(v).strip())
    df.columns = df.columns.map(lambda v: str(v).strip())
    lacking = [d for d in detectors if d not in df.index or d not in df.columns]
    if lacking:
        raise ValueError(f"matrix file lacks detectors: {', '.join(lacking)}")
    m = df.loc[detectors, detectors].apply(pd.to_numeric, errors="coerce").to_numpy(dtype=float)
    if not np.all(np.isfinite(m)):
        raise ValueError("matrix file has non-numeric cells")
    diag = np.diag(m)
    if np.allclose(diag, 100.0):
        m = m / 100.0
    elif not np.allclose(diag, 1.0):
        raise ValueError("matrix diagonal must be 1 (fractions) or 100 (percent)")
    return m.tolist()
