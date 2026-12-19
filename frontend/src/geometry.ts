import { blur2 } from "d3-array";
import { contours } from "d3-contour";
import type { GateKind, Sample } from "./types";
import { lbl } from "./i18n";

/** What decides which events a population holds: its gate, the gates above it and, for a Boolean gate, its operands
 * (shape, parameters and the resulting count of each). While this text stays the same a plot of the population can
 * keep the data it has; over a slow link reloading it takes about a megabyte. */
export function popSignature(s: Sample, id: string | null, seen = new Set<string>()): string {
  let out = "";
  for (let g = s.gates.find((o) => o.id === id); g && !seen.has(g.id); g = s.gates.find((o) => o.id === g!.parent_id)) {
    seen.add(g.id);
    out += `${g.id}:${g.kind}${g.curly ? "~" : ""}:${g.x_channel}:${g.y_channel}:${g.quadrant}:${g.op}:${g.count}:${JSON.stringify(g.vertices)}[${g.operands.map((o) => popSignature(s, o, seen)).join(",")}]|`;
  }
  return out;
}

/** Colour maps of the pseudo-colour plot, from few events to many. `at` is where each stop sits on the density scale
 * of paintGrid (0 - 1, the fourth root of the density); without it AT is used.
 * "flowjo" is the default: the hues found in FlowJo's pseudo-colour plots, blue - cyan - green - yellow - red at full
 * saturation (FlowJo does not publish its table). Half of the scale is blue to cyan and the rest is divided evenly,
 * as in the FlowJo-style ramp of wadeTools (blob_color). Viridis and magma are the matplotlib maps sampled at
 * 0, 0.2, ... 1. A map saved in the browser that no longer exists falls back to the default. */
export const COLORMAPS: Record<string, { label: string; stops: number[][]; at?: number[] }> = {
  flowjo: { label: lbl("レインボー(FlowJo 風、既定)"), stops: [[0, 0, 255], [0, 255, 255], [0, 255, 0], [255, 255, 0], [255, 0, 0]], at: [0, 1 / 2, 2 / 3, 5 / 6, 1] },
  viridis: { label: lbl("Viridis(色覚の違いに強い)"), stops: [[68, 1, 84], [65, 68, 135], [42, 120, 142], [34, 168, 132], [122, 209, 81], [253, 231, 37]] },
  magma: { label: "Magma", stops: [[0, 0, 4], [59, 15, 112], [140, 41, 129], [222, 73, 104], [254, 159, 109], [252, 253, 191]] },
  // matplotlib's jet sampled at 0, 0.125, ... 1; its first three steps (dark blue to cyan) take half of the scale
  jet: { label: "Jet", stops: [[0, 0, 128], [0, 0, 255], [0, 128, 255], [22, 255, 225], [125, 255, 122], [228, 255, 19], [255, 148, 0], [255, 30, 0], [128, 0, 0]], at: [0, 1 / 6, 1 / 3, 1 / 2, 0.6, 0.7, 0.8, 0.9, 1] },
};
const CMAP_KEY = "irisflow.colormap";
let cmap = "flowjo";
try { const saved = localStorage.getItem(CMAP_KEY); if (saved && COLORMAPS[saved]) cmap = saved; } catch { /* no storage: keep the default */ }
const cmapListeners = new Set<() => void>();
/** The colour map in use (kept per browser). Plots subscribe so that they repaint when it changes. */
export const colormap = { get: () => cmap, subscribe: (fn: () => void) => { cmapListeners.add(fn); return () => { cmapListeners.delete(fn); }; },
  set: (name: string) => { if (!COLORMAPS[name] || name === cmap) return; cmap = name; try { localStorage.setItem(CMAP_KEY, name); } catch { /* ignore */ } cmapListeners.forEach((fn) => fn()); } };

/** Where the stops of a six-stop map sit on the density scale: the first step takes half of it, like the rainbow. */
const AT = [0, 1 / 2, 2 / 3, 5 / 6, 11 / 12, 1];

/** A colour map as a CSS gradient, few events on the left and many on the right, along the scale the plot uses. */
export function colormapGradient(name: string): string {
  const m = COLORMAPS[name] ?? COLORMAPS.flowjo, at = m.at ?? AT;
  return `linear-gradient(to right, ${m.stops.map((c, i) => `rgb(${c.join(",")}) ${(at[i] * 100).toFixed(1)}%`).join(", ")})`;
}

/** Pseudo-colour plot of a (bins x bins) count grid into RGBA pixels; row 0 of the grid is the bottom of the plot.
 * The colour is the number of events in a pixel relative to the fullest pixel, on a fourth-root scale (the default
 * of R's smoothScatter and of flowCore's density plots), running from the emptiest painted pixel to the fullest.
 * The counts are not smoothed: FlowJo's plots have the same grain, and with it only scattered pixels in the core of
 * a population reach red. Measured against FlowJo's plots of the same data (how much of a plot each hue covers),
 * this puts cyan, green, yellow and red where FlowJo has them; FlowJo does not publish its own calculation.
 * The fullest pixel is looked for inside the plot only: events off scale pile up in the outermost bins, and would
 * otherwise set the scale and leave the real populations pale. Pixels without events stay white. With `fill` (the
 * "smooth" option) the plot is drawn by paintSmooth instead. */
