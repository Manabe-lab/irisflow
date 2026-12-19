import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { mfiChannelOf } from "./MfiButton";
import { MFI_LABELS, mfiLabel, DENSITY_STOPS, contourBlur, contourLevels, contourPaths, contourStep, curlyArms, ellipseParams, featureLook, onContourStep, onFeatureLook, paintDensity, paintDots, paintFeature, paintGrid, paintHist, paintSmooth, popSignature, type FeatureLook } from "./geometry";
import type { Gate, PlotLook, PlotMode, Sample } from "./types";
import { Plot } from "./Plot";
import { PlotFormat, type FormatItem } from "./PlotFormat";
import { COLORS, DASH } from "./Layout";
import { lbl, lblf, pick } from "./i18n";

/** Graph gallery (as in FlowJo 11): small copies of the selected plot under the plot area.
 *  "By sample" - the same population (matched by lineage) and axes for every sample of the group, with the gates
 *  of that sample and their share of the parent; "by parameter" - the selected sample and population with the
 *  X axis running over the parameters. A click shows the tile in the selected plot. Tiles are read-only: gates are
 *  drawn and edited in the plot itself. */

const BINS = 96;
const MODE_KEY = "irisflow.gallery.mode", SIZE_KEY = "irisflow.gallery.size", RANGE_KEY = "irisflow.gallery.range", STACK_KEY = "irisflow.gallery.stack", FMT_KEY = "irisflow.gallery.stackfmt";
const num = (v: number) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en-US") : Number(v.toPrecision(3)).toString());
const stored = (key: string, fallback: string) => { try { return localStorage.getItem(key) ?? fallback; } catch { return fallback; } };
const store = (key: string, value: string) => { try { localStorage.setItem(key, value); } catch { /* storage unavailable */ } };
const pct = (v: number | null) => (v == null ? "–" : `${v >= 10 ? v.toFixed(1) : v.toFixed(2)}%`);

const shownGates = (sample: Sample, popId: string | null, x: string, y: string | null) =>
  sample.gates.filter((g) => g.parent_id === popId && g.x_channel === x && (g.y_channel ?? null) === y);
/** The MFI of each gate, as the plot labels show it: the statistic of /api/samples/{id}/stats (median, geometric mean or mean). */
const fetchMfi = (sample: Sample, gates: Gate[], channel: string, kind: string): Promise<Record<string, number | null>> =>
  Promise.all(gates.map((g) => api.stats(sample.id, [channel], g.id).then((r) => [g.id, (r.stats[0] as unknown as Record<string, number | null> | undefined)?.[kind] ?? null] as const).catch(() => [g.id, null] as const)))
    .then((rows) => Object.fromEntries(rows));
const POP = "@pop";  // key of the shown population itself among the MFI values of a tile
/** The same statistic of the whole population shown (the corner label of the plot). */
const fetchPopMfi = (sample: Sample, popId: string | null, channel: string, kind: string): Promise<number | null> =>
  api.stats(sample.id, [channel], popId).then((r) => (r.stats[0] as unknown as Record<string, number | null> | undefined)?.[kind] ?? null).catch(() => null);
const mfiText = (v: number) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : Math.abs(v) >= 10 ? v.toFixed(1) : v.toFixed(2));
/** Name of the MFI parameter for labels: the marker ($PnS) where there is one. */
const mfiTitle = (sample: Sample, channel: string, kind: string) => {
  const raw = channel.endsWith("@raw"), base = raw ? channel.slice(0, -4) : channel;
  return `${raw ? pick("補正前 ", "Uncomp. ") : ""}${sample.channels.find((c) => c.name === base)?.label || base} ${MFI_LABELS.find(([k]) => k === kind)?.[2] ?? "MFI"}`;
};

