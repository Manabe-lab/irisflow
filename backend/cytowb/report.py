"""A report of the workspace: per sample the gating tree with counts, a plot of every gate on its parent
population, and the statistics added to the populations. PDF, PowerPoint, PNG or JPEG.

Nothing is computed here that the app does not already show: counts are Engine.count, the density of a plot is
Engine.grid / Engine.hist (the display grid of the plots), gate outlines are Engine.vertices_display, statistics are
Engine.stat_node_value. The pages are drawn with matplotlib. In a PDF the text, axes and gate outlines are vector
and the density is an image; the other formats hold one picture per page.
"""

from __future__ import annotations

import io
import zipfile

import numpy as np

from .engine import CURLY_K, RAW_SUFFIX, Engine, Gate, Sample, quad_sectors
from .lang import tr
from .plotpdf import _families
from .transforms import ticks

PAGE = (11.69, 8.27)  # A4 landscape, inches
COLS, ROWS = 4, 2  # plots per page
TREE_ROWS = 34  # lines of the gating tree per page
BINS = 128
INK, MUTED, GATE = "#1F2328", "#5B6570", "#D55E00"
STAT_LABEL = {"median": "Median", "mean": "Mean", "geomean": "Geometric mean", "mode": "Mode", "sd": "SD", "cv": "CV", "robust_cv": "Robust CV",
              "mad": "MAD", "rsd": "rSD", "rcv": "rCV", "count": "Count", "freq_parent": "Freq. of parent", "freq_grandparent": "Freq. of grandparent",
              "freq_total": "Freq. of total", "freq_of": "Freq. of", "stain_index": "Stain Index vs", "abs_count": "Absolute count, beads", "percentile": "Percentile"}
FORMATS = {"pdf": "application/pdf", "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
           "png": "image/png", "jpeg": "image/jpeg"}


def _tree(sample: Sample) -> list[tuple[Gate, int]]:
    """The populations in the order of the gating tree, with their depth."""
    out: list[tuple[Gate, int]] = []

    def walk(parent: str | None, depth: int) -> None:
        for g in sample.children(parent):
            out.append((g, depth))
            walk(g.id, depth + 1)

    walk(None, 0)
    return out


def _label(engine: Engine, sample: Sample, channel: str) -> str:
    raw = channel.endswith(RAW_SUFFIX)
    name = channel[: -len(RAW_SUFFIX)] if raw else channel
    c = next((c for c in engine.channels(sample) if c["name"] == name), None)
    return (f"{c['label']} : {name}" if c and c.get("label") else name) + (" (uncompensated)" if raw else "")


def _short(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def _number(v: float | None) -> str:
    if v is None or not np.isfinite(v):
        return "–"
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:.3g}" if abs(v) < 10 else f"{v:.1f}"


def _axis(ax, which: str, spec) -> None:
    """Tick marks of the app's axis on a 0 - 1 matplotlib axis."""
    major = [t for t in ticks(spec) if t["major"]]
    minor = [t["pos"] for t in ticks(spec) if not t["major"]]

    def text(v: float) -> str:
        if spec.kind == "linear":
            return "0" if v == 0 else f"{v / 1000:g}K" if abs(v) >= 1000 else f"{v:g}"
        if v == 0:
            return "0"
        return ("-" if v < 0 else "") + f"$10^{{{int(round(np.log10(abs(v))))}}}$"

    # labels that would run into each other are left out (the linear part of a biexponential axis is crowded)
    shown, last = [], -1.0
    for t in sorted(major, key=lambda t: t["pos"]):
        if t["pos"] - last >= 0.09:
            shown.append(t)
            last = t["pos"]
    axis = ax.xaxis if which == "x" else ax.yaxis
    axis.set_ticks([t["pos"] for t in shown])
    axis.set_ticklabels([text(t["value"]) for t in shown])
    axis.set_ticks([p for p in [*minor, *(t["pos"] for t in major if t not in shown)] if 0 <= p <= 1], minor=True)