export function paintGrid(grid: ArrayLike<number>, bins: number, out: Uint8ClampedArray, fill = false): ((x: number, y: number) => boolean) | undefined {
  if (fill) return paintSmooth(grid, bins, out);
  const dens = Float64Array.from(grid);
  let max = 0;
  for (let r = 2; r < bins - 2; r++) for (let c = 2; c < bins - 2; c++) if (dens[r * bins + c] > max) max = dens[r * bins + c];
  if (max <= 0) for (let i = 0; i < dens.length; i++) if (dens[i] > max) max = dens[i];
  if (max <= 0) max = 1;
  // the scale runs from the sparsest painted pixel to the densest, as image() does for smoothScatter
  let min = max;
  for (let i = 0; i < dens.length; i++) if ((fill ? dens[i] >= 0.05 : grid[i] > 0) && dens[i] < min) min = dens[i];
  const lo = Math.sqrt(Math.sqrt(min / max)), span = Math.max(1 - lo, 1e-9);
  const STOPS = COLORMAPS[cmap].stops;
  const LV = COLORMAPS[cmap].at ?? AT;
  const last = STOPS.length - 1;
  for (let row = 0; row < bins; row++) {
    const src = (bins - 1 - row) * bins;
    for (let col = 0; col < bins; col++) {
      const o = (row * bins + col) * 4;
      if (fill ? dens[src + col] < 0.05 : grid[src + col] <= 0) { out[o] = out[o + 1] = out[o + 2] = 255; out[o + 3] = 255; continue; }
      const t = Math.min(Math.max((Math.sqrt(Math.sqrt(dens[src + col] / max)) - lo) / span, 0), 0.9999);
      let i = 0;
      while (i < last - 1 && t >= LV[i + 1]) i++;
      const f = (t - LV[i]) / (LV[i + 1] - LV[i]);
      const a = STOPS[i], b = STOPS[i + 1];
      out[o] = a[0] + (b[0] - a[0]) * f;
      out[o + 1] = a[1] + (b[1] - a[1]) * f;
      out[o + 2] = a[2] + (b[2] - a[2]) * f;
      out[o + 3] = 255;
    }
  }
}

/** The "smooth" pseudo-colour plot, as FlowJo draws it: filled probability contours. The counts are blurred (d3-array
 * blur2, radius 4 bins of a 256 grid, scaled with the grid), and a pixel is coloured by the share of the events that
 * lies in pixels at least as dense, in 49 bands of 2 %: red for the densest 2 %, blue for 96 - 98 %. The sparsest 2 %
 * stay white. The colours of the map are spread evenly over the bands.
 * Measured on FlowJo 11.2's smoothed plot of the Basic Tutorial data (LD1_NS+NS_A01, FSC-A x SSC-A; 2026-12-01): its
 * plot has 49 colours in equal steps along blue - cyan - green - yellow - red, the band of a pixel falls by one per
 * 2 % of enclosed events, and the painted area agrees with this (intersection over union 0.96) for a radius of 4.
 * FlowJo does not publish the calculation. */
const SMOOTH_BANDS = 49, SMOOTH_STEP = 0.02;
export function paintSmooth(grid: ArrayLike<number>, bins: number, out: Uint8ClampedArray, stops?: number[][]): (x: number, y: number) => boolean {
  const dens = Float64Array.from(grid);
  blur2({ data: dens, width: bins, height: bins }, (4 * bins) / 256);
  const order = Uint32Array.from(dens, (_, i) => i).sort((a, b) => dens[b] - dens[a]);
  let total = 0;
  for (let i = 0; i < dens.length; i++) total += dens[i];
  // band of every pixel: how many steps of 2 % of the events lie in denser pixels (pixels of one density share a band)
  const band = new Int16Array(dens.length).fill(-1);
  let acc = 0;
  for (let i = 0; i < order.length && total > 0; ) {
    let j = i, sum = 0;
    while (j < order.length && dens[order[j]] === dens[order[i]]) sum += dens[order[j++]];
    if (dens[order[i]] <= 0) break;
    const k = Math.floor(acc / total / SMOOTH_STEP + 1e-9);
    if (k >= SMOOTH_BANDS) break;
    for (let m = i; m < j; m++) band[order[m]] = k;
    acc += sum; i = j;
  }
  const STOPS = stops ?? COLORMAPS[cmap].stops, last = STOPS.length - 1;
  for (let row = 0; row < bins; row++) {
    const src = (bins - 1 - row) * bins;
    for (let col = 0; col < bins; col++) {
      const o = (row * bins + col) * 4, k = band[src + col];
      out[o + 3] = 255;
      if (k < 0) { out[o] = out[o + 1] = out[o + 2] = 255; continue; }
      const t = (1 - k / (SMOOTH_BANDS - 1)) * last, i = Math.min(Math.floor(t), last - 1), f = t - i;
      const a = STOPS[i], b = STOPS[i + 1];
      out[o] = a[0] + (b[0] - a[0]) * f;
      out[o + 1] = a[1] + (b[1] - a[1]) * f;
      out[o + 2] = a[2] + (b[2] - a[2]) * f;
    }
  }
  // the places left white (display coordinates, y upwards): where "show outliers" draws the events as dots
  return (x, y) => band[Math.min(Math.max(Math.floor(y * bins), 0), bins - 1) * bins + Math.min(Math.max(Math.floor(x * bins), 0), bins - 1)] < 0;
}

/** "Large dots" for a count grid: every event also counts in the pixels around it (a square of `side` pixels), a pixel
 *  taking the largest count that reaches it, so that the dense colour stays on top. */
/** Counts for colouring a plot drawn finer than 256 x 256: every pixel that holds an event gets the number of events
 * in its cell of the 256 x 256 grid, so that the colours say the same as on the standard plot (the density there),
 * while the dots keep their finer places. Without this a fine grid holds one event per pixel almost everywhere and
 * every display turns into the same plain dots. At 256 the counts are returned as they are. */
