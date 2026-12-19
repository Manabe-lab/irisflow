import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { clusterNames, clusterText } from "./palettes";
import type { CSSProperties, PointerEvent as RPointerEvent } from "react";
import { api } from "./api";
import { FEATURE_MAPS, featureGradient, featureLook, onFeatureLook, paintFeature, MFI_LABELS, mfiLabel, plotLook, spreadGrid, cellCounts, paintSmooth, DENSITY_STOPS, contourBlur, contourLevels, contourStep, onContourStep, colormap, cdfLine, contourPaths, histBand, histPeak, curlyArms, contourPolygon, ellipseParams, fractionInside, paintDensity, paintClusters, paintDots, paintHistPart, spreadLabels, paintCells, paintGrid, paintHist, popSignature } from "./geometry";
import { STROKE_PT, cssColor, histShape, svgShapes } from "./plotPdf";
import type { PdfItem } from "./plotPdf";
import type { Axis, Gate, GateKind, OverlayItem, PlotLook, PlotMode, Sample, Tick, Tool } from "./types";
import { lbl, pick } from "./i18n";

const CLOSE_DIST = 0.03;
const featNum = (v: number) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en-US") : Number(v.toPrecision(3)).toString());
/** Width added to a saved image when the legend stands to the right of the plot (units of the 1040-wide image). */
export const SIDE_LEGEND = 296;
const LEG = "application/x-irisflow-legend"; // a legend entry dragged to another place in the legend

interface Props {
  sample: Sample;
  popId: string | null;
  x: string;
  y: string | null; // null = histogram of x
  gates: Gate[];
  selectedId: string | null;
  tool: Tool;
  mode: PlotMode; // 2-D rendering
  colorBy?: string | null; // mode "feature": the parameter the dots are coloured by
  colorLabel?: string;
  clusterBy?: string | null; // mode "pop": a cluster-number parameter (FlowSOM, PhenoGraph, ...) the dots are coloured by, in place of the marked populations
  clusterColor?(index: number): string; // colour of cluster number index + 1
  clusterLook?: string; // changes when those colours change
  mfiChannel?: string | null; // gate labels show the MFI of this parameter (on a histogram: its x)
  smooth: boolean; // pseudo-colour / density: smooth the counts before colouring
  autoLevel: number; // auto gate: fraction of events above the contour that becomes the gate
  onMessage(text: string): void;
  readOnly?: boolean; // layout cells: no editing, no buttons
  onRender?(fn: (() => Promise<HTMLCanvasElement | null>) | null): void; // hands out the image renderer
  cdf: boolean; // histogram only: draw the cumulative distribution instead of counts
  overlay: OverlayItem[] | null; // populations drawn on top of each other: histograms as lines, 2-D plots as coloured dots
  marks?: OverlayItem[]; // backgating: populations shown as dots of one colour on top of the 2-D display, whatever its type
  onLegend?: { menu(e: React.MouseEvent, i: number): void; color(i: number, value: string): void; move(from: number, to: number): void }; // layout plots: the legend is edited in place
  look?: PlotLook; // layout plots: grid, axis text, look of overlaid histograms
  onClusters?: (groups: number[][]) => Promise<void>; // main window: the numbers of the cluster legend are buttons; the chosen clusters become populations (one entry = one population, several numbers = their union)
  rev: number;
  accent: string;
  title: string; // used for the saved image
  xLabel: string;
  yLabel: string;
  onSelect(id: string | null): void;
  onOpen(id: string): void;
  onToolOff?(): void;  // Esc with nothing being drawn: leave the drawing tool
  onCreate(kind: GateKind, verts: number[][]): void;
  onCommit(id: string, verts: number[][]): void;
  onLabel?(id: string, offset: number[]): void; // the user dragged a gate label
  onMenu?(e: React.MouseEvent, id: string): void; // right click on a gate or its label
  onTiming(t: { grid?: number; frame?: number }): void;
}

type BoxKind = "rect" | "ellipse" | "range";
type Drag =
  | { mode: "box"; kind: BoxKind; start: number[] }
  | { mode: "pencil"; path: number[][] }
  | { mode: "move"; gate: Gate; start: number[]; orig: number[][]; last: number[][]; moved: boolean }
  | { mode: "vertex"; gate: Gate; index: number; orig: number[][]; last: number[][]; moved: boolean };

interface Edit { id: string; link: string | null; verts: number[][]; fracs: Record<string, number> }

function tickLabel(t: Tick, linear: boolean) {
  if (t.value === 0) return "0";
  if (linear) return Math.abs(t.value) >= 1000 ? `${Math.round(t.value / 1000)}K` : String(t.value);
  const exp = Math.round(Math.log10(Math.abs(t.value)));
  return <>{t.value < 0 ? "−" : ""}10<sup>{exp}</sup></>;
}

/** Tick marks to draw: on a log-like axis the marks below 100 crowd around zero, so only zero is kept there. */
function marks(axis: Axis | null): Tick[] {
  if (!axis) return [];
  const linear = axis.transform.kind === "linear";
  return axis.ticks.filter((t) => linear || t.value === 0 || Math.abs(t.value) >= 100);
}

function labelled(axis: Axis | null): Tick[] {
  if (!axis) return [];
  const linear = axis.transform.kind === "linear";
  const out: Tick[] = [];
  for (const t of axis.ticks) {
    if (!t.major) continue;
    if (!linear && t.value !== 0 && Math.abs(t.value) < 100) continue;
    if (out.length && t.pos - out[out.length - 1].pos < 0.07) {
      if (t.value === 0) out[out.length - 1] = t; // prefer the zero label when crowded
      continue;
    }
    out.push(t);
  }
  return out;
}

/** Ellipse vertices [centre, end a, end b] from the two corners of a dragged box. */
function boxEllipse(a: number[], b: number[]): number[][] {
  const cx = (a[0] + b[0]) / 2, cy = (a[1] + b[1]) / 2;
  return [[cx, cy], [cx + Math.abs(b[0] - a[0]) / 2, cy], [cx, cy + Math.abs(b[1] - a[1]) / 2]];
}

/** Keep semi-axis b perpendicular to a (the engine only uses its length). */
function normaliseEllipse(c: number[], a: number[], lb: number): number[][] {
  const ax = a[0] - c[0], ay = a[1] - c[1];
  const la = Math.hypot(ax, ay) || 1e-6;
  return [c, a, [c[0] - (ay / la) * lb, c[1] + (ax / la) * lb]];
}