/** The outline of one gate in display coordinates (0-1, y upwards). */
function Outline({ g, seen }: { g: Gate; seen: Set<string> }) {
  const v = g.vertices_display;
  const line = { fill: "none", stroke: "#1F2937", strokeWidth: 1.1, vectorEffect: "non-scaling-stroke" as const };
  if (g.kind === "quad") {
    if (!g.link_id || seen.has(g.link_id) || !v.length) return null;
    seen.add(g.link_id);
    const [cx, cy] = v[0];
    if (g.curly) {
      return <><line x1={cx} y1={cy} x2={cx - 3} y2={cy} {...line} /><line x1={cx} y1={cy} x2={cx} y2={cy - 3} {...line} />{curlyArms(cx, cy).map((pts, i) => <polyline key={i} points={pts} {...line} />)}</>;
    }
    const arms = v.length === 5 ? v.slice(1) : [[1, cy], [cx, 1], [0, cy], [cx, 0]];
    return <>{arms.map((a, i) => { const len = Math.hypot(a[0] - cx, a[1] - cy) || 1; return <line key={i} x1={cx} y1={cy} x2={cx + ((a[0] - cx) / len) * 3} y2={cy + ((a[1] - cy) / len) * 3} {...line} />; })}</>;
  }
  if (v.length < 2) return null;
  if (g.kind === "range" || g.kind === "rect") {
    const y0 = g.kind === "range" ? 0 : Math.min(v[0][1], v[1][1]), y1 = g.kind === "range" ? 1 : Math.max(v[0][1], v[1][1]);
    return <rect x={Math.min(v[0][0], v[1][0])} y={y0} width={Math.abs(v[1][0] - v[0][0])} height={y1 - y0} {...line} />;
  }
  if (g.kind === "ellipse") {
    if (v.length < 3) return null;
    const e = ellipseParams(v);
    return <ellipse cx={e.cx} cy={e.cy} rx={e.la} ry={e.lb} transform={`rotate(${(Math.atan2(e.uy, e.ux) * 180) / Math.PI} ${e.cx} ${e.cy})`} {...line} />;
  }
  return <polygon points={v.map((p) => p.join(",")).join(" ")} {...line} />;
}

interface TileProps {
  sample: Sample; popId: string | null; missing: boolean; x: string; y: string | null; size: number; smooth: boolean;
  caption: string; current: boolean; rev: number; hint: string; onPick(): void;
  mode: string;  // the display type of the selected plot (pseudo / density / dot / contour / zebra / feature)
  clook: string;  // contour level and smoothing (one setting for every plot), as "step|blur"
  colorBy: string | null; flook: FeatureLook;  // the selected plot colours its dots by a parameter: so do the tiles
  span: number[] | null | undefined;  // colour range shared by the tiles (display scale); null = not known yet, undefined = each tile its own
  mfi: string | null | undefined; mfiKind: string;  // the MFI setting of the selected plot: the tiles show the same value per gate
}