export function cellCounts(grid: ArrayLike<number>, bins: number): ArrayLike<number> {
  const f = Math.round(bins / 256);
  if (f <= 1) return grid;
  const n = Math.floor(bins / f), cell = new Float64Array(n * n), out = new Float64Array(grid.length);
  for (let r = 0; r < bins; r++) for (let c = 0; c < bins; c++) cell[Math.min(Math.floor(r / f), n - 1) * n + Math.min(Math.floor(c / f), n - 1)] += grid[r * bins + c];
  for (let r = 0; r < bins; r++) for (let c = 0; c < bins; c++) if (grid[r * bins + c] > 0) out[r * bins + c] = cell[Math.min(Math.floor(r / f), n - 1) * n + Math.min(Math.floor(c / f), n - 1)];
  return out;
}

export function spreadGrid(grid: ArrayLike<number>, bins: number, side: number): Float64Array {
  const out = Float64Array.from(grid);
  if (side <= 1) return out;
  const lo = Math.floor((side - 1) / 2), hi = side - 1 - lo, tmp = new Float64Array(out.length);
  for (let r = 0; r < bins; r++) for (let c = 0; c < bins; c++) {
    let m = 0;
    for (let k = Math.max(c - lo, 0); k <= Math.min(c + hi, bins - 1); k++) if (out[r * bins + k] > m) m = out[r * bins + k];
    tmp[r * bins + c] = m;
  }
  for (let r = 0; r < bins; r++) for (let c = 0; c < bins; c++) {
    let m = 0;
    for (let k = Math.max(r - lo, 0); k <= Math.min(r + hi, bins - 1); k++) if (tmp[k * bins + c] > m) m = tmp[k * bins + c];
    out[r * bins + c] = m;
  }
  return out;
}

/** Display options of the 2-D plots that FlowJo has under the pseudo-colour options: outliers on a smoothed plot,
 *  large dots, and the resolution of the plot. One setting for every plot, kept in the browser (display only).
 *  - outliers: on a smoothed pseudo-colour plot, the events in the part that is left white are drawn as black dots.
 *  - dot: the side of a dot in pixels of the plot, 1 (standard) to 5 ("5x"). FlowJo's "Draw Large Dots" has sizes
 *    1 - 6; what they are in pixels is not documented, so the sizes are not FlowJo's.
 *  - res: pixels along each axis (FlowJo saves graphResolution="256" in its workspaces). */
export interface PlotLook { outliers: boolean; dot: number; res: number }
export const PLOT_RES = [256, 512, 1024];
export const DOT_SIZES = [1, 2, 3, 4, 5];
const LOOK_KEY = "irisflow.plotlook2";  // "plotlook" held the first version's dot sizes (0 - 6) and a resolution of 128
export function plotLook(): PlotLook {
  let v: Partial<PlotLook> = {};
  try { v = JSON.parse(localStorage.getItem(LOOK_KEY) ?? "{}") ?? {}; } catch { /* storage unavailable or damaged */ }
  return { outliers: v.outliers === true, dot: DOT_SIZES.includes(Number(v.dot)) ? Number(v.dot) : 1, res: PLOT_RES.includes(Number(v.res)) ? Number(v.res) : 256 };
}
export function setPlotLook(change: Partial<PlotLook>) {
  try { localStorage.setItem(LOOK_KEY, JSON.stringify({ ...plotLook(), ...change })); } catch { /* storage unavailable */ }
  window.dispatchEvent(new CustomEvent("irisflow:contour"));
}

/** Centre, unit direction of semi-axis a, and the two semi-axis lengths of an ellipse given as [centre, end a, end b]. */
export function ellipseParams(v: number[][]) {
  const cx = v[0][0], cy = v[0][1];
  const ax = v[1][0] - cx, ay = v[1][1] - cy;
  const la = Math.hypot(ax, ay) || 1e-9;
  const lb = Math.hypot(v[2][0] - cx, v[2][1] - cy) || 1e-9;
  return { cx, cy, ux: ax / la, uy: ay / la, la, lb };
}

/** How fast the arms of a curly quadrant bend (display units): the same constant as the server's CURLY_K, which is
 * cytolib's 0.001 on an axis of 0 - 255. */
export const CURLY_K = 0.001 * 255;
/** The two curved arms of a curly quadrant as SVG points: to the right (bending up) and upwards (bending right). */
export function curlyArms(cx: number, cy: number, steps = 48): [string, string] {
  const right: string[] = [], up: string[] = [];
  for (let i = 0; i <= steps; i++) {
    const d = (i / steps) * 1.5;  // well past the edge of the plot; the drawing is clipped
    right.push(`${cx + d},${cy + CURLY_K * d * d}`);
    up.push(`${cx + CURLY_K * d * d},${cy + d}`);
  }
  return [right.join(" "), up.join(" ")];
}

