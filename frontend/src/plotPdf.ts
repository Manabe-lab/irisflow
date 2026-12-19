// A plot as a list of drawing parts (image, outlines, text) for the server's PDF writer (backend/cytowb/plotpdf.py).
// Units are those of the PNG export: a (left + S + right) x (top + S + bottom) page, y downwards.

export type Rgba = number[]; // [r, g, b] or [r, g, b, alpha 0..1]
export type PdfItem =
  | { kind: "image"; x: number; y: number; w: number; h: number; data: string }
  | { kind: "path"; subpaths: number[][][]; closed?: boolean; fill?: Rgba | null; stroke?: Rgba | null; width?: number; dash?: number[]; join?: "miter" | "round"; clip?: number[] }
  | { kind: "text"; x: number; y: number; text: string; size: number; color?: Rgba; weight?: "normal" | "bold"; ha?: "left" | "center" | "right"; va?: "top" | "center" | "baseline" | "center_baseline"; rotate?: number; math?: boolean; box?: boolean };

/** Screen pixels of a line width -> points on the page. */
export const STROKE_PT = 0.6;

/** A CSS colour as computed by the browser ("rgb(…)", "rgba(…)", "#rrggbb") -> [r, g, b, a]; null = nothing painted. */
export function cssColor(c: string | null | undefined): Rgba | null {
  if (!c || c === "none" || c === "transparent") return null;
  if (c[0] === "#" && c.length === 7) return [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16) || 0);
  const n = c.match(/-?\d*\.?\d+(?:e-?\d+)?/g)?.map(Number);
  if (!n || n.length < 3) return null;
  if (c.startsWith("color(")) return [n[0] * 255, n[1] * 255, n[2] * 255, n[3] ?? 1];
  const a = n[3] ?? 1;
  return a <= 0 ? null : [n[0], n[1], n[2], a];
}

/** The shapes of the plot's SVG overlay (contours, lines, gates) as paths on the page; plot area = (L, T) + S x S. */
export function svgShapes(svg: SVGSVGElement, L: number, T: number, S: number): PdfItem[] {
  const w = svg.clientWidth || 1, h = svg.clientHeight || 1;
  const out: PdfItem[] = [];
  svg.querySelectorAll<SVGGeometryElement>("line,polyline,polygon,rect,ellipse,circle,path").forEach((el) => {
    if (el.classList.contains("gate-handle")) return;
    const m = el.getCTM();
    if (!m) return;
    const at = (x: number, y: number) => [L + ((m.a * x + m.c * y + m.e) / w) * S, T + ((m.b * x + m.d * y + m.f) / h) * S];
    const tag = el.tagName.toLowerCase();
    let subs: number[][][] = [], closed = false;
    if (tag === "line") {
      const l = el as unknown as SVGLineElement;
      subs = [[at(l.x1.baseVal.value, l.y1.baseVal.value), at(l.x2.baseVal.value, l.y2.baseVal.value)]];
    } else if (tag === "polyline" || tag === "polygon") {
      const pts = (el as unknown as SVGPolygonElement).points, one: number[][] = [];
      for (let i = 0; i < pts.numberOfItems; i++) { const q = pts.getItem(i); one.push(at(q.x, q.y)); }
      subs = [one]; closed = tag === "polygon";
    } else if (tag === "rect") {
      const r = el as unknown as SVGRectElement, x = r.x.baseVal.value, y = r.y.baseVal.value, rw = r.width.baseVal.value, rh = r.height.baseVal.value;
      subs = [[at(x, y), at(x + rw, y), at(x + rw, y + rh), at(x, y + rh)]]; closed = true;
    } else if (tag === "ellipse" || tag === "circle") {
      const e = el as unknown as SVGEllipseElement, c = el as unknown as SVGCircleElement;
      const rx = tag === "circle" ? c.r.baseVal.value : e.rx.baseVal.value, ry = tag === "circle" ? c.r.baseVal.value : e.ry.baseVal.value;
      const one: number[][] = [];
      for (let i = 0; i < 180; i++) { const a = (i / 180) * 2 * Math.PI; one.push(at(e.cx.baseVal.value + rx * Math.cos(a), e.cy.baseVal.value + ry * Math.sin(a))); }
      subs = [one]; closed = true;
    } else {
      const d = el.getAttribute("d") ?? "";
      if (/^[MLZ\d\s,.e-]*$/i.test(d) && !/[ml]/.test(d)) {
        // straight segments only (the contour lines): keep every vertex
        for (const part of d.split(/M/).slice(1)) {
          const nums = part.match(/-?\d*\.?\d+(?:e-?\d+)?/g)?.map(Number) ?? [], one: number[][] = [];
          for (let i = 0; i + 1 < nums.length; i += 2) one.push(at(nums[i], nums[i + 1]));
          if (one.length > 1) subs.push(one);
        }
        closed = /z/i.test(d);
      } else {
        const len = el.getTotalLength(), one: number[][] = [];
        for (let i = 0; i <= 240; i++) { const q = el.getPointAtLength((len * i) / 240); one.push(at(q.x, q.y)); }
        subs = [one];
      }
    }
    if (!subs.length) return;
    const cs = getComputedStyle(el);
    const alpha = (c: Rgba | null, o: string) => (c ? [c[0], c[1], c[2], (c[3] ?? 1) * (Number(o) || (o === "0" ? 0 : 1)) * (Number(cs.opacity) || 1)] : null);
    const fill = alpha(cssColor(cs.fill), cs.fillOpacity), stroke = alpha(cssColor(cs.stroke), cs.strokeOpacity);
    const dash = cs.strokeDasharray && cs.strokeDasharray !== "none" ? (cs.strokeDasharray.match(/\d*\.?\d+/g) ?? []).map((v) => Number(v) * STROKE_PT) : undefined;
    out.push({ kind: "path", subpaths: subs, closed, fill, stroke, width: (parseFloat(cs.strokeWidth) || 1) * STROKE_PT, dash: dash?.length ? dash : undefined,
      join: cs.strokeLinejoin === "round" ? "round" : "miter", clip: [L, T, S, S] });
  });
  return out;
}

/** A histogram as a filled step outline: (L, T) + S x S, the highest bin at 96 % of the height (as on the screen). */
export function histShape(hist: ArrayLike<number>, peak: number, L: number, T: number, S: number): PdfItem[] {
  const n = hist.length, line: number[][] = [];
  for (let i = 0; i < n; i++) {
    const y = T + S - Math.min(1, (hist[i] / peak) * 0.96) * S;
    line.push([L + (i / n) * S, y], [L + ((i + 1) / n) * S, y]);
  }
  return [
    { kind: "path", subpaths: [[[L, T + S], ...line, [L + S, T + S]]], closed: true, fill: [157, 180, 232], clip: [L, T, S, S] },
    { kind: "path", subpaths: [line], stroke: [43, 76, 191], width: STROKE_PT, join: "round", clip: [L, T, S, S] },
  ];
}