export function Plot(p: Props) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const svgRef = useRef<SVGSVGElement>(null);
  const ptsRef = useRef<Float32Array>(new Float32Array(0));
  const gridRef = useRef<Uint32Array | null>(null); // last 2-D counts, used by the auto gate
  const dragRef = useRef<Drag | null>(null);
  const lastDownGate = useRef<string | null>(null); // pointer capture retargets dblclick to the svg
  const [axes, setAxes] = useState<{ x: Axis | null; y: Axis | null }>({ x: null, y: null });
  const [histMax, setHistMax] = useState(0);
  const [edit, setEdit] = useState<Edit | null>(null);
  const [draft, setDraft] = useState<number[][] | null>(null);
  const [hover, setHover] = useState<number[] | null>(null);
  const [labelEdit, setLabelEdit] = useState<{ id: string; offset: number[] } | null>(null);
  const labelDrag = useRef<{ id: string; start: number[]; orig: number[]; moved: boolean } | null>(null);
  const [loading, setLoading] = useState(false);
  const cmap = useSyncExternalStore(colormap.subscribe, colormap.get);  // repaint when the colour map is changed
  const [contour, setContour] = useState<string[]>([]);
  const [lines, setLines] = useState<{ name: string; color: string; points: string; dash?: string; base?: number }[]>([]);
  const [legend, setLegend] = useState<{ name: string; color: string; dash?: string; dot?: boolean }[]>([]);  // dot: the entry stands for coloured dots (clusters, populations), drawn as a disc instead of a line
  const look = p.look ?? {};
  const [flook, setFlook] = useState(featureLook);
  useEffect(() => onFeatureLook(() => setFlook(featureLook())), []);
  const [cstep, setCstep] = useState(contourStep);
  const [cblur, setCblur] = useState(contourBlur);
  const [mfi, setMfi] = useState(mfiLabel);
  const [plook, setPlook] = useState(plotLook);
  useEffect(() => onContourStep(() => { setCstep(contourStep()); setCblur(contourBlur()); setMfi(mfiLabel()); setPlook(plotLook()); }), []);
  const BINS = plook.res;  // pixels along each axis of the plot
  // histogram gate labels: the intensity of each gated population on the x parameter (the statistics table's values)
  const [mfiOf, setMfiOf] = useState<Record<string, number | null>>({});
  const mfiCh = p.mfiChannel ?? null;
  // the label names the parameter by its marker (the $PnS label) where there is one
  const mfiName = (() => {
    if (p.y === null || !mfiCh) return "";
    const raw = mfiCh.endsWith("@raw"), base = raw ? mfiCh.slice(0, -4) : mfiCh;
    return `${raw ? pick("補正前 ", "Uncomp. ") : ""}${p.sample.channels.find((c) => c.name === base)?.label || base} `;
  })();
  const mfiKind = mfi;
  const mfiGates = mfiCh && !look.compact ? p.gates.map((g) => g.id).join(",") : "";
  const mfiOn = !!mfiCh && !look.compact;
  // the values follow the gates: moved or reshaped (also an ancestor, or the population shown), they are fetched again
  const mfiSig = mfiOn ? `${popSignature(p.sample, p.popId)}#${p.gates.map((g) => popSignature(p.sample, g.id)).join("#")}` : "";
  const POP = "@pop";  // the shown population itself (the whole histogram), next to its gates
  useEffect(() => {
    if (!mfiOn) { setMfiOf({}); return; }
    let on = true;
    const key = mfiKind as "median" | "geomean" | "mean", ch = mfiCh!;
    const ids: [string, string | null][] = [[POP, p.popId], ...(mfiGates ? mfiGates.split(",") : []).map((id) => [id, id] as [string, string])];
    void Promise.all(ids.map(([k, id]) => api.stats(p.sample.id, [ch], id).then((r) => [k, r.stats[0]?.[key] ?? null] as const).catch(() => [k, null] as const)))
      .then((rows) => { if (on) setMfiOf(Object.fromEntries(rows)); });
    return () => { on = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mfiOn, mfiGates, mfiSig, mfiKind, mfiCh, p.sample.id, p.popId, p.rev]);
  const mfiText = (v: number) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2));
  // a thumbnail: every second tick label, small gate labels, no legend
  const thin = (ts: Tick[]) => (look.compact && ts.length > 3 ? ts.filter((_, i) => i % 2 === 0) : ts);
  const hist = p.y === null;
  const overlayKey = p.overlay ? p.overlay.map((o) => `${o.sid}:${o.pop ?? ""}:${o.sig ?? ""}`).join("|") : "";
  const overlayDots = p.overlay && p.y !== null ? `${look.dotOrder ?? "depth"}|${p.overlay.map((o) => o.depth ?? 0).join(",")}` : "";  // what decides the picture of a 2-D overlay besides its layers
  const overlayLook = p.overlay ? p.overlay.map((o) => `${o.name}:${o.color}:${o.dash ?? ""}:${o.depth ?? 0}`).join("|") : "";
  const popKey = popSignature(p.sample, p.popId);  // changes when the events of the plotted population can have changed
  const margOn = !!look.margins && !hist && !look.compact;  // layout: the histogram of each axis beside a 2-D plot

  // plot data: fetched only when what is shown changes (sample, population, axes, gates); the display type, smoothing,
  // CDF and colour map repaint the data already here, so switching them does not wait for the server
  const [data, setData] = useState<{ y: string | null; counts: Uint32Array; pts: Float32Array; hists: Uint32Array[] | null; clouds: Uint8Array | null; overlay: string | null } | null>(null);
  useEffect(() => {
    let stale = false;
    setLoading(true);
    const t0 = performance.now();
    const y = p.y;
    const overlay = p.overlay && p.overlay.length > 1 ? p.overlay : null;
    const extra = overlay && y === null ? Promise.all(overlay.map((o) => api.hist(o.sid, p.x, o.pop, BINS))) : Promise.resolve(null);
    // a 2-D overlay comes as one picture: the layer each pixel shows, decided by the server over all events
    const dots = overlay && y !== null ? api.overlayGrid(p.x, y, BINS, look.dotOrder ?? "depth", overlay.map((o) => ({ sid: o.sid, pop: o.pop, depth: o.depth ?? 0 }))) : Promise.resolve(null);
    const load = y === null
      ? Promise.all([api.hist(p.sample.id, p.x, p.popId, BINS), api.points(p.sample.id, p.x, p.x, p.popId), api.axis(p.x), null, extra, dots])
      : Promise.all([api.grid(p.sample.id, p.x, y, p.popId, BINS), api.points(p.sample.id, p.x, y, p.popId), api.axis(p.x), api.axis(y), extra, dots]);
    load
      .then(([counts, pts, ax, ay, hists, clouds]) => {
        if (stale) return;
        gridRef.current = y === null ? null : counts;
        ptsRef.current = pts;
        setAxes({ x: ax, y: ay });
        setData({ y, counts, pts, hists, clouds, overlay: overlay ? overlayKey : null });
        p.onTiming({ grid: performance.now() - t0 });
      })
      .catch(() => undefined)
      .finally(() => { if (!stale) setLoading(false); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.sample.id, p.popId, popKey, p.x, p.y, p.rev, overlayKey, overlayDots, BINS]);

  // marginal histograms: the counts of the 2-D grid summed along each axis (so they hold exactly the events the plot
  // shows, on its axes), in at most 128 bars. Each is scaled to its own peak, the two end bars left out as for a histogram.
  const margins = useMemo(() => {
    if (!margOn || !data || data.y === null || data.counts.length !== BINS * BINS) return null;
    const k = Math.max(1, Math.round(BINS / 128)), m = Math.ceil(BINS / k);
    const mx = new Float64Array(m), my = new Float64Array(m);
    for (let r = 0; r < BINS; r++) {
      const row = r * BINS, rr = Math.floor(r / k);
      for (let c = 0; c < BINS; c++) { const v = data.counts[row + c]; if (v) { mx[Math.floor(c / k)] += v; my[rr] += v; } }
    }
    const shape = (h: Float64Array, upright: boolean) => {
      const peak = histPeak(h), pts: number[][] = [[0, 1]];
      for (let i = 0; i < m; i++) {
        const v = Math.min(1, h[i] / peak) * 0.94, a = i / m, b = (i + 1) / m;
        if (upright) pts.push([a, 1 - v], [b, 1 - v]); else pts.push([v, 1 - a], [v, 1 - b]);
      }
      pts.push(upright ? [1, 1] : [0, 0]);
      return pts;
    };
    return { x: shape(mx, true), y: shape(my, false) };  // corners in the unit square of each strip, y downwards
  }, [margOn, data, BINS]);

  // backgating: the marked populations on the axes of this plot, counted over all events of the population on display
  // that are in the marked one too (so every pixel or bar that holds one of its cells is found, as the display itself is)
  // not where the dots are coloured by a parameter: the two colourings would fight over the same dots, and the
  // populations, drawn on top, would hide the parameter's colours
  const bg = p.marks?.length && !(p.y === null && (p.cdf || (p.overlay && p.overlay.length > 1))) && !(p.y !== null && p.mode === "feature") ? p.marks : null;
  const marksKey = bg ? `${p.sample.id}|${p.popId ?? ""}|${popKey}|${p.x}|${p.y ?? "hist"}|${BINS}|${bg.map((o) => `${o.pop ?? ""}:${o.sig ?? ""}`).join("|")}` : "";
  const marksLook = bg ? bg.map((o) => `${o.name}:${o.color}`).join("|") : "";
  const [markPts, setMarkPts] = useState<{ key: string; counts: Uint32Array[] } | null>(null);
  useEffect(() => {
    if (!bg) { setMarkPts(null); return; }
    let stale = false;
    const y = p.y;
    Promise.all(bg.map((o) => (y === null ? api.hist(p.sample.id, p.x, p.popId, BINS, o.pop) : api.grid(p.sample.id, p.x, y, p.popId, BINS, o.pop))))
      .then((counts) => { if (!stale) setMarkPts({ key: marksKey, counts }); }).catch(() => { if (!stale) setMarkPts(null); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [marksKey, p.rev]);

  // the values the dots are coloured by: fetched only for the "feature" display
  const featKey = p.mode === "feature" && p.y !== null && p.colorBy ? p.colorBy : "";
  const [feat, setFeat] = useState<{ key: string; pts: Float32Array; range: number[] } | null>(null);
  useEffect(() => {
    if (!featKey || p.y === null) { setFeat(null); return; }
    let stale = false;
    const key = `${p.sample.id}|${p.popId ?? ""}|${p.x}|${p.y}|${featKey}`;
    fetch(`/api/samples/${p.sample.id}/feature-points?x=${encodeURIComponent(p.x)}&y=${encodeURIComponent(p.y)}&channel=${encodeURIComponent(featKey)}${p.popId ? `&pop=${encodeURIComponent(p.popId)}` : ""}`)
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail);
        const range = (JSON.parse(r.headers.get("X-Ranges") ?? "[[0,0]]") as number[][])[0] ?? [0, 0];
        const pts = new Float32Array(await r.arrayBuffer());
        if (!stale) setFeat({ key, pts, range });
      })
      .catch((e) => { if (!stale) { setFeat(null); p.onMessage(pick(`色分けできませんでした: ${e instanceof Error ? e.message : String(e)}`, `Could not colour the dots: ${e instanceof Error ? e.message : String(e)}`)); } });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [p.sample.id, p.popId, popKey, p.x, p.y, p.rev, featKey]);
  // mode "pop" with a cluster parameter: the plotted events with their cluster numbers
  const clusKey = p.mode === "pop" && p.y !== null && p.clusterBy ? `${p.sample.id}|${p.popId ?? ""}|${p.x}|${p.y}|${p.clusterBy}` : "";
  const [clus, setClus] = useState<{ key: string; pts: Float32Array } | null>(null);
  useEffect(() => {
    if (!clusKey || p.y === null) { setClus(null); return; }
    let stale = false;
    fetch(`/api/samples/${p.sample.id}/cluster-points?x=${encodeURIComponent(p.x)}&y=${encodeURIComponent(p.y)}&cluster=${encodeURIComponent(p.clusterBy!)}${p.popId ? `&pop=${encodeURIComponent(p.popId)}` : ""}`)
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(r.statusText))))
      .then((buf) => { if (!stale) setClus({ key: clusKey, pts: new Float32Array(buf) }); })
      .catch(() => { if (!stale) setClus(null); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [clusKey, popKey, p.rev]);
  const clusOn = !!clus && !!clusKey && clus.key === clusKey;
  const featOn = !!feat && !!featKey && feat.key === `${p.sample.id}|${p.popId ?? ""}|${p.x}|${p.y}|${featKey}`;

  // drawing
  useEffect(() => {
    const ctx = canvasRef.current?.getContext("2d");
    if (!data || !ctx) return;
    const { y, counts, pts, hists, clouds } = data;
    // the layers as they are now (colours, names and order can change without new data), only while they match the data
    const overlay = data.overlay !== null && data.overlay === overlayKey ? p.overlay : null;
    let paths: string[] = [];
    let over: { name: string; color: string; points: string; dash?: string; base?: number }[] = [];
    let key: { name: string; color: string; dash?: string }[] = [];
    if (y === null && overlay && hists) {
      ctx.fillStyle = "#FFFFFF";
      ctx.fillRect(0, 0, BINS, BINS);
      key = overlay.map((o) => ({ name: o.name, color: o.color, dash: o.dash }));
      if (p.cdf) {
        over = overlay.map((_, i) => ({ ...key[i], points: cdfLine(hists[i]) }));
        setHistMax(0);
      } else {
        // FlowJo's overlay: "Auto" draws every layer on one count scale, "Modal" each to its own peak; "Offset" gives
        // each layer a band of its own, the first layer in front at the bottom
        const n = overlay.length, o = Math.min(1, Math.max(0, (look.offset ?? 0) / 100));
        const height = 0.96 / (1 + (n - 1) * o);
        const common = Math.max(...hists.map((h) => histPeak(h)));
        // "Unit Area": every layer as the share of its own events in each bin (count / all events of the layer), on
        // one scale, so that layers with different numbers of events compare by shape and height
        const totals = hists.map((h) => { let t = 0; for (let k = 0; k < h.length; k++) t += h[k]; return t || 1; });
        const share = Math.max(...hists.map((h, i) => histPeak(h) / totals[i]));
        const scaleOf = (i: number) => (look.yscale === "auto" ? common : look.yscale === "area" ? totals[i] * share : histPeak(hists[i]));
        over = overlay.map((_, i) => ({ ...key[i], base: i * o * height, points: histBand(hists[i], scaleOf(i), i * o * height, height) }));
        setHistMax(look.yscale === "auto" && o === 0 ? common : 0);
      }
    } else if (y !== null && overlay && clouds) {
      // dot plot overlay: every pixel in the colour of the layer the server chose for it
      const img = ctx.createImageData(BINS, BINS);
      img.data.fill(255);
      const rgb = overlay.map((o) => [1, 3, 5].map((k) => parseInt(o.color.slice(k, k + 2), 16) || 0));
      const labels = spreadLabels(clouds, BINS, plook.dot, (look.dotOrder ?? "depth") === "depth");  // the dot size of the plot options
      for (let row = 0; row < BINS; row++) {
        const src = (BINS - 1 - row) * BINS;
        for (let col = 0; col < BINS; col++) {
          const c = rgb[labels[src + col] - 1];
          if (!c) continue;
          const o = (row * BINS + col) * 4;
          img.data[o] = c[0]; img.data[o + 1] = c[1]; img.data[o + 2] = c[2];
        }
      }
      ctx.putImageData(img, 0, 0);
      key = overlay.map((o) => ({ name: o.name, color: o.color }));
    } else if (y === null && p.cdf) {
      ctx.fillStyle = "#FFFFFF";
      ctx.fillRect(0, 0, BINS, BINS);
      over = [{ name: "", color: "#2B4CBF", points: cdfLine(counts) }];
      setHistMax(0);
    } else if (y === null) {
      const max = paintHist(ctx, counts, BINS);
      setHistMax(max);
      if (bg && markPts && markPts.key === marksKey) {
        // the part of each bar that belongs to a marked population, on the count scale of the histogram
        for (let m = bg.length - 1; m >= 0; m--) paintHistPart(ctx, markPts.counts[m], BINS, max, bg[m].color);
        key = bg.map((o) => ({ name: o.name, color: o.color, dot: true }));
      }
    } else {
      // density displays (pseudo-colour, density) on a grid finer than 256: the colour of an event is the density of its
      // cell of the 256 grid and it covers as much of the plot as one pixel of the 256 grid does (times the dot size),
      // so the picture reads like the standard one, only placed more finely
      const fine = Math.max(1, Math.round(BINS / 256));
      const dense = (g: Uint32Array) => (plook.dot * fine <= 1 ? g : spreadGrid(cellCounts(g, BINS), BINS, plook.dot * fine));
      const img = ctx.createImageData(BINS, BINS);
      if (p.mode === "feature" && featOn && feat) {
        paintFeature(feat.pts, 3, 2, BINS, img.data, flook, plook.dot);
      } else if (p.mode === "pop" && clusOn && clus) {
        const hex = (c: string) => [1, 3, 5].map((k) => parseInt(c.slice(k, k + 2), 16) || 0);
        const seen = new Map<number, number[]>();
        const rgbOf = (id: number) => { if (id < 1) return null; let c = seen.get(id); if (!c) { c = hex(p.clusterColor ? p.clusterColor(id - 1) : "#1F77B4"); seen.set(id, c); } return c; };
        paintClusters(clus.pts, BINS, img.data, rgbOf, plook.dot);
        const cnames = clusterNames(p.sample, p.clusterBy);
        key = [...seen.keys()].sort((a, b) => a - b).map((id) => ({ name: clusterText(cnames, id), color: p.clusterColor ? p.clusterColor(id - 1) : "#1F77B4", dot: true }));
      } else if (p.mode === "pop") {
        paintDots(pts, BINS, img.data, undefined, [214, 218, 223], true, plook.dot);  // grey: the colours belong to the marked populations
      } else if (p.mode === "dot" || p.mode === "feature") {
        paintDots(pts, BINS, img.data, undefined, undefined, true, plook.dot);
      } else if (p.mode === "contour" || p.mode === "zebra") {
        const c = contourPaths(counts, BINS, contourLevels(cstep), (cblur * BINS) / 256);  // the smoothing is in pixels of a 256 plot: the same lines at every display resolution
        paths = c.paths;
        paintDots(pts, BINS, img.data, c.outside); // events outside the outermost contour are shown as dots
      } else if (p.mode === "density") {
        if (p.smooth) {
          const white = paintSmooth(counts, BINS, img.data, DENSITY_STOPS);
          if (plook.outliers) paintDots(pts, BINS, img.data, white, [0, 0, 0], false);
        } else paintDensity(dense(counts), BINS, img.data);  // the dot size of the plot options, as for pseudo-colour
      } else {
        const white = paintGrid(p.smooth ? counts : dense(counts), BINS, img.data, p.smooth);
        if (white && plook.outliers) paintDots(pts, BINS, img.data, white, [0, 0, 0], false);  // FlowJo: "Show Outliers", black dots
      }
      if (bg && markPts && markPts.key === marksKey && !(p.mode === "pop" && clusOn)) {
        // every pixel that holds a cell of a marked population takes its colour (the first one on top)
        // as large as the dots of the display, enlarged the same way: the dot display grows each dot, pseudo-colour spreads its grid
        const dotMode = p.mode === "dot" || p.mode === "feature" || p.mode === "pop", spread = !dotMode && p.mode !== "density" && p.mode !== "contour" && p.mode !== "zebra" && !p.smooth && plook.dot > 1;
        for (let m = bg.length - 1; m >= 0; m--) paintCells(spread ? spreadGrid(markPts.counts[m], BINS, plook.dot) : markPts.counts[m], BINS, img.data, [1, 3, 5].map((k) => parseInt(bg[m].color.slice(k, k + 2), 16) || 0), dotMode ? plook.dot : 1);
        key = bg.map((o) => ({ name: o.name, color: o.color, dot: true }));
      }
      ctx.putImageData(img, 0, 0);
    }
    setContour(paths);
    setLines(over);
    setLegend(key);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, p.mode, p.cdf, p.smooth, cmap, overlayKey, overlayLook, look.yscale, look.offset, look.dotOrder, marksKey, marksLook, markPts, cstep, cblur, feat, featOn, flook, plook, clus, clusOn, p.clusterLook, p.sample.keywords.CYTOWB_CLUSTER_NAMES]);

  // server result arrived: drop the local preview
  useEffect(() => { setEdit(null); setLabelEdit(null); }, [p.gates]);
  const escState = useRef({ drawing: false, tool: p.tool, off: p.onToolOff });
  escState.current = { drawing: !!draft, tool: p.tool, off: p.onToolOff };
  // leaving a drawing tool cancels the draft
  useEffect(() => { setDraft(null); setHover(null); }, [p.tool, p.x, p.y, p.popId, p.sample.id]);
  useEffect(() => {
    // Esc drops what is being drawn; with nothing being drawn it leaves the drawing tool
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (!escState.current.drawing && escState.current.tool !== "select") escState.current.off?.();
      setDraft(null); setHover(null);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const pos = (e: { clientX: number; clientY: number }): number[] => {
    const r = svgRef.current!.getBoundingClientRect();
    return [(e.clientX - r.left) / r.width, 1 - (e.clientY - r.top) / r.height];
  };

  /** Polygon drawing with Shift: the side from the previous vertex goes in 45-degree steps (as seen on screen). */
  const snap45 = (prev: number[], at: number[]): number[] => {
    const r = svgRef.current!.getBoundingClientRect();
    const dx = (at[0] - prev[0]) * r.width, dy = (at[1] - prev[1]) * r.height;
    const len = Math.hypot(dx, dy), ang = Math.round(Math.atan2(dy, dx) / (Math.PI / 4)) * (Math.PI / 4);
    return [prev[0] + (len * Math.cos(ang)) / r.width, prev[1] + (len * Math.sin(ang)) / r.height];
  };

  const vertsOf = (g: Gate): number[][] =>
    edit && (edit.id === g.id || (g.link_id !== null && g.link_id === edit.link)) ? edit.verts : g.vertices_display;
  const liveFrac = (g: Gate): number | null => (edit && g.id in edit.fracs ? edit.fracs[g.id] : null);

  const finishPolygon = (verts: number[][]) => {
    const clean = verts.filter((v, i) => i === 0 || Math.hypot(v[0] - verts[i - 1][0], v[1] - verts[i - 1][1]) > 1e-3);
    setDraft(null);
    setHover(null);
    if (clean.length >= 3) p.onCreate("polygon", clean);
  };

  const onBackgroundDown = (e: RPointerEvent<SVGSVGElement>) => {
    if (e.button !== 0) return;
    lastDownGate.current = null;
    let at = pos(e);
    if (p.tool === "polygon" && e.shiftKey && draft?.length) at = snap45(draft[draft.length - 1], at);
    if (p.tool === "rect" || p.tool === "ellipse" || p.tool === "range") {
      dragRef.current = { mode: "box", kind: p.tool, start: at };
      setDraft([at, at]);
      svgRef.current!.setPointerCapture(e.pointerId);
    } else if (p.tool === "polygon") {
      if (draft && draft.length >= 3 && Math.hypot(at[0] - draft[0][0], at[1] - draft[0][1]) < CLOSE_DIST) finishPolygon(draft);
      else setDraft([...(draft ?? []), at]);
    } else if (p.tool === "pencil") {
      dragRef.current = { mode: "pencil", path: [at] };
      setDraft([at]);
      svgRef.current!.setPointerCapture(e.pointerId);
    } else if (p.tool === "auto") {
      const poly = gridRef.current ? contourPolygon(gridRef.current, BINS, at, p.autoLevel) : null;
      if (poly) p.onCreate("polygon", poly);
      else p.onMessage(pick("クリックした位置には、その水準の等高線に囲まれた集団がありません。集団の中心付近をクリックするか、範囲を広げてください。", "No population enclosed by a contour of that level at the clicked position. Click near the centre of a population, or widen the range."));
    } else if (p.tool === "quad" || p.tool === "spider" || p.tool === "curly" || p.tool === "bisect") {
      // Spider: a crosshair that carries a point on each arm (to the edges of the plot), so the arms can be tilted
      if (p.tool === "spider") p.onCreate("quad", [at, [0.96, at[1]], [at[0], 0.96], [0.04, at[1]], [at[0], 0.04]]);
      else p.onCreate(p.tool, [at]);
    } else {
      p.onSelect(null);
    }
  };

  const startMove = (e: RPointerEvent, g: Gate) => {
    if (p.tool !== "select" || e.button !== 0) return;
    e.stopPropagation();
    p.onSelect(g.id);
    lastDownGate.current = g.id;
    dragRef.current = { mode: "move", gate: g, start: pos(e), orig: g.vertices_display, last: g.vertices_display, moved: false };
    svgRef.current!.setPointerCapture(e.pointerId);
  };

  const startVertex = (e: RPointerEvent, g: Gate, index: number, orig: number[][] = g.vertices_display) => {
    if (p.tool !== "select" || e.button !== 0) return;
    e.stopPropagation();
    if (g.kind === "quad") { p.onSelect(g.id); lastDownGate.current = null; }
    dragRef.current = { mode: "vertex", gate: g, index, orig, last: orig, moved: false };
    svgRef.current!.setPointerCapture(e.pointerId);
  };

  const onMove = (e: RPointerEvent<SVGSVGElement>) => {
    const d = dragRef.current;
    const at = pos(e);
    if (!d) {
      if (p.tool === "polygon" && draft) setHover(e.shiftKey && draft.length ? snap45(draft[draft.length - 1], at) : at);
      return;
    }
    if (d.mode === "box") { setDraft([d.start, at]); return; }
    if (d.mode === "pencil") {
      const last = d.path[d.path.length - 1];
      if (Math.hypot(at[0] - last[0], at[1] - last[1]) > 0.012) { d.path.push(at); setDraft([...d.path]); }
      return;
    }
    const g = d.gate;
    let verts: number[][];
    if (d.mode === "move") {
      const dx = at[0] - d.start[0], dy = g.kind === "range" ? 0 : at[1] - d.start[1];
      verts = d.orig.map(([vx, vy]) => [vx + dx, vy + dy]);
    } else if (g.kind === "range") {
      verts = d.orig.map((v, i) => (i === d.index ? [at[0], v[1]] : v));
    } else if (g.kind === "ellipse") {
      const c = d.orig[0];
      const e0 = ellipseParams(d.orig);
      if (d.index === 1 || d.index === 3) {
        verts = normaliseEllipse(c, d.index === 1 ? at : [2 * c[0] - at[0], 2 * c[1] - at[1]], e0.lb);
      } else {
        const lb = Math.max(Math.abs(-(at[0] - c[0]) * e0.uy + (at[1] - c[1]) * e0.ux), 0.005);
        verts = normaliseEllipse(c, d.orig[1], lb);
      }
    } else if (g.kind === "quad" && d.index === 0 && d.orig.length === 5) {
      // the arms keep their direction; an arm point that would leave the plot slides back along its arm
      verts = d.orig.map((v, i) => {
        if (i === 0) return at;
        const ax = v[0] - d.orig[0][0], ay = v[1] - d.orig[0][1];
        let t = 1;
        for (const [c, a] of [[at[0], ax], [at[1], ay]]) {
          if (a > 0) t = Math.min(t, (0.98 - c) / a);
          if (a < 0) t = Math.min(t, (0.02 - c) / a);
        }
        t = Math.max(t, 0.05);
        return [at[0] + ax * t, at[1] + ay * t];
      });
    } else {
      verts = d.orig.map((v, i) => (i === d.index ? at : v));
    }
    d.moved = true;
    d.last = verts;
    const t0 = performance.now();
    const fracs: Record<string, number> = {};
    const linked = g.link_id ? p.gates.filter((o) => o.link_id === g.link_id) : [g];
    for (const o of linked) fracs[o.id] = fractionInside(ptsRef.current, o.kind, verts, o.quadrant, !!o.curly);
    p.onTiming({ frame: performance.now() - t0 });
    setEdit({ id: g.id, link: g.link_id, verts, fracs });
  };

  const onUp = (e: RPointerEvent<SVGSVGElement>) => {
    const d = dragRef.current;
    if (!d) return;
    dragRef.current = null;
    svgRef.current!.releasePointerCapture(e.pointerId);
    if (d.mode === "box") {
      const at = pos(e);
      setDraft(null);
      const wide = Math.abs(at[0] - d.start[0]) > 0.01, tall = Math.abs(at[1] - d.start[1]) > 0.01;
      if (d.kind === "range") { if (wide) p.onCreate("range", [[d.start[0], 0], [at[0], 1]]); }
      else if (wide && tall) p.onCreate(d.kind, d.kind === "ellipse" ? boxEllipse(d.start, at) : [d.start, at]);
      return;
    }
    if (d.mode === "pencil") {
      setDraft(null);
      if (d.path.length >= 3) p.onCreate("polygon", d.path);
      return;
    }
    if (d.moved) p.onCommit(d.gate.id, d.last);
  };

  const rectShape = (verts: number[][]) => ({
    x: Math.min(verts[0][0], verts[1][0]), y: Math.min(verts[0][1], verts[1][1]),
    width: Math.abs(verts[1][0] - verts[0][0]), height: Math.abs(verts[1][1] - verts[0][1]),
  });
  const ellipseShape = (verts: number[][]) => {
    const e = ellipseParams(verts);
    return { cx: e.cx, cy: e.cy, rx: e.la, ry: e.lb, transform: `rotate(${(Math.atan2(e.uy, e.ux) * 180) / Math.PI} ${e.cx} ${e.cy})` };
  };

  /** Handle positions: [vertex index, x, y]. */
  const handles = (g: Gate, verts: number[][]): number[][] => {
    if (g.kind === "ellipse") {
      // both ends of both axes (FlowJo: four handles); 3 and 4 are the ends opposite to 1 and 2
      const [c, a, b] = verts;
      return [[1, a[0], a[1]], [2, b[0], b[1]], [3, 2 * c[0] - a[0], 2 * c[1] - a[1]], [4, 2 * c[0] - b[0], 2 * c[1] - b[1]]];
    }
    if (g.kind === "range") return [[0, verts[0][0], 0.5], [1, verts[1][0], 0.5]];
    return verts.map((v, i) => [i, v[0], v[1]]);
  };

  const labelStyle = (g: Gate, verts: number[][]): CSSProperties => {
    const [ox, oy] = labelEdit?.id === g.id ? labelEdit.offset : g.label_offset ?? [0, 0];
    if (g.kind === "quad") {
      const left = g.quadrant === 1 || g.quadrant === 4, top = g.quadrant === 1 || g.quadrant === 2;
      return { [left ? "left" : "right"]: `${1 + (left ? ox : -ox) * 100}%`, [top ? "top" : "bottom"]: `${1 + (top ? -oy : oy) * 100}%`, transform: "none" };
    }
    // the middle of the gate (FlowJo): centre of the box or ellipse, area centroid of a polygon; a range label sits near the top
    let cx: number, cy: number;
    if (g.kind === "ellipse") {
      const e = ellipseParams(verts); cx = e.cx; cy = e.cy;
    } else if (g.kind === "range") {
      cx = (verts[0][0] + verts[1][0]) / 2; cy = 0.9;
    } else if (g.kind === "polygon" && verts.length >= 3) {
      let a = 0, sx = 0, sy = 0;
      verts.forEach((v, k) => { const w = verts[(k + 1) % verts.length], c = v[0] * w[1] - w[0] * v[1]; a += c; sx += (v[0] + w[0]) * c; sy += (v[1] + w[1]) * c; });
      if (Math.abs(a) > 1e-12) { cx = sx / (3 * a); cy = sy / (3 * a); }
      else { cx = verts.reduce((t, v) => t + v[0], 0) / verts.length; cy = verts.reduce((t, v) => t + v[1], 0) / verts.length; }
    } else {
      const xs = verts.map((v) => v[0]), ys = verts.map((v) => v[1]);
      cx = (Math.min(...xs) + Math.max(...xs)) / 2; cy = (Math.min(...ys) + Math.max(...ys)) / 2;
    }
    // a gate that reaches beyond the axes keeps its label inside the plot
    return { left: `${(Math.min(Math.max(cx, 0.08), 0.92) + ox) * 100}%`, top: `${(Math.min(Math.max(1 - cy, 0.04), 0.96) - oy) * 100}%` };
  };

  const SUP: Record<string, string> = { "0": "⁰", "1": "¹", "2": "²", "3": "³", "4": "⁴", "5": "⁵", "6": "⁶", "7": "⁷", "8": "⁸", "9": "⁹" };
  const tickText = (t: Tick, linear: boolean) => {
    if (t.value === 0) return "0";
    if (linear) return Math.abs(t.value) >= 1000 ? `${Math.round(t.value / 1000)}K` : String(t.value);
    const exp = String(Math.round(Math.log10(Math.abs(t.value)))).split("").map((c) => SUP[c] ?? c).join("");
    return `${t.value < 0 ? "−" : ""}10${exp}`;
  };

  /** Render what the plot shows (data, gates, labels, axes) to a canvas. */
  const renderImage = async (): Promise<HTMLCanvasElement | null> => {
    const svg = svgRef.current, data = canvasRef.current;
    if (!svg || !data) return null;
    // with marginal histograms the plot is smaller by their depth, so that the image keeps its size
    const MG = margins ? Math.round(900 / 7) : 0;
    const S = 900 - MG, L = 110, T = 56 + MG, R = 30, B = 96;
    const sideLegend = (look.legend === "side" || look.legend === "below") && !look.compact && legend.some((l) => l.name);  // a saved image has the legend at the right in both cases
    const LX = sideLegend ? L + S + MG + 14 : L + S - 312;  // left edge of the legend
    const out = document.createElement("canvas");
    out.width = L + S + MG + R + (sideLegend ? SIDE_LEGEND : 0); out.height = T + S + B;
    const ctx = out.getContext("2d")!;
    ctx.fillStyle = "#FFFFFF"; ctx.fillRect(0, 0, out.width, out.height);
    if (margins) {
      ctx.fillStyle = "#9DB4E8";
      const fill = (pts: number[][], x0: number, y0: number, w: number, h: number) => { ctx.beginPath(); pts.forEach(([a, b], i) => (i ? ctx.lineTo(x0 + a * w, y0 + b * h) : ctx.moveTo(x0 + a * w, y0 + b * h))); ctx.closePath(); ctx.fill(); };
      fill(margins.x, L, T - MG, S, MG - 2);
      fill(margins.y, L + S + 2, T, MG - 2, S);
    }
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(data, L, T, S, S);
    // the gate overlay is vector: render the live SVG at the output size
    const clone = svg.cloneNode(true) as SVGSVGElement;
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    clone.setAttribute("width", String(S)); clone.setAttribute("height", String(S));
    clone.querySelectorAll(".gate-handle").forEach((n) => n.remove());
    const url = URL.createObjectURL(new Blob([new XMLSerializer().serializeToString(clone)], { type: "image/svg+xml" }));
    try {
      const img = new Image();
      await new Promise((ok, ng) => { img.onload = ok; img.onerror = ng; img.src = url; });
      ctx.imageSmoothingEnabled = true;
      ctx.drawImage(img, L, T, S, S);
    } finally { URL.revokeObjectURL(url); }
    ctx.strokeStyle = "#1F2328"; ctx.lineWidth = 2; ctx.strokeRect(L, T, S, S);
    const fk = Math.min(18, Math.max(7, look.font ?? 11)) / 11, ink = look.fcolor ?? "#1F2328"; // axis text as set for a layout plot
    ctx.fillStyle = ink; ctx.font = `${look.compact ? 34 : Math.round(22 * fk)}px system-ui, sans-serif`; // a thumbnail is drawn small: larger tick text keeps it readable
    ctx.textAlign = "center"; ctx.textBaseline = "top";
    for (const t of marks(axes.x)) ctx.fillRect(L + t.pos * S - 1, T + S, 2, t.major ? 10 : 5);
    for (const t of thin(labelled(axes.x))) {
      ctx.fillText(tickText(t, !!xLinear), L + t.pos * S, T + S + 14);
    }
    ctx.textAlign = "right"; ctx.textBaseline = "middle";
    if (hist) {
      if (histMax > 0) ctx.fillText(histMax.toLocaleString("en-US"), L - 12, T + S * 0.04);
      ctx.fillText("0", L - 12, T + S);
    } else {
      for (const t of marks(axes.y)) ctx.fillRect(L - (t.major ? 10 : 5), T + (1 - t.pos) * S - 1, t.major ? 10 : 5, 2);
      for (const t of thin(labelled(axes.y))) {
        ctx.fillText(tickText(t, !!yLinear), L - 14, T + (1 - t.pos) * S);
      }
    }
    ctx.font = `600 ${look.compact ? 28 : Math.round(24 * fk)}px system-ui, sans-serif`;
    ctx.textAlign = "center"; ctx.textBaseline = "alphabetic";
    ctx.fillText(p.xLabel, L + S / 2, T + S + 78, S);
    ctx.save(); ctx.translate(30, T + S / 2); ctx.rotate(-Math.PI / 2); ctx.fillText(p.yLabel, 0, 0, S); ctx.restore();
    ctx.fillStyle = "#1F2328"; ctx.font = "600 24px system-ui, sans-serif";
    ctx.textAlign = "left"; ctx.fillText(p.title, L, 36);
    // gate labels
    ctx.font = "20px system-ui, sans-serif"; ctx.textBaseline = "middle";
    const area = svg.getBoundingClientRect();
    svg.parentElement?.querySelectorAll<HTMLElement>(".gate-label").forEach((el) => {
      const r = el.getBoundingClientRect();
      const k = S / area.width;
      let x0 = L + (r.left - area.left) * k, y0 = T + (r.top - area.top) * k, w = r.width * k, h = r.height * k;
      if (!look.compact) {
        // the text has a fixed size here, so on a plot that is small on the screen (a layout) the box scaled from
        // the screen would be far larger than its text and hide the events: no larger than the text needs
        const w2 = Math.min(w, ctx.measureText((el.textContent ?? "").trim()).width + 14), h2 = Math.min(h, 30);
        // kept at the side it is anchored to: a quadrant label in its corner, the population's MFI in its corner, the rest by their middle
        const mfi = el.classList.contains("pop-mfi"), corner = el.style.transform === "none";
        const ax = mfi ? (el.classList.contains("left") ? 0 : 1) : corner ? (el.style.right ? 1 : 0) : 0.5;
        const ay = mfi ? 0 : corner ? (el.style.bottom ? 1 : 0) : 0.5;
        x0 += (w - w2) * ax; y0 += (h - h2) * ay; w = w2; h = h2;
      }
      ctx.fillStyle = "rgba(255,255,255,0.92)"; ctx.fillRect(x0, y0, w, h);
      ctx.strokeStyle = "#8A9199"; ctx.lineWidth = 1; ctx.strokeRect(x0, y0, w, h);
      ctx.fillStyle = "#1F2328"; ctx.textAlign = "left";
      if (look.compact) ctx.font = `${Math.round(parseFloat(getComputedStyle(el).fontSize) * k)}px system-ui, sans-serif`; // as large as on the screen
      if (look.compact) ctx.fillText((el.textContent ?? "").trim(), x0 + 6 * k, y0 + h / 2, w - 8 * k);
      else ctx.fillText((el.textContent ?? "").trim(), x0 + Math.min(7, 6 * k), y0 + h / 2, w - Math.min(12, 8 * k));
    });
    if (featOn && feat && !look.compact) {
      // the colour bar, as on the screen
      const w = 260, x0 = L + S - w - 16, y0 = T + 12;
      ctx.fillStyle = "rgba(255,255,255,0.9)"; ctx.fillRect(x0 - 10, y0 - 6, w + 20, 86);
      ctx.fillStyle = "#1F2328"; ctx.font = "20px system-ui, sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "top";
      ctx.fillText(p.colorLabel ?? p.colorBy ?? "", x0, y0, w);
      const grad = ctx.createLinearGradient(x0, 0, x0 + w, 0);
      const stops = (FEATURE_MAPS[flook.map] ?? FEATURE_MAPS.seurat).stops;
      stops.forEach((c, i) => grad.addColorStop(i / (stops.length - 1), `rgb(${c.join(",")})`));
      ctx.fillStyle = grad; ctx.fillRect(x0, y0 + 28, w, 16);
      ctx.fillStyle = "#1F2328"; ctx.font = "18px system-ui, sans-serif";
      ctx.fillText(featNum(feat.range[0]), x0, y0 + 50); ctx.textAlign = "right"; ctx.fillText(featNum(feat.range[1]), x0 + w, y0 + 50);
      ctx.textBaseline = "middle";
    }
    if (!look.compact && legend.some((l) => l.name)) {
      ctx.textAlign = "left";
      ctx.fillStyle = "rgba(255,255,255,0.9)"; ctx.fillRect(LX, T + 6, 306, legend.length * 30 + 8);
      legend.forEach((l, i) => {
        if (l.dot) { ctx.fillStyle = l.color; ctx.beginPath(); ctx.arc(LX + 28, T + 22 + i * 30, 9, 0, 2 * Math.PI); ctx.fill(); }
        else {
          ctx.strokeStyle = l.color; ctx.lineWidth = 5; ctx.setLineDash(l.dash ? l.dash.split(" ").map((v) => Number(v) * 1.6) : []);
          ctx.beginPath(); ctx.moveTo(LX + 12, T + 22 + i * 30); ctx.lineTo(LX + 44, T + 22 + i * 30); ctx.stroke(); ctx.setLineDash([]);
        }
        ctx.fillStyle = "#1F2328"; ctx.fillText(l.name, LX + 54, T + 22 + i * 30, 248);
      });
    }
    return out;
  };

  const renderRef = useRef(renderImage);
  renderRef.current = renderImage;
  useEffect(() => {
    p.onRender?.(() => renderRef.current());
    return () => p.onRender?.(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const savePng = async () => {
    const out = await renderImage();
    if (!out) return;
    const a = document.createElement("a");
    a.href = out.toDataURL("image/png");
    a.download = `${p.title.replace(/[^\p{L}\p{N}+._ -]+/gu, "_")}.png`;
    a.click();
  };

  /** What the plot shows as drawing parts for a PDF: the same page as the PNG, with text and outlines kept as vector. */
  const renderScene = (): { width: number; height: number; scale: number; items: PdfItem[] } | null => {
    const svg = svgRef.current, canvas = canvasRef.current;
    if (!svg || !canvas) return null;
    const S = 900, L = 110, T = 56, R = 30, B = 96, K = 1 / 3; // K: points per unit
    const pt = (px: number) => px * K;
    const INK = [31, 35, 40], items: PdfItem[] = [];
    const fk = Math.min(18, Math.max(7, look.font ?? 11)) / 11, ink = cssColor(look.fcolor ?? "") ?? INK;
    const box = (x: number, y: number, w: number, h: number) => [[x, y], [x + w, y], [x + w, y + h], [x, y + h]];
    if (!hist) {
      // dots / density: an image, enlarged without smoothing so that a PDF reader does not blur the pixels
      const big = document.createElement("canvas");
      big.width = big.height = BINS * 4;
      const bctx = big.getContext("2d")!;
      bctx.imageSmoothingEnabled = false;
      bctx.drawImage(canvas, 0, 0, big.width, big.height);
      items.push({ kind: "image", x: L, y: T, w: S, h: S, data: big.toDataURL("image/png") });
    } else if (data && data.y === null && lines.length === 0) {
      items.push(...histShape(data.counts, histPeak(data.counts), L, T, S));
    }
    items.push(...svgShapes(svg, L, T, S));
    items.push({ kind: "path", subpaths: [box(L, T, S, S)], closed: true, stroke: INK, width: 0.7 });
    const tick = (t: Tick, linear: boolean): { text: string; math?: boolean } => {
      if (t.value === 0 || linear) return { text: tickText(t, linear) };
      return { text: `${t.value < 0 ? "-" : ""}10^{${Math.round(Math.log10(Math.abs(t.value)))}}`, math: true };
    };
    const tsize = pt(22 * fk), tmark = (x0: number, y0: number, x1: number, y1: number): PdfItem => ({ kind: "path", subpaths: [[[x0, y0], [x1, y1]]], stroke: ink, width: 0.5 });
    for (const t of marks(axes.x)) items.push(tmark(L + t.pos * S, T + S, L + t.pos * S, T + S + (t.major ? 10 : 5)));
    for (const t of labelled(axes.x)) items.push({ kind: "text", x: L + t.pos * S, y: T + S + 14 + 18 * fk, ...tick(t, !!xLinear), size: tsize, color: ink, ha: "center", va: "baseline" });
    if (hist) {
      if (histMax > 0) items.push({ kind: "text", x: L - 12, y: T + S * 0.04, text: histMax.toLocaleString("en-US"), size: tsize, color: ink, ha: "right", va: "center_baseline" });
      items.push({ kind: "text", x: L - 12, y: T + S, text: "0", size: tsize, color: ink, ha: "right", va: "center_baseline" });
    } else {
      for (const t of marks(axes.y)) items.push(tmark(L - (t.major ? 10 : 5), T + (1 - t.pos) * S, L, T + (1 - t.pos) * S));
      for (const t of labelled(axes.y)) items.push({ kind: "text", x: L - 14, y: T + (1 - t.pos) * S, ...tick(t, !!yLinear), size: tsize, color: ink, ha: "right", va: "center_baseline" });
    }
    items.push({ kind: "text", x: L + S / 2, y: T + S + 78, text: p.xLabel, size: pt(24 * fk), color: ink, weight: "bold", ha: "center", va: "baseline" });
    items.push({ kind: "text", x: 30, y: T + S / 2, text: p.yLabel, size: pt(24 * fk), color: ink, weight: "bold", ha: "center", va: "baseline", rotate: 90 });
    items.push({ kind: "text", x: L, y: 36, text: p.title, size: pt(24), color: INK, weight: "bold", ha: "left", va: "baseline" });
    const area = svg.getBoundingClientRect();
    svg.parentElement?.querySelectorAll<HTMLElement>(".gate-label").forEach((el) => {
      const r = el.getBoundingClientRect(), k = S / area.width;
      items.push({ kind: "text", x: L + (r.left + r.width / 2 - area.left) * k, y: T + (r.top + r.height / 2 - area.top) * k,
        text: (el.textContent ?? "").replace(/\s+/g, " ").trim(), size: pt(20), color: INK, ha: "center", va: "center_baseline", box: true });
    });
    if (featOn && feat) {
      const w = 260, x0 = L + S - w - 16, y0 = T + 12;
      items.push({ kind: "path", subpaths: [box(x0 - 10, y0 - 6, w + 20, 86)], closed: true, fill: [255, 255, 255, 0.9] });
      items.push({ kind: "text", x: x0, y: y0 + 18, text: p.colorLabel ?? p.colorBy ?? "", size: pt(20), color: INK });
      const bar = document.createElement("canvas");
      bar.width = 256; bar.height = 4;
      const g = bar.getContext("2d")!, grad = g.createLinearGradient(0, 0, 256, 0);
      const stops = (FEATURE_MAPS[flook.map] ?? FEATURE_MAPS.seurat).stops;
      stops.forEach((c, i) => grad.addColorStop(i / (stops.length - 1), `rgb(${c.join(",")})`));
      g.fillStyle = grad; g.fillRect(0, 0, 256, 4);
      items.push({ kind: "image", x: x0, y: y0 + 28, w, h: 16, data: bar.toDataURL("image/png") });
      items.push({ kind: "text", x: x0, y: y0 + 66, text: featNum(feat.range[0]), size: pt(18), color: INK });
      items.push({ kind: "text", x: x0 + w, y: y0 + 66, text: featNum(feat.range[1]), size: pt(18), color: INK, ha: "right" });
    }
    const sideLegend = (look.legend === "side" || look.legend === "below") && legend.some((l) => l.name);
    if (legend.some((l) => l.name)) {
      const LX = sideLegend ? L + S + 14 : L + S - 312;
      items.push({ kind: "path", subpaths: [box(LX, T + 6, 306, legend.length * 30 + 8)], closed: true, fill: [255, 255, 255, 0.9] });
      legend.forEach((l, i) => {
        const y = T + 22 + i * 30;
        if (l.dot) items.push({ kind: "path", subpaths: [Array.from({ length: 32 }, (_, k) => [LX + 28 + 9 * Math.cos((k * Math.PI) / 16), y + 9 * Math.sin((k * Math.PI) / 16)])], closed: true, fill: cssColor(l.color) ?? INK });
        else items.push({ kind: "path", subpaths: [[[LX + 12, y], [LX + 44, y]]], stroke: cssColor(l.color) ?? INK, width: 1.5, dash: l.dash ? l.dash.split(" ").map((v) => Number(v) * STROKE_PT) : undefined });
        items.push({ kind: "text", x: LX + 54, y, text: l.name, size: pt(20), color: INK, va: "center_baseline" });
      });
    }
    return { width: L + S + R + (sideLegend ? SIDE_LEGEND : 0), height: T + S + B, scale: K, items };
  };

  const savePdf = async () => {
    try {
      const scene = renderScene();
      if (!scene) return;
      const r = await fetch("/api/plot/pdf", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(scene) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail);
      const url = URL.createObjectURL(await r.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `${p.title.replace(/[^\p{L}\p{N}+._ -]+/gu, "_")}.pdf`;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10000);
    } catch (e) {
      p.onMessage(pick(`PDF を保存できませんでした: ${e instanceof Error ? e.message : String(e)}`, `Could not save the PDF: ${e instanceof Error ? e.message : String(e)}`));
    }
  };

  const copyPng = async () => {
    try {
      const out = await renderImage();
      const blob = out && await new Promise<Blob | null>((ok) => out.toBlob(ok, "image/png"));
      if (!blob) throw new Error("no image");
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      p.onMessage(pick("プロットの画像をクリップボードにコピーしました", "Copied the plot image to the clipboard"));
    } catch {
      p.onMessage(pick("この環境ではクリップボードへコピーできませんでした。PNG で保存してください。", "Could not copy to the clipboard in this environment. Save it as PNG instead."));
    }
  };

  const xLinear = axes.x?.transform.kind === "linear";
  const yLinear = axes.y?.transform.kind === "linear";
  const seenLinks = new Set<string>();

  // clusters chosen in the legend, to make populations of
  const [cpick, setCpick] = useState<number[]>([]);
  const [cbusy, setCbusy] = useState(false);
  useEffect(() => setCpick([]), [p.sample.id, p.popId, p.clusterBy]);
  const cpickOn = !!p.onClusters && p.mode === "pop" && clusOn && look.legend === "below" && !look.compact;
  const cmake = (groups: number[][]) => { setCbusy(true); void p.onClusters!(groups).then(() => setCpick([])).finally(() => setCbusy(false)); };
  const sideLegendOn = look.legend === "side" && !look.compact;
  const belowLegendOn = look.legend === "below" && !look.compact;
  const legendEl = legend.some((l) => l.name) && (
          <div className={`legend${p.onLegend ? " live" : ""}${look.legend === "side" ? " side" : ""}${belowLegendOn ? " below" : ""}`}>
            {legend.map((l, i) => {
              const sw = l.dash ? { background: `repeating-linear-gradient(90deg, ${l.color} 0 ${l.dash === "2 3" ? 2 : 5}px, transparent 0 ${l.dash === "2 3" ? 4 : 8}px)` } : { background: l.color };
              const on = p.onLegend;
              if (cpickOn) { const id = parseInt(l.name, 10), sel = cpick.includes(id); return (
                <button key={i} type="button" aria-pressed={sel} className={sel ? "on" : ""} title={pick(`クラスタ ${l.name}: クリックで選ぶ / 外す(選んだクラスタを集団にできます)`, `Cluster ${l.name}: click to choose or drop it (the chosen clusters can be made into populations)`)}
                  onClick={() => setCpick((o) => (sel ? o.filter((c) => c !== id) : [...o, id].sort((x, y) => x - y)))}><span className={`swatch${l.dot ? " dot" : ""}`} style={sw} />{l.name}</button>); }
              if (!on) return <div key={i}><span className={`swatch${l.dot ? " dot" : ""}`} style={sw} />{l.name}</div>;
              // FlowJo: click the colour box, right click the name, drag the name up or down
              return (
                <div key={i} draggable title={pick("色の四角をクリック: 色。右クリック: 線種など。上下にドラッグ: 重ね順", "Click the colour box: colour. Right-click: line style and more. Drag up or down: drawing order")}
                  onDragStart={(e) => { e.dataTransfer.setData(LEG, String(i)); e.dataTransfer.effectAllowed = "move"; }}
                  onDragOver={(e) => { if (e.dataTransfer.types.includes(LEG)) { e.preventDefault(); e.stopPropagation(); e.dataTransfer.dropEffect = "move"; } }}
                  onDrop={(e) => { const raw = e.dataTransfer.getData(LEG); if (raw === "") return; e.preventDefault(); e.stopPropagation(); if (Number(raw) !== i) on.move(Number(raw), i); }}
                  onContextMenu={(e) => { e.preventDefault(); e.stopPropagation(); on.menu(e, i); }}>
                  <label className="swatch" style={sw}><input type="color" aria-label={pick(`${l.name} の色`, `Colour of ${l.name}`)} defaultValue={l.color} ref={(el) => { if (el && document.activeElement !== el) el.value = l.color; }} onChange={(e) => on.color(i, e.target.value)} /></label>{l.name}
                </div>
              );
            })}
            {cpickOn && (
              <span className="legend-make">
                {cpick.length === 0 ? <span className="note">{pick("番号を押して選ぶと、そのクラスタを集団にできます", "Click numbers to choose clusters and make populations of them")}</span> : <>
                  <button type="button" className="make" disabled={cbusy} title={pick("選んだクラスタ 1 つにつき集団を 1 つ作ります", "Makes one population for each chosen cluster")} onClick={() => cmake(cpick.map((c) => [c]))}>{cpick.length > 1 ? pick(`${cpick.length} 個をそれぞれ集団にする`, `One population each (${cpick.length})`) : pick(`クラスタ ${cpick[0]} を集団にする`, `Make a population of cluster ${cpick[0]}`)}</button>
                  {cpick.length > 1 && <button type="button" className="make" disabled={cbusy} title={pick("選んだクラスタを合わせた集団を 1 つ作ります(もとになる各クラスタの集団もできます)", "Makes a single population of all the chosen clusters together (the population of each cluster is made too)")} onClick={() => cmake([cpick])}>{lbl("1 つの集団にまとめる")}</button>}
                  <button type="button" className="make plain" disabled={cbusy} onClick={() => setCpick([])}>{lbl("選択を外す")}</button>
                </>}
              </span>
            )}
          </div>
        );
  return (
    <div className={`plot-grid${look.compact ? " compact" : ""}${sideLegendOn ? " legend-side" : ""}${margOn ? " margins" : ""}`}>
      {margOn && <div className="marg-x" aria-hidden="true">{margins && <svg viewBox="0 0 1 1" preserveAspectRatio="none"><polygon points={margins.x.map((q) => q.join(",")).join(" ")} /></svg>}</div>}
      <div className="yticks" style={p.look ? { fontSize: look.font, color: look.fcolor } : undefined}>
        {hist
          ? histMax > 0 ? <><span style={{ top: "4%" }}>{histMax.toLocaleString("en-US")}</span><span style={{ top: "100%" }}>0</span></>
            : lines.length > 0 && <>{!(look.offset && !p.cdf) && <span style={{ top: "4%" }}>{p.cdf ? "100%" : pick("最大", "Max")}</span>}<span style={{ top: "100%" }}>0</span></>
          : <>
            {marks(axes.y).map((t) => <i key={`m${t.value}`} className={t.major ? "major" : ""} style={{ top: `${(1 - t.pos) * 100}%` }} />)}
            {thin(labelled(axes.y)).map((t) => (
              <span key={t.value} style={{ top: `${(1 - t.pos) * 100}%` }}>{tickLabel(t, !!yLinear)}</span>
            ))}
          </>}
      </div>
      <div className={`plot-area tool-${p.tool}${p.readOnly ? " read-only" : ""}${p.readOnly && p.onLabel ? " labels-live" : ""}`}>
        <canvas ref={canvasRef} width={BINS} height={BINS} />
        <svg ref={svgRef} viewBox="0 0 1 1" preserveAspectRatio="none"
          onPointerDown={onBackgroundDown} onPointerMove={onMove} onPointerUp={onUp}
          onDoubleClick={() => {
            if (p.tool === "polygon" && draft) finishPolygon(draft);
            else if (p.tool === "select" && lastDownGate.current) p.onOpen(lastDownGate.current);
          }}>
          <g transform="matrix(1 0 0 -1 0 1)">
            {contour.map((d, i) => (
              <path key={i} d={d} fill={p.mode === "zebra" ? (i % 2 === 0 ? "#2B4CBF" : "#FFFFFF") : "none"} fillRule="evenodd"
                stroke="#2B4CBF" strokeWidth={1} vectorEffect="non-scaling-stroke" pointerEvents="none" />
            ))}
            {look.grid && <g className="plot-gridlines" pointerEvents="none">
              {(axes.x?.ticks ?? []).filter((t) => t.major && t.pos > 0.001 && t.pos < 0.999).map((t) => <line key={`x${t.value}`} x1={t.pos} y1={0} x2={t.pos} y2={1} stroke="#C4C9D1" strokeWidth={1} vectorEffect="non-scaling-stroke" />)}
              {(hist ? [0.24, 0.48, 0.72].map((v) => ({ pos: v, value: v })) : (axes.y?.ticks ?? []).filter((t) => t.major && t.pos > 0.001 && t.pos < 0.999)).map((t) => <line key={`y${t.value}`} x1={0} y1={t.pos} x2={1} y2={t.pos} stroke="#C4C9D1" strokeWidth={1} vectorEffect="non-scaling-stroke" />)}
            </g>}
            {/* back to front, so that the first layer is drawn last */}
            {lines.map((_, k) => { const i = lines.length - 1 - k, l = lines[i]; return (
              <g key={i} pointerEvents="none">
                {look.fill && l.base !== undefined && <polygon points={`0,${l.base} ${l.points} 1,${l.base}`} fill={l.color} fillOpacity={0.28} stroke="none" />}
                <polyline points={l.points} fill="none" stroke={l.color} strokeWidth={look.weight ?? 1.75} strokeDasharray={l.dash || undefined} strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
              </g>
            ); })}
            {p.gates.map((g) => {
              const verts = vertsOf(g);
              const linkSelected = g.link_id !== null && p.gates.some((o) => o.link_id === g.link_id && o.id === p.selectedId);
              const selected = g.id === p.selectedId || linkSelected;
              if (g.kind === "quad") {
                if (seenLinks.has(g.link_id!)) return null;
                seenLinks.add(g.link_id!);
                const owner = p.gates.find((o) => o.link_id === g.link_id && o.id === p.selectedId) ?? g;
                const [cx, cy] = verts[0];
                const line = { stroke: selected ? p.accent : "#3A4149", strokeWidth: selected ? 2 : 1.25, vectorEffect: "non-scaling-stroke" as const, pointerEvents: "none" as const };
                // arm points: stored ones for a spider, otherwise the ends of the straight arms (drawing only)
                const arms = verts.length === 5 ? verts : [verts[0], [0.96, cy], [cx, 0.96], [0.04, cy], [cx, 0.04]];
                return (
                  <g key={g.link_id}>
                    {g.curly
                      // Curly Quad: straight to the left and downwards, curved to the right and upwards
                      ? <>
                        <line x1={cx} y1={cy} x2={cx - 3} y2={cy} {...line} /><line x1={cx} y1={cy} x2={cx} y2={cy - 3} {...line} />
                        {curlyArms(cx, cy).map((pts, i) => <polyline key={i} points={pts} fill="none" {...line} />)}
                      </>
                      : arms.slice(1).map((a, i) => {
                        const len = Math.hypot(a[0] - cx, a[1] - cy) || 1;
                        return <line key={i} x1={cx} y1={cy} x2={cx + ((a[0] - cx) / len) * 3} y2={cy + ((a[1] - cy) / len) * 3} {...line} />;
                      })}
                    {p.tool === "select" && (
                      <circle cx={cx} cy={cy} r={0.013} fill="#FFFFFF" stroke={selected ? p.accent : "#3A4149"} strokeWidth={1.5}
                        vectorEffect="non-scaling-stroke" className="gate-handle" onPointerDown={(e) => startVertex(e, owner, 0)} />
                    )}
                    {/* only a spider has handles on its arms; a quad stays at right angles (as in FlowJo) */}
                    {p.tool === "select" && selected && !g.curly && verts.length === 5 && arms.slice(1).map((a, i) => (
                      <circle key={i} cx={a[0]} cy={a[1]} r={0.011} fill="#FFFFFF" stroke={p.accent} strokeWidth={1.5}
                        vectorEffect="non-scaling-stroke" className="gate-handle arm" onPointerDown={(e) => startVertex(e, owner, i + 1, arms)} />
                    ))}
                  </g>
                );
              }
              const common = {
                fill: selected ? "rgba(15,118,110,0.06)" : "transparent",
                stroke: selected ? p.accent : "#3A4149",
                strokeWidth: selected ? 2 : 1.25,
                vectorEffect: "non-scaling-stroke" as const,
                className: "gate-shape",
                onPointerDown: (e: RPointerEvent) => startMove(e, g),
                onContextMenu: (e: React.MouseEvent) => { if (p.onMenu) { e.preventDefault(); e.stopPropagation(); p.onMenu(e, g.id); } },
              };
              return (
                <g key={g.id}>
                  {g.kind === "rect" ? <rect {...rectShape(verts)} {...common} />
                    : g.kind === "range" ? <rect {...rectShape([[verts[0][0], 0], [verts[1][0], 1]])} {...common} fill={selected ? "rgba(15,118,110,0.10)" : "rgba(58,65,73,0.05)"} />
                    : g.kind === "ellipse" ? <ellipse {...ellipseShape(verts)} {...common} />
                    : <polygon points={verts.map((v) => v.join(",")).join(" ")} {...common} />}
                  {selected && p.tool === "select" && handles(g, verts).map(([i, hx, hy]) => (
                    <circle key={i} cx={hx} cy={hy} r={0.011} fill="#FFFFFF" stroke={p.accent} strokeWidth={1.5}
                      vectorEffect="non-scaling-stroke" className="gate-handle" onPointerDown={(e) => startVertex(e, g, i)} />
                  ))}
                </g>
              );
            })}
            {draft && p.tool === "rect" && (
              <rect {...rectShape(draft)} fill="rgba(15,118,110,0.08)" stroke={p.accent} strokeWidth={1.5} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
            )}
            {draft && p.tool === "range" && (
              <rect {...rectShape([[draft[0][0], 0], [draft[1][0], 1]])} fill="rgba(15,118,110,0.10)" stroke={p.accent} strokeWidth={1.5} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
            )}
            {draft && p.tool === "ellipse" && (
              <ellipse {...ellipseShape(boxEllipse(draft[0], draft[1]))} fill="rgba(15,118,110,0.08)" stroke={p.accent} strokeWidth={1.5} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
            )}
            {draft && p.tool === "pencil" && (
              <polyline points={draft.map((v) => v.join(",")).join(" ")} fill="none" stroke={p.accent} strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
            )}
            {draft && p.tool === "polygon" && (
              <>
                <polyline points={[...draft, ...(hover ? [hover] : [])].map((v) => v.join(",")).join(" ")}
                  fill="none" stroke={p.accent} strokeWidth={1.5} strokeDasharray="4 3" vectorEffect="non-scaling-stroke" />
                {draft.map((v, i) => (
                  <circle key={i} cx={v[0]} cy={v[1]} r={i === 0 ? 0.013 : 0.008} fill={i === 0 ? p.accent : "#FFFFFF"} stroke={p.accent}
                    strokeWidth={1.5} vectorEffect="non-scaling-stroke" pointerEvents="none" />
                ))}
              </>
            )}
          </g>
        </svg>
        {p.gates.map((g) => {
          const live = liveFrac(g);
          const pct = live !== null ? live * 100 : g.pct_parent;
          return (
            <div key={g.id} className={`gate-label${g.id === p.selectedId ? " selected" : ""}`} style={labelStyle(g, vertsOf(g))}
              onClick={() => p.onSelect(g.id)} onDoubleClick={() => p.onOpen(g.id)}
              onContextMenu={(e) => { if (p.onMenu) { e.preventDefault(); e.stopPropagation(); p.onMenu(e, g.id); } }}
              onPointerDown={(e) => {
                if (p.tool !== "select" || e.button !== 0 || !p.onLabel) return;
                labelDrag.current = { id: g.id, start: pos(e), orig: g.label_offset ?? [0, 0], moved: false };
                e.currentTarget.setPointerCapture(e.pointerId);
              }}
              onPointerMove={(e) => {
                const d = labelDrag.current;
                if (!d || d.id !== g.id) return;
                const at = pos(e), dx = at[0] - d.start[0], dy = at[1] - d.start[1];
                if (!d.moved && Math.hypot(dx, dy) < 0.008) return; // a click, not a drag
                d.moved = true;
                setLabelEdit({ id: g.id, offset: [d.orig[0] + dx, d.orig[1] + dy] });
              }}
              onPointerUp={(e) => {
                const d = labelDrag.current;
                labelDrag.current = null;
                if (!d) return;
                e.currentTarget.releasePointerCapture(e.pointerId);
                if (d.moved) { const at = pos(e); p.onLabel?.(g.id, [d.orig[0] + at[0] - d.start[0], d.orig[1] + at[1] - d.start[1]]); }
              }}>
              {g.name} <span className="num">{live !== null ? "≈" : ""}{pct === null ? "–" : pct.toFixed(1)}%</span>
              {live === null && mfiOf[g.id] != null && <span className="num mfi"> {mfiName}{MFI_LABELS.find(([k]) => k === mfiKind)?.[2]} {mfiText(mfiOf[g.id]!)}</span>}
            </div>
          );
        })}
        {mfiOn && !p.overlay && mfiOf[POP] != null && (
          <div className={`gate-label pop-mfi${featOn && feat ? " left" : ""}`} title={pick("表示している集団全体の値です(統計量の表と同じ計算)", "Of the whole population shown (computed as in the statistics table)")}>
            {pick("全体", "All")} <span className="num mfi">{mfiName}{MFI_LABELS.find(([k]) => k === mfiKind)?.[2]} {mfiText(mfiOf[POP]!)}</span>
          </div>
        )}
        {!sideLegendOn && !belowLegendOn && legendEl}
        {featOn && feat && (
          <div className="featbar" title={pick(`${p.colorLabel ?? p.colorBy} の強さ。色の範囲は、描いた細胞の 1 パーセンタイルから 99 パーセンタイル(補正後の線形値で ${featNum(feat.range[0])} 〜 ${featNum(feat.range[1])})。外の値は端の色になります`,
            `Intensity of ${p.colorLabel ?? p.colorBy}. The colour range runs from the 1st to the 99th percentile of the plotted cells (${featNum(feat.range[0])} to ${featNum(feat.range[1])} in compensated linear values). Values outside get the colour of the nearest end`)}>
            <div className="name">{p.colorLabel ?? p.colorBy}</div>
            <div className="bar" style={{ background: featureGradient(flook.map) }} />
            <div className="ends"><span>{featNum(feat.range[0])}</span><span>{featNum(feat.range[1])}</span></div>
          </div>
        )}
        {loading && <div className="plot-loading">{lbl("読み込み中…")}</div>}
      </div>
      {margOn && <div className="marg-y" aria-hidden="true">{margins && <svg viewBox="0 0 1 1" preserveAspectRatio="none"><polygon points={margins.y.map((q) => q.join(",")).join(" ")} /></svg>}</div>}
      <div className="plot-save" style={p.readOnly ? { visibility: "hidden" } : undefined}>
        <button type="button" className="png" aria-label={lbl("画像を保存")} title={pick("このプロットを PNG 画像として保存", "Save this plot as a PNG image")} onClick={() => void savePng()}>PNG</button>
        <button type="button" className="png" aria-label={lbl("PDF を保存")} title={pick("このプロットを PDF として保存(文字・軸・ゲートの線はベクターのまま、ドットや密度は画像)", "Save this plot as a PDF (text, axes and gate lines stay vector; dots and densities are images)")} onClick={() => void savePdf()}>PDF</button>
        <button type="button" className="png" aria-label={lbl("画像をコピー")} title={pick("このプロットの画像をクリップボードにコピー", "Copy the image of this plot to the clipboard")} onClick={() => void copyPng()}>{lbl("コピー")}</button>
      </div>
      {sideLegendOn && legendEl}
      <div className="xticks" style={p.look ? { fontSize: look.font, color: look.fcolor } : undefined}>
        {marks(axes.x).map((t) => <i key={`m${t.value}`} className={t.major ? "major" : ""} style={{ left: `${t.pos * 100}%` }} />)}
        {thin(labelled(axes.x)).map((t) => (
          <span key={t.value} style={{ left: `${t.pos * 100}%` }}>{tickLabel(t, !!xLinear)}</span>
        ))}
      </div>
      {belowLegendOn && legendEl}
    </div>
  );
}