/** Fraction of subsample points inside a gate (display coordinates). Used only for the live readout while dragging. */
export function fractionInside(pts: Float32Array, kind: GateKind, v: number[][], quadrant: number | null = null, curly = false): number {
  const n = pts.length / 2;
  if (n === 0) return 0;
  let inside = 0;
  if (kind === "quad" && curly) {  // the same rule as the server's curly_masks
    const cx = v[0][0], cy = v[0][1];
    for (let i = 0; i < n; i++) {
      const x = pts[2 * i], y = pts[2 * i + 1];
      const q4 = x < cx && y < cy;
      const q1 = !q4 && y >= cy && x < cx + CURLY_K * Math.max(y - cy, 0) ** 2;
      const q3 = !q4 && !q1 && y < cy + CURLY_K * Math.max(x - cx, 0) ** 2;
      if ((q4 ? 4 : q1 ? 1 : q3 ? 3 : 2) === quadrant) inside++;
    }
    return inside / n;
  }
  if (kind === "rect") {
    const x0 = Math.min(v[0][0], v[1][0]), x1 = Math.max(v[0][0], v[1][0]);
    const y0 = Math.min(v[0][1], v[1][1]), y1 = Math.max(v[0][1], v[1][1]);
    for (let i = 0; i < n; i++) {
      const x = pts[2 * i], y = pts[2 * i + 1];
      if (x >= x0 && x < x1 && y >= y0 && y < y1) inside++;
    }
    return inside / n;
  }
  if (kind === "range") {
    const x0 = Math.min(v[0][0], v[1][0]), x1 = Math.max(v[0][0], v[1][0]);
    for (let i = 0; i < n; i++) { const x = pts[2 * i]; if (x >= x0 && x < x1) inside++; }
    return inside / n;
  }
  if (kind === "quad" && v.length === 5) {
    // tilted arms: the quadrant lies between two neighbouring arms (counter-clockwise)
    const [a, b] = ({ 2: [1, 2], 1: [2, 3], 4: [3, 4], 3: [4, 1] } as Record<number, number[]>)[quadrant ?? 2];
    const cx = v[0][0], cy = v[0][1];
    const ax = v[a][0] - cx, ay = v[a][1] - cy, bx = v[b][0] - cx, by = v[b][1] - cy;
    for (let i = 0; i < n; i++) {
      const px = pts[2 * i] - cx, py = pts[2 * i + 1] - cy;
      if (ax * py - ay * px >= 0 && px * by - py * bx > 0) inside++;
    }
    return inside / n;
  }
  if (kind === "quad") {
    const cx = v[0][0], cy = v[0][1];
    const wantRight = quadrant === 2 || quadrant === 3, wantUpper = quadrant === 1 || quadrant === 2;
    for (let i = 0; i < n; i++) {
      if ((pts[2 * i] >= cx) === wantRight && (pts[2 * i + 1] >= cy) === wantUpper) inside++;
    }
    return inside / n;
  }
  if (kind === "ellipse") {
    const e = ellipseParams(v);
    for (let i = 0; i < n; i++) {
      const dx = pts[2 * i] - e.cx, dy = pts[2 * i + 1] - e.cy;
      const px = (dx * e.ux + dy * e.uy) / e.la, py = (-dx * e.uy + dy * e.ux) / e.lb;
      if (px * px + py * py <= 1) inside++;
    }
    return inside / n;
  }
  const m = v.length;
  const xs = new Float64Array(m), ys = new Float64Array(m);
  let bx0 = Infinity, bx1 = -Infinity, by0 = Infinity, by1 = -Infinity;
  for (let k = 0; k < m; k++) {
    xs[k] = v[k][0]; ys[k] = v[k][1];
    bx0 = Math.min(bx0, xs[k]); bx1 = Math.max(bx1, xs[k]); by0 = Math.min(by0, ys[k]); by1 = Math.max(by1, ys[k]);
  }
  for (let i = 0; i < n; i++) {
    const x = pts[2 * i], y = pts[2 * i + 1];
    if (x < bx0 || x > bx1 || y < by0 || y > by1) continue;
    let c = false;
    for (let k = 0, j = m - 1; k < m; j = k++) {
      if ((ys[k] > y) !== (ys[j] > y) && x < ((xs[j] - xs[k]) * (y - ys[k])) / (ys[j] - ys[k]) + xs[k]) c = !c;
    }
    if (c) inside++;
  }
  return inside / n;
}

/** Paint a histogram (counts per bin) as a filled profile into a square canvas of `size` pixels. Returns the tallest bin. */
/** Height the histogram is scaled to: the tallest bin inside the axis. Events beyond an end of the axis are
 *  piled into the first and last bin (as FlowJo piles them on the axis); they must not set the scale, or one
 *  spike at the edge flattens the real peaks. Those two bins are drawn up to the top of the plot at most. */
export function histPeak(hist: ArrayLike<number>): number {
  let max = 0;
  for (let i = 1; i < hist.length - 1; i++) if (hist[i] > max) max = hist[i];
  return max > 0 ? max : Math.max(1, hist[0] ?? 0, hist[hist.length - 1] ?? 0);
}

export function paintHist(ctx: CanvasRenderingContext2D, hist: Uint32Array, size: number): number {
  const max = histPeak(hist);
  ctx.fillStyle = "#FFFFFF";
  ctx.fillRect(0, 0, size, size);
  const w = size / hist.length, top = size * 0.04;
  ctx.fillStyle = "#9DB4E8";
  for (let i = 0; i < hist.length; i++) {
    const h = Math.min(size, (hist[i] / max) * (size - top));
    ctx.fillRect(i * w, size - h, w, h);
  }
  ctx.fillStyle = "#2B4CBF";
  for (let i = 0; i < hist.length; i++) {
    if (!hist[i]) continue;
    const h = Math.min(size, (hist[i] / max) * (size - top));
    ctx.fillRect(i * w, size - h, w, 1);
  }
  return max;
}

/** Dot plot: one dark pixel per subsample point. */
/** The layer picture of an overlay with its dots enlarged to `side` pixels, over the same neighbourhood as spreadGrid
 *  (so that it lines up with a pseudo-colour display of the same dot size). Where enlarged dots meet: with
 *  `frontWins` the front layer (the smallest label) takes the pixel; otherwise a pixel that has a layer of its own
 *  keeps it, and only empty pixels are filled. */