def _outline(ax, engine: Engine, sample: Sample, gate: Gate, drawn: set) -> None:
    """The gate on a plot whose axes are the display range 0 - 1."""
    from matplotlib.patches import Ellipse, Polygon, Rectangle

    v = np.asarray(engine.vertices_display(gate), dtype=np.float64)
    style = {"fill": False, "edgecolor": GATE, "linewidth": 1.2}
    if gate.kind == "rect":
        (x0, y0), (x1, y1) = np.clip(v, -0.02, 1.02)
        ax.add_patch(Rectangle((min(x0, x1), min(y0, y1)), abs(x1 - x0), abs(y1 - y0), **style))
    elif gate.kind == "polygon":
        ax.add_patch(Polygon(v, closed=True, **style))
    elif gate.kind == "ellipse":
        c, a, b = v[0], v[1] - v[0], v[2] - v[0]
        ax.add_patch(Ellipse(c, 2 * np.hypot(*a), 2 * np.hypot(*b), angle=np.degrees(np.arctan2(a[1], a[0])), **style))
    elif gate.kind == "quad":
        if gate.link_id in drawn:
            return
        drawn.add(gate.link_id)
        line = {"color": GATE, "linewidth": 1.2}
        if gate.curly:
            (u0, v0), s = v[0], np.linspace(0, 1.1, 60)
            ax.plot([u0, u0], [-0.1, v0], **line)
            ax.plot([-0.1, u0], [v0, v0], **line)
            ax.plot(u0 + s, v0 + CURLY_K * s**2, **line)  # the arm to the right bends upwards
            ax.plot(u0 + CURLY_K * s**2, v0 + s, **line)  # the arm upwards bends to the right
        elif len(v) == 5:
            for q, poly in quad_sectors(v).items():
                ax.add_patch(Polygon(np.asarray(poly), closed=True, **style))
        else:
            ax.axvline(v[0][0], **line)
            ax.axhline(v[0][1], **line)


def _plot(ax, engine: Engine, sample: Sample, gate: Gate, drawn: set) -> None:
    """One gate on its parent population."""
    from matplotlib.colors import LogNorm

    parent = sample.gates.get(gate.parent_id) if gate.parent_id else None
    n_parent = engine.count(sample, gate.parent_id)
    ax.set_xlim(0, 1)
    ax.tick_params(labelsize=6, length=3, width=0.6, colors=INK)
    ax.tick_params(which="minor", length=1.5, width=0.4)
    for s in ax.spines.values():
        s.set_linewidth(0.7)
    _axis(ax, "x", engine.spec(gate.x_channel))
    ax.set_xlabel(_label(engine, sample, gate.x_channel), fontsize=7, color=INK, labelpad=2)
    mates = [g for g in sample.gates.values() if g.kind == "quad" and g.link_id == gate.link_id] if gate.kind == "quad" else [gate]
    if gate.kind == "range":
        h = engine.hist(sample.id, gate.x_channel, gate.parent_id, 256).astype(np.float64)
        edges = np.linspace(0, 1, 257)
        ax.fill_between(edges[:-1], h, step="post", color="#0072B2", alpha=0.55, linewidth=0)
        top = max(1.0, float(h[1:-1].max()) if h.size > 2 else 1.0)  # off-scale events pile up in the end bins
        ax.set_ylim(0, top * 1.08)
        ax.set_ylabel("Count", fontsize=7, color=INK, labelpad=2)
        x0, x1 = sorted(np.clip(np.asarray(engine.vertices_display(gate))[:, 0], -0.02, 1.02))
        ax.axvspan(x0, x1, facecolor=GATE, alpha=0.10, edgecolor=GATE, linewidth=1.2)
    else:
        grid = engine.grid(sample.id, gate.x_channel, gate.y_channel, gate.parent_id, BINS).astype(np.float64)
        if grid.max() > 0:
            ax.imshow(np.ma.masked_less_equal(grid, 0), origin="lower", extent=(0, 1, 0, 1), aspect="auto", cmap="turbo",
                      norm=LogNorm(vmin=1, vmax=max(2.0, grid.max())), interpolation="nearest")
        ax.set_ylim(0, 1)
        _axis(ax, "y", engine.spec(gate.y_channel))
        ax.set_ylabel(_label(engine, sample, gate.y_channel), fontsize=7, color=INK, labelpad=2)
        _outline(ax, engine, sample, gate, drawn)
    # the four populations of a quadrant share the plot: Q1 upper left, Q2 upper right, Q3 lower right, Q4 lower left
    share = "  ·  ".join((f"Q{g.quadrant} " if len(mates) > 1 else "") + (f"{100 * engine.count(sample, g.id) / n_parent:.1f}%" if n_parent else "–")
                         for g in sorted(mates, key=lambda g: g.quadrant or 0))
    title = gate.name if len(mates) == 1 else "Quadrants"
    ax.set_title(_short(f"{_short(parent.name, 22) if parent else 'All events'} › {title}", 50), fontsize=7.5, color=INK, pad=14, loc="left")
    ax.text(0, 1.015, f"{share}   (parent {n_parent:,})", transform=ax.transAxes, fontsize=6, color=MUTED, va="bottom", ha="left", clip_on=False)


