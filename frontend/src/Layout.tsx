import { offered, showAllParams } from "./params";
import { useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import { Plot } from "./Plot";
import { PlotFormat } from "./PlotFormat";
import { cell } from "./StatsTable";
import { statLabel, statValue } from "./StatDialog";
import { MfiButton, mfiChannelOf } from "./MfiButton";
import { ModeButton } from "./ModeButton";
import { PlotOptionsButton } from "./PlotOptionsButton";
import { gatesOn, FEATURE_MAPS, FEATURE_ORDERS, featureLook, onFeatureLook, setFeatureLook, CONTOUR_BLURS, CONTOUR_STEPS, contourBlur, setContourBlur, contourStep, onContourStep, setContourStep, popSignature } from "./geometry";
import { ALL_SAMPLES } from "./types";
import type { AppState, OverlayItem, PlotLook, PlotMode, Sample } from "./types";
import { lbl, pick } from "./i18n";
import { clusterColorNow, clusterParamsOf } from "./palettes";

export const HIST = "__hist__";
// The two axes of a map belong together: choosing one of them on either axis puts its partner on the other axis
// (UMAP_2 on Y -> UMAP_1 on X). A histogram stays a histogram, and nothing changes when the partner is not in the sample.
export const MAP_AXIS = /^(UMAP|tSNE|optSNE|PaCMAP|EmbedSOM)_[12]$/;
const mapPartner = (v: string, s: Sample): string | null => {
  if (!MAP_AXIS.test(v)) return null;
  const o = v.replace(/[12]$/, (d) => (d === "1" ? "2" : "1"));
  return s.channels.some((c) => c.name === o) ? o : null;
};
export const pickAxis = (p: { x: string; y: string }, axis: "x" | "y", v: string, s: Sample): { x?: string; y?: string } => {
  const o = mapPartner(v, s);
  if (axis === "y") return o && p.x !== o ? { y: v, x: o } : { y: v };
  return o && p.y !== HIST && p.y !== o ? { x: v, y: o } : { x: v };
};
const RAW = "@raw";
export const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#8A9199"];

/** A population of a chosen sample drawn on top of a plot (FlowJo: a population dragged onto a graph). */
export interface LayoutLayer { sid: string; lineage: string | null }
export interface LayerLook { color?: string | null; dash?: "" | "dashed" | "dotted" }
export interface LayoutItem {
  id: string; lineage: string | null; x: string; y: string; mode: string; cdf: boolean; smooth: boolean; overlay: boolean; caption: string;
  px?: number | null; py?: number | null; pw?: number | null; // free placement: left, top, width on the page
  layers?: LayoutLayer[]; look?: Record<string, LayerLook>; order?: string[]; // overlay: further populations, their look by layer key, and the order front to back
  yscale?: "auto" | "modal" | "area"; offset?: number; weight?: number; fill?: boolean; // overlaid histograms
  legend?: "in" | "side" | null; // the legend of an overlay or of clusters: on the plot, or to its right (not chosen: to the right)
  dorder?: "depth" | "level" | "all"; // 2-D overlay: layers front to back, random within a gating depth, or random over all dots
  grid?: boolean; font?: number; fcolor?: string; // grid lines, size and colour of the axis text
  marg?: boolean; // 2-D plot: the histogram of each axis above the plot and at its right
  mfi?: string | null; // gate labels show the MFI: of this parameter (2-D plot), of x (histogram, any value)
  cby?: string | null; // mode "feature": the parameter the dots are coloured by
  clu?: string | null; // mode "pop": the cluster-number parameter the dots are coloured by (FlowSOM, Leiden, ...)
  of?: string | null; // a thumbnail of the gating ancestry of the plot with this id (FlowJo: Ancestry), drawn to its right
}
type Layer = OverlayItem & { key: string; li: number | null }; // li: index in `layers` (null: the plot's own population, or a sample of the group)
export const DASH = { "": "", dashed: "6 4", dotted: "2 3" };
const DND = "application/x-irisflow-pop"; // a population dragged from the list at the left: { sid, lineage }
/** Things drawn on a free page besides plots. Lines, arrows and frames run from (x, y) to (x2, y2). */
export interface LayoutNote {
  id: string; kind: "text" | "line" | "arrow" | "box"; x: number; y: number; x2: number; y2: number;
  text: string; size: number; color: string; width: number; bold: boolean;
  table?: string; scope?: "all" | "page"; // a text note that shows a statistics table: the id of its definition; every sample, or the sample of the page
}
export interface LayoutDef {
  items: LayoutItem[]; columns: number; batch: boolean; title: string; tile: number; free?: boolean; notes?: LayoutNote[];
  tileby?: "cols" | "rows"; tiledir?: "across" | "down"; id?: string; name?: string; v?: number;
  iterby?: "sample" | "panel" | "keyword"; itern?: number; iterkey?: string; // what one page stands for (FlowJo: Iterate by)
}

const PW = 1000; // width of a free page, in page units (= CSS px on screen)
const AR = 1052 / 1040; // height / width of a rendered plot image
const CAP = 49; // room under a plot for its three caption lines (sample, population and count, axes)
const ZOOMS = [50, 67, 75, 100, 125, 150];
const ZOOM = "irisflow.layoutzoom";
// page breaks (FlowJo: the dashed lines of the Layout Editor): the page is as wide as the sheet, so only its height counts
const BREAK = "irisflow.layoutbreak";
const BREAKS: [string, string, number][] = [["p", lbl("A4 縦"), Math.round((PW * 297) / 210)], ["l", lbl("A4 横"), Math.round((PW * 210) / 297)], ["off", lbl("出さない"), 0]];
const boxH = (w: number) => Math.round(w * AR) + CAP;
const uid = () => Math.random().toString(36).slice(2, 10);
interface Box { x: number; y: number; w: number; h: number }
const arrowHead = (n: LayoutNote): [number, number][] => {
  const a = Math.atan2(n.y2 - n.y, n.x2 - n.x), l = 8 + n.width * 3, w = l * 0.45;
  return [[n.x2, n.y2], [n.x2 - l * Math.cos(a) + w * Math.sin(a), n.y2 - l * Math.sin(a) - w * Math.cos(a)], [n.x2 - l * Math.cos(a) - w * Math.sin(a), n.y2 - l * Math.sin(a) + w * Math.cos(a)]];
};
/** Where the shaft of an arrow stops, so that the tip stays sharp. */
const shaftEnd = (n: LayoutNote): [number, number] => {
  if (n.kind !== "arrow") return [n.x2, n.y2];
  const a = Math.atan2(n.y2 - n.y, n.x2 - n.x), l = (8 + n.width * 3) * 0.8;
  return [n.x2 - l * Math.cos(a), n.y2 - l * Math.sin(a)];
};
/** A statistic of a population of the sample for a text note, "{population | what}": the population by its name
 *  (or its path, "Lymphocytes/Live"; "all" = all events), `what` = count, % (of parent), %total, the label of one of
 *  its statistics as the tree shows it, or Σ1, Σ2, ... (its statistics in order). null when there is no such value. */
function statToken(s: Sample, popName: string, what: string): string | null {
  const w = what.toLowerCase();
  const isCount = ["count", "件数", "#"].includes(w);
  if (["all", "すべて", "すべてのイベント", "all events"].includes(popName.toLowerCase())) return isCount ? s.n_events.toLocaleString("en-US") : null;
  const path = (g: Sample["gates"][number]): string => { const up = s.gates.find((o) => o.id === g.parent_id); return up ? `${path(up)}/${g.name}` : g.name; };
  const g = s.gates.find((o) => o.name === popName) ?? s.gates.find((o) => path(o) === popName);
  if (!g) return null;
  if (isCount) return g.count.toLocaleString("en-US");
  const pct = (v: number | null) => (v === null ? "–" : `${v.toFixed(v < 1 ? 2 : 1)}%`);
  if (["%", "親比", "% of parent", "%parent"].includes(w)) return pct(g.pct_parent);
  if (["%total", "全体比", "% of total"].includes(w)) return pct(g.pct_total);
  const nth = /^[Σσ](\d+)$/.exec(what);
  const v = nth ? g.stat_values[Number(nth[1]) - 1] : g.stat_values.find((o) => statLabel(o).toLowerCase() === w);
  return v ? statValue(v, (x) => cell(x)) : null;
}
/** Text of a note for one sample: {sample}, {group}, {keyword name} and {population | statistic} are filled in. */
const fill = (t: string, s: Sample) => t.replace(/\{([^{}]+)\}/g, (m, k: string) => {
  if (k === "sample") return s.name;
  if (k === "group") return s.group;
  const bar = k.lastIndexOf("|");
  return (bar > 0 ? statToken(s, k.slice(0, bar).trim(), k.slice(bar + 1).trim()) : null) ?? s.keywords[k] ?? m;
});

// ---- a statistics table on the page (a text note with `table`): drawn from one geometry on the screen and in the export ----
interface TableData { columns: string[]; rows: (string | number | null)[][]; ids?: string[]; summary?: { label: string; values: (number | null)[] }[] }
const TABLES = new Map<string, TableData | null>();  // the table last built for each definition (null: could not be built)
let measurer: CanvasRenderingContext2D | null = null;
const textWidth = (t: string, size: number, bold: boolean) => {
  measurer ??= document.createElement("canvas").getContext("2d");
  if (!measurer) return t.length * size * 0.6;
  measurer.font = `${bold ? 600 : 400} ${size}px system-ui, sans-serif`;
  return measurer.measureText(t).width;
};
interface TableGeom { w: number; h: number; rowH: number; pad: number; colX: number[]; colW: number[]; lines: { cells: string[]; num: boolean[]; bold: boolean }[] }
/** The rows a table note shows for a page (the group column is left out): the heading, the rows of every sample
 *  with the summary rows, or (scope "page") the row of the sample of the page. */
function tableGeom(n: LayoutNote, s: Sample): TableGeom | null {
  const t = n.table ? TABLES.get(n.table) : null;
  if (!t || t.columns.length < 2) return null;
  const keep = t.columns.map((_, j) => j).slice(1);
  const body = n.scope === "page" ? t.rows.filter((_, i) => t.ids?.[i] === s.id) : t.rows;
  const lines = [{ cells: keep.map((j) => t.columns[j]), num: keep.map(() => false), bold: true },
    ...body.map((r) => ({ cells: keep.map((j) => cell(r[j])), num: keep.map((j) => typeof r[j] === "number"), bold: false })),
    ...(n.scope === "page" ? [] : t.summary ?? []).map((r) => ({ cells: keep.map((j) => (j === 1 ? r.label : r.values[j] === null ? "" : cell(r.values[j]))), num: keep.map((j) => j !== 1), bold: true }))];
  const pad = n.size * 0.55, rowH = Math.round(n.size * 1.7);
  const colW = keep.map((_, c) => Math.ceil(Math.max(...lines.map((l) => textWidth(l.cells[c], n.size, l.bold))) + 2 * pad));
  const colX = colW.map((_, c) => colW.slice(0, c).reduce((a, b) => a + b, 0));
  return { w: colW.reduce((a, b) => a + b, 0), h: rowH * lines.length, rowH, pad, colX, colW, lines };
}
function drawTable(ctx: CanvasRenderingContext2D, n: LayoutNote, g: TableGeom) {
  ctx.save();
  ctx.fillStyle = "#F3F4F6"; ctx.fillRect(n.x, n.y, g.w, g.rowH);
  ctx.strokeStyle = "#AFB8C1"; ctx.lineWidth = 1;
  for (let i = 0; i <= g.lines.length; i++) { ctx.beginPath(); ctx.moveTo(n.x, n.y + i * g.rowH); ctx.lineTo(n.x + g.w, n.y + i * g.rowH); ctx.stroke(); }
  ctx.fillStyle = n.color; ctx.textBaseline = "middle";
  g.lines.forEach((l, i) => l.cells.forEach((c, j) => {
    ctx.font = `${l.bold ? 600 : 400} ${n.size}px system-ui, sans-serif`; ctx.textAlign = l.num[j] ? "right" : "left";
    ctx.fillText(c, n.x + g.colX[j] + (l.num[j] ? g.colW[j] - g.pad : g.pad), n.y + (i + 0.5) * g.rowH);
  }));
  ctx.restore();
}
const textBox = (n: LayoutNote, s: Sample): Box => {
  if (n.table) { const g = tableGeom(n, s); return { x: n.x, y: n.y, w: g?.w ?? 220, h: g?.h ?? Math.round(n.size * 1.7) }; }
  const lines = fill(n.text, s).split("\n");
  return { x: n.x, y: n.y, w: Math.max(...lines.map((l) => l.length)) * n.size * 0.62 + 4, h: lines.length * n.size * 1.3 };
};

const CUR = "irisflow.layout"; // id of the layout last looked at: plots added from the main window go there
const currentLayout = () => { try { return localStorage.getItem(CUR) ?? ""; } catch { return ""; } };
const JSON_HEAD = { "Content-Type": "application/json" };
export const loadLayout = async (): Promise<LayoutDef> => {
  const id = currentLayout();
  let r = await fetch(`/api/layout${id ? `?id=${encodeURIComponent(id)}` : ""}`);
  if (r.status === 404) r = await fetch("/api/layout"); // the remembered layout is from another workspace
  return r.json();
};
export const saveLayout = (d: LayoutDef): Promise<LayoutDef> =>
  fetch(`/api/layout${d.id ? `?id=${encodeURIComponent(d.id)}` : ""}`, { method: "PUT", headers: JSON_HEAD, body: JSON.stringify(d) }).then((r) => r.json());

/** A layout saved by an earlier version, brought to what the editor works with now: always a free page (the grid view
 *  is gone; only a "…-Batch" layout keeps showing every sample), and room for a third caption line under each plot. */
export const upgradeLayout = (d: LayoutDef): LayoutDef => {
  let n = d;
  if (!n.free) n = { ...n, free: true, batch: !!n.batch && /-Batch$/.test(n.name ?? "") };
  if ((n.v ?? 1) < 2) {
    const grow = CAP - 34, oldH = (w: number) => Math.round(w * AR) + 34;
    const its = n.items.filter((o) => o.px != null && o.py != null && o.pw != null).sort((a, b) => a.py! - b.py!);
    // every plot moves down by one caption line for each row of plots above it
    const depth = new Map<string, number>();
    const above = (y: number) => Math.max(0, ...its.filter((q) => depth.has(q.id) && q.py! + oldH(q.pw!) <= y + 12).map((q) => depth.get(q.id)! + 1));
    for (const o of its) depth.set(o.id, above(o.py!));
    n = { ...n, v: 2,
      items: n.items.map((o) => (depth.get(o.id) ? { ...o, py: o.py! + grow * depth.get(o.id)! } : o)),
      notes: (n.notes ?? []).map((o) => { const k = above(o.kind === "text" ? o.y : Math.min(o.y, o.y2)) * grow; return k ? { ...o, y: o.y + k, y2: o.kind === "text" ? o.y2 : o.y2 + k } : o; }) };
  }
  return n;
};
/** Tell an open layout editor (in this or a detached window) that the layouts on the server have changed. */
let pendingFocus: string | null = null; // the plot just added from the main window: selected and scrolled to once the layout shows it
export const layoutChanged = (focus?: string) => { if (focus) pendingFocus = focus; window.dispatchEvent(new Event("irisflow-layout")); };

type Renderer = () => Promise<HTMLCanvasElement | null>;
const noop = () => undefined;

/** Layout editor (FlowJo's Layout Editor): one free page that plots, text and lines are placed on, shown for one sample
 *  at a time; a batch report tiles the page for every sample. It lives in a tab of the main window or in a window of
 *  its own (`mode`); populations are dragged in from the gating tree of the main window. */
export function Layout({ app, sample: shown, mode, onDetach, onAttach, onBack, onNotice, onSample, onReveal }: { onReveal?(sid: string, gid: string | null): void; onSample?(s: Sample): void; app: AppState; sample: Sample; mode: "tab" | "window"; onDetach(tab?: boolean): void; onAttach(): void; onBack?(): void; onNotice(t: string): void }) {
  const root = useRef<HTMLDivElement>(null);
  const win = () => root.current?.ownerDocument.defaultView ?? window; // the window the editor is shown in
  const [zoom, setZoomV] = useState(() => { try { const z = Number(localStorage.getItem(ZOOM)); return ZOOMS.includes(z) ? z : 100; } catch { return 100; } });
  const setZoom = (z: number) => { setZoomV(z); try { localStorage.setItem(ZOOM, String(z)); } catch { /* ignore */ } };
  const zk = zoom / 100;
  const [brk, setBrkV] = useState(() => { try { const b = localStorage.getItem(BREAK) ?? "p"; return BREAKS.some(([k]) => k === b) ? b : "p"; } catch { return "p"; } });
  const setBrk = (b: string) => { setBrkV(b); try { localStorage.setItem(BREAK, b); } catch { /* ignore */ } };
  const breakH = BREAKS.find(([k]) => k === brk)?.[2] ?? 0;
  const [flook, setFlook] = useState(featureLook);
  useEffect(() => onFeatureLook(() => setFlook(featureLook())), []);
  const [cstep, setCstep] = useState(contourStep);
  const [cblur, setCblur] = useState(contourBlur);
  useEffect(() => onContourStep(() => { setCstep(contourStep()); setCblur(contourBlur()); }), []);
  const [defs, setDefs] = useState<LayoutDef[] | null>(null);
  const [cur, setCur] = useState(currentLayout);
  const [busy, setBusy] = useState(false);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [props, setProps] = useState<string | null>(null); // id of the plot whose format window is open
  const renderers = useRef(new Map<string, Renderer>());

  const def = defs?.find((d) => d.id === cur) ?? defs?.[0] ?? null;
  const choose = (id: string) => { setCur(id); setSel([]); setProps(null); try { localStorage.setItem(CUR, id); } catch { /* ignore */ } };
  const norm = (ds: LayoutDef[]) => ds.map((d) => { const n = upgradeLayout(d); if (n !== d) void saveLayout(n); return n; });
  useEffect(() => {
    const load = (first: boolean) => fetch("/api/layouts").then((r) => r.json()).then((ds: LayoutDef[]) => {
      setDefs(norm(ds));
      const now = currentLayout();
      if (first ? !ds.some((d) => d.id === cur) : false) choose(ds[0].id!);
      else if (!first && ds.some((d) => d.id === now)) setCur(now);
      if (pendingFocus) { setFocus(pendingFocus); pendingFocus = null; }
    }).catch(() => onNotice(pick("レイアウトを読み込めませんでした", "The layouts could not be loaded")));
    void load(true);
    // a plot was added from the main window ("レイアウトへ")
    const again = () => void load(false);
    window.addEventListener("irisflow-layout", again);
    return () => window.removeEventListener("irisflow-layout", again);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const setDef = (next: LayoutDef) => setDefs((ds) => ds && ds.map((o) => (o.id === next.id ? next : o)));
  const upd = (patch: Partial<LayoutDef>) => {
    if (!def) return;
    const next = { ...def, ...patch };
    setDef(next);
    void saveLayout(next);
  };
  const setItem = (id: string, patch: Partial<LayoutItem>) => {
    if (!def) return;
    // FlowJo: a plot that becomes an overlay loses its ancestry thumbnails (the legend takes their place)
    const over = patch.overlay === true || (patch.layers?.length ?? 0) > 0;
    upd({ items: def.items.filter((o) => !(over && o.of === id)).map((o) => (o.id === id ? { ...o, ...patch } : o)) });
  };
  /** The same page with its empty horizontal bands closed up (top margin and every vertical gap wider than
   *  `gap`): a batch report repeats the page once per sample, so blank bands multiply. */
  const tighten = (d: LayoutDef, gap = 10, top = 12): LayoutDef => {
    const span = (n: LayoutNote): [number, number] => (n.kind === "text" ? [n.y, n.y + textBox(n, sample).h] : [Math.min(n.y, n.y2), Math.max(n.y, n.y2)]);
    const spans = [...d.items.filter(placed).map((o): [number, number] => [o.py!, o.py! + boxH(o.pw!)]), ...(d.notes ?? []).map(span)].sort((a, b) => a[0] - b[0]);
    if (!spans.length) return d;
    const cuts: [number, number][] = [];  // [from this y on, move up by this much]
    let end = -Infinity, moved = 0;
    for (const [a, b] of spans) {
      if (end === -Infinity) moved = Math.max(0, a - top);  // the first thing goes to the top margin
      else if (a - end > gap) moved += a - end - gap;  // an empty band: keep `gap` of it
      cuts.push([a, moved]);
      end = Math.max(end, b);
    }
    const up = (y: number) => { let m = 0; for (const [from, by] of cuts) if (y >= from - 0.5) m = by; return y - m; };
    return { ...d, items: d.items.map((o) => (placed(o) ? { ...o, py: up(o.py!) } : o)),
      notes: (d.notes ?? []).map((n) => (n.kind === "text" ? { ...n, y: up(n.y) } : { ...n, y: up(n.y), y2: up(n.y2) })) };
  };
  /** FlowJo "Create Batch Report": a copy of this layout named "…-Batch" that shows every sample of the group. */
  const batchReport = async () => {
    if (!def) return;
    const r = await fetch("/api/layouts", { method: "POST", headers: JSON_HEAD, body: JSON.stringify({ copy_of: def.id }) });
    if (!r.ok) { onNotice(pick("バッチレポートを作れませんでした", "The batch report could not be created")); return; }
    const out = (await r.json()) as { id: string; layouts: LayoutDef[] };
    const made = out.layouts.find((d) => d.id === out.id);
    if (!made) return;
    const next = await saveLayout({ ...tighten(made), name: `${def.name}-Batch`, batch: true });
    setDefs(norm(out.layouts.map((d) => (d.id === out.id ? next : d)))); choose(out.id);
    onNotice(pick(`「${next.name}」を作りました。元のレイアウトはそのままです。`, `Created "${next.name}". The original layout is unchanged.`));
  };
  // several layouts (FlowJo: the list of layouts at the left of the Layout Editor)
  const addLayout = async (copy: boolean) => {
    if (!def) return;
    const r = await fetch("/api/layouts", { method: "POST", headers: JSON_HEAD, body: JSON.stringify(copy ? { copy_of: def.id } : {}) });
    if (!r.ok) { onNotice(pick("レイアウトを追加できませんでした", "The layout could not be added")); return; }
    const out = (await r.json()) as { id: string; layouts: LayoutDef[] };
    setDefs(norm(out.layouts)); choose(out.id);
  };
  const deleteLayout = async () => {
    if (!def || !window.confirm(pick(`レイアウト「${def.name}」を削除します。元に戻せません。よろしいですか?`, `Delete layout "${def.name}"? This cannot be undone.`))) return;
    const r = await fetch(`/api/layouts/${def.id}`, { method: "DELETE" });
    if (!r.ok) { onNotice(pick("レイアウトを削除できませんでした", "The layout could not be deleted")); return; }
    const ds = (await r.json()) as LayoutDef[];
    setDefs(norm(ds)); choose(ds[0].id!);
  };
  const rename = (d: LayoutDef, name: string) => {
    setRenaming(null);
    const n = name.trim();
    if (!n || n === d.name) return;
    const next = { ...d, name: n };
    setDef(next); void saveLayout(next);
  };

  // the samples the layout runs over: a chosen group, or those sharing a group with the sample on screen
  const [grp, setGrp] = useState("");
  const [iter, setIter] = useState<string | null>(null);
  const group = useMemo(() => {
    const g = grp === ALL_SAMPLES ? app.samples : grp ? app.samples.filter((s) => s.groups.includes(grp))
      : app.samples.filter((s) => s.id === shown.id || !shown.groups.length || shown.groups.some((n) => s.groups.includes(n)));
    return g.length ? g : [shown];
  }, [app, shown, grp]);
  // the one sample shown when the layout is not expanded to the group (FlowJo: Iterate by Sample)
  const sample = group.find((s) => s.id === iter) ?? group.find((s) => s.id === shown.id) ?? group[0];
  // one page stands for a sample, for every n samples in turn ("panel"), or for the samples sharing a keyword value;
  // a page of several samples shows its first sample, and plots set to overlay draw all of them
  const units = useMemo(() => {
    const by = def?.iterby ?? "sample";
    if (by === "panel") {
      const n = Math.max(1, def?.itern ?? 2), out = [];
      for (let i = 0; i < group.length; i += n) { const ss = group.slice(i, i + n); out.push({ title: ss.length > 1 ? pick(`${ss[0].name} ほか ${ss.length - 1}`, `${ss[0].name} and ${ss.length - 1} more`) : ss[0].name, samples: ss }); }
      return out;
    }
    if (by === "keyword" && def?.iterkey) {
      const m = new Map<string, Sample[]>();
      for (const s of group) { const v = s.keywords[def.iterkey] ?? ""; m.set(v, [...(m.get(v) ?? []), s]); }
      return [...m.entries()].map(([v, ss]) => ({ title: `${def.iterkey}: ${v || lbl("(なし)")}`, samples: ss }));
    }
    return group.map((s) => ({ title: s.name, samples: [s] }));
  }, [group, def?.iterby, def?.itern, def?.iterkey]);
  const several = (def?.iterby ?? "sample") !== "sample";
  const unitOf = (s: Sample) => units.find((u) => u.samples.includes(s)) ?? units[0];
  const heads = units.map((u) => u.samples[0]);
  const head = unitOf(sample).samples[0];
  const stepSample = (d: number) => setIter(heads[(heads.indexOf(head) + d + heads.length) % heads.length].id);
  const rows = def?.batch ? heads : [head];
  const iterKeys = useMemo(() => {
    const all = new Set<string>();
    for (const s of group) for (const k of Object.keys(s.keywords)) all.add(k);
    return [...all].filter((k) => new Set(group.map((s) => s.keywords[k] ?? "")).size > 1).sort();
  }, [group]);
  const tiling = (n: number) => {
    const t = Math.max(1, Math.min(def?.tile ?? 1, n || 1));
    const cols = (def?.tileby ?? "cols") === "cols" ? t : Math.ceil(n / t);
    return { cols, rws: Math.ceil(n / cols), down: def?.tiledir === "down" };
  };

  const chName = (s: Sample, ch: string) => {
    const base = ch.endsWith(RAW) ? ch.slice(0, -RAW.length) : ch;
    const c = s.channels.find((o) => o.name === base);
    const label = c?.label ? `${c.label} : ${base}` : base;
    if (ch.endsWith(RAW)) return pick(`補正前 ${label}`, `Uncompensated ${label}`);
    return (s.compensation?.enabled && s.compensation.detectors.includes(base) ? "Comp-" : "") + label;
  };
  const cellOf = (s: Sample, it: LayoutItem) => {
    const pop = it.lineage ? s.gates.find((g) => g.lineage_id === it.lineage) ?? null : null;
    const names = new Set([...s.channels.map((c) => c.name), ...(s.compensation?.detectors ?? []).map((d) => d + RAW)]);
    const ok = (!it.lineage || pop) && names.has(it.x) && (it.y === HIST || names.has(it.y));
    return { pop, ok };
  };
  /** What a plot draws for sample `s`: its own population (or that of every sample of the group), then the populations
   *  dragged onto it, front to back. Fewer than two layers is an ordinary plot. */
  const layersOf = (it: LayoutItem, s: Sample): Layer[] => {
    const raw: { key: string; smp: Sample; lineage: string | null; li: number | null }[] = it.overlay
      ? (several ? unitOf(s).samples : group).map((m) => ({ key: `${m.id}:${it.lineage ?? ""}`, smp: m, lineage: it.lineage, li: null }))
      : [{ key: "base", smp: s, lineage: it.lineage, li: null }];
    (it.layers ?? []).forEach((l, li) => { const m = l.sid ? app.samples.find((o) => o.id === l.sid) : s; if (m) raw.push({ key: `${l.sid || "self"}:${l.lineage ?? ""}`, smp: m, lineage: l.lineage, li }); });
    const mixed = new Set(raw.map((r) => r.lineage ?? "")).size > 1;
    const seen = new Set<string>(), out: Layer[] = [], depth: number[] = [];
    const depthOf = (m: Sample, g: Sample["gates"][number] | null) => { let n = 0; for (let c = g; c; c = c.parent_id ? m.gates.find((o) => o.id === c!.parent_id) ?? null : null) n++; return n; };
    raw.forEach((r, i) => {
      const id = `${r.smp.id}:${r.lineage ?? ""}`;
      const g = r.lineage ? r.smp.gates.find((o) => o.lineage_id === r.lineage) ?? null : null;
      if (seen.has(id) || (r.lineage && !g) || !r.smp.channels.some((c) => c.name === (it.x.endsWith(RAW) ? it.x.slice(0, -RAW.length) : it.x))) return;
      seen.add(id);
      depth.push(depthOf(r.smp, g));
      const lk = it.look?.[r.key];
      out.push({ key: r.key, li: r.li, sid: r.smp.id, pop: g ? g.id : null, name: r.smp.name + (mixed ? ` · ${g ? g.name : lbl("すべてのイベント")}` : ""),
        color: lk?.color || COLORS[i % COLORS.length], dash: DASH[lk?.dash ?? ""], sig: popSignature(r.smp, g ? g.id : null), depth: depth[depth.length - 1] });
    });
    const ord = it.order ?? [];
    const rank = (k: string) => { const i = ord.indexOf(k); return i < 0 ? ord.length : i; };
    // Layers without a place of their own: on a 2-D plot the deeper population comes in front, so that the events of a
    // child take the child's colour on its parent (the layers share one subsample: a child's dots are dots of the parent)
    const dots = it.y !== HIST;
    return out.map((o, i) => ({ o, i, d: dots ? depth[i] : 0 })).sort((a, b) => rank(a.o.key) - rank(b.o.key) || b.d - a.d || a.i - b.i).map((v) => v.o);
  };
  const overlayFor = (it: LayoutItem, s: Sample): OverlayItem[] | null => { const l = layersOf(it, s); return l.length > 1 ? l : null; };
  /** Where the legend of an item stands: as chosen; one that was never placed stands beside the plot, where it does not cover the data. */
  const legendAt = (it: LayoutItem): "in" | "side" => it.legend ?? "side";
  const lookOf = (it: LayoutItem): PlotLook => ({ grid: !!it.grid, font: it.font ?? 11, fcolor: it.fcolor ?? "#1F2328", yscale: it.yscale ?? "modal", offset: it.offset ?? 0, weight: it.weight ?? 1.75, fill: !!it.fill, compact: !!it.of, legend: legendAt(it), dotOrder: it.dorder ?? "depth", margins: !!it.marg && it.y !== HIST });

  // ---- populations dragged from the gating tree of the main window: onto a plot = a layer on it, onto the page = a new plot ----
  const dragOver = (e: React.DragEvent) => { if (e.dataTransfer.types.includes(DND)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; } };
  const dropped = (e: React.DragEvent): LayoutLayer | null => {
    const raw = e.dataTransfer.getData(DND);
    if (!raw) return null;
    e.preventDefault(); e.stopPropagation();
    try { return JSON.parse(raw) as LayoutLayer; } catch { return null; }
  };
  /** The axes a population is looked at with: those of the first gate drawn in it, else those of its own gate. */
  const axesFor = (s: Sample, lineage: string | null) => {
    const g = lineage ? s.gates.find((o) => o.lineage_id === lineage) ?? null : null;
    const src = s.gates.find((o) => o.parent_id === (g ? g.id : null) && o.x_channel) ?? (g?.x_channel ? g : null);
    if (src) return { x: src.x_channel!, y: src.y_channel ?? HIST };
    const ch = offered(s, showAllParams(), []).map((c) => c.name);
    return { x: ch[0], y: ch[1] ?? HIST };
  };
  const addPlot = (l: LayoutLayer, at?: { x: number; y: number }) => {
    const s = app.samples.find((o) => o.id === l.sid);
    if (!def || !s) return;
    const item: LayoutItem = { id: uid(), lineage: l.lineage, ...axesFor(s, l.lineage), mode: "pseudo", cdf: false, smooth: false, overlay: false, caption: "",
      ...(def.free && at ? { px: Math.max(0, Math.round(at.x - 150)), py: Math.max(0, Math.round(at.y - 150)), pw: 300 } : {}) };
    upd({ items: [...def.items, item] });
    if (!def.batch && group.some((o) => o.id === s.id)) setIter(s.id);
    if (def.free) setSel([item.id]);
  };
  const addLayer = (it: LayoutItem, l: LayoutLayer, row: Sample) => {
    const s = app.samples.find((o) => o.id === l.sid);
    if (!s) return;
    const same = (a: string | null, b: string | null) => (a ?? "") === (b ?? "");
    if ((it.layers ?? []).some((o) => o.sid === l.sid && same(o.lineage, l.lineage)) || (same(it.lineage, l.lineage) && (it.overlay ? (several ? unitOf(row).samples : group).some((o) => o.id === l.sid) : l.sid === row.id))) {
      onNotice(pick("その集団は、すでにこのプロットに描かれています", "That population is already drawn in this plot")); return;
    }
    setItem(it.id, { layers: [...(it.layers ?? []), { sid: l.sid, lineage: l.lineage }] });
    // a layer keeps the sample it was dragged from: say so when that is not the sample of the page it was dropped on
    if (s.id !== row.id && !it.overlay) onNotice(pick(`⚠ 別のサンプルの集団を重ねました: 重ねたのは ${s.name}、このページのサンプルは ${row.name} です。層はドラッグ元のサンプルに固定され、ページのサンプルを替えても変わりません(サンプル間の比較用)。同じサンプルの集団を重ねるには、左でこのページのサンプルの集団をドラッグしてください。`,
      `⚠ Overlaid a population of another sample: the layer is from ${s.name}, the sample of this page is ${row.name}. A layer keeps the sample it was dragged from and does not change with the page (for comparing samples). To overlay a population of the same sample, drag it from this page's sample at the left.`));
    else onNotice(pick(`${s.name} を重ねました。色や線は「書式」で変えられます。`, `Overlaid ${s.name}. Colours and lines can be changed in "Properties…".`));
  };

  // ---- free placement (FlowJo's Layout Editor): plots, text, lines, arrows and frames anywhere on a page ----
  const [sel, setSel] = useState<string[]>([]);
  // a plot added with "レイアウトへ": select it and bring it into view as soon as it is on the page
  const [focus, setFocus] = useState<string | null>(null);
  useEffect(() => {
    if (!focus) return;
    const el = root.current?.querySelector(`[data-item="${focus}"]`);
    if (!el) return;
    setSel([focus]); setFocus(null);
    el.scrollIntoView({ block: "center", inline: "center" });
  });
  const [editing, setEditing] = useState<string | null>(null);  // the text being typed in place
  const free = true; // the grid view is gone: every layout is a free page
  const notes = def?.notes ?? [];
  const placed = (it: LayoutItem) => it.px != null && it.py != null && it.pw != null;
  // ancestry thumbnails belong to a plot: they sit to its right, move with it and go when it goes
  const kidsOf = (d: LayoutDef, id: string) => d.items.filter((o) => o.of === id);
  const isTop = (d: LayoutDef, o: LayoutItem) => !o.of || !d.items.some((q) => q.id === o.of);
  const withKids = (d: LayoutDef, ids: string[]) => [...ids, ...d.items.filter((o) => o.of && ids.includes(o.of) && !ids.includes(o.id)).map((o) => o.id)];
  const perRow = (n: number) => Math.max(2, Math.ceil(Math.sqrt(n))); // thumbnails in one line of the strip
  /** Thumbnails of a placed plot: in the space of one more plot to its right (below it at the edge of the page). */
  const placeKids = (o: LayoutItem, kids: LayoutItem[]): LayoutItem[] => {
    const gap = 10, k = perRow(kids.length), tw = Math.floor((o.pw! - (k - 1) * gap) / k);
    const right = o.px! + 2 * o.pw! + gap <= PW;
    const x0 = right ? o.px! + o.pw! + gap : o.px!, y0 = right ? o.py! : o.py! + boxH(o.pw!) + gap;
    return kids.map((c, i) => ({ ...c, px: x0 + (i % k) * (tw + gap), py: y0 + Math.floor(i / k) * (boxH(tw) + gap), pw: tw }));
  };
  const boxOf = (d: LayoutDef, id: string): Box | null => {
    const it = d.items.find((o) => o.id === id);
    if (it) return placed(it) ? { x: it.px!, y: it.py!, w: it.pw!, h: boxH(it.pw!) } : null;
    const n = (d.notes ?? []).find((o) => o.id === id);
    if (!n) return null;
    if (n.kind === "text") return textBox(n, sample);
    return { x: Math.min(n.x, n.x2), y: Math.min(n.y, n.y2), w: Math.abs(n.x2 - n.x), h: Math.abs(n.y2 - n.y) };
  };
  const shift = (d: LayoutDef, moves: Map<string, [number, number]>): LayoutDef => ({
    ...d,
    items: d.items.map((o) => { const m = moves.get(o.id); return m && placed(o) ? { ...o, px: Math.max(0, o.px! + m[0]), py: Math.max(0, o.py! + m[1]) } : o; }),
    notes: (d.notes ?? []).map((o) => { const m = moves.get(o.id); return m ? { ...o, x: o.x + m[0], y: o.y + m[1], x2: o.x2 + m[0], y2: o.y2 + m[1] } : o; }),
  });
  /** Plots in a grid of `columns`, below a line with the sample name: the starting point of a free page. */
  const arranged = (d: LayoutDef): LayoutDef => {
    // the width comes from the number of columns alone, so that a single plot does not cover the page
    const cols = Math.max(1, d.columns), gap = 10;
    const w = Math.floor((PW - 40 - (cols - 1) * gap) / cols);
    const at = new Map<string, LayoutItem>();
    let slot = 0;
    for (const o of d.items.filter((q) => isTop(d, q))) {
      const kids = kidsOf(d, o.id), span = kids.length && cols > 1 ? 2 : 1; // a plot with thumbnails takes two places
      if ((slot % cols) + span > cols) slot += cols - (slot % cols);
      const me = { ...o, px: 20 + (slot % cols) * (w + gap), py: 60 + Math.floor(slot / cols) * (boxH(w) + gap), pw: kids.length && cols === 1 ? Math.floor((w - gap) / 2) : w };
      at.set(o.id, me);
      for (const c of placeKids(me, kids)) at.set(c.id, c);
      slot += span;
    }
    const items = d.items.map((o) => at.get(o.id) ?? o);
    const ns = d.notes ?? [];
    return { ...d, items, notes: ns.length ? ns : [{ id: uid(), kind: "text", x: 20, y: 16, x2: 0, y2: 0, text: d.title ? `${d.title} · {sample}` : "{sample}", size: 22, color: "#1F2328", width: 2, bold: true }] };
  };
  const pageH = useMemo(() => {
    if (!def) return 600;
    const bottoms = [...def.items.filter(placed).map((o) => o.py! + boxH(o.pw!)), ...(def.notes ?? []).map((n) => (n.kind === "text" ? n.y + textBox(n, sample).h : Math.max(n.y, n.y2)))];
    // a batch tile ends just under what is on it; a single page keeps room to work in
    return def.batch ? Math.max(120, Math.ceil(Math.max(0, ...bottoms)) + 14) : Math.max(600, Math.ceil(Math.max(0, ...bottoms)) + 40);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [def, sample]);
  // a batch report tiles the page once per sample: a tile is as wide as what is on it
  const pageW = useMemo(() => {
    if (!def?.batch) return PW;
    const rights = [...def.items.filter(placed).map((o) => o.px! + o.pw!), ...(def.notes ?? []).map((n) => (n.kind === "text" ? n.x + textBox(n, sample).w : Math.max(n.x, n.x2)))];
    return Math.min(PW, Math.max(200, Math.ceil(Math.max(0, ...rights)) + 20));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [def, sample]);
  // plots added from the main window have no place yet: put them under what is already on the page
  useEffect(() => {
    if (!def?.free || def.items.every(placed)) return;
    if (!def.items.some(placed)) { upd(arranged(def)); return; }
    const near = new Map<string, LayoutItem>();
    for (const o of def.items.filter(placed)) { const kids = kidsOf(def, o.id); if (kids.some((c) => !placed(c))) for (const c of placeKids(o, kids)) near.set(c.id, c); }
    let y = Math.max(...def.items.filter(placed).map((o) => o.py! + boxH(o.pw!))) + 10, x = 20;
    upd({ items: def.items.map((o) => { if (placed(o)) return o; if (near.has(o.id)) return near.get(o.id)!; const at = { ...o, px: x, py: y, pw: 300 }; x += 310; if (x + 300 > PW) { x = 20; y += boxH(300) + 10; } return at; }) });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [def]);

  /** Drag on the page: move the selection, resize a plot, or move one end of a line / corner of a frame. */
  const begin = (e: React.PointerEvent, id: string, mode: "move" | "resize" | "p1" | "p2") => {
    if (!def || e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    let ids = [id];
    if (mode === "move") ids = e.shiftKey ? (sel.includes(id) ? sel.filter((o) => o !== id) : [...sel, id]) : sel.includes(id) ? sel : [id];
    setSel(ids);
    if (!ids.includes(id)) return;
    const base = def, sx = e.clientX, sy = e.clientY;
    let last = def, moved = false;
    const onMove = (ev: PointerEvent) => {
      const g = ev.altKey ? 1 : 5, snap = (v: number) => Math.round(v / g) * g;
      const dx = (ev.clientX - sx) / zk, dy = (ev.clientY - sy) / zk;
      if (!moved && Math.abs(dx) + Math.abs(dy) < 3) return;
      moved = true;
      if (mode === "move") {
        const b = boxOf(base, id);
        const mx = b ? snap(b.x + dx) - b.x : dx, my = b ? snap(b.y + dy) - b.y : dy;
        last = shift(base, new Map(withKids(base, ids).map((o) => [o, [mx, my] as [number, number]])));
      } else if (mode === "resize") {
        last = { ...base, items: base.items.map((o) => (o.id === id ? { ...o, pw: Math.max(140, Math.min(PW, snap(o.pw! + dx))) } : o)) };
      } else {
        last = { ...base, notes: (base.notes ?? []).map((o) => (o.id !== id ? o : mode === "p1" ? { ...o, x: snap(o.x + dx), y: snap(o.y + dy) } : { ...o, x2: snap(o.x2 + dx), y2: snap(o.y2 + dy) })) };
      }
      setDef(last);
    };
    const w = win();
    const onUp = () => {
      w.removeEventListener("pointermove", onMove);
      if (moved) void saveLayout(last);
    };
    w.addEventListener("pointermove", onMove);
    w.addEventListener("pointerup", onUp, { once: true });
  };
  const removeSel = () => { if (def && sel.length) { const gone = withKids(def, sel); upd({ items: def.items.filter((o) => !gone.includes(o.id)), notes: notes.filter((o) => !sel.includes(o.id)) }); setSel([]); } };
  useEffect(() => {
    if (!free) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (!def || !sel.length || (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName))) return;
      const step = e.shiftKey ? 10 : 1;
      const d: Record<string, [number, number]> = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] };
      if (e.key === "Delete" || e.key === "Backspace") { e.preventDefault(); removeSel(); }
      else if (d[e.key]) { e.preventDefault(); upd(shift(def, new Map(withKids(def, sel).map((o) => [o, d[e.key]])))); }
    };
    const w = win();
    w.addEventListener("keydown", onKey);
    return () => w.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [free, def, sel]);
  // statistics tables on the page: the definitions (for the choice), and the table of every definition in use
  const [tableDefs, setTableDefs] = useState<{ id: string; name: string }[]>([]);
  const [, setTableTick] = useState(0);
  const tableIds = [...new Set((def?.notes ?? []).map((n) => n.table).filter((t): t is string => !!t))].sort().join(",");
  useEffect(() => {
    if (!tableIds) return;
    let on = true;
    fetch("/api/tabledefs").then((r) => r.json()).then((ds: { id: string; name: string }[]) => { if (on) setTableDefs(ds.map((d) => ({ id: d.id, name: d.name }))); }).catch(() => undefined);
    for (const id of tableIds.split(",")) {
      fetch(`/api/table?saved=true&id=${encodeURIComponent(id)}`).then((r) => (r.ok ? r.json() : null)).then((t: TableData | null) => { if (on) { TABLES.set(id, t); setTableTick((k) => k + 1); } }).catch(() => { if (on) { TABLES.set(id, null); setTableTick((k) => k + 1); } });
    }
    return () => { on = false; };
  }, [tableIds, app]);
  const addTable = async () => {
    if (!def) return;
    try {
      const ds = (await (await fetch("/api/tabledefs")).json()) as { id: string; name: string }[];
      setTableDefs(ds.map((d) => ({ id: d.id, name: d.name })));
      const n: LayoutNote = { id: uid(), kind: "text", x: 420, y: 40 + (notes.length % 8) * 14, x2: 0, y2: 0, text: "", size: 12, color: "#1F2328", width: 2, bold: false, table: ds[0].id, scope: "all" };
      upd({ notes: [...notes, n] }); setSel([n.id]);
    } catch (e) { onNotice(e instanceof Error ? e.message : String(e)); }
  };
  const addNote = (kind: LayoutNote["kind"]) => {
    if (!def) return;
    const y = 30 + (notes.length % 8) * 14;
    const n: LayoutNote = { id: uid(), kind, x: 420, y, x2: kind === "text" ? 0 : 580, y2: kind === "text" ? 0 : kind === "box" ? y + 120 : y, text: kind === "text" ? pick("テキスト", "Text") : "", size: 16, color: "#1F2328", width: 2, bold: false };
    upd({ notes: [...notes, n] }); setSel([n.id]);
    if (kind === "text") setEditing(n.id);  // type straight away
  };
  const align = (how: "left" | "top" | "width" | "hspace" | "vspace") => {
    if (!def) return;
    const bs = sel.map((id) => ({ id, b: boxOf(def, id) })).filter((o): o is { id: string; b: Box } => !!o.b);
    if (bs.length < 2) return;
    const moves = new Map<string, [number, number]>();
    if (how === "left") { const x = Math.min(...bs.map((o) => o.b.x)); bs.forEach((o) => moves.set(o.id, [x - o.b.x, 0])); }
    else if (how === "top") { const y = Math.min(...bs.map((o) => o.b.y)); bs.forEach((o) => moves.set(o.id, [0, y - o.b.y])); }
    else if (how === "width") {
      const w = def.items.find((o) => o.id === sel.find((id) => def.items.some((i) => i.id === id)))?.pw;
      if (w) upd({ items: def.items.map((o) => (sel.includes(o.id) ? { ...o, pw: w } : o)) });
      return;
    } else {
      const h = how === "hspace";
      const sorted = [...bs].sort((a, b) => (h ? a.b.x - b.b.x : a.b.y - b.b.y));
      const size = (o: Box) => (h ? o.w : o.h), pos = (o: Box) => (h ? o.x : o.y);
      const first = sorted[0].b, lastB = sorted[sorted.length - 1].b;
      const gap = (pos(lastB) + size(lastB) - pos(first) - sorted.reduce((a, o) => a + size(o.b), 0)) / (sorted.length - 1);
      let at = pos(first);
      sorted.forEach((o) => { const d = Math.round(at - pos(o.b)); moves.set(o.id, h ? [d, 0] : [0, d]); at += size(o.b) + gap; });
    }
    upd(shift(def, moves));
  };
  /** What one plot of the layout shows: population, axes and display. Changing it here does not touch the main window. */
  const itemEdit = (it: LayoutItem, n: string, ne: string) => {
    if (!def) return null;
    const set = (patch: Partial<LayoutItem>) => setItem(it.id, patch);
    const chans = [...offered(sample, showAllParams(), [it.x, it.y]).map((c) => c.name), ...(sample.compensation?.detectors ?? []).map((d) => d + RAW)];
    const depth = (g: Sample["gates"][number]) => { let k = 0, p = g.parent_id; while (p) { k++; p = sample.gates.find((o) => o.id === p)?.parent_id ?? null; } return k; };
    const hist = it.y === HIST;
    return (
      <>
        <select aria-label={pick(`${n}の集団`, `Population of ${ne}`)} title={pick("このプロットに表示する集団", "The population shown in this plot")} value={it.lineage ?? ""} onChange={(e) => set({ lineage: e.target.value || null })}>
          <option value="">{lbl("すべてのイベント")}</option>
          {sample.gates.map((g) => <option key={g.id} value={g.lineage_id}>{"\u00A0\u00A0".repeat(depth(g))}{g.name}</option>)}
        </select>
        <select aria-label={pick(`${n}の X 軸`, `X axis of ${ne}`)} title={pick("X 軸", "X axis")} value={it.x} onChange={(e) => set(pickAxis(it, "x", e.target.value, sample))}>
          {chans.map((c) => <option key={c} value={c}>{chName(sample, c)}</option>)}
        </select>
        <select aria-label={pick(`${n}の Y 軸`, `Y axis of ${ne}`)} title={lbl("Y 軸")} value={it.y} onChange={(e) => set(pickAxis(it, "y", e.target.value, sample))}>
          <option value={HIST}>Histogram</option>
          {chans.map((c) => <option key={c} value={c}>{chName(sample, c)}</option>)}
        </select>
        {hist ? (
          <>
            <select aria-label={pick(`${n}の表示方法`, `Display of ${ne}`)} value={it.cdf ? "cdf" : "hist"} onChange={(e) => set({ cdf: e.target.value === "cdf" })}>
              <option value="hist">{lbl("ヒストグラム")}</option><option value="cdf">{lbl("累積(CDF)")}</option>
            </select>
<MfiButton hist value={it.mfi} groups={[]} label={pick(`${n}のゲート名に出す MFI`, `MFI shown in the gate names of ${ne}`)} onChange={(v) => set({ mfi: v })} />
          </>
        ) : (
          <ModeButton label={pick(`${n}の表示方法`, `Display of ${ne}`)} value={it.mode} onChange={(v) => set(v === "feature" && !it.cby ? { mode: "feature", cby: chans.find((c) => c !== it.x && c !== it.y) ?? null } : { mode: v })} />
        )}
        {!hist && <MfiButton hist={false} value={it.mfi} groups={[["", chans.map((c) => ({ value: c, label: chName(sample, c) }))]]} label={pick(`${n}のゲート名に出す MFI`, `MFI shown in the gate names of ${ne}`)} onChange={(v) => set({ mfi: v })} />}
        {!hist && (clusterParamsOf(sample).length > 0 || it.mode === "pop") && (
          <select aria-label={pick(`${n}のクラスタの色分け`, `Cluster colouring of ${ne}`)} title={pick("クラスタ番号のパラメータ(FlowSOM など)で点を色分けします。色はゲートを描く画面の「集団で色分け」のパレットです", "Colours the dots by a cluster-number parameter (FlowSOM and so on). The colours are the palette of \"Colour by population\" on the gating screen")}
            value={it.mode === "pop" ? it.clu ?? "" : ""} onChange={(e) => set(e.target.value ? { mode: "pop", clu: e.target.value, legend: it.legend ?? "side" } : { mode: "dot", clu: null })}>
            <option value="">{pick("クラスタ: なし", "Clusters: none")}</option>
            {[...new Set([...clusterParamsOf(sample), ...(it.mode === "pop" && it.clu ? [it.clu] : [])])].map((c) => <option key={c} value={c}>{pick(`クラスタ: ${c}`, `Clusters: ${c}`)}</option>)}
          </select>
        )}
        {!hist && it.mode === "pop" && !!it.clu && (
          <label className="check" title={pick("クラスタの凡例を、プロットの中ではなく右横に出します(データに重なりません)", "Puts the cluster legend to the right of the plot instead of on it (it does not cover the data)")}>
            <input type="checkbox" checked={legendAt(it) === "side"} onChange={(e) => set({ legend: e.target.checked ? "side" : "in" })} /><span>{lbl("凡例を横に")}</span>
          </label>
        )}
        {!hist && it.mode === "feature" && (
          <><select aria-label={pick(`${n}の色分けに使うパラメータ`, `Parameter that colours ${ne}`)} title={pick("このパラメータの強さで、各点を塗ります(Seurat の FeaturePlot)。色の範囲は、描いた細胞の 1 〜 99 パーセンタイルです", "Each dot is coloured by the intensity of this parameter (Seurat's FeaturePlot). The colour range spans the 1st to 99th percentile of the cells drawn")} value={it.cby ?? ""} onChange={(e) => set({ cby: e.target.value })}>
            {chans.map((c) => <option key={c} value={c}>{chName(sample, c)}</option>)}
          </select>
          <select aria-label={lbl("色分けの配色")} title={pick("色分けの配色。すべてのプロットに共通の設定です", "Colour scheme of the colouring. This setting is shared by all plots")} value={flook.map} onChange={(e) => setFeatureLook({ map: e.target.value })}>
            {Object.entries(FEATURE_MAPS).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
          </select>
          <select aria-label={lbl("点を描く順番")} title={pick("点を描く順番。ランダム: 重なった場所の色が、そこにいる細胞の割合を表します。高い値を上に: 少数の陽性細胞が目立ちます(実際より多く見えます)。低い値を上に: その逆。すべてのプロットに共通の設定です", "Order in which the dots are drawn. Random: where dots overlap, the colour reflects the proportions of the cells there. High values on top: a few positive cells stand out (they look more numerous than they are). Low values on top: the opposite. This setting is shared by all plots")} value={flook.order} onChange={(e) => setFeatureLook({ order: e.target.value })}>
            {FEATURE_ORDERS.map(([k, name]) => <option key={k} value={k}>{pick("順番", "Order")}: {lbl(name)}</option>)}
          </select></>
        )}
        {!hist && (it.mode === "contour" || it.mode === "zebra") && (
          <><select aria-label={lbl("等高線のレベル")} title={pick("等高線の間隔(FlowJo の Contour Level)。10% ではいちばん外の線がイベントの 90% を、2% では 98% を囲み、その外はドットになります。すべてのプロットに共通の設定で、ゲートや統計の数値は変わりません", "Spacing of the contour lines (FlowJo: Contour Level). At 10% the outermost line encloses 90% of the events, at 2% it encloses 98%; events outside it are drawn as dots. This setting is shared by all plots and does not change gates or statistics")} value={cstep} onChange={(e) => setContourStep(Number(e.target.value))}>
            {CONTOUR_STEPS.map((n) => <option key={n} value={n}>{n}%</option>)}
          </select>
          <select aria-label={lbl("等高線の平滑化")} title={pick("等高線を引く前の平滑化の強さ。強くすると、まばらな場所でも線がつながり、ドットが減ります。小さな集団は丸くなります。FlowJo の平滑化の強さは公開されていないので、見比べて選んでください。すべてのプロットに共通の設定で、ゲートや統計の数値は変わりません", "Strength of the smoothing applied before the contour lines are drawn. Stronger smoothing joins the lines even in sparse regions, leaving fewer dots; small populations become rounder. FlowJo's smoothing strength is not published, so compare and choose. This setting is shared by all plots and does not change gates or statistics")} value={cblur} onChange={(e) => setContourBlur(Number(e.target.value))}>
            {CONTOUR_BLURS.map(([r, name]) => <option key={r} value={r}>{pick("平滑化", "Smoothing")}: {lbl(name)}</option>)}
          </select></>
        )}
        {hist && (
          <label className="check"><input type="checkbox" checked={it.smooth} onChange={(e) => set({ smooth: e.target.checked })} /><span>{lbl("スムーズ")}</span></label>
        )}
        {!hist && <PlotOptionsButton mode={it.mode} smooth={it.smooth} onSmooth={(v) => set({ smooth: v })} />}
        <label className="check" title={pick("グループの全サンプルを 1 枚に重ねて描きます(ヒストグラムは線、2 次元はドット)", "Draws all samples of the group overlaid in one plot (lines for histograms, dots for 2-D plots)")}><input type="checkbox" checked={it.overlay} onChange={(e) => set({ overlay: e.target.checked })} /><span>{lbl("重ね描き")}</span></label>
        <button type="button" aria-label={pick(`${n}の書式`, `Properties of ${ne}`)} title={pick("格子、軸の文字、重ね描きの色・線・順番(FlowJo の Graph Definition)", "Grid, axis text, and the colours, lines and order of an overlay (FlowJo: Graph Definition)")} onClick={() => setProps(it.id)}>{lbl("書式…")}</button>
      </>
    );
  };
  const one = sel.length === 1 ? sel[0] : null;
  const selItem = one ? def?.items.find((o) => o.id === one) ?? null : null;
  const selNote = one ? notes.find((o) => o.id === one) ?? null : null;
  const patchNote = (patch: Partial<LayoutNote>) => { if (selNote) upd({ notes: notes.map((o) => (o.id === selNote.id ? { ...o, ...patch } : o)) }); };
  const capText = (s: Sample, it: LayoutItem) => {
    const { pop, ok } = cellOf(s, it);
    return ok ? `${it.caption ? `${it.caption} · ` : ""}${(pop ? pop.count : s.n_events).toLocaleString("en-US")}${pick(" 件", " events")}` : "";
  };

  /** One image per sample of a free page: everything drawn where it sits on the screen. */
  const renderFree = async (): Promise<{ title: string; canvas: HTMLCanvasElement }[]> => {
    if (!def) return [];
    const K = 2, out = [];
    for (const s of rows) {
      const canvas = document.createElement("canvas");
      canvas.width = pageW * K; canvas.height = pageH * K;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = "#FFFFFF"; ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.scale(K, K);
      for (const it of def.items.filter(placed)) {
        const c = (await renderers.current.get(`${s.id}:${it.id}`)?.()) ?? null;
        const x = it.px!, y = it.py!, w = it.pw!, h = w * AR;
        ctx.fillStyle = "#1F2328"; ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.font = "12px system-ui, sans-serif";
        if (c) { ctx.drawImage(c, x, y, (w * c.width) / 1040, h); ctx.fillText(capText(s, it), x + w / 2, y + h + 12, w); }
        else { ctx.fillStyle = "#8A9199"; ctx.fillText(lbl("(このサンプルにはありません)"), x + w / 2, y + h / 2, w); }
      }
      for (const n of notes) {
        ctx.strokeStyle = n.color; ctx.fillStyle = n.color; ctx.lineWidth = n.width; ctx.lineCap = "round";
        if (n.kind === "text" && n.table) { const g = tableGeom(n, s); if (g) drawTable(ctx, n, g); }
        else if (n.kind === "text") {
          ctx.font = `${n.bold ? 600 : 400} ${n.size}px system-ui, sans-serif`; ctx.textAlign = "left"; ctx.textBaseline = "top";
          fill(n.text, s).split("\n").forEach((l, i) => ctx.fillText(l, n.x, n.y + i * n.size * 1.3 + n.size * 0.15));
        } else if (n.kind === "box") ctx.strokeRect(Math.min(n.x, n.x2), Math.min(n.y, n.y2), Math.abs(n.x2 - n.x), Math.abs(n.y2 - n.y));
        else {
          const [ex, ey] = shaftEnd(n);
          ctx.beginPath(); ctx.moveTo(n.x, n.y); ctx.lineTo(ex, ey); ctx.stroke();
          if (n.kind === "arrow") { const h = arrowHead(n); ctx.beginPath(); ctx.moveTo(h[0][0], h[0][1]); ctx.lineTo(h[1][0], h[1][1]); ctx.lineTo(h[2][0], h[2][1]); ctx.closePath(); ctx.fill(); }
        }
      }
      out.push({ title: unitOf(s).title, canvas });
    }
    return out;
  };

  const download = (blob: Blob, name: string) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  const exportAs = async (fmt: "png" | "pdf" | "pptx" | "html") => {
    setBusy(true);
    try {
      const pages = await renderFree();
      if (!pages.length) return;
      const tl = tiling(pages.length);
      const file = (def?.name ?? "layout").replace(/[^\p{L}\p{N}+._ -]+/gu, "_") || "layout";
      if (fmt === "png") {
        const all = document.createElement("canvas");
        const w = Math.max(...pages.map((p) => p.canvas.width)), h = Math.max(...pages.map((p) => p.canvas.height));
        all.width = w * tl.cols;
        all.height = h * tl.rws;
        const ctx = all.getContext("2d")!;
        ctx.fillStyle = "#FFFFFF"; ctx.fillRect(0, 0, all.width, all.height);
        pages.forEach((p, i) => ctx.drawImage(p.canvas, (tl.down ? Math.floor(i / tl.rws) : i % tl.cols) * w, (tl.down ? i % tl.rws : Math.floor(i / tl.cols)) * h));
        const blob = await new Promise<Blob | null>((ok) => all.toBlob(ok, "image/png"));
        if (blob) download(blob, `${file}.png`);
      } else if (fmt === "html") {
        // FlowJo's batch to a web page, as one file: the images are inside the page
        const esc = (t: string) => t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
        const flow = tl.down ? `grid-auto-flow:column;grid-template-rows:repeat(${tl.rws},auto);grid-auto-columns:minmax(0,1fr)` : `grid-template-columns:repeat(${tl.cols},minmax(0,1fr))`;
        const head = [def?.name, def?.title].filter(Boolean).join(" · ");
        const html = `<!doctype html>\n<html lang="ja"><head><meta charset="utf-8"><title>${esc(head)}</title><style>body{font-family:system-ui,sans-serif;margin:24px;color:#1F2328}h1{font-size:20px}.pages{display:grid;gap:16px;${flow}}figure{margin:0}img{width:100%;height:auto;border:1px solid #d0d7de}figcaption{font-size:13px;margin-top:4px}</style></head><body><h1>${esc(head)}</h1><div class="pages">\n${pages.map((p) => `<figure><img alt="${esc(p.title)}" src="${p.canvas.toDataURL("image/png")}"><figcaption>${esc(p.title)}</figcaption></figure>`).join("\n")}\n</div></body></html>\n`;
        download(new Blob([html], { type: "text/html" }), `${file}.html`);
      } else {
        const r = await fetch("/api/layout/export", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ format: fmt, pages: pages.map((p) => ({ title: p.title, image: p.canvas.toDataURL("image/png") })) }),
        });
        if (!r.ok) throw new Error((await r.json()).detail ?? r.statusText);
        download(await r.blob(), `${file}.${fmt}`);
      }
      onNotice(pick(`レイアウトを ${fmt.toUpperCase()} で書き出しました(${pages.length} ${fmt === "png" ? "サンプル" : "ページ"})`, `Exported the layout as ${fmt.toUpperCase()} (${pages.length} ${fmt === "png" ? "samples" : "pages"})`));
    } catch (e) { onNotice(pick(`書き出せませんでした: ${e instanceof Error ? e.message : String(e)}`, `Could not export: ${e instanceof Error ? e.message : String(e)}`)); }
    setBusy(false);
  };

  /** FlowJo "Ancestry" (right click on a plot): small plots to the right of the plot, one per gate on the way down
   *  to its population, each drawn in its parent. `backgate` (FlowJo "Backgating"): the final population is drawn on
   *  each of them, in colour over the grey events of the thumbnail's own population. */
  const addAncestry = (it: LayoutItem, backgate = false) => {
    if (!def) return;
    const chain = [];
    let g = sample.gates.find((o) => o.lineage_id === it.lineage) ?? null;
    while (g) { chain.unshift(g); const pid: string | null = g.parent_id; g = pid ? sample.gates.find((o) => o.id === pid) ?? null : null; }
    const key = `self:${it.lineage ?? ""}`;
    const layered = (o: LayoutItem): LayoutItem => ((o.layers ?? []).some((l) => l.sid === "" && l.lineage === it.lineage) ? o
      : { ...o, layers: [...(o.layers ?? []), { sid: "", lineage: it.lineage }], order: [key, ...(o.order ?? ["base"]).filter((k) => k !== key)], look: { base: { color: "#B4BAC2" }, ...(o.look ?? {}), [key]: { color: "#D55E00" } } });
    const wanted: LayoutItem[] = chain.filter((a) => a.x_channel).map((a) => {
      const parent = a.parent_id ? sample.gates.find((o) => o.id === a.parent_id) : null;
      return { id: uid(), lineage: parent ? parent.lineage_id : null, x: a.x_channel!, y: a.y_channel ?? HIST,
        mode: "pseudo", cdf: false, smooth: false, overlay: false, caption: `→ ${a.name}`, of: it.id, font: 9 };
    });
    if (!wanted.length) { onNotice(pick("この集団の上流には、軸を持つゲートがありません", "There is no gate with axes above this population")); return; }
    const same = (o: LayoutItem, n: LayoutItem) => o.lineage === n.lineage && o.x === n.x && o.y === n.y;
    const mine = kidsOf(def, it.id);
    const extra = wanted.filter((n) => !mine.some((o) => same(o, n)));
    const there = backgate ? mine.filter((o) => layered(o) !== o) : [];
    if (!extra.length && !there.length) { onNotice(backgate ? pick("上流のサムネイルには、すでにこの集団を重ねてあります", "This population is already overlaid on the ancestry thumbnails") : pick("上流のゲートのサムネイルは、すでに並んでいます", "The ancestry thumbnails are already shown")); return; }
    // in the order of the gating tree, whatever was there before
    let kids = wanted.map((n) => mine.find((o) => same(o, n)) ?? n).concat(mine.filter((o) => !wanted.some((n) => same(o, n))));
    if (backgate) kids = kids.map(layered);
    if (def.free && placed(it)) kids = placeKids(it, kids);
    const rest = def.items.filter((o) => o.of !== it.id);
    const at = rest.findIndex((o) => o.id === it.id);
    upd({ items: [...rest.slice(0, at + 1), ...kids, ...rest.slice(at + 1)] });
  };
  const dropAncestry = (it: LayoutItem) => { if (def) upd({ items: def.items.filter((o) => o.of !== it.id) }); };
  const dropItem = (it: LayoutItem) => { if (def) { upd({ items: def.items.filter((o) => o.id !== it.id && o.of !== it.id) }); setSel(sel.filter((o) => o !== it.id)); } };
  // right click on a plot (FlowJo: Ancestry, Backgating and the graph definition are reached this way)
  type MItem = { label: string; run(): void; disabled?: boolean; danger?: boolean; title?: string };
  const [menu, setMenu] = useState<{ x: number; y: number; items: MItem[] } | null>(null);
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null), onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setMenu(null); };
    const w = win();
    w.addEventListener("pointerdown", close); w.addEventListener("keydown", onKey);
    return () => { w.removeEventListener("pointerdown", close); w.removeEventListener("keydown", onKey); };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [menu]);
  const tick = (on: boolean, label: string) => `${on ? "✓ " : "　"}${label}`;
  const showMenu = (e: React.MouseEvent, it: LayoutItem, items: MItem[]) => { e.preventDefault(); e.stopPropagation(); if (def?.free) setSel([it.id]); setMenu({ x: e.clientX, y: e.clientY, items }); };
  const openMenu = (e: React.MouseEvent, it: LayoutItem, row: Sample) => {
    if (!def) return;
    const items: MItem[] = [];
    if (onReveal) {
      const pop = it.lineage ? row.gates.find((g) => g.lineage_id === it.lineage) ?? null : null;
      if (!it.lineage || pop) items.push({ label: lbl("ツリーでこの集団を表示"), title: pick("左の「サンプルと集団」で、このプロットの集団の行を見える位置に出し、少しのあいだ光らせます。選択や表示中の集団は変わりません。", "Brings the row of this plot's population into view in \"Samples and populations\" at the left and lights it for a moment. Neither the selection nor the population on display changes."), run: () => onReveal(row.id, pop?.id ?? null) });
    }
    if (!it.of) {
      items.push({ label: lbl("上流のゲートを表示 (Ancestry)"), disabled: !it.lineage, title: it.lineage ? pick("この集団に至るまでのゲートを、小さなプロットにして右に並べます", "Shows the gates leading to this population as small plots to the right") : pick("すべてのイベントのプロットには、上流がありません", "A plot of all events has no ancestry"), run: () => addAncestry(it) });
      items.push({ label: lbl("バックゲート (Backgating)"), disabled: !it.lineage, run: () => addAncestry(it, true) });
      if (kidsOf(def, it.id).length) items.push({ label: lbl("上流のゲートを消す"), run: () => dropAncestry(it) });
    }
    if (it.y === HIST && !it.cdf && layersOf(it, sample).length > 1) {
      // FlowJo: Histograms » Offset, Line Weight, Coloring at the bottom of the menu of an overlay
      const off = (it.offset ?? 0) > 0, w = it.weight ?? 1.75;
      items.push({ label: tick(off, lbl("ヒストグラム » ずらして積む (Offset)")), run: () => setItem(it.id, { offset: off ? 0 : 60 }) });
      for (const [v, name] of [[1, "細い (Thin)"], [1.75, "標準 (Normal)"], [3, "太い (Heavy)"]] as [number, string][]) items.push({ label: tick(w === v, `${lbl("線の太さ")} » ${lbl(name)}`), run: () => setItem(it.id, { weight: v }) });
      items.push({ label: tick(!it.fill, lbl("塗り » なし (None)")), run: () => setItem(it.id, { fill: false }) });
      items.push({ label: tick(!!it.fill, lbl("塗り » 薄く塗る (Tinted)")), run: () => setItem(it.id, { fill: true }) });
    }
    if (!it.of && (layersOf(it, sample).length > 1 || (it.mode === "pop" && !!it.clu))) items.push({ label: tick(legendAt(it) === "side", lbl("凡例をプロットの横に出す")), run: () => setItem(it.id, { legend: legendAt(it) === "side" ? "in" : "side" }) });
    items.push({ label: lbl("書式… (Properties)"), run: () => setProps(it.id) });
    items.push({ label: it.of ? lbl("このサムネイルを外す") : lbl("プロットを外す"), danger: true, run: () => dropItem(it) });
    showMenu(e, it, items);
  };
  /** Right click on the name of an axis: choose another parameter (FlowJo: right click the axis label). */
  const axisMenu = (e: React.MouseEvent, it: LayoutItem, axis: "x" | "y") => {
    const chans = [...offered(sample, showAllParams(), [it.x, it.y]).map((c) => c.name), ...(sample.compensation?.detectors ?? []).map((d) => d + RAW)];
    const items: MItem[] = chans.map((c) => ({ label: tick(it[axis] === c, chName(sample, c)), run: () => setItem(it.id, { [axis]: c }) }));
    if (axis === "y") items.unshift({ label: tick(it.y === HIST, "Histogram"), run: () => setItem(it.id, { y: HIST }) });
    showMenu(e, it, items);
  };
  /** The legend of an overlay, edited in place (FlowJo): colour box, right click on a name, drag to reorder. */
  const legendOf = (it: LayoutItem, s: Sample) => {
    const key = (i: number) => layersOf(it, s)[i];
    const setLook = (k: string, patch: LayerLook) => setItem(it.id, { look: { ...(it.look ?? {}), [k]: { ...(it.look?.[k] ?? {}), ...patch } } });
    return {
      color: (i: number, value: string) => { const l = key(i); if (l) setLook(l.key, { color: value }); },
      move: (from: number, to: number) => { const keys = layersOf(it, s).map((l) => l.key); const [k] = keys.splice(from, 1); if (k === undefined) return; keys.splice(to, 0, k); setItem(it.id, { order: keys }); },
      menu: (e: React.MouseEvent, i: number) => {
        const l = key(i);
        if (!l) return;
        const cur = it.look?.[l.key]?.dash ?? "";
        const items: MItem[] = it.y === HIST
          ? ([["", "実線 (Solid)"], ["dashed", "破線 (Dashed)"], ["dotted", "点線 (Dotted)"]] as [LayerLook["dash"], string][]).map(([v, name]) => ({ label: tick(cur === v, `${lbl("線種")} » ${lbl(name)}`), run: () => setLook(l.key, { dash: v }) }))
          : [];
        if (l.li !== null) items.push({ label: lbl("この層を外す"), danger: true, run: () => setItem(it.id, { layers: (it.layers ?? []).filter((_, k) => k !== l.li) }) });
        items.push({ label: lbl("書式… (Properties)"), run: () => setProps(it.id) });
        showMenu(e, it, items);
      },
    };
  };
  /** The name of an axis, written on the axis (FlowJo); right click or click chooses another parameter. */
  const axisName = (s: Sample, it: LayoutItem, axis: "x" | "y") => (
    <span className="axis-pick" title={pick("右クリック(またはクリック)で、この軸のパラメータを変えます", "Right-click (or click) to change the parameter of this axis")} onContextMenu={(e) => axisMenu(e, it, axis)} onClick={(e) => axisMenu(e, it, axis)} onPointerDown={(e) => e.stopPropagation()}>
      {axis === "x" ? chName(s, it.x) : it.y === HIST ? (it.cdf ? lbl("累積") : lbl("件数")) : chName(s, it.y)}
    </span>
  );

  const propsItem = props ? def?.items.find((o) => o.id === props) ?? null : null;
  const tl = tiling(rows.length);
  // on the screen the sheet reaches a little past the first page break, so that the break can be seen (not in a batch report)
  const breaks = def && !def.batch && breakH > 0;
  const viewH = breaks ? Math.max(pageH, breakH + 24) : pageH;
  // the tiles of a batch report: `tile` columns (or rows), filled across or down
  const boardStyle: React.CSSProperties = { zoom: zk,
    ...(tl.down ? { gridAutoFlow: "column", gridTemplateRows: `repeat(${tl.rws}, max-content)`, gridAutoColumns: "max-content" } : { gridTemplateColumns: `repeat(${tl.cols}, max-content)` }) };

  return (
    <div ref={root} className={`layout-view ${mode}`} role="region" aria-label={lbl("レイアウト")}>
      <div className="layout-tabs" role="tablist" aria-label={lbl("レイアウトの一覧")}>
        <strong>{lbl("レイアウト")}</strong>
        {(defs ?? []).map((d) => renaming === d.id
          ? <input key={d.id} aria-label={lbl("レイアウトの名前")} autoFocus defaultValue={d.name} onBlur={(e) => rename(d, e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter") rename(d, e.currentTarget.value); else if (e.key === "Escape") setRenaming(null); }} />
          : <button key={d.id} type="button" role="tab" aria-selected={d.id === def?.id} className={d.id === def?.id ? "on" : ""} title={pick("ダブルクリックで名前を変えられます", "Double-click to rename")}
              onClick={() => choose(d.id!)} onDoubleClick={() => setRenaming(d.id!)}>{d.name}</button>)}
        <button type="button" title={pick("空のレイアウトを追加します", "Adds an empty layout")} disabled={!def} onClick={() => void addLayout(false)}>{lbl("＋ 新規")}</button>
        <button type="button" title={pick("表示中のレイアウトを複製します(重ね描き用の別版を作るときなど)", "Duplicates the layout shown (for example to make a version for overlays)")} disabled={!def} onClick={() => void addLayout(true)}>{lbl("複製")}</button>
        <button type="button" title={pick("表示中のレイアウトを削除します", "Deletes the layout shown")} disabled={!def} onClick={() => void deleteLayout()}>{lbl("削除")}</button>
        <span className="grow" />
        {(["png", "pdf", "pptx", "html"] as const).map((f) => (
          <button key={f} type="button" disabled={busy || !def?.items.length} title={f === "html" ? pick("Web ページ(1 つの HTML ファイル)として書き出します", "Exports as a web page (a single HTML file)") : undefined} onClick={() => void exportAs(f)}>{f.toUpperCase()}</button>
        ))}
        {mode === "tab" && onBack && <button type="button" title={pick("グラフの画面に戻ります(上の「レイアウト」ボタンでも切り替えられます)", "Returns to the graph view (the \"Layout\" button at the top also switches)")} onClick={onBack}>{lbl("グラフに戻る")}</button>}
        {mode === "tab"
          ? <>
              <button type="button" title={pick("レイアウトをブラウザの別のタブで開きます。そのタブを閉じると元に戻ります", "Opens the layout in another browser tab. Closing that tab brings it back")} onClick={() => onDetach(true)}>{lbl("別タブ")}</button>
              <button type="button" title={pick("レイアウトを別のウィンドウに切り離します(FlowJo の Layout Editor のように、ワークスペースと並べて使えます)。そのウィンドウを閉じると元に戻ります", "Detaches the layout into a window of its own (to use side by side with the workspace, like FlowJo's Layout Editor). Closing that window brings it back")} onClick={() => onDetach(false)}>{lbl("別ウィンドウ")}</button>
            </>
          : <button type="button" title={pick("レイアウトをメインの画面に戻します", "Brings the layout back into the main window")} onClick={onAttach}>{lbl("戻す")}</button>}
      </div>
      <div className="layout-bar" key={def?.id ?? "x"}>
        <input aria-label={lbl("レイアウトのタイトル")} placeholder={lbl("タイトル(任意)")} defaultValue={def?.title ?? ""}
          onBlur={(e) => { if (def && e.target.value !== def.title) upd({ title: e.target.value }); }} />
        <label className="check" title={pick("レイアウトを当てはめるサンプルの範囲(FlowJo の Group)", "The samples the layout is applied to (FlowJo: Group)")}><span>{lbl("グループ")}</span>
          <select aria-label={lbl("レイアウトのグループ")} value={grp} onChange={(e) => { setGrp(e.target.value); setIter(null); }}>
            <option value="">{lbl("表示中のサンプルのグループ")}</option>
            {app.groups.map((g) => <option key={g.name} value={g.name}>{g.name}({g.count})</option>)}
          </select>
        </label>
        <span className="check" title={pick("1 ページが何を表すか(FlowJo の Iterate by)。「n サンプルごと」と「キーワードの値ごと」では、1 ページに複数のサンプルが入ります。「重ね描き」にしたプロットはその全サンプルを重ね、ほかのプロットは最初のサンプルを表示します", "What one page stands for (FlowJo: Iterate by). With \"Every n samples\" and \"By keyword value\" a page holds several samples: plots set to \"Overlay\" overlay all of them, the other plots show the first sample")}>
          <span>{lbl("ページの単位")}</span>
          <select aria-label={lbl("ページの単位")} value={def?.iterby ?? "sample"} onChange={(e) => upd({ iterby: e.target.value as "sample" | "panel" | "keyword", ...(e.target.value === "keyword" && !def?.iterkey ? { iterkey: iterKeys[0] ?? "" } : {}) })}>
            <option value="sample">{lbl("サンプル (Sample)")}</option><option value="panel">{lbl("n サンプルごと (Panel)")}</option><option value="keyword">{lbl("キーワードの値ごと (Keyword)")}</option>
          </select>
          {def?.iterby === "panel" && <input type="number" aria-label={lbl("1 ページのサンプル数")} min={1} max={96} value={def.itern ?? 2} onChange={(e) => { const n = e.target.valueAsNumber; if (n >= 1 && n <= 96) upd({ itern: n }); }} />}
          {def?.iterby === "keyword" && (
            <select aria-label={lbl("ページを分けるキーワード")} value={def.iterkey ?? ""} onChange={(e) => upd({ iterkey: e.target.value })}>
              {!iterKeys.includes(def.iterkey ?? "") && <option value={def.iterkey ?? ""}>{def.iterkey || lbl("(キーワードを選ぶ)")}</option>}
              {iterKeys.map((k) => <option key={k} value={k}>{k}</option>)}
            </select>
          )}
        </span>
        {def?.batch
          ? <><strong className="batch-tag" title={pick("バッチレポート: グループの全サンプルを、1 枚の紙面に並べています。配置を変えると、すべてのサンプルに同じように反映されます", "Batch report: all samples of the group are laid out on one sheet. Changes to the arrangement apply to every sample alike")}>{pick(`バッチレポート(${units.length} サンプル)`, `Batch report (${units.length} samples)`)}</strong>
            <button type="button" title={pick("このレイアウトを、1 サンプルずつ表示する普通のレイアウトに戻します", "Turns this layout back into an ordinary layout that shows one sample at a time")} onClick={() => upd({ batch: false })}>{lbl("1 サンプル表示にする")}</button></>
          : <button type="button" title={pick("このレイアウトを複製して「名前-Batch」とし、グループの全サンプルを 1 枚に並べます(FlowJo の Create Batch Report)。並べ方は右の「列数 / 行数」「横へ / 縦へ」に従います。元のレイアウトはそのまま残ります", "Duplicates this layout as \"name-Batch\" and lays out all samples of the group on one sheet (FlowJo: Create Batch Report). The arrangement follows \"Columns / Rows\" and \"Across / Down\" at the right. The original layout is kept as it is")} disabled={!def?.items.length} onClick={() => void batchReport()}>{lbl("バッチレポートを作る")}</button>}
        {def && (
          <span className="check" title={pick("バッチレポートでのサンプルの並べ方(FlowJo のバッチの Columns / Rows と Across / Down)。画像と HTML にも反映されます", "How the samples are arranged in a batch report (FlowJo batch: Columns / Rows and Across / Down). Also applies to the images and HTML")}>
            <select aria-label={lbl("バッチの並べ方")} value={def.tileby ?? "cols"} onChange={(e) => upd({ tileby: e.target.value as "cols" | "rows" })}>
              <option value="cols">{lbl("列数 (Columns)")}</option><option value="rows">{lbl("行数 (Rows)")}</option>
            </select>
            <input type="number" aria-label={lbl("サンプルを並べる数")} min={1} max={8} value={def.tile ?? 1} onChange={(e) => { const n = e.target.valueAsNumber; if (n >= 1 && n <= 8) upd({ tile: n }); }} />
            <select aria-label={lbl("バッチの向き")} value={def.tiledir ?? "across"} onChange={(e) => upd({ tiledir: e.target.value as "across" | "down" })}>
              <option value="across">{lbl("横へ (Across)")}</option><option value="down">{lbl("縦へ (Down)")}</option>
            </select>
          </span>
        )}
        {def && !def.batch && (
          <span className="check" title={pick("レイアウトに表示するサンプルを切り替えます(FlowJo の Iterate by Sample の Value と ▲▼)", "Switches the sample shown in the layout (FlowJo: the Value and ▲▼ of Iterate by Sample)")}>
            <span>{several ? lbl("ページ") : lbl("サンプル")}</span>
            <button type="button" aria-label={lbl("前のサンプル")} disabled={heads.length < 2} onClick={() => stepSample(-1)}>▲</button>
            <select aria-label={lbl("レイアウトのサンプル")} value={head.id} onChange={(e) => setIter(e.target.value)}>
              {units.map((u) => <option key={u.samples[0].id} value={u.samples[0].id}>{u.title}</option>)}
            </select>
            <button type="button" aria-label={lbl("次のサンプル")} disabled={heads.length < 2} onClick={() => stepSample(1)}>▼</button>
          </span>
        )}
      </div>
      {def && def.items.length === 0 && (
        <div className="empty big">{pick(<>{mode === "tab" ? "左の「サンプルと集団」" : "メインのウィンドウの「サンプルと集団」"}から、集団(またはサンプル)をここへドラッグしてください(Drag Populations Here)。グラフのプロットの「レイアウトへ」ボタンでも追加できます。</>, <>Drag Populations Here: drag a population (or a sample) from {mode === "tab" ? "\"Samples and populations\" at the left" : "\"Samples and populations\" in the main window"}. Plots can also be added with the \"To layout\" button of a plot in the graph view.</>)}</div>
      )}
      {def && free && (
        <div className="layout-items free-tools">
          <button type="button" onClick={() => addNote("text")}>{lbl("文字")}</button>
          <button type="button" onClick={() => addNote("line")}>{lbl("線")}</button>
          <button type="button" onClick={() => addNote("arrow")}>{lbl("矢印")}</button>
          <button type="button" onClick={() => addNote("box")}>{lbl("枠")}</button>
          <button type="button" title={pick("統計テーブルをページに置きます。表の中身は「統計テーブル」で作った定義のとおりで、ゲートを直すと表も変わります", "Puts a statistics table on the page. Its content is that of a definition made in the statistics table window, and follows when gates change")} onClick={() => void addTable()}>{lbl("表")}</button>
          <button type="button" title={pick("プロットを、右の列数で格子状に並べ直します(文字や線は動かしません)。並べたあとも自由に動かせます", "Rearranges the plots in a grid with the number of columns at the right (text and lines are not moved). They can still be moved freely afterwards")} disabled={!def.items.length} onClick={() => upd({ items: arranged(def).items })}>{lbl("整列")}</button>
          <input type="number" aria-label={lbl("整列の列数")} title={pick("「整列」で並べる列数", "Number of columns for \"Arrange\"")} min={1} max={8} value={def.columns ?? 3} onChange={(e) => { const n = e.target.valueAsNumber; if (n >= 1 && n <= 8) upd({ columns: n }); }} />
          <span className="sep" />
          <button type="button" disabled={sel.length < 2} onClick={() => align("left")}>{lbl("左を揃える")}</button>
          <button type="button" disabled={sel.length < 2} onClick={() => align("top")}>{lbl("上を揃える")}</button>
          <button type="button" disabled={sel.length < 2} title={pick("選んだプロットの大きさを、最初に選んだプロットに合わせます", "Makes the selected plots the size of the first selected plot")} onClick={() => align("width")}>{lbl("大きさを揃える")}</button>
          <button type="button" disabled={sel.length < 3} onClick={() => align("hspace")}>{lbl("横に等間隔")}</button>
          <button type="button" disabled={sel.length < 3} onClick={() => align("vspace")}>{lbl("縦に等間隔")}</button>
          <span className="sep" />
          {selItem && <>
            <input aria-label={lbl("選んだプロットの見出し")} placeholder={lbl("見出し(任意)")} defaultValue={selItem.caption} key={selItem.id}
              onBlur={(e) => { if (e.target.value !== selItem.caption) upd({ items: def.items.map((o) => (o.id === selItem.id ? { ...o, caption: e.target.value } : o)) }); }} />
            {itemEdit(selItem, "選んだプロット", "the selected plot")}
            {selItem.lineage && <button type="button" title={pick("この集団に至るまでのゲートを、小さなプロットにして右に並べます(FlowJo の Ancestry)。プロットの右クリックからも出せます", "Shows the gates leading to this population as small plots to the right (FlowJo: Ancestry). Also available by right-clicking the plot")} onClick={() => addAncestry(selItem)}>{lbl("上流")}</button>}
            {selItem.lineage && <button type="button" title={pick("上流の各プロットに、この集団を色付きで重ねます(FlowJo の Backgating)", "Overlays this population in colour on each ancestry plot (FlowJo: Backgating)")} onClick={() => addAncestry(selItem, true)}>{lbl("バックゲート")}</button>}
          </>}
          {selNote?.kind === "text" && selNote.table && <>
            <label className="check"><span>{lbl("表")}</span>
              <select aria-label={lbl("ページに置く統計テーブル")} value={selNote.table} onChange={(e) => patchNote({ table: e.target.value })}>
                {!tableDefs.some((d) => d.id === selNote.table) && <option value={selNote.table}>{lbl("(この表はありません)")}</option>}
                {tableDefs.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </select>
            </label>
            <label className="check"><span>{lbl("行")}</span>
              <select aria-label={lbl("表に出す行")} value={selNote.scope ?? "all"} onChange={(e) => patchNote({ scope: e.target.value as "all" | "page" })}>
                <option value="all">{lbl("表のすべてのサンプル")}</option><option value="page">{lbl("このページのサンプルだけ")}</option>
              </select>
            </label>
          </>}
          {selNote?.kind === "text" && <>
            <label className="check"><span>{lbl("大きさ")}</span><input type="number" aria-label={lbl("文字の大きさ")} min={8} max={72} value={selNote.size} onChange={(e) => { const n = e.target.valueAsNumber; if (n >= 8 && n <= 72) patchNote({ size: n }); }} /></label>
            <label className="check"><input type="checkbox" checked={selNote.bold} onChange={(e) => patchNote({ bold: e.target.checked })} /><span>{lbl("太字")}</span></label>
          </>}
          {selNote && selNote.kind !== "text" && (
            <label className="check"><span>{lbl("太さ")}</span><input type="number" aria-label={lbl("線の太さ")} min={1} max={12} value={selNote.width} onChange={(e) => { const n = e.target.valueAsNumber; if (n >= 1 && n <= 12) patchNote({ width: n }); }} /></label>
          )}
          {selNote && <label className="check"><span>{lbl("色")}</span><input type="color" aria-label={lbl("色")} value={selNote.color} onChange={(e) => patchNote({ color: e.target.value })} /></label>}
          {sel.length > 0 && <button type="button" onClick={removeSel}>{lbl("選んだものを削除")}</button>}
          <span className="muted">{sel.length ? pick(`${sel.length} 個を選択中`, `${sel.length} selected`) : pick("ドラッグで移動。Shift + クリックで複数選択、矢印キーで微調整、Delete で削除、Alt でスナップなし", "Drag to move. Shift + click to select several, arrow keys to nudge, Delete to delete, Alt to move without snapping")}</span>
        </div>
      )}
      <div className="layout-main">
      <div className="layout-body" onDragOver={dragOver} onDrop={(e) => { const l = dropped(e); if (l) addPlot(l); }}>
        {def && <div className={def.batch ? "artboard batch" : "artboard"} style={boardStyle}>
        {rows.map((s) => (
          <section key={s.id} className="free-page" aria-label={pick(`ページ ${s.name}`, `Page ${s.name}`)} style={{ width: pageW, height: viewH }} onPointerDown={(e) => { if (e.target === e.currentTarget) setSel([]); }}
            onDragOver={dragOver} onDrop={(e) => { const r = e.currentTarget.getBoundingClientRect(); const l = dropped(e); if (l) addPlot(l, { x: (e.clientX - r.left) / zk, y: (e.clientY - r.top) / zk }); }}>
            {def.items.filter(placed).map((it) => {
              const { pop, ok } = cellOf(s, it);
              const hist = it.y === HIST;
              const key = `${s.id}:${it.id}`;
              const on = sel.includes(it.id);
              return (
                <figure key={it.id} data-item={it.id} className={`free-item${on ? " sel" : ""}${it.of ? " anc" : ""}`} style={{ left: it.px!, top: it.py!, width: it.pw!, height: boxH(it.pw!) }} onContextMenu={(e) => openMenu(e, it, s)}
                  onDragOver={dragOver} onDrop={(e) => { const l = dropped(e); if (l) addLayer(it, l, s); }}>
                  <div className="free-plot">
                  {ok && <div className="free-ylab" style={{ fontSize: Math.min(it.font ?? 11, 13), color: it.fcolor ?? undefined }}>{axisName(s, it, "y")}</div>}
                  {ok ? (
                    <Plot sample={s} popId={pop?.id ?? null} x={it.x} y={hist ? null : it.y} mode={it.mode as PlotMode} colorBy={it.cby ?? null} colorLabel={it.cby ? chName(s, it.cby) : undefined}
                      clusterBy={it.mode === "pop" && it.clu && s.channels.some((c) => c.name === it.clu) ? it.clu : null} clusterColor={clusterColorNow().color} clusterLook={clusterColorNow().look} mfiChannel={mfiChannelOf(hist, it.x, it.mfi)} cdf={it.cdf} smooth={it.smooth}
                      autoLevel={0.9} overlay={overlayFor(it, s)} look={lookOf(it)} onLegend={it.of || (it.mode === "pop" && it.clu) ? undefined : legendOf(it, s) /* the cluster legend is not edited in place */} tool="select" rev={0} accent="#0F766E" selectedId={null} readOnly
                      gates={gatesOn(s.gates, pop?.id ?? null, it.x, hist ? null : it.y)}
                      title={`${s.name} - ${pop ? pop.name : lbl("すべてのイベント")}`} xLabel={chName(s, it.x)} yLabel={hist ? lbl("件数") : chName(s, it.y)}
                      onSelect={noop} onOpen={noop} onCreate={noop} onCommit={noop} onTiming={noop} onMessage={noop}
                      onLabel={onSample && !it.of ? (id, offset) => { if (gatesOn(s.gates, pop?.id ?? null, it.x, hist ? null : it.y).find((o) => o.id === id)?.flipped) offset = [offset[1], offset[0]]; api.patchGate(s.id, id, { label_offset: offset }).then(onSample).catch((e) => onNotice(e instanceof Error ? e.message : String(e))); } : undefined}
                      onRender={(fn) => { if (fn) renderers.current.set(key, fn); else renderers.current.delete(key); }} />
                  ) : <div className="layout-missing">{lbl("このサンプルにはありません")}</div>}
                  </div>
                  <figcaption>
                    <div className="free-xlab" style={{ fontSize: Math.min(it.font ?? 11, 13), color: it.fcolor ?? undefined }}>{ok ? axisName(s, it, "x") : "\u00A0"}</div>
                    <div>{s.name}</div>
                    <div><strong>{pop ? pop.name : it.lineage ? "—" : lbl("すべてのイベント")}</strong>{ok && <span className="muted num"> · {capText(s, it)}</span>}</div>
                  </figcaption>
                  <div className="free-grab" role="button" aria-label={pick(`プロット ${pop ? pop.name : "すべてのイベント"} を動かす`, `Move plot ${pop ? pop.name : "All events"}`)} onPointerDown={(e) => begin(e, it.id, "move")} onDoubleClick={() => setProps(it.id)} title={pick("ドラッグで移動、ダブルクリックで書式", "Drag to move, double-click for properties")} />
                  {on && one && <div className="free-resize" aria-label={lbl("大きさを変える")} onPointerDown={(e) => begin(e, it.id, "resize")} />}
                </figure>
              );
            })}
            {breaks && Array.from({ length: Math.floor(viewH / breakH) }, (_, k) => (
              <div key={`pb${k}`} className="page-break" style={{ top: (k + 1) * breakH }}><span>{pick(`${k + 1} ページ目の下端(${BREAKS.find(([b]) => b === brk)?.[1]})`, `Bottom of page ${k + 1} (${BREAKS.find(([b]) => b === brk)?.[1]})`)}</span></div>
            ))}
            <svg className="free-svg" width={pageW} height={pageH}>
              {notes.filter((n) => n.kind !== "text").map((n) => {
                const on = sel.includes(n.id);
                const [ex, ey] = shaftEnd(n);
                const r = { x: Math.min(n.x, n.x2), y: Math.min(n.y, n.y2), width: Math.abs(n.x2 - n.x), height: Math.abs(n.y2 - n.y) };
                return (
                  <g key={n.id} className={`free-shape${on ? " sel" : ""}`} onPointerDown={(e) => begin(e, n.id, "move")}>
                    {n.kind === "box"
                      ? <><rect {...r} fill="none" stroke="transparent" strokeWidth={14} /><rect {...r} fill="none" stroke={n.color} strokeWidth={n.width} /></>
                      : <><line x1={n.x} y1={n.y} x2={n.x2} y2={n.y2} stroke="transparent" strokeWidth={14} /><line x1={n.x} y1={n.y} x2={ex} y2={ey} stroke={n.color} strokeWidth={n.width} strokeLinecap="round" /></>}
                    {n.kind === "arrow" && <polygon points={arrowHead(n).map((p) => p.join(",")).join(" ")} fill={n.color} />}
                    {on && one && <>
                      <circle className="free-end" cx={n.x} cy={n.y} r={5} onPointerDown={(e) => begin(e, n.id, "p1")} />
                      <circle className="free-end" cx={n.x2} cy={n.y2} r={5} onPointerDown={(e) => begin(e, n.id, "p2")} />
                    </>}
                  </g>
                );
              })}
            </svg>
            {notes.filter((n) => n.kind === "text").map((n) => (
              editing === n.id
                ? <textarea key={n.id} className="free-text editing" aria-label={lbl("文字の内容")} autoFocus defaultValue={n.text}
                    rows={n.text.split("\n").length} cols={Math.max(6, ...n.text.split("\n").map((l) => [...l].reduce((w, ch) => w + (ch.charCodeAt(0) > 255 ? 2 : 1), 0))) + 2}
                    style={{ left: n.x, top: n.y, fontSize: n.size, lineHeight: 1.3, color: n.color, fontWeight: n.bold ? 600 : 400 }}
                    title={pick("Esc で取り消し、欄の外を押すか Ctrl+Enter で確定。{sample} はサンプル名、{group} はグループ名、{キーワード名} はそのキーワードの値になります。統計値は {集団名 | 件数}、{集団名 | %}(親比)、{集団名 | %total}、{集団名 | Σ1}(その集団の 1 つめの統計量。ツリーに出ている名前でも書けます)", "Statistics: {population | count}, {population | %} (of parent), {population | %total}, {population | Σ1} (the first statistic of the population; its label in the tree works too). Esc cancels; click outside the box or press Ctrl+Enter to confirm. {sample} becomes the sample name, {group} the group name, and {keyword name} the value of that keyword")}
                    onFocus={(e) => e.currentTarget.select()} onPointerDown={(e) => e.stopPropagation()}
                    onInput={(e) => { const t = e.currentTarget; t.rows = t.value.split("\n").length; t.cols = Math.max(6, ...t.value.split("\n").map((l) => [...l].reduce((w, ch) => w + (ch.charCodeAt(0) > 255 ? 2 : 1), 0))) + 2; }}
                    onKeyDown={(e) => {
                      e.stopPropagation();
                      if (e.key === "Escape") { e.currentTarget.value = n.text; setEditing(null); }
                      else if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) e.currentTarget.blur();
                    }}
                    onBlur={(e) => { const v = e.target.value; setEditing(null); if (v !== n.text) upd({ notes: notes.map((o) => (o.id === n.id ? { ...o, text: v } : o)) }); }} />
                : n.table ? (() => {
                    const g = tableGeom(n, s);
                    return (
                      <div key={n.id} className={`free-text free-table${sel.includes(n.id) ? " sel" : ""}`} style={{ left: n.x, top: n.y, fontSize: n.size, color: n.color }}
                        title={pick("統計テーブル。ドラッグで移動。上の欄で表・行・文字の大きさを選べます。列や要約の行は「統計テーブル」で決めます", "Statistics table. Drag to move. Choose the table, its rows and the text size above; the columns and summary rows are set in the statistics table window")} onPointerDown={(e) => begin(e, n.id, "move")}>
                        {g ? (
                          <svg width={g.w} height={g.h} style={{ display: "block" }}>
                            <rect x={0} y={0} width={g.w} height={g.rowH} fill="#F3F4F6" />
                            {g.lines.map((_, i) => <line key={`l${i}`} x1={0} x2={g.w} y1={i * g.rowH} y2={i * g.rowH} stroke="#AFB8C1" />)}
                            <line x1={0} x2={g.w} y1={g.h} y2={g.h} stroke="#AFB8C1" />
                            {g.lines.map((l, i) => l.cells.map((c, j) => (
                              <text key={`${i}:${j}`} x={g.colX[j] + (l.num[j] ? g.colW[j] - g.pad : g.pad)} y={(i + 0.5) * g.rowH} textAnchor={l.num[j] ? "end" : "start"} dominantBaseline="central"
                                fill={n.color} fontSize={n.size} fontWeight={l.bold ? 600 : 400} fontFamily="system-ui, sans-serif">{c}</text>
                            )))}
                          </svg>
                        ) : <span className="muted">{TABLES.has(n.table) ? lbl("表を作れません(統計テーブルで確認してください)") : lbl("表を読み込み中…")}</span>}
                      </div>
                    );
                  })()
                : <div key={n.id} className={`free-text${sel.includes(n.id) ? " sel" : ""}`} style={{ left: n.x, top: n.y, fontSize: n.size, lineHeight: 1.3, color: n.color, fontWeight: n.bold ? 600 : 400 }}
                    title={pick("ダブルクリックでその場で書き換えられます", "Double-click to edit in place")} onPointerDown={(e) => begin(e, n.id, "move")} onDoubleClick={() => { setSel([n.id]); setEditing(n.id); }}>{fill(n.text, s)}</div>
            ))}
          </section>
        ))}
        </div>}
      </div>
      </div>
      <div className="layout-foot">
        <label className="check" title={pick("紙面の表示倍率(FlowJo の Zoom)。書き出す画像の大きさは変わりません", "Zoom of the page on screen (FlowJo: Zoom). The size of exported images does not change")}><span>{lbl("表示倍率")}</span>
          <select aria-label={lbl("レイアウトの表示倍率")} value={zoom} onChange={(e) => setZoom(Number(e.target.value))}>{ZOOMS.map((z) => <option key={z} value={z}>{z}%</option>)}</select>
        </label>
        <label className="check" title={pick("紙 1 枚に入る範囲を、破線で示します(FlowJo の Pagebreaks)。紙面の幅を紙の幅としたときの、ページの下端です。目安の線で、書き出す画像や PDF は、この線では分かれません。バッチレポートには出ません", "Dashed lines show what fits on one sheet of paper (FlowJo: Pagebreaks): the bottom of a page when the width of the layout is the width of the paper. They are a guide only; exported images and PDFs are not split at these lines. Not shown in batch reports")}><span>{lbl("ページ区切り")}</span>
          <select aria-label={lbl("ページ区切り")} value={brk} onChange={(e) => setBrk(e.target.value)}>{BREAKS.map(([k, name]) => <option key={k} value={k}>{name}</option>)}</select>
        </label>
        <span className="muted">{def?.batch ? pick(`${rows.length} サンプルを並べています`, `${rows.length} samples laid out`) : pick(`表示中: ${unitOf(sample).title}`, `Showing: ${unitOf(sample).title}`)}</span>
      </div>
      {menu && (
        <div className={menu.items.length > 12 ? "ctx-menu long" : "ctx-menu"} role="menu" onPointerDown={(e) => e.stopPropagation()}
          style={{ left: Math.max(0, Math.min(menu.x, win().innerWidth - 300)), top: Math.max(0, Math.min(menu.y, win().innerHeight - Math.min(menu.items.length * 30 + 12, win().innerHeight * 0.7))) }}>
          {menu.items.map((m, i) => <button key={i} type="button" role="menuitem" className={m.danger ? "danger" : ""} disabled={m.disabled} title={m.title} onClick={() => { setMenu(null); m.run(); }}>{m.label}</button>)}
        </div>
      )}
      {propsItem && def && <PlotFormat it={propsItem} hist={propsItem.y === HIST} layers={layersOf(propsItem, sample)} set={(patch) => setItem(propsItem.id, patch)} onClose={() => setProps(null)} />}
    </div>
  );
}