export function spreadLabels(labels: Uint8Array, bins: number, side: number, frontWins: boolean): Uint8Array {
  if (side <= 1) return labels;
  const lo = Math.floor((side - 1) / 2), hi = side - 1 - lo, out = new Uint8Array(labels.length);
  for (let r = 0; r < bins; r++) for (let c = 0; c < bins; c++) {
    const own = labels[r * bins + c];
    if (own && !frontWins) { out[r * bins + c] = own; continue; }
    let m = 0;
    for (let rr = Math.max(r - lo, 0); rr <= Math.min(r + hi, bins - 1); rr++) for (let cc = Math.max(c - lo, 0); cc <= Math.min(c + hi, bins - 1); cc++) {
      const v = labels[rr * bins + cc];
      if (v && (!m || v < m)) m = v;
    }
    out[r * bins + c] = m;
  }
  return out;
}

/** The pixels of a count grid that hold at least one event, in one colour (backgating). `side`: as the dots of the
 *  display are drawn (1 = the pixel itself). */
export function paintCells(grid: ArrayLike<number>, bins: number, out: Uint8ClampedArray, rgb: number[], side = 1): void {
  const lo = Math.floor((side - 1) / 2), hi = side - 1 - lo;
  for (let row = 0; row < bins; row++) {
    const src = (bins - 1 - row) * bins;
    for (let col = 0; col < bins; col++) {
      if (grid[src + col] <= 0) continue;
      for (let r = Math.max(row - lo, 0); r <= Math.min(row + hi, bins - 1); r++) for (let c = Math.max(col - lo, 0); c <= Math.min(col + hi, bins - 1); c++) {
        const o = (r * bins + c) * 4;
        out[o] = rgb[0]; out[o + 1] = rgb[1]; out[o + 2] = rgb[2]; out[o + 3] = 255;
      }
    }
  }
}

/** A part of the events of a histogram (backgating), drawn over it on the same count scale `max`. */
export function paintHistPart(ctx: CanvasRenderingContext2D, hist: Uint32Array, size: number, max: number, color: string): void {
  const w = size / hist.length, top = size * 0.04;
  for (let i = 0; i < hist.length; i++) {
    if (!hist[i]) continue;
    const h = Math.max(1, Math.min(size, (hist[i] / max) * (size - top)));
    ctx.globalAlpha = 0.55; ctx.fillStyle = color; ctx.fillRect(i * w, size - h, w, h);
    ctx.globalAlpha = 1; ctx.fillRect(i * w, size - h, w, 1);
  }
}

/** Dots coloured by cluster number: pts holds x, y (display 0..1) and the cluster number per event; rgbOf gives the
 *  colour of a number (null = an event outside the clustering, drawn first in the grey of unmarked events). */
export function paintClusters(pts: Float32Array, size: number, out: Uint8ClampedArray, rgbOf: (id: number) => number[] | null, side = 1): void {
  out.fill(255);
  const n = pts.length / 3, lo = Math.floor((side - 1) / 2), hi = side - 1 - lo, grey = [214, 218, 223];
  for (const pass of [0, 1]) for (let i = 0; i < n; i++) {
    const rgb = rgbOf(pts[3 * i + 2]);
    if ((pass === 1) !== (rgb !== null)) continue;
    const c0 = rgb ?? grey;
    const col = Math.min(Math.max(Math.floor(pts[3 * i] * size), 0), size - 1);
    const row = size - 1 - Math.min(Math.max(Math.floor(pts[3 * i + 1] * size), 0), size - 1);
    for (let r = Math.max(row - lo, 0); r <= Math.min(row + hi, size - 1); r++) for (let c = Math.max(col - lo, 0); c <= Math.min(col + hi, size - 1); c++) {
      const o = (r * size + c) * 4;
      out[o] = c0[0]; out[o + 1] = c0[1]; out[o + 2] = c0[2]; out[o + 3] = 255;
    }
  }
}
export function paintDots(pts: Float32Array, size: number, out: Uint8ClampedArray, keep?: (x: number, y: number) => boolean, rgb: number[] = [43, 76, 191], clear = true, side = 1): void {
  if (clear) out.fill(255);
  const n = pts.length / 2, lo = Math.floor((side - 1) / 2), hi = side - 1 - lo;
  for (let i = 0; i < n; i++) {
    const x = pts[2 * i], y = pts[2 * i + 1];
    if (keep && !keep(x, y)) continue;
    const col = Math.min(Math.max(Math.floor(x * size), 0), size - 1);
    const row = size - 1 - Math.min(Math.max(Math.floor(y * size), 0), size - 1);
    for (let r = Math.max(row - lo, 0); r <= Math.min(row + hi, size - 1); r++) for (let c = Math.max(col - lo, 0); c <= Math.min(col + hi, size - 1); c++) {
      const o = (r * size + c) * 4;
      out[o] = rgb[0]; out[o + 1] = rgb[1]; out[o + 2] = rgb[2]; out[o + 3] = 255;
    }
  }
}

/** Colouring the dots of a plot by another parameter (Seurat's FeaturePlot; FlowJo's Heatmap Statistic).
 *  The palette and the order in which the dots are drawn are one setting for every plot, kept in the browser.
 *  Order: "random" lets the colour of a crowded spot follow the share of the cells there; "high" draws the high
 *  values last, so that few positive cells stand out (and look more than they are); "low" is the opposite. */