def _pages(engine: Engine, sample: Sample, tree: bool, plots: bool, stats: bool):
    """The figures of one sample."""
    from matplotlib.figure import Figure

    nodes = _tree(sample)
    total = sample.data.n_events
    head = f"{sample.name}   ·   {total:,} events" + (f"   ·   {sample.group}" if sample.group else "")
    comp = "compensation: " + ("on" if sample.comp is not None and sample.comp_enabled else "off" if sample.comp is not None else "none")

    def page(subtitle: str) -> Figure:
        fig = Figure(figsize=PAGE, dpi=150)
        fig.text(0.04, 0.955, head, fontsize=12, color=INK, weight="bold", va="center")
        fig.text(0.96, 0.955, f"{subtitle}   ·   {comp}", fontsize=8, color=MUTED, va="center", ha="right")
        fig.add_artist(__import__("matplotlib.lines", fromlist=["Line2D"]).Line2D([0.04, 0.96], [0.93, 0.93], color="#C9CED4", linewidth=0.6))
        return fig

    if tree:
        rows = [("All events", 0, total, None, 100.0)]
        for g, depth in nodes:
            n, np_ = engine.count(sample, g.id), engine.count(sample, g.parent_id)
            rows.append((g.name, depth + 1, n, 100 * n / np_ if np_ else None, 100 * n / total if total else None))
        values = []
        if stats:
            for g, _ in nodes:
                for node in g.stat_nodes:
                    if node.stat in ("count", "freq_parent", "freq_total"):
                        continue  # already in the tree
                    of = next((a.name for a in (sample.gates.values() if node.stat in ("stain_index", "abs_count") else engine._ancestors(sample, g)) if a.lineage_id == node.of), "") if node.stat in ("freq_of", "stain_index", "abs_count") else ""
                    v = engine.stat_node_value(sample, g, node)
                    unit = "%" if node.stat.startswith("freq") or node.stat in ("cv", "robust_cv", "rcv") else ""
                    values.append((g.name, f"{node.amount:g}th percentile" if node.stat == "percentile" and node.amount is not None else f"{STAT_LABEL[node.stat]} {of}".strip(), _label(engine, sample, node.channel) if node.channel else "", _number(v) + (unit if v is not None else "")))
        blocks = [rows[i:i + TREE_ROWS] for i in range(0, len(rows), TREE_ROWS)]
        stat_blocks = [values[i:i + TREE_ROWS] for i in range(0, len(values), TREE_ROWS)]
        for k in range(max(len(blocks), len(stat_blocks))):
            fig = page("Gating tree" + (f" ({k + 1}/{max(len(blocks), len(stat_blocks))})" if max(len(blocks), len(stat_blocks)) > 1 else ""))
            y, dy = 0.895, 0.0245
            if k < len(blocks):
                for x, text, ha in ((0.04, "Population", "left"), (0.40, "Events", "right"), (0.48, "% of parent", "right"), (0.56, "% of total", "right")):
                    fig.text(x, y, text, fontsize=8, color=MUTED, ha=ha, weight="bold")
                for i, (name, depth, n, of_parent, of_total) in enumerate(blocks[k]):
                    yy = y - (i + 1) * dy
                    fig.text(0.04 + 0.012 * depth, yy, name if len(name) <= 46 - 2 * depth else name[:45 - 2 * depth] + "…", fontsize=8, color=INK)
                    fig.text(0.40, yy, f"{n:,}", fontsize=8, color=INK, ha="right")
                    fig.text(0.48, yy, "–" if of_parent is None else f"{of_parent:.1f}", fontsize=8, color=INK, ha="right")
                    fig.text(0.56, yy, "–" if of_total is None else f"{of_total:.2f}", fontsize=8, color=INK, ha="right")
            if k < len(stat_blocks):
                for x, text, ha in ((0.60, "Population", "left"), (0.72, "Statistic", "left"), (0.83, "Parameter", "left"), (0.96, "Value", "right")):
                    fig.text(x, y, text, fontsize=8, color=MUTED, ha=ha, weight="bold")
                for i, (pop, stat, channel, value) in enumerate(stat_blocks[k]):
                    yy = y - (i + 1) * dy
                    fig.text(0.60, yy, pop if len(pop) <= 16 else pop[:15] + "…", fontsize=8, color=INK)
                    fig.text(0.72, yy, stat if len(stat) <= 16 else stat[:15] + "…", fontsize=8, color=INK)
                    fig.text(0.83, yy, channel if len(channel) <= 14 else channel[:13] + "…", fontsize=8, color=INK)
                    fig.text(0.96, yy, value, fontsize=8, color=INK, ha="right")
            yield fig
    if plots:
        drawn: set = set()
        shown = []
        for g, _ in nodes:  # a gate without a shape (boolean) has no plot; the four of a quadrant share one
            if g.kind == "bool" or (g.kind == "quad" and g.link_id in drawn):
                continue
            if not engine.has_channel(sample, g.x_channel) or (g.y_channel and not engine.has_channel(sample, g.y_channel)):
                continue
            if g.kind == "quad":
                drawn.add(g.link_id)
            shown.append(g)
        per = COLS * ROWS
        for k in range(0, len(shown), per):
            fig = page("Gates" + (f" ({k // per + 1}/{(len(shown) + per - 1) // per})" if len(shown) > per else ""))
            axes = fig.subplots(ROWS, COLS, gridspec_kw={"left": 0.06, "right": 0.97, "top": 0.86, "bottom": 0.08, "wspace": 0.36, "hspace": 0.48})
            outlined: set = set()
            for ax, g in zip(axes.ravel(), shown[k:k + per]):
                ax.set_box_aspect(1)
                _plot(ax, engine, sample, g, outlined)
            for ax in axes.ravel()[len(shown[k:k + per]):]:
                ax.set_axis_off()
            yield fig