function Tile({ sample, popId, missing, x, y, size, smooth, caption, current, rev, hint, onPick, mode, clook, colorBy, flook, span, mfi, mfiKind }: TileProps) {
  const box = useRef<HTMLElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [visible, setVisible] = useState(false);
  const [failed, setFailed] = useState(false);
  const [paths, setPaths] = useState<string[]>([]);
  // tiles outside the scrolled view are not fetched (a plate has 96 or 384 samples)
  useEffect(() => {
    const el = box.current;
    if (!el || typeof IntersectionObserver === "undefined") { setVisible(true); return; }
    const io = new IntersectionObserver((entries) => { if (entries.some((e) => e.isIntersecting)) setVisible(true); }, { rootMargin: "120px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);
  const key = missing ? "" : popSignature(sample, popId);  // changes when the events of the population can have changed
  useEffect(() => {
    const feature = !!(y && colorBy);
    if (!visible || missing || (feature && span === null)) return;
    let stale = false;
    setFailed(false);
    const base = `x=${encodeURIComponent(x)}${y ? `&y=${encodeURIComponent(y)}` : ""}${popId ? `&pop=${popId}` : ""}`;
    const get = (what: string, more = "") => fetch(`/api/samples/${sample.id}/${what}?${base}${more}`).then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(r.statusText))));
    const lines = !!y && !feature && (mode === "contour" || mode === "zebra"), dots = !!y && !feature && mode === "dot";
    // what the display type needs: counts per pixel, the events themselves, or both (contours with the dots outside them)
    Promise.all([
      feature ? get("feature-points", `&channel=${encodeURIComponent(colorBy!)}${span ? `&dlo=${span[0]}&dhi=${span[1]}` : ""}`) : dots ? null : get(y ? "grid" : "hist", `&bins=${BINS}`),
      lines || dots ? get("points") : null,
    ]).then(([buf, ptsBuf]) => {
      const ctx = canvas.current?.getContext("2d");
      if (stale || !ctx) return;
      let drawn: string[] = [];
      if (!y) paintHist(ctx, new Uint32Array(buf!), BINS);
      else {
        const img = ctx.createImageData(BINS, BINS);
        if (feature) paintFeature(new Float32Array(buf!), 3, 2, BINS, img.data, flook);  // each tile on its own colour range unless `span`
        else if (dots) paintDots(new Float32Array(ptsBuf!), BINS, img.data);
        else if (lines) {
          const [step, blur] = clook.split("|").map(Number);
          const c = contourPaths(new Uint32Array(buf!), BINS, contourLevels(step), (blur * BINS) / 256);  // the smoothing is in pixels of a 256 plot
          drawn = c.paths;
          paintDots(new Float32Array(ptsBuf!), BINS, img.data, c.outside);
        } else if (mode === "density") {
          if (smooth) paintSmooth(new Uint32Array(buf!), BINS, img.data, DENSITY_STOPS);
          else paintDensity(new Uint32Array(buf!), BINS, img.data);
        } else paintGrid(new Uint32Array(buf!), BINS, img.data, smooth);
        ctx.putImageData(img, 0, 0);
      }
      setPaths(drawn);
    }).catch(() => { if (!stale) setFailed(true); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, missing, sample.id, popId, x, y, key, smooth, rev, mode, clook, colorBy, flook, span === null ? null : span?.join(",")]);
  const gates = missing ? [] : shownGates(sample, popId, x, y);
  const mfiCh = mfiChannelOf(y === null, x, mfi);
  const [mfiOf, setMfiOf] = useState<Record<string, number | null>>({});
  const mfiKey = visible && mfiCh && !missing ? `${popId ?? ""}|${gates.map((g) => popSignature(sample, g.id)).join("#")}` : "";  // follows a moved or reshaped gate
  useEffect(() => {
    if (!mfiKey) { setMfiOf({}); return; }
    let on = true;
    void Promise.all([fetchMfi(sample, gates, mfiCh!, mfiKind), fetchPopMfi(sample, popId, mfiCh!, mfiKind)]).then(([v, all]) => { if (on) setMfiOf({ ...v, [POP]: all }); });
    return () => { on = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mfiKey, mfiCh, mfiKind, sample.id, key, rev]);
  const seen = new Set<string>();
  return (
    <figure ref={box} className={`gallery-tile${current ? " on" : ""}`} title={`${caption}\n${hint}`} onClick={onPick} style={{ width: size }}>
      <figcaption>{caption}</figcaption>
      <div className="gallery-plot" style={{ width: size, height: size }}>
        {missing ? <div className="gallery-none">{lbl("この集団がありません")}</div>
          : failed ? <div className="gallery-none">{lbl("表示できません")}</div>
          : <>
            <canvas ref={canvas} width={BINS} height={BINS} role="img" aria-label={caption} />
            <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true"><g transform="matrix(1 0 0 -1 0 1)">
              {paths.map((d, i) => <path key={i} d={d} fill={mode === "zebra" ? (i % 2 === 0 ? "#2B4CBF" : "#FFFFFF") : "none"} fillRule="evenodd" stroke="#2B4CBF" strokeWidth={0.7} vectorEffect="non-scaling-stroke" />)}
              {gates.map((g) => <Outline key={g.id} g={g} seen={seen} />)}</g></svg>
          </>}
      </div>
      {mfiOf[POP] != null && <div className="gallery-gates"><span title={mfiTitle(sample, mfiCh!, mfiKind)}>{pick("全体", "All")} <em>{mfiText(mfiOf[POP]!)}</em></span></div>}
      {gates.length > 0 && <div className="gallery-gates">{gates.map((g) => <span key={g.id}><i style={{ background: g.color }} />{g.name} <b>{pct(g.pct_parent)}</b>{mfiOf[g.id] != null && <em title={mfiTitle(sample, mfiCh!, mfiKind)}> {mfiText(mfiOf[g.id]!)}</em>}</span>)}</div>}
    </figure>
  );
}

const STACK_FMT: FormatItem = { cdf: false, grid: false, font: 11, fcolor: "#1F2328", yscale: "modal", offset: 60, weight: 1.75, fill: true, legend: "side", look: {}, order: [] };
const loadFmt = (): FormatItem => { try { return { ...STACK_FMT, ...(JSON.parse(localStorage.getItem(FMT_KEY) ?? "{}") ?? {}) }; } catch { return STACK_FMT; } };

/** The histograms of the samples in one plot, drawn as an overlay of the layout is (the same plot, the same format
 *  window): offset bands, line weight, tint, colours, line styles, order, legend on the plot or beside it. */
function StackPlot({ samples, sample, lineage, x, xLabel, width, rev, mfi, mfiKind, format, onFormat }: {
  mfiKind: string;
  samples: Sample[]; sample: Sample; lineage: string | null; x: string; xLabel: string; width: number; rev: number;
  mfi: string | null | undefined; format: boolean; onFormat(open: boolean): void;
}) {
  const [fmt, setFmtRaw] = useState(loadFmt);
  const setFmt = (patch: Partial<FormatItem>) => setFmtRaw((f) => { const n = { ...f, ...patch }; store(FMT_KEY, JSON.stringify(n)); return n; });
  const raw = samples.map((s, i) => ({ s, i, g: lineage ? s.gates.find((o) => o.lineage_id === lineage) ?? null : null })).filter((o) => !lineage || o.g);
  const ord = fmt.order ?? [];
  const rank = (k: string) => { const n = ord.indexOf(k); return n < 0 ? ord.length : n; };
  // each sample's own share of the gates on this axis, after its name in the legend (the lines drawn are the selected sample's)
  const shares = (o: { s: Sample; g: Gate | null }) => shownGates(o.s, o.g ? o.g.id : null, x, null).map((g) => `${g.name} ${pct(g.pct_parent)}`).join(" · ");
  // each sample's MFI of the population shown, when the plot shows the MFI (the corner label of the plot, per sample)
  const mfiCh = mfiChannelOf(true, x, mfi);
  const [mfiAll, setMfiAll] = useState<Record<string, number | null>>({});
  const mfiKey = mfiCh ? raw.map((o) => `${o.s.id}:${popSignature(o.s, o.g ? o.g.id : null)}`).join("|") : "";
  useEffect(() => {
    if (!mfiKey) { setMfiAll({}); return; }
    let on = true;
    void Promise.all(raw.map((o) => fetchPopMfi(o.s, o.g ? o.g.id : null, mfiCh!, mfiKind).then((v) => [o.s.id, v] as const))).then((rows) => { if (on) setMfiAll(Object.fromEntries(rows)); });
    return () => { on = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mfiKey, mfiCh, mfiKind, rev]);
  const mfiNote = (sid: string) => (mfiAll[sid] != null ? `${MFI_LABELS.find(([k]) => k === mfiKind)?.[2] ?? "MFI"} ${mfiText(mfiAll[sid]!)}` : "");
  const layers = raw.map((o) => ({ key: o.s.id, li: null, sid: o.s.id, pop: o.g ? o.g.id : null, name: o.s.name, i: o.i, shares: [mfiNote(o.s.id), shares(o)].filter(Boolean).join(" · "),
    color: fmt.look?.[o.s.id]?.color || COLORS[o.i % COLORS.length], dash: DASH[fmt.look?.[o.s.id]?.dash ?? ""], sig: popSignature(o.s, o.g ? o.g.id : null) }))
    .sort((a, b) => rank(a.key) - rank(b.key) || a.i - b.i);
  const pop = lineage ? sample.gates.find((g) => g.lineage_id === lineage) ?? null : null;
  const setLook = (k: string, patch: { color?: string }) => setFmt({ look: { ...(fmt.look ?? {}), [k]: { ...(fmt.look?.[k] ?? {}), ...patch } } });
  const look: PlotLook = { grid: !!fmt.grid, font: fmt.font ?? 11, fcolor: fmt.fcolor ?? "#1F2328", yscale: fmt.yscale ?? "modal", offset: fmt.offset ?? 0, weight: fmt.weight ?? 1.75, fill: !!fmt.fill, legend: fmt.legend ?? "side" };
  if (lineage && !pop) return <div className="note">{lbl("この集団がありません")}</div>;
  return (
    <div className={`gallery-stack${look.legend === "side" ? " side" : ""}`}>
      <div className="gallery-stack-plot" style={{ width }}>
        <Plot sample={sample} popId={pop?.id ?? null} x={x} y={null} mode={"pseudo" as PlotMode} mfiChannel={mfiChannelOf(true, x, mfi)} cdf={false} smooth={false}
          autoLevel={0.9} overlay={layers.length > 1 ? layers.map((l) => (l.shares ? { ...l, name: `${l.name}  ${l.shares}` } : l)) : null} look={look} tool="select" rev={rev} accent="#0F766E" selectedId={null} readOnly
          onLegend={{
            color: (i, value) => { const l = layers[i]; if (l) setLook(l.key, { color: value }); },
            move: (from, to) => { const keys = layers.map((l) => l.key); const [k] = keys.splice(from, 1); if (k === undefined) return; keys.splice(to, 0, k); setFmt({ order: keys }); },
            menu: () => onFormat(true),
          }}
          gates={shownGates(sample, pop?.id ?? null, x, null)}
          title={`${pop ? pop.name : lbl("すべてのイベント")} - ${xLabel}`} xLabel={xLabel} yLabel={lbl("件数")}
          onSelect={noop} onOpen={noop} onCreate={noop} onCommit={noop} onTiming={noop} onMessage={noop} />
        <div className="gallery-stack-xname">{xLabel}</div>
      </div>
      {format && <PlotFormat it={fmt} hist layers={layers} set={setFmt} onClose={() => onFormat(false)} />}
    </div>
  );
}
const noop = () => undefined;

export function Gallery({ samples, sample, popId, x, y, mode: plotMode, smooth, colorBy, mfi, keywords, params, rev, onSample, onAxis }: {
  keywords: string[];  // the keyword columns of the sample list: saved next to the sample name
  mfi: string | null | undefined;  // the MFI setting of the selected plot (PanelState.mfi)
  mode: string;  // the display type of the selected plot: the tiles are drawn the same way
  colorBy: string | null;  // the parameter the selected plot colours its dots by, if it does
  samples: Sample[];  // the samples of the group (with the selected one)
  sample: Sample; popId: string | null; x: string; y: string | null;  // the selected plot; y null = histogram
  smooth: boolean; params: { value: string; label: string }[]; rev: number;
  onSample(s: Sample): void; onAxis(x: string): void;
}) {
  const [mode, setModeRaw] = useState(() => (stored(MODE_KEY, "sample") === "param" ? "param" : "sample"));
  const [size, setSizeRaw] = useState(() => Number(stored(SIZE_KEY, "128")) || 128);
  const [clook, setClook] = useState(() => `${contourStep()}|${contourBlur()}`);
  useEffect(() => onContourStep(() => setClook(`${contourStep()}|${contourBlur()}`)), []);
  const [mfiKind, setMfiKind] = useState(mfiLabel);
  useEffect(() => onContourStep(() => setMfiKind(mfiLabel())), []);
  const [saving, setSaving] = useState(false);
  const [failedSave, setFailedSave] = useState(false);
  const [flook, setFlook] = useState(featureLook);
  useEffect(() => onFeatureLook(() => setFlook(featureLook())), []);
  const [sharedRaw, setSharedRaw] = useState(() => stored(RANGE_KEY, "own") === "shared");
  const [stackRaw, setStackRaw] = useState(() => stored(STACK_KEY, "off") === "on");
  const [format, setFormat] = useState(false);  // the format window of the stacked histograms
  const setStack = (v: boolean) => { setStackRaw(v); store(STACK_KEY, v ? "on" : "off"); };
  const setShared = (v: boolean) => { setSharedRaw(v); store(RANGE_KEY, v ? "shared" : "own"); };
  const setMode = (m: string) => { setModeRaw(m); store(MODE_KEY, m); };
  const setSize = (n: number) => { setSizeRaw(n); store(SIZE_KEY, String(n)); };
  const lineage = sample.gates.find((g) => g.id === popId)?.lineage_id ?? null;
  const popName = sample.gates.find((g) => g.id === popId)?.name ?? lbl("すべてのイベント");
  // one colour range for all samples: from the lowest 1st percentile to the highest 99th of the tiles
  const feature = !!(colorBy && y), shared = feature && mode === "sample" && sharedRaw;
  const items = samples.map((s) => ({ s, g: lineage ? s.gates.find((o) => o.lineage_id === lineage) ?? null : null })).filter((o) => !lineage || o.g);
  const rangeKey = shared ? `${colorBy}|${rev}|${items.map((o) => `${o.s.id}:${popSignature(o.s, o.g ? o.g.id : null)}`).join(";")}` : "";
  const [range, setRange] = useState<{ key: string; display: number[]; linear: number[] } | null>(null);
  useEffect(() => {
    if (!rangeKey) { setRange(null); return; }
    let stale = false;
    fetch("/api/feature-range", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ channel: colorBy, items: items.map((o) => ({ sid: o.s.id, pop: o.g ? o.g.id : null })) }) })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then((j) => { if (!stale) setRange(j.used ? { key: rangeKey, display: j.display, linear: j.linear } : null); })
      .catch(() => { if (!stale) setRange(null); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rangeKey]);
  const span = !shared ? undefined : range && range.key === rangeKey ? range.display : null;
  const xs = params.filter((o) => o.value !== y);
  const stack = y === null && mode === "sample" && stackRaw;  // histograms of the samples in one figure, one above the other
  const n = mode === "sample" ? samples.length : xs.length;
  /** What the tiles show, as a table: one row per tile, per gate its share of the parent, its count and (if the plot shows one) its MFI. */
  const save = async (format: "csv" | "xlsx") => {
    setSaving(true); setFailedSave(false);
    try {
      const tiles = mode === "sample"
        ? samples.map((s) => { const g = lineage ? s.gates.find((o) => o.lineage_id === lineage) : null; return { s, pop: g ? g.id : null, missing: !!lineage && !g, tx: x, caption: s.name }; })
        : xs.map((o) => ({ s: sample, pop: popId, missing: false, tx: o.value, caption: o.label }));
      const cols: { key: string; name: string }[] = [];  // gates by lineage (by sample) or by parameter and lineage
      const rows = await Promise.all(tiles.map(async (t) => {
        const gates = t.missing ? [] : shownGates(t.s, t.pop, t.tx, y);
        const ch = mfiChannelOf(y === null, t.tx, mfi);
        const values = ch && gates.length ? await fetchMfi(t.s, gates, ch, mfiKind) : {};
        const all = ch && !t.missing ? await fetchPopMfi(t.s, t.pop, ch, mfiKind) : null;
        const n = t.missing ? null : t.pop ? t.s.gates.find((g) => g.id === t.pop)?.count ?? null : t.s.n_events;
        return { t, ch, all, n, cells: gates.map((g) => ({ key: g.lineage_id, name: g.name, pct: g.pct_parent, count: g.count, mfi: values[g.id] ?? null })) };
      }));
      for (const r of rows) for (const c of r.cells) if (!cols.some((o) => o.key === c.key)) cols.push({ key: c.key, name: c.name });
      const anyMfi = rows.find((r) => r.ch);
      // by parameter the MFI channel of a histogram is the tile's own X: the header then says only which statistic
      const mfiHead = !anyMfi ? null : mode === "sample" || y !== null ? mfiTitle(sample, anyMfi.ch!, mfiKind) : MFI_LABELS.find(([k]) => k === mfiKind)?.[2] ?? "MFI";
      const cell = (v: string | number | null | undefined) => { const t = v == null ? "" : String(v); return /[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t; };
      const kws = mode === "sample" ? keywords : [];
      const head = [mode === "sample" ? "Sample" : "Parameter", ...kws, "Population", "Population | Count", ...(mfiHead ? [`Population | ${mfiHead}`] : []), ...cols.flatMap((c) => [`${c.name} | %Parent`, `${c.name} | Count`, ...(mfiHead ? [`${c.name} | ${mfiHead}`] : [])])];
      const lines = [head, ...rows.map((r) => [r.t.caption, ...kws.map((k) => r.t.s.keywords[k] ?? ""), r.t.missing ? "" : popName, r.n, ...(mfiHead ? [r.all] : []), ...cols.flatMap((c) => { const v = r.cells.find((o) => o.key === c.key); return [v?.pct, v?.count, ...(mfiHead ? [v?.mfi] : [])]; })])];
      let blob: Blob;
      if (format === "csv") {
        blob = new Blob(["\ufeff" + lines.map((l) => l.map(cell).join(",")).join("\r\n") + "\r\n"], { type: "text/csv" });  // BOM so Excel opens Japanese names correctly
      } else {
        const r = await fetch("/api/sheet.xlsx", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ columns: head, rows: lines.slice(1).map((l) => l.map((v) => v ?? null)) }) });
        if (!r.ok) throw new Error(r.statusText);
        blob = await r.blob();
      }
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob); a.download = `gallery.${format}`; a.click();
      window.setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    } catch { setFailedSave(true); } finally { setSaving(false); }
  };
  return (
    <div className="gallery">
      <div className="gallery-bar">
        <label className="check"><span>{lbl("並べ方")}</span>
          <select aria-label={lbl("ギャラリーの並べ方")} value={mode} onChange={(e) => setMode(e.target.value)}>
            <option value="sample">{lbl("サンプルごと")}</option>
            <option value="param">{lbl("パラメータごと")}</option>
          </select>
        </label>
        <label className="check"><span>{lbl("大きさ")}</span>
          <select aria-label={lbl("ギャラリーの図の大きさ")} value={size} onChange={(e) => setSize(Number(e.target.value))}><option value={96}>{lbl("小")}</option><option value={128}>{lbl("中")}</option><option value={184}>{lbl("大")}</option></select>
        </label>
        {y === null && mode === "sample" && (
          <label className="check" title={pick("全サンプルのヒストグラムを 1 枚のプロットにまとめます(レイアウトの重ね描きと同じ描き方)。見た目は「書式…」で変えられます。ゲートの線と割合は、選択中のサンプルのものです。保存する表は、並べたときと同じです。", "Puts the histograms of all samples into one plot (drawn as an overlay of the layout is). Change its look with Properties…. The gate lines and shares are those of the selected sample. The saved table is the same as for the tiles.")}>
            <input type="checkbox" checked={stackRaw} onChange={(e) => setStack(e.target.checked)} /><span>{lbl("まとめる")}</span>
          </label>
        )}
        {stack && <button type="button" className="btn" onClick={() => setFormat(true)} title={pick("レイアウトと同じ書式の画面です: Y 軸(Modal / Auto)、ずらして積む量、線の太さ、塗り、格子、軸の文字、凡例の位置、サンプルごとの色・線種・順番。凡例の色の四角をクリックしても色を変えられ、名前を上下にドラッグすると順番が変わります。", "The same format window as in the layout: Y axis (Modal / Auto), offset, line weight, tint, grid, axis text, where the legend stands, and per sample its colour, line style and place. A click on a colour box of the legend changes the colour too, and dragging a name up or down changes the order.")}>{lbl("書式…")}</button>}
        {feature && mode === "sample" && (
          <label className="check"><span>{lbl("色の範囲")}</span>
            <select aria-label={lbl("ギャラリーの色の範囲")} value={sharedRaw ? "shared" : "own"} onChange={(e) => setShared(e.target.value === "shared")}
              title={pick("図ごと: 各図の細胞の 1〜99 パーセンタイル(大きいプロットと同じ)。共通: 各図の 1 パーセンタイルのうち最小から、99 パーセンタイルのうち最大まで。図の間で色を比べられます。", "Per tile: 1st to 99th percentile of the cells of each tile (as in the plot). Shared: from the lowest 1st percentile to the highest 99th percentile of the tiles, so that colours can be compared between tiles.")}>
              <option value="own">{lbl("図ごと")}</option>
              <option value="shared">{lbl("共通")}</option>
            </select>
          </label>
        )}
        <button type="button" className="btn" disabled={saving} onClick={() => void save("csv")}
          title={pick("図に出している数値を表で保存します。1 行が 1 枚の図で、ゲートごとに親に対する割合・イベント数と、プロットで MFI を表示しているときはその MFI が入ります。", "Saves the numbers shown on the tiles as a table: one row per tile, and per gate its share of the parent, its event count and, when the plot shows an MFI, that MFI.")}>{lbl("CSV を保存")}</button>
        <button type="button" className="btn" disabled={saving} onClick={() => void save("xlsx")} title={pick("同じ表を Excel のファイルで保存します。", "Saves the same table as an Excel file.")}>{lbl("Excel を保存")}</button>
        {failedSave && <span className="note" role="alert">{lbl("保存できませんでした")}</span>}
        <span className="note">
          {mode === "sample"
            ? pick(`選択中のプロットと同じ集団(${popName})・同じ軸を、グループの全サンプルで並べます。ゲートの線と、親に対する割合を重ねます。クリックでそのサンプルへ移ります。`,
              `The population (${popName}) and axes of the selected plot, for every sample of the group, with the gates and their share of the parent. Click a tile to go to that sample.`)
            : pick(`${sample.name} の ${popName} について、横軸を各パラメータに変えて並べます。クリックで選択中のプロットの横軸をそのパラメータにします。`,
              `${popName} of ${sample.name} with each parameter on the X axis. Click a tile to put that parameter on the X axis of the selected plot.`)}
          {!feature ? "" : shared
            ? (range && range.key === rangeKey ? pick(` 色の範囲は全図で共通です(${num(range.linear[0])} 〜 ${num(range.linear[1])}、補正後の線形値)。大きいプロットの凡例とは範囲が違います。`, ` One colour range for all tiles (${num(range.linear[0])} to ${num(range.linear[1])}, compensated linear values); it differs from the legend of the plot.`) : pick(" 共通の色の範囲を計算しています…", " Computing the shared colour range…"))
            : pick(" 色分けの範囲は図ごとに決まります(その図の細胞の 1〜99 パーセンタイル)。図の間で色の濃さは比べられません。", " The colour range is set per tile (1st to 99th percentile of its cells): colours cannot be compared between tiles.")}
          {" "}{stack ? lblf("{0} サンプル", n) : lblf("{0} 枚", n)}
        </span>
      </div>
      {stack && <StackPlot mfiKind={mfiKind} samples={samples} sample={sample} lineage={lineage} x={x} xLabel={params.find((o) => o.value === x)?.label ?? x} width={size === 96 ? 300 : size === 128 ? 420 : 560} rev={rev} mfi={mfi} format={format} onFormat={setFormat} />}
      {!stack && <div className="gallery-grid">
        {mode === "sample"
          ? samples.map((s) => {
            const g = lineage ? s.gates.find((o) => o.lineage_id === lineage) : null;
            return <Tile key={s.id} sample={s} popId={g ? g.id : null} missing={!!lineage && !g} x={x} y={y} size={size} smooth={smooth} caption={s.name} current={s.id === sample.id} rev={rev} mode={plotMode} clook={clook} colorBy={colorBy} flook={flook} span={span} mfi={mfi} mfiKind={mfiKind}
              hint={lbl("クリックすると、このサンプルを表示します")} onPick={() => { if (s.id !== sample.id) onSample(s); }} />;
          })
          : xs.map((o) => <Tile key={o.value} sample={sample} popId={popId} missing={false} x={o.value} y={y} size={size} smooth={smooth} caption={o.label} current={o.value === x} rev={rev} mode={plotMode} clook={clook} colorBy={colorBy} flook={flook} span={undefined} mfi={mfi} mfiKind={mfiKind}
            hint={lbl("クリックすると、横軸をこのパラメータにします")} onPick={() => { if (o.value !== x) onAxis(o.value); }} />)}
      </div>}
    </div>
  );
}