export const FEATURE_MAPS: Record<string, { label: string; stops: number[][] }> = {
  seurat: { label: lbl("灰 → 青"), stops: [[217, 220, 224], [29, 59, 196]] },
  viridis: { label: "Viridis", stops: COLORMAPS.viridis.stops },
  magma: { label: "Magma", stops: COLORMAPS.magma.stops },
  rainbow: { label: lbl("レインボー(青 → 赤)"), stops: COLORMAPS.flowjo.stops },
  redblue: { label: lbl("青 → 白 → 赤"), stops: [[33, 102, 172], [247, 247, 247], [178, 24, 43]] },
};
export const FEATURE_ORDERS: [string, string][] = [["random", lbl("ランダム(既定)")], ["high", lbl("高い値を上に")], ["low", lbl("低い値を上に")]];
export interface FeatureLook { map: string; order: string }
const FEAT_KEY = "irisflow.feature", FEAT_EVENT = "irisflow:feature";
export function featureLook(): FeatureLook {
  try {
    const v = JSON.parse(localStorage.getItem(FEAT_KEY) ?? "{}") as Partial<FeatureLook>;
    return { map: v.map && FEATURE_MAPS[v.map] ? v.map : "seurat", order: FEATURE_ORDERS.some(([k]) => k === v.order) ? v.order! : "random" };
  } catch { return { map: "seurat", order: "random" }; }
}
export function setFeatureLook(patch: Partial<FeatureLook>) {
  try { localStorage.setItem(FEAT_KEY, JSON.stringify({ ...featureLook(), ...patch })); } catch { /* storage unavailable */ }
  window.dispatchEvent(new CustomEvent(FEAT_EVENT));
}
export function onFeatureLook(fn: () => void): () => void {
  window.addEventListener(FEAT_EVENT, fn);
  return () => window.removeEventListener(FEAT_EVENT, fn);
}
/** The colour of a value between 0 and 1: the stops of the palette at equal steps, joined by straight lines. */
export function featureColor(map: string, v: number): number[] {
  const stops = (FEATURE_MAPS[map] ?? FEATURE_MAPS.seurat).stops, last = stops.length - 1;
  const t = Math.min(Math.max(v, 0), 1) * last, i = Math.min(Math.floor(t), last - 1), f = t - i;
  return [0, 1, 2].map((k) => Math.round(stops[i][k] + (stops[i + 1][k] - stops[i][k]) * f));
}
export function featureGradient(map: string, to = "right"): string {
  const stops = (FEATURE_MAPS[map] ?? FEATURE_MAPS.seurat).stops;
  return `linear-gradient(to ${to}, ${stops.map((c, i) => `rgb(${c.join(",")}) ${((i / (stops.length - 1)) * 100).toFixed(1)}%`).join(", ")})`;
}
/** The order in which n dots are drawn. Random is a Fisher-Yates shuffle with a fixed seed (mulberry32), so that
 *  the same plot looks the same every time it is drawn. */