def build(engine: Engine, sample_ids: list[str], fmt: str, tree: bool = True, plots: bool = True, stats: bool = True) -> tuple[bytes, str, str]:
    """The report of the given samples. Returns (file content, media type, file extension): PNG and JPEG with more
    than one page come as a ZIP of numbered pictures."""
    from matplotlib import rc_context
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backends.backend_pdf import PdfPages

    if fmt not in FORMATS:
        raise ValueError("format must be pdf, pptx, png or jpeg")
    if not sample_ids:
        raise ValueError(tr("サンプルがありません", "There are no samples"))
    if not (tree or plots):
        raise ValueError(tr("ゲーティングツリーの表か、ゲートのプロットのどちらかを選んでください", "Choose the gating tree table, the gate plots, or both"))
    samples = [engine.samples[s] for s in sample_ids]
    buf = io.BytesIO()
    with rc_context({"font.family": list(_families()), "pdf.fonttype": 42, "axes.unicode_minus": False, "mathtext.default": "regular"}):
        figures = (fig for s in samples for fig in _pages(engine, s, tree, plots, stats))
        if fmt == "pdf":
            n = 0
            with PdfPages(buf) as pdf:
                for fig in figures:
                    pdf.savefig(fig)
                    n += 1
            if not n:
                raise ValueError(tr("書き出すものがありません(ゲートがありません)", "There is nothing to export (there are no gates)"))
            return buf.getvalue(), FORMATS[fmt], "pdf"
        from PIL import Image

        images = []
        for fig in figures:
            canvas = FigureCanvasAgg(fig)
            canvas.draw()
            images.append(Image.frombuffer("RGBA", canvas.get_width_height(), canvas.buffer_rgba(), "raw", "RGBA", 0, 1).convert("RGB"))
    if not images:
        raise ValueError(tr("書き出すものがありません(ゲートがありません)", "There is nothing to export (there are no gates)"))
    if fmt == "pptx":
        from pptx import Presentation
        from pptx.util import Inches

        prs = Presentation()
        prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
        for im in images:
            slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
            scale = min(prs.slide_width / im.width, prs.slide_height / im.height)
            w, h = int(im.width * scale), int(im.height * scale)
            png = io.BytesIO()
            im.save(png, format="PNG")
            png.seek(0)
            slide.shapes.add_picture(png, int((prs.slide_width - w) / 2), int((prs.slide_height - h) / 2), w, h)
        prs.save(buf)
        return buf.getvalue(), FORMATS[fmt], "pptx"
    kind, ext, opts = ("PNG", "png", {}) if fmt == "png" else ("JPEG", "jpg", {"quality": 92})
    if len(images) == 1:
        images[0].save(buf, format=kind, **opts)
        return buf.getvalue(), FORMATS[fmt], ext
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:
        for i, im in enumerate(images):
            one = io.BytesIO()
            im.save(one, format=kind, **opts)
            z.writestr(f"report_{i + 1:03d}.{ext}", one.getvalue())
    return buf.getvalue(), "application/zip", "zip"
