"""A plot as a vector PDF: the browser describes what it shows (images, outlines, text), matplotlib writes the page.

Text is embedded as TrueType (PDF font type 42), so it stays text in Illustrator and similar editors. Dots and density
stay an image; axes, tick marks, labels, gate outlines, contour lines and histogram curves are vector.
"""
from __future__ import annotations

import base64
import io
from functools import lru_cache

from .lang import tr

# Latin first (journals ask for Arial / Helvetica), then fonts with Japanese glyphs for names that need them
# Japanese: fonts with TrueType outlines before Noto Sans CJK / Hiragino (CFF outlines, which matplotlib embeds in a
# form some PDF readers warn about)
_FONTS = ["Arial", "Helvetica", "Liberation Sans", "DejaVu Sans",
          "Yu Gothic", "Meiryo", "IPAPGothic", "TakaoPGothic", "IPAGothic", "MS Gothic", "Hiragino Sans", "Noto Sans CJK JP"]
MAX_ITEMS = 5000


@lru_cache(maxsize=1)
def _families() -> tuple[str, ...]:
    from matplotlib import font_manager
    found = []
    for name in _FONTS:
        try:
            font_manager.findfont(name, fallback_to_default=False)
        except Exception:
            continue
        found.append(name)
    return tuple(found) or ("DejaVu Sans",)


def _rgba(c) -> tuple[float, float, float, float] | None:
    """[r, g, b] or [r, g, b, a] (0-255, alpha 0-1) -> matplotlib colour; None = not painted."""
    if c is None:
        return None
    if len(c) not in (3, 4):
        raise ValueError(tr("色の指定が正しくありません", "Invalid colour"))
    a = float(c[3]) if len(c) == 4 else 1.0
    if a <= 0:
        return None
    return (min(255.0, max(0.0, float(c[0]))) / 255, min(255.0, max(0.0, float(c[1]))) / 255,
            min(255.0, max(0.0, float(c[2]))) / 255, min(1.0, a))


def render_pdf(scene: dict) -> bytes:
    """scene: width, height (drawing units, y downwards), scale (points per unit) and items, drawn in order.

    item kinds:
      image: x, y, w, h, data (PNG data URL)
      path:  subpaths [[[x, y], ...], ...], closed, fill, stroke, width (pt), dash (pt), evenodd, clip [x, y, w, h]
      text:  x, y, text, size (pt), color, weight, ha, va, rotate (degrees), math (10^{4} style), box
    """
    from matplotlib import rc_context
    from matplotlib.backends.backend_pdf import FigureCanvasPdf
    from matplotlib.figure import Figure
    from matplotlib.patches import PathPatch, Rectangle
    from matplotlib.path import Path
    from PIL import Image

    W, H, k = float(scene["width"]), float(scene["height"]), float(scene.get("scale", 1 / 3))
    items = scene.get("items") or []
    if not (0 < W <= 20000 and 0 < H <= 20000 and 0 < k <= 10):
        raise ValueError(tr("ページの大きさが正しくありません", "Invalid page size"))
    if len(items) > MAX_ITEMS:
        raise ValueError(tr("図の部品が多すぎます", "The figure has too many elements"))
    fam = list(_families())
    rc = {"pdf.fonttype": 42, "font.family": fam, "mathtext.fontset": "custom", "mathtext.rm": fam[0],
          "mathtext.default": "rm", "pdf.compression": 6, "path.simplify": False}
    with rc_context(rc):
        fig = Figure(figsize=(W * k / 72, H * k / 72))
        FigureCanvasPdf(fig)
        ax = fig.add_axes((0, 0, 1, 1))
        ax.set_xlim(0, W)
        ax.set_ylim(H, 0)
        ax.axis("off")
        for z, it in enumerate(items):
            kind = it.get("kind")
            if kind == "image":
                head, _, b64 = str(it["data"]).partition(",")
                if not head.startswith("data:image/png"):
                    raise ValueError(tr("画像は PNG で渡してください", "Images must be given as PNG"))
                img = Image.open(io.BytesIO(base64.b64decode(b64))).convert("RGB")
                x, y, w, h = (float(it[n]) for n in ("x", "y", "w", "h"))
                ax.imshow(img, extent=(x, x + w, y + h, y), interpolation="none", aspect="auto", zorder=z)
                ax.set_xlim(0, W)
                ax.set_ylim(H, 0)
            elif kind == "path":
                verts, codes = [], []
                for sub in it["subpaths"]:
                    if len(sub) < 2:
                        continue
                    verts += [(float(a), float(b)) for a, b in sub]
                    codes += [Path.MOVETO] + [Path.LINETO] * (len(sub) - 1)
                    if it.get("closed"):
                        verts.append(verts[-len(sub)])
                        codes.append(Path.CLOSEPOLY)
                if not verts:
                    continue
                fill, stroke = _rgba(it.get("fill")), _rgba(it.get("stroke"))
                if fill is None and stroke is None:
                    continue
                patch = PathPatch(Path(verts, codes), facecolor=fill or "none", edgecolor=stroke or "none",
                                  linewidth=float(it.get("width", 1)) if stroke else 0, zorder=z,
                                  joinstyle=it.get("join", "miter"), capstyle="butt")
                if it.get("dash") and stroke:
                    patch.set_linestyle((0, [max(0.1, float(d)) for d in it["dash"]]))
                ax.add_patch(patch)
                if it.get("clip"):
                    cx, cy, cw, ch = (float(v) for v in it["clip"])
                    patch.set_clip_path(Rectangle((cx, cy), cw, ch, transform=ax.transData))
            elif kind == "text":
                s = str(it["text"])
                if not s:
                    continue
                math = bool(it.get("math"))
                box = None
                if it.get("box"):
                    box = dict(boxstyle="square,pad=0.25", facecolor=(1, 1, 1, 0.92), edgecolor=(0.54, 0.57, 0.6), linewidth=0.4)
                ax.text(float(it["x"]), float(it["y"]), f"$\\mathdefault{{{s}}}$" if math else s, parse_math=math,
                        fontsize=float(it.get("size", 8)), color=_rgba(it.get("color")) or (0.12, 0.14, 0.16, 1),
                        fontweight=it.get("weight", "normal"), ha=it.get("ha", "left"), va=it.get("va", "baseline"),
                        rotation=float(it.get("rotate", 0)), rotation_mode="anchor", bbox=box, zorder=z, clip_on=False)
            else:
                raise ValueError(tr(f"知らない部品です: {kind}", f"Unknown element: {kind}"))
        buf = io.BytesIO()
        fig.savefig(buf, format="pdf", metadata={"Creator": "IrisFlow", "Producer": None, "CreationDate": None})
    return buf.getvalue()