export function featureOrder(n: number, value: (i: number) => number, order: string): Uint32Array {
  const idx = new Uint32Array(n);
  for (let i = 0; i < n; i++) idx[i] = i;
  if (order === "high") return idx.sort((a, b) => value(a) - value(b));
  if (order === "low") return idx.sort((a, b) => value(b) - value(a));
  let s = 0x9e3779b9;
  const rnd = () => { s = (s + 0x6d2b79f5) | 0; let t = Math.imul(s ^ (s >>> 15), 1 | s); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  for (let i = n - 1; i > 0; i--) { const j = Math.floor(rnd() * (i + 1)); const k = idx[i]; idx[i] = idx[j]; idx[j] = k; }
  return idx;
}
/** Dots coloured by a value: `p` holds, per event, x, y (0 - 1) and further columns; column `col` is the value (0 - 1). */
export function paintFeature(p: Float32Array, stride: number, col: number, size: number, out: Uint8ClampedArray, look: FeatureLook, side = 1): void {
  out.fill(255);
  const n = p.length / stride, lo = Math.floor((side - 1) / 2), hi = side - 1 - lo;
  const lut = Array.from({ length: 256 }, (_, i) => featureColor(look.map, i / 255));
  for (const i of featureOrder(n, (k) => p[k * stride + col], look.order)) {
    const x = p[i * stride], y = p[i * stride + 1];
    const c = Math.min(Math.max(Math.floor(x * size), 0), size - 1);
    const r = size - 1 - Math.min(Math.max(Math.floor(y * size), 0), size - 1);
    const rgb = lut[Math.min(255, Math.max(0, Math.round(p[i * stride + col] * 255)))];
    for (let rr = Math.max(r - lo, 0); rr <= Math.min(r + hi, size - 1); rr++) for (let cc = Math.max(c - lo, 0); cc <= Math.min(c + hi, size - 1); cc++) {
      const o = (rr * size + cc) * 4;
      out[o] = rgb[0]; out[o + 1] = rgb[1]; out[o + 2] = rgb[2]; out[o + 3] = 255;
    }
  }
}

/** How far apart the probability contours are, in percent of the events (FlowJo: contour level 10 % / 5 % / 2 %).
 *  One setting for every plot, kept in the browser; 5 % unless chosen (the level in workspaces written by FlowJo).
 *  With 10 % the outermost line encloses 90 % of the events, with
 *  2 % it encloses 98 %; what lies outside is drawn as dots. Display only. */
export const CONTOUR_STEPS = [10, 5, 2];
const STEP_KEY = "irisflow.contour", STEP_EVENT = "irisflow:contour";
export function contourStep(): number {
  try { const n = Number(localStorage.getItem(STEP_KEY)); return CONTOUR_STEPS.includes(n) ? n : 5; } catch { return 5; }
}
export function setContourStep(n: number) {
  try { localStorage.setItem(STEP_KEY, String(n)); } catch { /* storage unavailable: the setting lasts until reload */ }
  window.dispatchEvent(new CustomEvent(STEP_EVENT));
}
/** How strongly the count grid is smoothed before the contours are traced: the radius of d3-array's blur2, in bins.
 *  2 is what Irisflow always used; a larger radius joins sparse events into lines, and rounds off small populations.
 *  FlowJo does not publish its smoothing, so none of these is "the FlowJo value". Display only, kept in the browser. */
export const CONTOUR_BLURS: [number, string][] = [[2, lbl("標準")], [4, lbl("強い")], [7, lbl("とても強い")]];
const BLUR_KEY = "irisflow.contourblur";
export function contourBlur(): number {
  try { const n = Number(localStorage.getItem(BLUR_KEY)); return CONTOUR_BLURS.some(([r]) => r === n) ? n : 2; } catch { return 2; }
}
export function setContourBlur(n: number) {
  try { localStorage.setItem(BLUR_KEY, String(n)); } catch { /* storage unavailable */ }
  window.dispatchEvent(new CustomEvent(STEP_EVENT));
}
/** Gate labels on histograms: the fluorescence intensity of the gated events on the x parameter, next to the percentage.
 *  "MFI" is the median unless chosen otherwise (the values of the statistics table: /api/samples/{id}/stats).
 *  Which statistic is one setting for every plot, kept in the browser; whether a plot shows it, and for which parameter,
 *  belongs to the plot (MfiButton). */
export const MFI_LABELS: [string, string, string][] = [["median", lbl("中央値"), "MFI"], ["geomean", lbl("幾何平均"), "gMFI"], ["mean", lbl("平均"), lbl("平均")]];
const MFI_KEY = "irisflow.mfilabel";
export function mfiLabel(): string {
  try { const v = localStorage.getItem(MFI_KEY); return MFI_LABELS.some(([k]) => k === v) ? v! : "median"; } catch { return "median"; }
}
export function setMfiLabel(v: string) {
  try { localStorage.setItem(MFI_KEY, v); } catch { /* storage unavailable */ }
  window.dispatchEvent(new CustomEvent(STEP_EVENT));
}
/** Calls back when the contour level, the smoothing or the MFI label changes; returns the function that stops listening. */
export function onContourStep(fn: () => void): () => void {
  window.addEventListener(STEP_EVENT, fn);
  return () => window.removeEventListener(STEP_EVENT, fn);
}
/** The fractions of events enclosed by the lines for a step in percent: 10 -> 0.1, 0.2, ... 0.9. */
export const contourLevels = (step: number) => Array.from({ length: Math.round(100 / step) - 1 }, (_, i) => ((i + 1) * step) / 100);

/**
 * Probability contours of a count grid (display only). The grid is smoothed (d3-array blur2), and each
 * level is the density above which the given fraction of events lies, so the outermost line (90 %)
 * encloses 90 % of the events. Lines are traced by d3-contour and returned as SVG paths in 0..1 coordinates.
 */
export function contourPaths(grid: Uint32Array, bins: number, levels = [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9], blur = 2) {
  const data = Float64Array.from(grid);
  blur2({ data, width: bins, height: bins }, blur);
  const sorted = Float64Array.from(data).sort().reverse();
  let total = 0;
  for (let i = 0; i < sorted.length; i++) total += sorted[i];
  const thresholds: number[] = [];
  if (total > 0) {
    let acc = 0, k = 0;
    for (let i = 0; i < sorted.length && k < levels.length; i++) {
      acc += sorted[i];
      while (k < levels.length && acc >= levels[k] * total) { thresholds.push(sorted[i]); k++; }
    }
  }
  const uniq = [...new Set(thresholds)].filter((t) => t > 0).sort((a, b) => a - b);
  const shapes = uniq.length ? contours().size([bins, bins]).thresholds(uniq)(Array.from(data)) : [];
  const paths = shapes.map((shape) =>
    shape.coordinates.map((poly) => poly.map((ring) => "M" + ring.map(([x, y]) => `${(x / bins).toFixed(4)},${(y / bins).toFixed(4)}`).join("L") + "Z").join("")).join(""));
  const lowest = uniq.length ? uniq[0] : Infinity;
  const outside = (x: number, y: number) => {
    const col = Math.min(Math.max(Math.floor(x * bins), 0), bins - 1), row = Math.min(Math.max(Math.floor(y * bins), 0), bins - 1);
    return data[row * bins + col] < lowest;
  };
  return { paths, outside };
}

/** Histogram as a polyline (0..1 coordinates), normalised to its own tallest bin. */
export function histLine(hist: Uint32Array): string {
  const max = histPeak(hist);
  const pts: string[] = [];
  for (let i = 0; i < hist.length; i++) pts.push(`${((i + 0.5) / hist.length).toFixed(4)},${Math.min(1, (hist[i] / max) * 0.96).toFixed(4)}`);
  return pts.join(" ");
}

/** A histogram as a polyline in a band of the plot: counts divided by `scale`, drawn from `base` upwards over `height`. */
export function histBand(hist: Uint32Array, scale: number, base: number, height: number): string {
  const pts: string[] = [];
  for (let i = 0; i < hist.length; i++) pts.push(`${((i + 0.5) / hist.length).toFixed(4)},${(base + Math.min(1, hist[i] / scale) * height).toFixed(4)}`);
  return pts.join(" ");
}

/** Cumulative distribution of a histogram as a polyline (0..1 coordinates, top of the plot = 100 %). */
export function cdfLine(hist: Uint32Array): string {
  let total = 0;
  for (let i = 0; i < hist.length; i++) total += hist[i];
  const pts: string[] = ["0,0"];
  let acc = 0;
  for (let i = 0; i < hist.length; i++) {
    acc += hist[i];
    pts.push(`${((i + 1) / hist.length).toFixed(4)},${(total ? (acc / total) * 0.96 : 0).toFixed(4)}`);
  }
  return pts.join(" ");
}

/** Smoothed copy of a count grid (display only, d3-array blur2). */
export function smoothGrid(grid: Uint32Array, bins: number, radius = 1): Float64Array {
  const data = Float64Array.from(grid);
  blur2({ data, width: bins, height: bins }, radius);
  return data;
}

/** The greys of the density plot, from the sparsest painted place to the densest. */
export const DENSITY_STOPS = [[235, 235, 235], [20, 20, 20]];

/** Density plot: grey scale, darker = more events (log scaled like the pseudo-colour plot). With smoothing the plot is
 *  drawn by paintSmooth in these greys instead (FlowJo's documentation: a smoothed pseudo-colour plot looks "like a
 *  density plot, using color instead of grayscale"; no FlowJo density plot was measured). */
export function paintDensity(grid: ArrayLike<number>, bins: number, out: Uint8ClampedArray): void {
  let max = 1;
  for (let i = 0; i < grid.length; i++) if (grid[i] > max) max = grid[i];
  const denom = Math.log(1 + max);
  for (let row = 0; row < bins; row++) {
    const src = (bins - 1 - row) * bins;
    for (let col = 0; col < bins; col++) {
      const c = grid[src + col];
      const o = (row * bins + col) * 4;
      const v = c < 0.05 ? 255 : Math.round(235 - 215 * Math.min(Math.log(1 + c) / denom, 1));
      out[o] = out[o + 1] = out[o + 2] = v; out[o + 3] = 255;
    }
  }
}

function inRing(ring: number[][], x: number, y: number): boolean {
  let c = false;
  for (let k = 0, j = ring.length - 1; k < ring.length; j = k++) {
    if ((ring[k][1] > y) !== (ring[j][1] > y) && x < ((ring[j][0] - ring[k][0]) * (y - ring[k][1])) / (ring[j][1] - ring[k][1]) + ring[k][0]) c = !c;
  }
  return c;
}

/**
 * Drawing aid for the auto gate: the density contour around a clicked point, as polygon vertices in 0..1
 * coordinates. `level` is the fraction of the plotted events lying above the contour's density (as for
 * the contour plot). Returns null when the click is outside every region at that level. The result is an
 * ordinary polygon gate that the user sees and can edit.
 */
export function contourPolygon(grid: Uint32Array, bins: number, at: number[], level: number, maxVertices = 32): number[][] | null {
  const data = Float64Array.from(grid);
  blur2({ data, width: bins, height: bins }, (2 * bins) / 256);  // 2 pixels of a 256 plot, whatever the display resolution
  const sorted = Float64Array.from(data).sort().reverse();
  let total = 0;
  for (let i = 0; i < sorted.length; i++) total += sorted[i];
  if (total <= 0) return null;
  let acc = 0, threshold = 0;
  for (let i = 0; i < sorted.length; i++) { acc += sorted[i]; if (acc >= level * total) { threshold = sorted[i]; break; } }
  if (threshold <= 0) return null;
  const shape = contours().size([bins, bins]).thresholds([threshold])(Array.from(data))[0];
  const px = at[0] * bins, py = at[1] * bins;
  for (const poly of shape?.coordinates ?? []) {
    const outer = poly[0];
    if (!inRing(outer, px, py)) continue;
    const step = Math.max(1, Math.ceil((outer.length - 1) / maxVertices));
    const out: number[][] = [];
    for (let i = 0; i < outer.length - 1; i += step) out.push([outer[i][0] / bins, outer[i][1] / bins]);
    return out.length >= 3 ? out : null;
  }
  return null;
}

/** Vertices of a gate mirrored across the diagonal: what a gate drawn on X vs Y looks like on the plot of Y vs X.
 *  The four arm ends of a spider quad (right, top, left, bottom) change places with it. Its own inverse. */
export function flipVerts(kind: string, verts: number[][]): number[][] {
  const v = verts.map(([a, b]) => [b, a]);
  return kind === "quad" && v.length === 5 ? [v[0], v[2], v[1], v[4], v[3]] : v;
}

/** A gate as it is shown on the plot with the axes the other way round (quadrants: upper left <-> lower right). */
export function flipGate<G extends { kind: string; x_channel: string | null; y_channel: string | null; quadrant: number | null; label_offset: number[]; vertices_display: number[][] }>(g: G): G & { flipped: boolean } {
  return { ...g, x_channel: g.y_channel, y_channel: g.x_channel, vertices_display: flipVerts(g.kind, g.vertices_display),
    quadrant: g.quadrant === 1 ? 3 : g.quadrant === 3 ? 1 : g.quadrant, label_offset: g.label_offset?.length === 2 ? [g.label_offset[1], g.label_offset[0]] : g.label_offset, flipped: true };
}

/** The gates of a population that a plot of x vs y shows (y null = histogram): those drawn on these axes, and on a
 *  2-D plot also those drawn with the axes the other way round, mirrored (not a Curly Quad: its arms are not symmetric). */
export function gatesOn<G extends { kind: string; parent_id: string | null; x_channel: string | null; y_channel: string | null; quadrant: number | null; label_offset: number[]; vertices_display: number[][]; curly?: boolean }>(gates: G[], popId: string | null, x: string, y: string | null): G[] {
  const out: G[] = [];
  for (const g of gates) {
    if (g.parent_id !== popId) continue;
    if (g.x_channel === x && (g.y_channel ?? null) === y) out.push(g);
    else if (y !== null && x !== y && g.x_channel === y && g.y_channel === x && !g.curly) out.push(flipGate(g));
  }
  return out;
}
