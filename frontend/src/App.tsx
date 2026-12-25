import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { createPortal } from "react-dom";
import { AxisDialog } from "./AxisDialog";
import { CHANNEL_STATS, StatDialog, statLabel, statValue } from "./StatDialog";
import { Help } from "./Help";
import { api, json } from "./api";
import { RunInfo, RUN_NAME, type RunNote } from "./RunInfo";
import { ReportDialog, type ImageFormat } from "./ReportDialog";
import { MethodsDialog } from "./MethodsDialog";
import { HelpDialog } from "./HelpDialog";
import { NByN } from "./NByN";
import { AccountDialog, logout, type Me } from "./Account";
import { CompCheck } from "./CompCheck";
import { CompEditor } from "./CompEditor";
import { CompWizard } from "./CompWizard";
import { Advanced } from "./Advanced";
import { MARK_PALETTES, paletteColor, readCustomPalette, clusterNames } from "./palettes";
import { ReduceDialog, REDUCE_METHODS, type ReduceMethod } from "./ReduceDialog";
import { FilePicker, gatingmlRemarks } from "./FilePicker";
import { ALL_PARAMS, isUnused, offered } from "./params";
import { KeywordEditor } from "./KeywordEditor";
import { ExportDialog } from "./ExportDialog";
import { PlateDialog } from "./PlateDialog";
import { GateCompare } from "./GateCompare";
import { PlotOptionsButton } from "./PlotOptionsButton";
import { Gallery } from "./Gallery";
import { SampleProperties } from "./SampleProperties";
import { droppedFiles } from "./dropfiles";
import { exportH5ad } from "./h5ad";
import { IndexPlate } from "./IndexPlate";
import { SidePanel, openPanelWindow } from "./SidePanel";
import { Layout, layoutChanged, loadLayout, saveLayout, MAP_AXIS, pickAxis } from "./Layout";
import { Plot } from "./Plot";
import { MfiButton, mfiChannelOf } from "./MfiButton";
import { CountDiffDialog, type CountCheck } from "./CountDiffDialog";
import { DownloadDialog } from "./DownloadDialog";
import { StandaloneDialog } from "./StandaloneDialog";
import { KeywordQuick } from "./KeywordQuick";
import { CLUSTER_PARAMS } from "./palettes";
import { ModeButton } from "./ModeButton";
import { ClusterDialog } from "./ClusterDialog";
import { DerivedDialog } from "./DerivedDialog";
import { KineticsDialog } from "./KineticsDialog";
import { CombosDialog } from "./CombosDialog";
import { gatesOn, flipVerts, FEATURE_MAPS, FEATURE_ORDERS, featureLook, onFeatureLook, setFeatureLook, CONTOUR_BLURS, CONTOUR_STEPS, contourBlur, setContourBlur, contourStep, onContourStep, setContourStep, COLORMAPS, colormap, colormapGradient, popSignature } from "./geometry";
import { StatsTable } from "./StatsTable";
import { Unmix } from "./Unmix";
import { GroupDialog } from "./GroupDialog";
import { ALL_SAMPLES, qualityLevel } from "./types";
import type { AppState, Gate, GateKind, OverlayItem, PlotLook, PlotMode, Sample, StatRow, Tool, TransformSpec } from "./types";
import { lang, lbl, lblf, pick, setLang } from "./i18n";

const ACCENT = "#0F766E";
const FREE_PANELS = "cytowb.freePanels";
const MAX_PANELS = 12;
const PANEL_W = 380; // width of a freely placed plot until it is resized
const RAW = "@raw"; // suffix of a detector's uncompensated view
const baseCh = (ch: string) => (ch.endsWith(RAW) ? ch.slice(0, -RAW.length) : ch);
  // cluster-number parameters added by the clustering methods (derive.METHODS)
const LEGEND_BELOW: PlotLook = { legend: "below" }; // main window: every legend (overlay, populations, clusters) stands under the plot, not on the data
const HIST = "__hist__"; // Y selection meaning "histogram of X"
/** Warnings of an opened workspace: data files that are not the ones it was saved with, and matrices in a doubtful detector order. */
const loadWarning = (res: { comp_order?: string[]; data_changed?: string[] }): string => {
  const names = res.data_changed ?? [];
  const changed = !names.length ? "" : pick(
    `データファイルが、保存したときのものと違います(${names.length} サンプル: ${names.slice(0, 3).join(", ")}${names.length > 3 ? " ほか" : ""})。同じ名前の別のファイルに置き換わったか、書き換えられた可能性があります。ゲートなどはそのまま当てていますが、別のデータの上の結果かもしれません。正しいファイルかどうかを確かめてください。`,
    `The data files are not the ones this workspace was saved with (${names.length} samples: ${names.slice(0, 3).join(", ")}${names.length > 3 ? " and more" : ""}). A file may have been replaced by another of the same name, or rewritten. The gates are applied as they are, but the results may be those of other data. Check that these are the right files.`);
  return [changed, orderWarning(res.comp_order)].filter(Boolean).join(" ");
};
/** Warning for a workspace saved before the detectors were stored with the matrix: these samples' matrices look written in another detector order. */
const orderWarning = (names: string[] | undefined): string => (!names?.length ? "" : pick(
  `補正行列の検出器の並びが FCS と合っていない可能性があります(${names.length} サンプル: ${names.slice(0, 3).join(", ")}${names.length > 3 ? " ほか" : ""})。このファイルは検出器の並びを保存していない古い形式で、FlowJo から取り込んだ行列などは、検出器が入れ替わって読まれます(例: PE と PE-Cy7)。補正行列の画面で確かめるか、FlowJo のワークスペースを取り込み直してください。行列は保存されていたとおりに使っています。`,
  `The compensation matrix may be in another detector order than the FCS file (${names.length} samples: ${names.slice(0, 3).join(", ")}${names.length > 3 ? " and more" : ""}). This file is in an older format that did not store the order of the detectors, so a matrix imported from FlowJo, for one, is read with detectors exchanged (e.g. PE and PE-Cy7). Check it in the compensation matrix window, or import the FlowJo workspace again. The matrix is used as it was saved.`));
const KIND_LABEL: Record<GateKind, string> = { rect: "矩形", polygon: "ポリゴン", ellipse: "楕円", range: "範囲", quad: "四分割", bool: "ブール", bisect: "二分割", curly: "カーリー四分割" };
const OVERLAY_COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#8A9199"];
const OP_LABEL = { and: "AND", or: "OR", not: "NOT" } as const;
/** No tool chosen: the plot moves and reshapes the gates that are there. A tool is left by pressing it again or with Esc. */
const IDLE_HINT = "ゲートをドラッグで移動、ハンドルで変形、ダブルクリックで中へ";
const TOOLS: [Tool, string, string][] = [
  ["rect", "矩形", "ドラッグで矩形を描く"],
  ["polygon", "ポリゴン", "クリックで頂点を追加、ダブルクリックか始点クリックで確定、Esc で取消"],
  ["pencil", "フリーハンド", "ドラッグでなぞった形のポリゴンを作る"],
  ["auto", "オート", "集団の中心付近をクリックすると、密度の等高線に沿ったポリゴンを作る"],
  ["ellipse", "楕円", "ドラッグで楕円を描く。描いた後にハンドルで回転と変形"],
  ["quad", "四分割", "クリックした位置で 4 つの集団に分ける。腕はまっすぐで直交したまま。動かせるのは交点だけ"],
  ["spider", "スパイダー", "クリックした位置で 4 つの集団に分ける。選ぶと腕の端にハンドルが出て、腕を 1 本ずつ傾けられる"],
  ["curly", "カーリー四分割", "クリックした位置で 4 つの集団に分ける。右と上への境界が曲線になる。両方の軸が蛍光のときに使える。動かせるのは交点だけ"],
  ["range", "範囲", "ヒストグラム上を左右にドラッグして範囲を指定"],
  ["bisect", "二分割", "ヒストグラム上をクリックした位置で、陰性と陽性の 2 集団に分ける"],
];
/** Toolbar icons of the gate tools that draw a shape (20 x 20, drawn in the text colour). Tools without one show their name. */
const TOOL_ICON: Partial<Record<Tool, JSX.Element>> = {
  rect: <rect x="3" y="5" width="14" height="10" />,
  polygon: <polygon points="4,8 11,3 17,8 14,16 6,15" />,
  pencil: <path d="M4 12c-1-4 2-8 6-8 3 0 6 1 6 4 0 2-3 2-3 4 0 3 2 3 0 4-3 2-8 0-9-4z" strokeDasharray="2.2 1.8" />,
  ellipse: <ellipse cx="10" cy="10" rx="7.5" ry="4.5" transform="rotate(-25 10 10)" />,
  quad: <><rect x="3" y="3" width="14" height="14" strokeOpacity="0.35" /><path d="M10 2v16M2 10h16" /></>,
  spider: <><path d="M9 10 17 7.5M9 10 11 2.5M9 10 2.5 12M9 10 8 17.5" /><rect x="15.6" y="6.1" width="2.8" height="2.8" fill="currentColor" stroke="none" /><rect x="9.6" y="1.1" width="2.8" height="2.8" fill="currentColor" stroke="none" /></>,
  curly: <path d="M2.5 11H8M8 17.5V11M8 11c4 0 7-1 9.5-4M8 11c0-4 1-6.5 4-8.5" />,
  range: <path d="M4 6v8M16 6v8M4 10h12" />,
  bisect: <><path d="M3 15c3 0 3-8 5-8s2 8 4 8 2-5 3-5 1 5 2 5" strokeOpacity="0.45" /><path d="M10 3v14" /></>,
};
// English counts: "1 sample", "2 samples" (Japanese has no plural)
const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`;
// FlowJo 11 (.flowjo) keeps the event count of every gate: how the imported gates compare with them
const countsNote = (c?: { checked: number; equal: number; differ: { sample: string; gate: string; flowjo: number; here: number }[] }, source?: string) => {
  if (!c || !c.checked) return "";
  const app = source === "diva" ? "FACSDiva" : "FlowJo";
  if (!c.differ.length) return pick(`。${app} が保存していた件数と照合: ${c.checked} 個のゲートすべてが一致`, `. Checked against the counts saved by ${app}: all ${c.checked} gates match`);
  const w = c.differ[0];
  const pct = (100 * Math.abs(w.here - w.flowjo) / Math.max(w.flowjo, 1)).toFixed(1);
  const gn = w.gate.length > 30 ? w.gate.slice(0, 30) + "…" : w.gate;
  return pick(`。${app} が保存していた件数と照合: ${c.checked} 個中 ${c.equal} 個が一致。差が最も大きいのは ${w.sample} の「${gn}」(${app} ${w.flowjo} 個 / ここ ${w.here} 個、${pct}%)。`,
    `. Checked against the counts saved by ${app}: ${c.equal} of ${c.checked} gates match. The largest difference is "${gn}" in ${w.sample} (${app} ${w.flowjo} / here ${w.here}, ${pct}%). `)
    + (source === "diva" ? pick("FACSDiva の XML の形式は公開されていないので、少数の差が出ることがあります(CytoML の読み方に合わせています)", "The FACSDiva XML format is not published, so small differences can occur (it is read the way CytoML reads it)")
      : pick("FlowJo 11 は多角形・楕円・傾いた四分割を表示の升目に丸めて数えるため、差が出ます(IrisFlow はイベントの正確な位置で判定します)", "FlowJo 11 rounds polygons, ellipses and tilted quadrants to the cells of the plot when it counts, so differences occur (IrisFlow tests the exact position of an event)"));
};
// what the import of a Gating-ML document did besides adding the gates, as sentences for the notice
const gatingmlImportRemarks = (res: { approximated?: number; axes?: string[]; compensation?: string | null; replaced?: number }): string => {
  const out: string[] = [];
  if (res.replaced) out.push(pick(`うち ${res.replaced} 個は、同じ名前のゲートを置き換えました。`, `${res.replaced} of them replaced ${res.replaced === 1 ? "the gate" : "gates"} of the same name. `));
  if (res.axes?.length) out.push(pick(`文書の変換に合わせて ${res.axes.join("、")} の軸を変えました。`, `The ${res.axes.length === 1 ? "axis" : "axes"} of ${res.axes.join(", ")} ${res.axes.length === 1 ? "was" : "were"} set to the transformation of the document. `));
  if (res.compensation) out.push(pick(`このサンプルの補正行列を、文書が指定する行列(${res.compensation})に変えました。`, `The compensation matrix of this sample was set to the one the document specifies (${res.compensation}). `));
  if (res.approximated) out.push(pick(`${res.approximated} 個は、ここの軸に合わない形のため、辺を細かく分けた多角形として取り込みました。`, `${res.approximated} ${res.approximated === 1 ? "gate does" : "gates do"} not fit the axes here and ${res.approximated === 1 ? "was" : "were"} taken as ${res.approximated === 1 ? "a polygon" : "polygons"} with finely divided edges. `));
  return out.join("");
};
const wsName = (source?: string) => (source === "diva" ? pick("FACSDiva の実験", "FACSDiva experiment") : pick("FlowJo のワークスペース", "FlowJo workspace"));
const EXPORT_NOTE = pick("FCS は元ファイルと同じ値(補正前)で、補正行列を引き継ぎます。CSV は線形値(補正を掛けていればその値)です", "FCS keeps the values of the original file (uncompensated) and carries the compensation matrix over. CSV holds linear values (compensated values when compensation is applied)");
const winOf = (e: { currentTarget: EventTarget }) => (e.currentTarget as HTMLElement).ownerDocument?.defaultView ?? window;
type MenuItem = { label: string; run?: () => void; href?: string; danger?: boolean; disabled?: boolean; title?: string; bar?: string; sub?: MenuItem[] };  // sub: a second level, opened by hover or click
const GATE_COLORS = ["#0072B2", "#E69F00", "#009E73", "#56B4E9", "#D55E00", "#CC79A7", "#8A9199", "#5B4B8A", "#1F2328"]; // the palette new gates cycle through (engine.PALETTE) + black
interface PanelState { id: number; popId: string | null; x: string; y: string; mode: PlotMode; under?: PlotMode; color?: string; cluster?: string; mfi?: string; overlayOn: boolean; cdf: boolean; smooth: boolean; mapSmooth?: boolean; fx?: number; fy?: number; fw?: number; sid?: string } // sid: the sample this plot shows when plots are placed freely (otherwise all follow the current sample) // fx, fy, fw: place and width when the plots are placed freely
/** What a 2-D plot is drawn as: "colour by population" may sit on another display (`under`); colouring by clusters is always on grey dots. */
const isMap = (p: { x: string; y: string }) => MAP_AXIS.test(p.x) && MAP_AXIS.test(p.y);
/** Smoothing of pseudo-colour and density. On a map the events are sparse (mostly one per pixel), so smoothing is on until the user turns it off there. */
// a cluster-number parameter (not the SOM node)
const isClusterParam = (s: Sample, n: string) => !n.endsWith("_node") && (CLUSTER_PARAMS.includes(n) || runsOf(s).some((r) => !!r.k && r.parameters[0] === n));
const smoothOf = (p: PanelState): boolean => (isMap(p) ? p.mapSmooth ?? true : p.smooth);
const drawn = (p: PanelState): PlotMode => (p.mode === "pop" && p.under && p.under !== "dot" && !p.cluster ? p.under : p.mode);
const fmt = (n: number) => n.toLocaleString("en-US");
const pct = (v: number | null) => (v === null ? "–" : `${v.toFixed(1)}%`);
const chLabel = (c: { name: string; label: string }) => (c.label ? `${c.label} : ${c.name}` : c.name);
const num = (v: number | null) => {
  if (v === null) return "–";
  const a = Math.abs(v);
  return a >= 1000 ? Math.round(v).toLocaleString("en-US") : a >= 10 ? v.toFixed(1) : v.toFixed(2);
};

/** The small triangle that folds a group, a sample's gates or a gate's sub-populations (as in FlowJo). */
function Twisty({ open, onToggle, label, hidden }: { open: boolean; onToggle(): void; label: string; hidden?: boolean }) {
  if (hidden) return <span className="twisty none" />;
  return <button type="button" className="twisty" aria-label={pick(`${label} を${open ? lbl("たたむ") : lbl("開く")}`, `${open ? lbl("たたむ") : lbl("開く")} ${label}`)} aria-expanded={open} title={open ? lbl("たたむ") : lbl("開く")}
    onClick={(e) => { e.stopPropagation(); onToggle(); }} onDoubleClick={(e) => e.stopPropagation()}>{open ? "▼" : "▶"}</button>;
}

// An analysis kept with the sample (keyword CYTOWB_RUNS, written by the server): what was computed on which population.
function runsOf(s: Sample): RunNote[] {
  try {
    const have = new Set(s.channels.map((c) => c.name));
    return (JSON.parse(s.keywords.CYTOWB_RUNS ?? "[]") as RunNote[]).filter((r) => Array.isArray(r.parameters) && r.parameters.every((n) => have.has(n)));
  } catch { return []; }
}
/** The results the tree lists: the recorded ones, and a stand-in for every cluster parameter that has populations made from it
 *  under some population but no record of its own (the file came with the parameter, or the record was written by an older
 *  version). Without the stand-in those populations would sit among the hand-drawn gates, after all of them. */
function treeRuns(s: Sample): RunNote[] {
  const runs = runsOf(s), ids = new Set(s.gates.map((g) => g.id));
  const known = new Set(runs.filter((r) => r.k).flatMap((r) => r.parameters.map((n) => `${r.gate_id && ids.has(r.gate_id) ? r.gate_id : ""}|${n}`)));
  const loose = new Map<string, RunNote>();
  for (const g of s.gates) {
    if (g.kind !== "range" || !g.x_channel || !CLUSTER_PARAMS.includes(g.x_channel)) continue;
    const key = `${g.parent_id ?? ""}|${g.x_channel}`;
    if (known.has(key) || loose.has(key)) continue;
    const parent = s.gates.find((o) => o.id === g.parent_id);
    loose.set(key, { method: g.x_channel.toLowerCase(), gate_id: g.parent_id, population: parent?.name ?? null, parameters: [g.x_channel], n: parent?.count ?? s.n_events, k: 1, loose: true });
  }
  return [...runs, ...loose.values()];
}
/** The populations made from the clusters of a result ("clusters as populations"): the range gates on its cluster number under the
 *  population it was computed on, and the Boolean gates that only combine those. The tree lists them below the result, not among the hand-drawn gates. */
function clusterGates(s: Sample, r: RunNote): Gate[] {
  if (!r.k) return [];
  const ids = new Set(s.gates.map((g) => g.id)), at = r.gate_id && ids.has(r.gate_id) ? r.gate_id : null;
  const own = s.gates.filter((g) => g.parent_id === at && g.kind === "range" && !!g.x_channel && r.parameters.includes(g.x_channel));
  own.sort((a, b) => (a.x_channel === b.x_channel ? (a.vertices[0]?.[0] ?? 0) - (b.vertices[0]?.[0] ?? 0) : 0));  // by cluster number, whatever the order they were made in
  const set = new Set(own.map((g) => g.id));
  return [...own, ...s.gates.filter((g) => g.parent_id === at && g.kind === "bool" && g.operands.length > 0 && g.operands.every((o) => set.has(o)))];
}
// FlowJo shows a derived parameter (UMAP, FlowSOM, ...) as a node below the population it was computed on
function RunRows(p: { sample: Sample; gateId: string | null; depth: number; onRun(r: RunNote): void; onRunMenu(e: React.MouseEvent, r: RunNote): void; folded: Record<string, boolean>; onFold(key: string, open: boolean): void; below(r: RunNote): React.ReactNode }) {
  const ids = new Set(p.sample.gates.map((g) => g.id));
  const runs = treeRuns(p.sample).filter((r) => (r.gate_id && ids.has(r.gate_id) ? r.gate_id : null) === p.gateId);
  return (
    <>
      {runs.map((r) => { const made = clusterGates(p.sample, r).length > 0, fkey = `r:${p.sample.id}:${r.parameters.join("|")}`, open = !p.folded[fkey]; return (
        <div key={r.parameters.join("|")}>
        <div role="button" tabIndex={0} className={`row run-node${r.kept ? " kept" : ""}`} data-run={`${p.sample.id}:${r.method}`} style={{ paddingLeft: (made ? 22 : 38) + p.depth * 14 }}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); p.onRun(r); } }}
          title={pick(`${RUN_NAME[r.method] ?? r.method}: ${r.population ?? "全イベント"} の ${r.n.toLocaleString()} イベントで計算${r.applied ? "(保存したマップを当てはめた結果)" : ""}。パラメータ ${r.parameters.join(", ")}${r.created ? `\n${r.created.replace("T", " ")}` : ""}\nクリック: プロットで開く。右クリック: 解析条件、名前を付けて残す、高度な解析の結果を開く`,
            `${RUN_NAME[r.method] ?? r.method}: computed on the ${r.n.toLocaleString()} events of ${r.population ?? "all events"}${r.applied ? " (a saved map applied)" : ""}. Parameters ${r.parameters.join(", ")}${r.created ? `\n${r.created.replace("T", " ")}` : ""}\nClick: open in the plot. Right-click: conditions, keep under a name, open the results in the advanced analysis`)}
          onClick={(e) => { e.stopPropagation(); p.onRun(r); }} onContextMenu={(e) => { e.preventDefault(); e.stopPropagation(); p.onRunMenu(e, r); }}>
          {made && <Twisty open={open} hidden={false} label={RUN_NAME[r.method] ?? r.method} onToggle={() => p.onFold(fkey, !open)} />}
          <span className="run-mark" aria-hidden="true">{r.k ? "▦" : "◍"}</span>
          <span className="grow">{r.label ? `${r.label}: ` : ""}{RUN_NAME[r.method] ?? r.method}{r.loose ? pick(" · クラスタ", " · clusters") : r.k ? pick(` · ${r.k} クラスタ`, ` · ${r.k} clusters`) : ""}{r.applied ? pick("(マップ)", " (map)") : ""}</span>
          <span className="num count">{fmt(r.n)}</span>
        </div>
        {made && open && p.below(r)}
        </div>
      ); })}
    </>
  );
}

function GateRows(p: { flash?: string | null; sample: Sample; parent: string | null; depth: number; selId: string | null; popId: string | null; multi: string[]; groupColor: string | null;
  onStatMenu(e: React.MouseEvent, g: Gate, index: number): void; onRun(r: RunNote): void; onRunMenu(e: React.MouseEvent, r: RunNote): void;
  onClick(g: Gate, e: React.MouseEvent): void; onOpen(g: Gate): void; onMenu(e: React.MouseEvent, g: Gate): void; folded: Record<string, boolean>; onFold(key: string, open: boolean): void;
  of?: RunNote /* list only the populations made from this result's clusters */ }) {
  const runs = treeRuns(p.sample);
  const fromRuns = new Set(runs.flatMap((r) => clusterGates(p.sample, r).map((g) => g.id)));
  const kids = p.of ? clusterGates(p.sample, p.of) : p.sample.gates.filter((g) => g.parent_id === p.parent && !fromRuns.has(g.id));
  const below = (r: RunNote) => <GateRows {...p} of={r} parent={r.gate_id ?? null} depth={p.depth + 2} />;
  const ran = new Set(runs.map((r) => r.gate_id));
  return (
    <>
      {p.parent === null && !p.of && <RunRows sample={p.sample} gateId={null} depth={-1} onRun={p.onRun} onRunMenu={p.onRunMenu} folded={p.folded} onFold={p.onFold} below={(r) => <GateRows {...p} of={r} parent={null} depth={1} />} />}
      {kids.map((g) => { const hasKids = p.sample.gates.some((o) => o.parent_id === g.id) || g.stat_values.length > 0 || ran.has(g.id); const open = !p.folded[`n:${g.id}`]; return (
        <div key={g.id}>
          <div role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); (e.currentTarget as HTMLElement).click(); } }} data-row={`g:${p.sample.id}:${g.id}`} className={`row${g.id === p.selId ? " selected" : ""}${g.id === p.popId ? " open" : ""}${p.multi.includes(`g:${p.sample.id}:${g.id}`) ? " multi" : ""}${p.flash === `g:${p.sample.id}:${g.id}` ? " flash" : ""}`}
            style={{ paddingLeft: 22 + p.depth * 14 }} onClick={(e) => p.onClick(g, e)} onDoubleClick={() => p.onOpen(g)}
            onContextMenu={(e) => p.onMenu(e, g)} draggable
            onDragStart={(e) => { e.dataTransfer.setData("text/plain", g.name); e.dataTransfer.setData("application/x-cytowb", JSON.stringify({ kind: "gates", sid: p.sample.id })); e.dataTransfer.setData("application/x-irisflow-pop", JSON.stringify({ sid: p.sample.id, lineage: g.lineage_id })); e.dataTransfer.effectAllowed = "copy"; }}>
            <Twisty open={open} hidden={!hasKids} label={g.name} onToggle={() => p.onFold(`n:${g.id}`, !open)} />
            <span className="dot" style={{ background: g.color }} />
            {/* FlowJo: a group-owned gate is written in the group's colour; one changed on this sample alone turns black.
                All Samples has no colour, so a gate shared there is bold in the text colour. No badge repeats this;
                only the gate taken out of its group is marked, since black alone also means "a gate of this sample only". */}
            <span className="grow" style={g.linked > 0 && !g.detached ? { color: p.groupColor ?? undefined, fontWeight: 600 } : undefined}
              title={g.detached ? pick("このサンプルだけの形(グループのゲートと別)", "Shape for this sample only (different from the group's gate)") : g.linked > 0 ? pick("ほかのサンプルにも同じゲートがあります", "The same gate exists in other samples") : undefined}>{g.name}</span>
            {g.detached && <span className="link off" title={pick("グループのゲートから切り離して、このサンプルだけ形を変えたゲートです。ゲートを選んで「グループのゲートに戻す」で元に戻せます", "This gate was taken out of the group's gate and reshaped on this sample alone. Select it and use \"Back to the group's gate\" to undo that")}>{lbl("個別")}</span>}
            <span className="num pct">{pct(g.pct_parent)}</span>
            <span className="num count">{fmt(g.count)}</span>
          </div>
          {open && g.stat_values.map((v, i) => (
            // FlowJo: a statistic node is black while it is this sample's own, and takes the group's colour once the group has it
            <div key={`${v.stat}-${v.channel}-${v.of ?? ""}`} className="row stat-node" style={{ paddingLeft: 52 + p.depth * 14 }}
              title={pick("右クリック: グループへコピー、削除", "Right-click: copy to group, delete")} onContextMenu={(e) => p.onStatMenu(e, g, i)}>
              <span className="grow" style={(v.shared ?? 0) > 0 && p.groupColor ? { color: p.groupColor, fontWeight: 600 } : undefined}>Σ {statLabel(v)}</span>
              <span className="num">{statValue(v, num)}</span>
              <span className="count" />
            </div>
          ))}
          {open && <RunRows sample={p.sample} gateId={g.id} depth={p.depth} onRun={p.onRun} onRunMenu={p.onRunMenu} folded={p.folded} onFold={p.onFold} below={below} />}
          {open && <GateRows flash={p.flash} {...p} of={undefined} parent={g.id} depth={p.depth + 1} />}
        </div>
      ); })}
    </>
  );
}

export function App({ me }: { me?: Me }) {
  const [showAccount, setShowAccount] = useState(!!me?.must_change); // a temporary password has to be replaced first
  const [flook, setFlook] = useState(featureLook);
  useEffect(() => onFeatureLook(() => setFlook(featureLook())), []);
  const [cstep, setCstep] = useState(contourStep);
  const [cblur, setCblur] = useState(contourBlur);
  useEffect(() => onContourStep(() => { setCstep(contourStep()); setCblur(contourBlur()); }), []);
  const [app, setApp] = useState<AppState | null>(null);
  const [sid, setSid] = useState<string | null>(null);
  // Plot panels. One is active: the inspector, the toolbar and the tree act on it.
  const [backgate, setBackgateRaw] = useState<string[]>(() => { try { const v = JSON.parse(localStorage.getItem("irisflow.backgate") ?? "[]"); return Array.isArray(v) ? v.filter((o) => typeof o === "string") : []; } catch { return []; } });
  // palette of the populations coloured on the plots ("colour by population"), and the user's own colours
  const [markPalette, setMarkPaletteRaw] = useState<string>(() => { try { const v = localStorage.getItem("irisflow.markPalette") ?? ""; return v in MARK_PALETTES ? v : "tab20"; } catch { return "tab20"; } });
  const setMarkPalette = (v: string) => { setMarkPaletteRaw(v); try { localStorage.setItem("irisflow.markPalette", v); } catch { /* storage unavailable */ } };
  const [customPalette, setCustomPaletteRaw] = useState<string[]>(readCustomPalette);
  const setCustomPalette = (v: string[]) => { setCustomPaletteRaw(v); try { localStorage.setItem("irisflow.customPalette", JSON.stringify(v)); } catch { /* storage unavailable */ } };
  const markColor = (i: number) => paletteColor(i, markPalette, customPalette);
  const setBackgate = (v: string[]) => { setBackgateRaw(v); try { localStorage.setItem("irisflow.backgate", JSON.stringify(v)); } catch { /* storage unavailable */ } };
  const [panels, setPanels] = useState<PanelState[]>([{ id: 1, popId: null, x: "", y: "", mode: "pseudo", overlayOn: false, cdf: false, smooth: false }]);
  const [activeId, setActiveId] = useState(1);
  const cur = panels.find((p) => p.id === activeId) ?? panels[0];
  const updPanel = (id: number, patch: Partial<PanelState>) => setPanels((ps) => ps.map((p) => (p.id === id ? { ...p, ...patch } : p)));
  const { popId, x, y } = cur;
  const setPopId = (v: string | null) => updPanel(cur.id, { popId: v });
  const setX = (v: string) => updPanel(cur.id, { x: v });
  const setY = (v: string) => updPanel(cur.id, { y: v });
  const [selId, setSelId] = useState<string | null>(null);
  // Several rows of the tree picked with Ctrl / Shift (as in FlowJo's workspace): keys "s:<sample>" and "g:<sample>:<gate>".
  // Empty while only one row is in use; the plots keep following the single selection (sid / selId).
  const [multi, setMulti] = useState<string[]>([]);
  const anchor = useRef<string | null>(null);
  const [tool, setTool] = useState<Tool>("select");
  const isHist = y === HIST;
  const toolFits = (t: Tool, hist: boolean) => t === "select" || (hist ? t === "range" || t === "bisect" : t !== "range" && t !== "bisect");
  const toolOk = (t: Tool) => toolFits(t, isHist);
  useEffect(() => { setTool("select"); }, [isHist, activeId]);
  const [rev, setRev] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [picker, setPicker] = useState<"open" | "save" | null>(null);
  const relinking = useRef(false); // the file window is open to choose the folder that holds data files not found (FlowJo: Search for FCS files)
  const [stats, setStats] = useState<StatRow[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  // the comparison of counts of the last workspace import, kept with the notice that reports it
  const [countDiff, setCountDiff] = useState<{ notice: string; counts: CountCheck; source?: string } | null>(null);
  const [showCountDiff, setShowCountDiff] = useState(false);
  const [showTable, setShowTable] = useState(false);
  const [showPlate, setShowPlate] = useState(false);
  // folding of the sample list: "g:<group>" / "n:<gate id>" = true when folded; "s:<sample id>" = true / false when
  // the user opened or folded that sample's gates (not set: the current sample is open, the others folded)
  const [folded, setFolded] = useState<Record<string, boolean>>(() => { try { return JSON.parse(localStorage.getItem("cytowb.folded") ?? "{}") as Record<string, boolean>; } catch { return {}; } });
  // "show in the tree" (from a layout plot): the row is brought into view and lit for a moment; nothing is selected
  const [flash, setFlash] = useState<string | null>(null);
  useEffect(() => {
    if (!flash) return;
    document.querySelector(`[data-row="${flash}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
    const t = window.setTimeout(() => setFlash(null), 2600);
    return () => window.clearTimeout(t);
  }, [flash]);
  const fold = (key: string, value: boolean | null) => setFolded((prev) => {
    const next = { ...prev };
    if (value === null) delete next[key]; else next[key] = value;
    try { localStorage.setItem("cytowb.folded", JSON.stringify(next)); } catch { /* ignore */ }
    return next;
  });
  const foldAll = (open: boolean) => {
    const next: Record<string, boolean> = {};
    for (const smp of app?.samples ?? []) next[`s:${smp.id}`] = open;
    setFolded(next);
    try { localStorage.setItem("cytowb.folded", JSON.stringify(next)); } catch { /* ignore */ }
  };
  const [showComp, setShowComp] = useState(false);
  const cmapNow = useSyncExternalStore(colormap.subscribe, colormap.get);
  const [showWizard, setShowWizard] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [runInfo, setRunInfo] = useState<{ sid: string; run: RunNote } | null>(null);  // the conditions of a result
  const [showDerived, setShowDerived] = useState(false);
  const [showKinetics, setShowKinetics] = useState(false);
  const [showCombos, setShowCombos] = useState(false);
  const [advStart, setAdvStart] = useState<{ sid: string; cluster?: string; x?: string; y?: string } | null>(null);  // open the advanced screen on these results
  const [reduce, setReduce] = useState<{ sid: string; gateId: string | null; method: ReduceMethod } | null>(null);  // FlowJo-style: method first
  const [boolWith, setBoolWith] = useState("");
  const [nameFocus, setNameFocus] = useState<string | null>(null);
  // FlowJo asks for the gate name where the pointer is: a small box at the right click, or where the gate was just drawn
  const [colorAt, setColorAt] = useState<{ sid: string; gid: string; x: number; y: number; win?: Window } | null>(null); // the colour popup of a gate
  const [renameAt, setRenameAt] = useState<{ sid: string; gid: string; x: number; y: number; win?: Window; fresh?: PanelState } | null>(null);  // fresh: the gate was just drawn in that plot
  const lastPointer = useRef<[number, number]>([200, 200]);
  useEffect(() => { const h = (e: PointerEvent) => { lastPointer.current = [e.clientX, e.clientY]; }; window.addEventListener("pointerup", h, true); return () => window.removeEventListener("pointerup", h, true); }, []);
  const [curGroup, setCurGroup] = useState<string>(ALL_SAMPLES); // the group whose samples are listed (FlowJo's group pane)
  const [groupDialog, setGroupDialog] = useState<{ old: string | null } | null>(null); // create (old = null) or modify a group
  const [showKeywords, setShowKeywords] = useState(false);
  const [kwQuick, setKwQuick] = useState<{ sids: string[]; key?: string } | null>(null); // the small keyword dialog of the sample list
  const [showExport, setShowExport] = useState(false);
  const [showWells, setShowWells] = useState(false);
  const [showGateCmp, setShowGateCmp] = useState(false); // samples side by side for the gated populations
  // keywords shown as columns of the sample list (FlowJo: Edit Columns); kept in this browser
  const [kwCols, setKwColsRaw] = useState<string[]>(() => { try { return JSON.parse(localStorage.getItem("irisflow.kwcols") ?? "[]") as string[]; } catch { return []; } });
  // widths of the keyword columns, dragged at the right edge of a column title
  const KW_W = 46;
  const [kwWidths, setKwWidthsRaw] = useState<Record<string, number>>(() => { try { return JSON.parse(localStorage.getItem("irisflow.kwwidths") ?? "{}") as Record<string, number>; } catch { return {}; } });
  const setKwWidth = (k: string, w: number | null) => setKwWidthsRaw((old) => {
    const next = { ...old };
    if (w === null) delete next[k]; else next[k] = Math.max(28, Math.min(400, Math.round(w)));
    try { localStorage.setItem("irisflow.kwwidths", JSON.stringify(next)); } catch { /* ignore */ }
    return next;
  });
  const kwW = (k: string) => kwWidths[k] ?? KW_W;
  const dragKwWidth = (k: string, e: React.PointerEvent) => {
    e.preventDefault(); e.stopPropagation();
    const x0 = e.clientX, w0 = kwW(k);
    const move = (ev: PointerEvent) => setKwWidth(k, w0 + ev.clientX - x0);
    const up = () => { window.removeEventListener("pointermove", move); window.removeEventListener("pointerup", up); };
    window.addEventListener("pointermove", move); window.addEventListener("pointerup", up);
  };
  const setKwCols = (c: string[]) => { setKwColsRaw(c); try { localStorage.setItem("irisflow.kwcols", JSON.stringify(c)); } catch { /* ignore */ } };
  const [propsOf, setPropsOf] = useState<string | null>(null); // sample whose properties window is open
  // the layout editor: a tab beside the graphs, or a window of its own (FlowJo: the Layout Editor next to the workspace)
  const [view, setView] = useState<"graph" | "layout">("graph");
  const [layoutWin, setLayoutWin] = useState<Window | null>(null);
  const openLayout = () => { if (layoutWin && !layoutWin.closed) layoutWin.focus(); else setView("layout"); };
  const detachLayout = async (tab = false) => { const w = await openPanelWindow("layout", lbl("レイアウト"), 1240, 860, tab); if (w) { setLayoutWin(w); setView("graph"); } };
  const attachLayout = () => { const w = layoutWin; setLayoutWin(null); setView("layout"); w?.close(); };
  useEffect(() => {
    if (!layoutWin) return;
    // closing the detached window brings the layout back as a tab; leaving the main window closes it
    const back = () => setLayoutWin(null), closeChild = () => layoutWin.close();
    layoutWin.addEventListener("pagehide", back);
    window.addEventListener("pagehide", closeChild);
    const timer = window.setInterval(() => { if (layoutWin.closed) back(); }, 700);
    return () => { layoutWin.removeEventListener("pagehide", back); window.removeEventListener("pagehide", closeChild); window.clearInterval(timer); };
  }, [layoutWin]);
  const layoutTab = view === "layout" && !layoutWin;
  const layoutTabRef = useRef(false); // read by the key handler: Delete and the arrow keys belong to the layout while it is shown
  layoutTabRef.current = layoutTab;
  const [showUnmix, setShowUnmix] = useState(false);
  const [showCheck, setShowCheck] = useState(false);
  const [showReport, setShowReport] = useState(false);
  const [showMethods, setShowMethods] = useState(false);
  const [showHelp, setShowHelp] = useState(false);
  const [showNByN, setShowNByN] = useState(false);
  // the workspaces last opened or saved, newest first (kept in this browser)
  const [recent, setRecent] = useState<string[]>(() => { try { const v = JSON.parse(localStorage.getItem("irisflow.recent") ?? "[]"); return Array.isArray(v) ? v.filter((o) => typeof o === "string").slice(0, 8) : []; } catch { return []; } });
  const noteRecent = (path: string, gone = false) => setRecent((was) => {
    const next = [...(gone ? [] : [path]), ...was.filter((o) => o !== path)].slice(0, 8);
    try { localStorage.setItem("irisflow.recent", JSON.stringify(next)); } catch { /* storage unavailable */ }
    return next;
  });
  const panelRenderers = useRef(new Map<number, () => Promise<HTMLCanvasElement | null>>()); // the image of every plot on the screen
  const [autoLevel, setAutoLevel] = useState(0.9);
  const [menu, setMenu] = useState<{ x: number; y: number; items: MenuItem[]; win?: Window; from?: string } | null>(null);
  const [subOpen, setSubOpen] = useState<string | null>(null);  // second level of the menu opened by a click (hover opens it too)
  useEffect(() => { if (!menu) setSubOpen(null); }, [menu]);
  const [dropGroup, setDropGroup] = useState<string | null>(null);
  const [dropBefore, setDropBefore] = useState<string | null>(null); // sample row a dragged sample would be placed above
  const dragKind = useRef<"sample" | null>(null); // what is being dragged from the list (the data itself cannot be read before the drop)
  const [nodeStat, setNodeStat] = useState("median");
  const [nodeCh, setNodeCh] = useState("");
  const [timing, setTiming] = useState({ grid: 0, commit: 0, frame: 0 });
  const frameMax = useRef(0);

  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));
  const [qcRun, setQcRun] = useState(false);
  // FlowJo's "Check Sample Quality": the quality check on every sample of the group that is shown, one after another
  const checkAllQuality = async () => {
    const todo = listed.slice();
    if (!todo.length || qcRun) return;
    setQcRun(true); setError(null);
    const count = [0, 0, 0, 0], failed: string[] = [];
    let reason = "";
    for (let i = 0; i < todo.length; i++) {
      setNotice(pick(`サンプルの品質を確認しています ${i + 1} / ${todo.length}: ${todo[i].name}`, `Checking sample quality ${i + 1} / ${todo.length}: ${todo[i].name}`));
      try {
        const next = await api.checkQuality(todo[i].id);
        putSample(next);
        const lv = qualityLevel(next.quality);
        if (lv) count[[lbl("良好"), lbl("おおむね良好"), lbl("注意"), lbl("不良")].indexOf(lv.label)] += 1; // qualityLevel() gives the label in the language of the screen
      } catch (e) {
        failed.push(todo[i].name); reason = e instanceof Error ? e.message : String(e);
        if (i === 0) break; // nothing works (no R or no PeacoQC): do not repeat the same error for every sample
      }
    }
    setQcRun(false);
    if (failed.length) setError(pick(`品質を確認できませんでした(${failed.slice(0, 4).join(" / ")}${failed.length > 4 ? ` ほか ${failed.length - 4} 件` : ""}): ${reason}`,
      `Could not check the quality (${failed.slice(0, 4).join(" / ")}${failed.length > 4 ? ` and ${failed.length - 4} more` : ""}): ${reason}`));
    const done = count[0] + count[1] + count[2] + count[3];
    setNotice(done ? pick(`${done} サンプルの品質を確認しました(良好 ${count[0]}・おおむね良好 ${count[1]}・注意 ${count[2]}・不良 ${count[3]})。丸の色で示しています。丸をダブルクリックすると内訳を見られます`,
      `Checked the quality of ${done} samples (${lbl("良好")} ${count[0]}, ${lbl("おおむね良好")} ${count[1]}, ${lbl("注意")} ${count[2]}, ${lbl("不良")} ${count[3]}). The colour of the circle shows the result; double-click the circle to see the breakdown`) : null);
  };

  useEffect(() => { api.state().then(setApp).catch(fail); }, []);

  const sample = useMemo(() => app?.samples.find((s) => s.id === sid) ?? null, [app, sid]);
  // Free placement of the plot panels (like FlowJo's separate graph windows): each plot keeps its own sample.
  const [allParams, setAllParams] = useState(() => { try { return localStorage.getItem(ALL_PARAMS) === "1"; } catch { return false; } });
  const [freePanels, setFreePanels] = useState(() => { try { return localStorage.getItem(FREE_PANELS) === "1"; } catch { return false; } });
  const sampleOfPanel = (p: PanelState): Sample | null => (freePanels && p.sid ? app?.samples.find((s) => s.id === p.sid) : null) ?? sample;
  // left list: the samples of the group selected in the group pane ("All Samples": every sample)
  const inGroup = (s: Sample, g: string) => g === ALL_SAMPLES || s.groups.includes(g);
  const listed = useMemo(() => (app ? app.samples.filter((s) => curGroup === ALL_SAMPLES || s.groups.includes(curGroup)) : []), [app, curGroup]);
  // search box of the sample tree: the rows of the samples whose name or keyword values contain every word typed.
  // Only what the tree shows changes; the group and everything done "for the group" keep all its samples.
  const [sampleQuery, setSampleQuery] = useState("");
  const [searching, setSearching] = useState(false);  // the title of the list is the search field (the magnifier, or Ctrl+F)
  const shownSamples = useMemo(() => {
    const words = sampleQuery.toLowerCase().split(/\s+/).filter(Boolean);
    if (!words.length) return listed;
    return listed.filter((s) => {
      const text = [s.name, ...Object.entries(s.keywords).filter(([k]) => !k.startsWith("$") && !k.startsWith("CYTOWB_")).map(([, v]) => v)].join("\n").toLowerCase();
      return words.every((w) => text.includes(w));
    });
  }, [listed, sampleQuery]);
  useEffect(() => { if (app && curGroup !== ALL_SAMPLES && !app.groups.some((g) => g.name === curGroup)) setCurGroup(ALL_SAMPLES); }, [app, curGroup]);

  // keywords worth sorting by: those whose value differs between samples (per-parameter and bookkeeping ones left out)
  const sortKeywords = useMemo(() => {
    if (!app || app.samples.length < 2) return [];
    const values = new Map<string, Set<string>>();
    for (const t of app.samples) for (const [k, v] of Object.entries(t.keywords)) { if (!values.has(k)) values.set(k, new Set()); values.get(k)!.add(String(v)); }
    return [...values].filter(([k, v]) => v.size > 1 && !/^\$?P\d+|^\$(BEGIN|END|NEXT|TOT$|BTIM|ETIM|DATE)|SPILL|^\$?FLOWRATE|^P\d+/i.test(k)).map(([k]) => k).sort((p, q) => p.localeCompare(q)).slice(0, 60);
  }, [app]);

  // keep a valid active sample / population / axes
  useEffect(() => {
    if (!app) return;
    if (!sample) { setSid(app.samples[0]?.id ?? null); setSelId(null); return; }
    const fixed = panels.map((p) => {
      const ps = sampleOfPanel(p) ?? sample;
      const names = [...ps.channels.map((c) => c.name), ...(ps.compensation?.detectors ?? []).map((d) => d + RAW)];
      const nx = names.includes(p.x) ? p.x : names.includes("FSC-A") ? "FSC-A" : names[0];
      const ny = p.y === HIST || names.includes(p.y) ? p.y : names.includes("SSC-A") ? "SSC-A"
        : names.find((n) => n.startsWith("SSC") && n.endsWith("-A")) ?? names[Math.min(1, names.length - 1)];
      const np = p.popId && !ps.gates.some((g) => g.id === p.popId) ? null : p.popId;
      return nx === p.x && ny === p.y && np === p.popId ? p : { ...p, x: nx, y: ny, popId: np };
    });
    if (fixed.some((p, i) => p !== panels[i])) setPanels(fixed);
    if (selId && !sample.gates.some((g) => g.id === selId)) setSelId(null);
  }, [app, sample, panels, selId]);

  /** Take a sample as the server now describes it. `redraw` false is for changes to gates: each plot reloads by
   *  itself when the gates that define its population change (popSignature) and otherwise keeps the data it has,
   *  which matters over a slow link, where reloading a plot takes about a megabyte. */
  const putSample = useCallback((s: Sample, redraw = true) => {
    setApp((prev) => (prev ? { ...prev, samples: prev.samples.map((o) => (o.id === s.id ? s : o)) } : prev));
    if (redraw) setRev((r) => r + 1);
  }, []);

  const onTiming = useCallback((t: { grid?: number; frame?: number }) => {
    if (t.frame !== undefined) {
      if (t.frame <= frameMax.current) return;
      frameMax.current = t.frame;
    }
    setTiming((prev) => ({ ...prev, grid: t.grid ?? prev.grid, frame: frameMax.current }));
  }, []);

  // edits to a linked gate change other samples too: reload the whole state after them
  const refresh = async () => { setApp(await api.state()); setRev((r) => r + 1); };
  const isLinked = (gid: string) => {
    const g = sample?.gates.find((o) => o.id === gid);
    // a synchronised group mirrors the edit to every copy, also to copies changed on one sample before (linked = 0)
    if (g && app && (app.synced.includes(ALL_SAMPLES) || sample!.groups.some((n) => app.synced.includes(n)))) return true;
    return !!g && (g.linked > 0 || (g.link_id !== null && sample!.gates.some((o) => o.link_id === g.link_id && o.linked > 0)));
  };
  const patchSelected = async (patch: { name?: string; detached?: boolean; stat_nodes?: { stat: string; channel: string }[] }) => {
    if (!sample || !sel) return;
    try {
      const linked = isLinked(sel.id) || patch.detached !== undefined;
      putSample(await api.patchGate(sample.id, sel.id, patch), false);
      if (linked) setApp(await api.state());
    } catch (e) { fail(e); }
  };
  const applyGroup = async (scope: "group" | "all" = "group") => {
    if (!sample) return;
    try {
      const res = await api.applyGroup(sample.id, scope, scope === "group" ? curGroup : undefined);
      setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
      setRev((r) => r + 1);
      setNotice(res.applied.length
        ? pick(`${res.applied.length} サンプルへ適用しました${res.skipped.length ? `(親の集団かチャネルが無く除外: ${res.skipped.join(", ")})` : ""}`, `Applied to ${res.applied.length} samples${res.skipped.length ? ` (left out, without the parent population or a channel: ${res.skipped.join(", ")})` : ""}`)
        : res.skipped.length ? pick(`チャネルが合わないため適用できませんでした: ${res.skipped.join(", ")}`, `Could not apply: the channels do not match: ${res.skipped.join(", ")}`) : scope === "all" ? pick("ほかのサンプルがありません", "There are no other samples") : pick("同じグループにほかのサンプルがありません", "There are no other samples in the same group"));
    } catch (e) { fail(e); }
  };

  const history = async (dir: "undo" | "redo") => {
    try {
      setApp(await (dir === "undo" ? api.undo() : api.redo()));
      setRev((r) => r + 1);
      setNotice(dir === "undo" ? pick("取り消しました", "Undone") : pick("やり直しました", "Redone"));
    } catch (e) { setNotice(e instanceof Error ? e.message : String(e)); }
  };

  const createGate = async (panel: PanelState, kind: GateKind, verts: number[][]) => {
    if (!sample) return;
    const { x, y, popId } = panel;
    const isHist = y === HIST;
    try {
      // FlowJo suggests a name made from the parameters of the plot ("CD3, CD19 subset"); the prompt below lets it be changed
      const used = new Set(sample.gates.map((g) => g.name));
      const base = `${isHist ? nameOf(x, sample) : `${nameOf(x, sample)}, ${nameOf(y, sample)}`} subset`;
      let n = 1;
      while (used.has(n === 1 ? base : `${base} ${n}`)) n++;
      const s = await api.addGate(sample.id, { name: n === 1 ? base : `${base} ${n}`, kind, x_channel: x, y_channel: isHist ? null : y, vertices_display: verts, parent_id: popId });
      putSample(s, false);
      await afterNewGate(s);
      const made = kind === "quad" || kind === "curly" || kind === "bisect" ? null : s.gates[s.gates.length - 1].id;
      // the spider tool leaves the new crosshair selected, so that the handles at the ends of its arms are there to drag
      setSelId(kind === "quad" && tool === "spider" ? s.gates[s.gates.length - 4]?.id ?? null : made);
      if (made) setRenameAt({ sid: s.id, gid: made, x: lastPointer.current[0] + 8, y: lastPointer.current[1] + 8, fresh: panel }); // FlowJo asks for a name right after drawing, at the gate
      setTool("select");
    } catch (e) { fail(e); }
  };

  const commitGate = async (gid: string, verts: number[][]) => {
    if (!sample) return;
    const t0 = performance.now();
    try {
      const linked = isLinked(gid);
      putSample(await api.patchGate(sample.id, gid, { vertices_display: verts }), false);
      if (linked) setApp(await api.state());
      const dt = performance.now() - t0;
      setTiming((prev) => ({ ...prev, commit: dt }));
    } catch (e) { fail(e); }
  };

  const commitRaw = async (gid: string, vertices: number[][]) => {
    if (!sample) return;
    try {
      const linked = isLinked(gid);
      putSample(await api.patchGate(sample.id, gid, { vertices }), false);
      if (linked) setApp(await api.state());
    } catch (e) { fail(e); }
  };

  const multiGates = () => multi.filter((k) => k.startsWith("g:")).map((k) => { const [, sample_id, gate_id] = k.split(":"); return { sample_id, gate_id }; });
  /** A quad becomes a spider: the same crosshair, now with a point on each arm (where the arm meets the edge of the plot). */
  const toSpider = async (g: Gate) => {
    if (!sample) return;
    const [cx, cy] = g.vertices_display[0];
    try { putSample(await api.patchGate(sample.id, g.id, { vertices_display: [[cx, cy], [0.96, cy], [cx, 0.96], [0.04, cy], [cx, 0.04]] }), false); if (isLinked(g.id)) setApp(await api.state()); } catch (e) { fail(e); }
  };
  const deleteMulti = async () => {
    try {
      const res = await api.deleteGates(multiGates());
      setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
      setMulti([]); setSelId(null); setRev((r) => r + 1);
      setNotice(pick(`${res.deleted} 個のゲートを削除しました(「取り消す」で戻せます)`, `Deleted ${res.deleted} gates (Undo brings them back)`));
    } catch (e) { fail(e); }
  };
  const deleteSelected = useCallback(async () => {
    if (multiGates().length > 1) { await deleteMulti(); return; }
    if (!sample || !selId) return;
    try {
      const linked = isLinked(selId);
      // a quadrant: the whole crosshair goes (deleting one quadrant at a time left the cross on the plot)
      putSample(await api.deleteGate(sample.id, selId, true), false);
      setSelId(null);
      if (linked) setApp(await api.state());
    } catch (e) { fail(e); }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sample, selId, putSample, multi]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA") return;
      const inLayout = layoutTabRef.current;
      if (!inLayout && (e.key === "Delete" || e.key === "Backspace")) void deleteSelected();
      const step = inLayout ? undefined : ({ ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] } as Record<string, number[]>)[e.key];
      if (step) { e.preventDefault(); nudgeRef.current(step[0] * (e.shiftKey ? 10 : 1), step[1] * (e.shiftKey ? 10 : 1)); }
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") { e.preventDefault(); void history(e.shiftKey ? "redo" : "undo"); }
      if (mod && e.key.toLowerCase() === "y") { e.preventDefault(); void history("redo"); }
      if (mod && e.key.toLowerCase() === "f" && !inLayout && !document.querySelector(".modal-back")) { e.preventDefault(); setSearching(true); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deleteSelected]);

  /** Arrow keys: move the selected gate by one screen pixel of its plot (Shift: ten), as in FlowJo. */
  const nudgeRef = useRef<(dx: number, dy: number) => void>(() => undefined);
  nudgeRef.current = (dx, dy) => {
    const g = sample?.gates.find((o) => o.id === selId);
    const area = document.querySelector(".panel.active .plot-area, .panel .plot-area")?.getBoundingClientRect();
    const shown = g && panels.map((p) => gatesFor(p).find((o) => o.id === g.id)).find(Boolean);  // as its plot shows it (mirrored on swapped axes)
    if (!g || g.kind === "bool" || !area || !shown) return;
    const ux = dx / area.width, uy = g.kind === "range" ? 0 : dy / area.height;
    if (ux === 0 && uy === 0) return;
    const moved = shown.vertices_display.map(([vx, vy]) => [vx + ux, vy + uy]);
    void commitGate(g.id, shown.flipped ? flipVerts(g.kind, moved) : moved);
  };

  const setTransformKind = async (channel: string, kind: TransformSpec["kind"]) => {
    if (!app) return;
    try { setApp(await api.setTransform(channel, { ...app.transforms[channel], kind })); setRev((r) => r + 1); } catch (e) { fail(e); }
  };

  // FlowJo's [T] button beside an axis: the scale of that parameter, and the Customize Axis dialog
  // the folded sections under the plots; which ones are open is remembered in this browser
  const [dockOpen, setDockOpen] = useState<{ gate: boolean; stats: boolean; gallery: boolean }>(() => {
    try { return { gate: false, stats: false, gallery: false, ...JSON.parse(localStorage.getItem("irisflow.dock") ?? "{}") }; } catch { return { gate: false, stats: false, gallery: false }; }
  });
  const setDock = (key: "gate" | "stats" | "gallery", open: boolean) => setDockOpen((d) => {
    const next = { ...d, [key]: open };
    try { localStorage.setItem("irisflow.dock", JSON.stringify(next)); } catch { /* storage unavailable */ }
    return next;
  });
  const [showStat, setShowStat] = useState(false);
  const statMenu = (s: Sample, g: Gate, index: number): MenuItem[] => {
    const v = g.stat_values[index];
    return [
      { label: lblf("この統計量をグループ「{0}」へコピー", curGroup), title: pick("この統計量だけを、グループのほかのサンプルの同じ集団に付けます。ゲートの形は変えません", "Adds only this statistic to the same population in the other samples of the group. The gate shapes are not changed"), run: () => {
        json<AppState & { applied: string[]; skipped: string[] }>(`/api/samples/${s.id}/gates/${g.id}/stat-to-group?index=${index}&scope=group&group=${encodeURIComponent(curGroup)}`, { method: "POST" })
          .then((res) => {
            setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
            setNotice(res.applied.length ? pick(`「${statLabel(v)}」を ${res.applied.length} サンプルへコピーしました${res.skipped.length ? `(集団かパラメータが無く除外: ${res.skipped.join(", ")})` : ""}`,
              `Copied "${statLabel(v)}" to ${res.applied.length} samples${res.skipped.length ? ` (left out, without the population or the parameter: ${res.skipped.join(", ")})` : ""}`)
              : pick("そのグループに、この集団を持つほかのサンプルがありません", "No other sample in that group has this population"));
          }).catch(fail);
      } },
      { label: lbl("この統計量を削除"), danger: true, run: () => { api.patchGate(s.id, g.id, { stat_nodes: g.stat_nodes.filter((_, j) => j !== index) }).then(() => refresh()).catch(fail); } },
    ];
  };
  const [axisOf, setAxisOf] = useState<{ channel: string; sid: string; popId: string | null } | null>(null);
  const tMenu = (e: React.MouseEvent<HTMLElement>, ch: string, ps: Sample, pop: string | null, from: string) => {
    const channel = baseCh(ch), spec = app?.transforms[channel];
    if (!spec) return;
    const r = e.currentTarget.getBoundingClientRect();
    const kinds: [TransformSpec["kind"], string][] = [["linear", lbl("線形 (Linear)")], ["log", lbl("対数 (Log)")], ["biex", "Biex"], ["logicle", "logicle"], ["asinh", "arcsinh"]];
    setMenu(menu?.from === from ? null : { x: r.left, y: r.bottom + 4, from, items: [
      ...kinds.map(([k, label]) => ({ label: `${k === spec.kind ? "✓" : "　"} ${label}`, run: () => void setTransformKind(channel, k) })),
      { label: lbl("　軸をカスタマイズ… (Customize Axis)"), title: pick("最小・最大、Biex の負側の桁数と幅の基準などを、ヒストグラムを見ながら調整し、複数のパラメータへまとめて適用します", "Adjust the minimum and maximum, the negative decades and the width basis of Biex and so on while looking at the histogram, and apply them to several parameters at once"), run: () => setAxisOf({ channel, sid: ps.id, popId: pop }) },
    ] });
  };
  // a synchronised group: the gate just made was also created on the group's other samples
  const afterNewGate = async (res: { shared: string[]; skipped: string[] }) => {
    if (!res.shared.length && !res.skipped.length) return;
    setApp(await api.state());
    setNotice(pick(`同期中のグループなので、ほか ${res.shared.length} サンプルにも同じゲートを作りました${res.skipped.length ? `。作れなかったサンプル(親の集団かチャネルが無い): ${res.skipped.slice(0, 4).join(" / ")}${res.skipped.length > 4 ? ` ほか ${res.skipped.length - 4} 件` : ""}` : ""}`,
      `The group is synchronised, so the same gate was also made on ${res.shared.length} other samples${res.skipped.length ? `. Samples where it could not be made (no parent population or channel): ${res.skipped.slice(0, 4).join(" / ")}${res.skipped.length > 4 ? ` and ${res.skipped.length - 4} more` : ""}` : ""}`));
  };
  const setSync = async (group: string, on: boolean) => {
    try {
      const res = await api.setSync(group, on);
      setApp(res);
      if (!res.differs) return;
      // the samples of the group have different gating trees: offer to make them the same now
      const inGroup = sample && (group === ALL_SAMPLES || sample.groups.includes(group));
      if (!inGroup) { setNotice(pick(`グループ「${group}」を同期にしました。サンプルごとに gating tree が違っています。揃えるには、このグループのサンプルを選んで「グループへ適用」を押します(揃えなくても、ゲートを動かした時点でそのゲートは揃います)`, `Group "${group}" is now synchronised. Its samples have different gating trees. To make them the same, select a sample of this group and press "Apply to group" (even without that, a gate becomes the same across the group as soon as it is moved)`)); return; }
      if (!window.confirm(pick(`グループ「${group}」のサンプルは gating tree が同じではありません。\n今選んでいるサンプル「${sample.name}」の gating tree に、グループの全サンプルを揃えますか?\n\n「OK」: 揃えます(ほかのサンプルで個別に変えたゲートは置き換わります。「取り消す」で戻せます)\n「キャンセル」: 今は揃えません(ゲートを動かした時点で、そのゲートは揃います)`,
        `The samples of group "${group}" do not have the same gating tree.\nMake all samples of the group match the gating tree of the sample selected now, "${sample.name}"?\n\nOK: make them match (gates changed individually on other samples are replaced; Undo brings them back)\nCancel: not now (a gate becomes the same as soon as it is moved)`))) return;
      const done = await api.applyGroup(sample.id, "group", group);
      setApp(done);
      setNotice(pick(`${done.applied.length} サンプルを「${sample.name}」の gating tree に揃えました${done.skipped.length ? `(チャネルが合わず除外: ${done.skipped.join(", ")})` : ""}`,
        `Made ${done.applied.length} samples match the gating tree of "${sample.name}"${done.skipped.length ? ` (left out, the channels do not match: ${done.skipped.join(", ")})` : ""}`));
    } catch (e) { fail(e); }
  };

  const setCompEnabled = async (enabled: boolean) => {
    if (!sample) return;
    try { putSample(await api.setCompensation(sample.id, { enabled })); } catch (e) { fail(e); }
  };

  // everything in one file: the workspace, the data files and the settings this browser keeps
  const saveBundle = async () => {
    setNotice(pick("まとめて保存するファイルを作っています…(データが大きいと時間がかかります)", "Creating the file that saves everything… (this takes a while with large data)"));
    try {
      const client: Record<string, string> = {};
      try { for (let i = 0; i < localStorage.length; i++) { const k = localStorage.key(i); if (k?.startsWith("cytowb.guided2.")) client[k] = localStorage.getItem(k) ?? ""; } } catch { /* storage unavailable */ }
      const r = await fetch("/api/workspace/bundle", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ client }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail);
      const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "irisflow.irisflow.zip");
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      setNotice(pick(`${name}(${(blob.size / 1e6).toFixed(1)} MB)を保存しました。ワークスペースと、使っているデータのファイルがすべて入っています。「開く / 追加」でこの ZIP を選ぶと再開できます`,
        `Saved ${name} (${(blob.size / 1e6).toFixed(1)} MB). It contains the workspace and all the data files it uses. Choose this ZIP with Open / Add to continue`));
    } catch (e) { setNotice(null); fail(e); }
  };
  // File > Download workspace: the formats of the save window, sent to this computer
  const [showDownload, setShowDownload] = useState(false);
  // files dropped on the plot area: copied to the server, then opened like files chosen in the picker
  const [dropping, setDropping] = useState(false);
  // single-user (local) use: dropped files are copied, files chosen with "open" are read in place
  const [localUploads, setLocalUploads] = useState<string | null>(null);
  // what this installation offers: the standalone versions for download (a server), and whether it stops when no page is open
  const [install, setInstall] = useState<{ version?: string; downloads?: boolean; idle_exit?: boolean }>({});
  const [showStandalone, setShowStandalone] = useState(false);
  useEffect(() => { json<{ version?: string; downloads?: boolean; idle_exit?: boolean }>("/api/capabilities").then(setInstall).catch(() => undefined); }, []);
  useEffect(() => {  // the standalone app started in the background stops once no page has been in touch for a while
    if (!install.idle_exit) return;
    const t = window.setInterval(() => { void fetch("/api/ping").catch(() => undefined); }, 30_000);
    return () => window.clearInterval(t);
  }, [install.idle_exit]);
  useEffect(() => { api.listDir("~").then((l) => setLocalUploads(l.roots ? null : l.upload_dir ?? null)).catch(() => undefined); }, []);
  const onDropFiles = async (dt: DataTransfer) => {
    setDropping(false);
    try {
      const files = await droppedFiles(dt);
      if (!files.length) { setError(pick("FCS・CSV・ワークスペース(.cwb)・ZIP・FlowJo の .wsp / .wspt / .flowjo / .acs のファイルか、それらが入ったフォルダをドロップしてください", "Drop FCS, CSV, workspace (.cwb), ZIP or FlowJo .wsp / .wspt / .flowjo / .acs files, or a folder that contains them")); return; }
      let added = 0; const skipped: string[] = []; let last = ""; let wspNote = ""; let wspHint = ""; let checked: { counts: CountCheck; source?: string } | null = null;
      for (let i = 0; i < files.length; i++) {
        const f = files[i];
        setNotice(pick(`読み込んでいます ${i + 1} / ${files.length}: ${f.name}(${(f.size / 1e6).toFixed(1)} MB)`, `Loading ${i + 1} / ${files.length}: ${f.name} (${(f.size / 1e6).toFixed(1)} MB)`));
        const up = await fetch(`/api/upload?name=${encodeURIComponent(f.name)}`, { method: "PUT", body: f });
        if (!up.ok) throw new Error(`${f.name}: ${(await up.json().catch(() => ({ detail: up.statusText }))).detail}`);
        const path = ((await up.json()) as { path: string }).path;
        const low = f.name.toLowerCase();
        if (low.endsWith(".zip") || low.endsWith(".acs")) {
          const res = await api.openBundle(path);
          try { for (const [k, v] of Object.entries(res.client)) if (k.startsWith("cytowb.guided2.")) localStorage.setItem(k, v); } catch { /* storage unavailable */ }
          setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
          added += res.bundle ? res.samples.length : res.added.length;
          if (loadWarning(res)) wspHint = loadWarning(res);
          skipped.push(...res.skipped.map((o) => o.name));
          last = res.samples[res.samples.length - 1]?.id ?? last;
        } else if (low.endsWith(".wsp") || low.endsWith(".flowjo") || low.endsWith(".xml")) {
          try {
            const res = await api.importWsp(path, low.endsWith(".xml") ? ((await api.state()).samples.find((o) => o.id === (last || sid)) ?? (await api.state()).samples[0])?.id ?? null : null);
            setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
            added += res.opened?.length ?? 0;
            const ng = res.imported.reduce((a, s) => a + s.gates, 0);
            if (res.source === "gatingml") {
              wspNote = pick(`。Gating-ML の文書 ${f.name} から ${res.imported[0].name} に ${ng} 個のゲートを取り込みました。${gatingmlImportRemarks(res)}`, `. Imported ${plural(ng, "gate")} into ${res.imported[0].name} from the Gating-ML document ${f.name}. ${gatingmlImportRemarks(res)}`);
              skipped.push(...res.skipped.slice(0, 3), ...(res.differing ?? []).slice(0, 2));
              continue;
            }
            wspNote = ng ? pick(`。${wsName(res.source)} ${f.name} から ${res.imported.length} サンプルに ${ng} 個のゲートを取り込みました`, `. Imported ${plural(ng, "gate")} into ${plural(res.imported.length, "sample")} from the ${wsName(res.source)} ${f.name}`)
              : pick(`。${wsName(res.source)} ${f.name} にはゲートが 1 つも入っていません(${res.imported.length} サンプルに軸の変換と補正行列だけを取り込みました)`, `. The ${wsName(res.source)} ${f.name} contains no gates (only the axis transforms and compensation matrices were imported into ${plural(res.imported.length, "sample")})`);
            if (res.unmatched.length) wspNote += pick(`。開いていないサンプル ${res.unmatched.length} 件は飛ばしました`, `. ${plural(res.unmatched.length, "sample")} of the workspace ${res.unmatched.length === 1 ? "is" : "are"} not open and ${res.unmatched.length === 1 ? "was" : "were"} skipped`);
            wspNote += countsNote(res.counts, res.source);
            if (res.counts?.differ.length) checked = { counts: res.counts, source: res.source };
            skipped.push(...res.skipped.slice(0, 3));
            if (res.hint) wspHint = res.hint;
          } catch (e) { wspHint = `${f.name}: ${e instanceof Error ? e.message : String(e)}`; }
        } else if (low.endsWith(".wspt")) {
          try {
            const target = (await api.state()).samples.find((o) => o.id === (last || sid)) ?? (await api.state()).samples[0];
            if (!target) throw new Error(pick("テンプレートを取り込むサンプルがありません。FCS を先に開いてください", "There is no sample to import the template into. Open an FCS file first"));
            const res = await api.loadWspTemplate(path, target.id);
            wspNote = pick(`。FlowJo のテンプレート ${f.name} から ${target.name} に ${res.gates} 個のゲートを取り込みました`, `. Imported ${res.gates} gates into ${target.name} from the FlowJo template ${f.name}`);
            skipped.push(...res.skipped.slice(0, 3));
          } catch (e) { skipped.push(`${f.name}(${e instanceof Error ? e.message : String(e)})`); }
        } else if (low.endsWith(".cwb")) {
          const res = await api.loadWorkspace(path);
          setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
          added += res.samples.length;
          if (res.missing.length) skipped.push(...res.missing);
          if (loadWarning(res)) wspHint = loadWarning(res);
        } else {
          try {
            const res = await api.addSample(path);
            added += res.added.length; last = res.added[res.added.length - 1]?.id ?? last;
          } catch (e) { skipped.push(`${f.name}(${e instanceof Error ? e.message : String(e)})`); }
        }
      }
      const st = await api.state();
      setApp(st);
      setRev((r) => r + 1);
      if (!sid && st.samples.length) setSid(st.samples.find((o) => o.id === last)?.id ?? st.samples[0].id);
      const mb = files.reduce((a, f) => a + f.size, 0) / 1e6;
      const hint = localUploads && mb >= 200 ? pick(`。${Math.round(mb).toLocaleString()} MB の写しを ${localUploads} に作りました(「開く / 追加」から場所を選ぶと、写しは作られません)`, `. A ${Math.round(mb).toLocaleString()} MB copy was made in ${localUploads} (choosing the location with Open / Add makes no copy)`) : "";
      const text = pick(`${added} サンプルを開きました${wspNote}${hint}${skipped.length ? `。読み込めなかったもの: ${skipped.slice(0, 4).join(" / ")}${skipped.length > 4 ? ` ほか ${skipped.length - 4} 件` : ""}` : ""}`,
        `Opened ${plural(added, "sample")}${wspNote}${hint}${skipped.length ? `. Could not be read: ${skipped.slice(0, 4).join(" / ")}${skipped.length > 4 ? ` and ${skipped.length - 4} more` : ""}` : ""}`);
      setNotice(text);
      setCountDiff(checked ? { notice: text, ...checked } : null);
      if (wspHint) { setError(wspHint); if (!added) setNotice(null); }
    } catch (e) { setNotice(null); fail(e); }
  };
  const hasFiles = (e: React.DragEvent) => Array.from(e.dataTransfer.types).includes("Files");
  const onPicked = async (path: string, kind: "fcs" | "folder" | "csvfolder" | "cwb" | "cwt" | "wsp" | "wspt" | "bundle" | "save") => {
    setPicker(null);
    try {
      if (relinking.current) {
        relinking.current = false;
        if (kind !== "folder" && kind !== "csvfolder") { setError(pick("データのあるフォルダを開いて、「このフォルダを開く」を押してください", "Open the folder that holds the data and press \"Open this folder\"")); return; }
        const res = await api.relinkWorkspace(path);
        setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
        setRev((r) => r + 1);
        if (!sid && res.samples.length) setSid(res.samples[0].id);
        setNotice(res.found.length ? pick(`${res.found.length} 個のデータファイルが見つかり、ゲートごと元に戻しました`, `Found ${res.found.length} data files and restored them with their gates`) : pick("このフォルダとその下には、探しているファイルがありませんでした", "The missing files are not in this folder or below it"));
        if (loadWarning(res)) setError(loadWarning(res));  // found by name alone: not the files of the workspace
        else if (res.missing.length) setError(pick(`まだ見つからないファイル(${res.missing.length}): ${res.missing.slice(0, 5).join(", ")}${res.missing.length > 5 ? " ほか" : ""}`, `Files still not found (${res.missing.length}): ${res.missing.slice(0, 5).join(", ")}${res.missing.length > 5 ? " and more" : ""}`));
        return;
      }
      if (kind === "bundle") {
        const res = await api.openBundle(path);
        try { for (const [k, v] of Object.entries(res.client)) if (k.startsWith("cytowb.guided2.")) localStorage.setItem(k, v); } catch { /* storage unavailable */ }
        setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
        setRev((r) => r + 1);
        const fj = res.flowjo;
        setNotice(pick(`${res.samples.length} サンプルを開きました(データは ${res.folder} に展開しました)${fj && !fj.error ? `。中の FlowJo ワークスペース ${fj.file} から、${fj.samples} サンプルに ${fj.gates} 個のゲートを取り込みました` : ""}`,
          `Opened ${res.samples.length} samples (the data were extracted to ${res.folder})${fj && !fj.error ? `. Imported ${fj.gates} gates into ${fj.samples} samples from the FlowJo workspace inside it, ${fj.file}` : ""}`));
        if (res.missing.length) setError(pick(`見つからないファイル: ${res.missing.join(", ")}`, `Files not found: ${res.missing.join(", ")}`));
        else if (loadWarning(res)) setError(loadWarning(res));
        else if (fj?.error) setError(pick(`中の FlowJo ワークスペース ${fj.file} を読めませんでした: ${fj.error}`, `Could not read the FlowJo workspace inside it, ${fj.file}: ${fj.error}`));
        else if (fj?.skipped?.length) setError(pick(`取り込めなかったゲート(${fj.skipped.length}): ${fj.skipped.slice(0, 5).join(" / ")}${fj.skipped.length > 5 ? " ほか" : ""}`, `Gates not imported (${fj.skipped.length}): ${fj.skipped.slice(0, 5).join(" / ")}${fj.skipped.length > 5 ? " and more" : ""}`));
        return;
      }
      if (kind === "save" && /\.xml$/i.test(path)) {
        const res = await api.saveFlowJo(path, sample?.id ?? null);
        setNotice(pick(`Gating-ML 2.0 で書き出しました: ${res.path}(${res.gates} 個のゲート)。${gatingmlRemarks(res)}`, `Exported in Gating-ML 2.0: ${res.path} (${res.gates} gates). ${gatingmlRemarks(res)}`));
        const notes = [...res.skipped, ...(res.differing ?? [])];
        if (notes.length) setError(pick(`書き出せなかったもの・件数が変わるもの(${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` ほか ${notes.length - 5} 件` : ""}`, `Not exported, or counted differently (${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` and ${notes.length - 5} more` : ""}`));
        return;
      }
      if (kind === "save" && /\.(wsp|wspt|acs)$/i.test(path)) {
        const res = await api.saveFlowJo(path, sample?.id ?? null);
        setNotice(pick(`FlowJo の形式で書き出しました: ${res.path}(${res.samples ? `${res.samples} サンプル・` : ""}${res.gates} 個のゲート)`, `Exported in FlowJo format: ${res.path} (${res.samples ? `${res.samples} samples, ` : ""}${res.gates} gates)`));
        const notes = [...res.skipped, ...(res.axes.length ? [pick(`軸の変換を書けなかったパラメータ(arcsinh): ${res.axes.join(", ")}`, `Parameters whose axis transform could not be written (arcsinh): ${res.axes.join(", ")}`)] : [])];
        if (notes.length) setError(pick(`書き出せなかったもの(${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` ほか ${notes.length - 5} 件` : ""}`, `Not exported (${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` and ${notes.length - 5} more` : ""}`));
        return;
      }
      if (kind === "wspt") {
        if (!sample) { setError(pick("テンプレートを取り込むサンプルを先に開いてください", "Open the sample to import the template into first")); return; }
        const res = await api.loadWspTemplate(path, sample.id);
        setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
        setRev((r) => r + 1);
        setNotice(pick(`FlowJo のテンプレート(グループ「${res.group}」)から ${res.gates} 個のゲートを取り込みました`, `Imported ${res.gates} gates from the FlowJo template (group "${res.group}")`));
        if (res.skipped.length) setError(pick(`取り込めなかったゲート: ${res.skipped.slice(0, 5).join(" / ")}${res.skipped.length > 5 ? ` ほか ${res.skipped.length - 5} 件` : ""}`, `Gates not imported: ${res.skipped.slice(0, 5).join(" / ")}${res.skipped.length > 5 ? ` and ${res.skipped.length - 5} more` : ""}`));
        return;
      }
      if (kind === "save" && path.toLowerCase().endsWith(".cwt")) {
        if (!sample) return;
        const saved = (await api.saveTemplate(path, sample.id)).path;
        setNotice(pick(`テンプレートを保存しました: ${saved}`, `Template saved: ${saved}`));
        return;
      }
      if (kind === "save") { const saved = (await api.saveWorkspace(path)).path; noteRecent(saved); setNotice(pick(`保存しました: ${saved}`, `Saved: ${saved}`)); return; }
      if (kind === "cwt") {
        if (!sample) { setError(pick("テンプレートを取り込むサンプルを先に開いてください", "Open the sample to import the template into first")); return; }
        const res = await api.loadTemplate(path, sample.id);
        setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
        setRev((r) => r + 1);
        setNotice(pick(`テンプレートから ${res.gates} 個のゲートを取り込みました`, `Imported ${res.gates} gates from the template`));
        return;
      }
      if (kind === "wsp") {
        const res = await api.importWsp(path, /\.xml$/i.test(path) ? sample?.id ?? null : null);
        setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
        setRev((r) => r + 1);
        const n = res.imported.reduce((a, s) => a + s.gates, 0);
        if (res.source === "gatingml") {
          setNotice(pick(`Gating-ML の文書から ${res.imported[0].name} に ${n} 個のゲートを取り込みました。${gatingmlImportRemarks(res)}`, `Imported ${plural(n, "gate")} into ${res.imported[0].name} from the Gating-ML document. ${gatingmlImportRemarks(res)}`));
          const notes = [...res.skipped, ...(res.differing ?? [])];
          if (notes.length) setError(pick(`取り込めなかったもの・件数が変わるもの(${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` ほか ${notes.length - 5} 件` : ""}`, `Not imported, or counted differently (${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` and ${notes.length - 5} more` : ""}`));
          else setError(null);  // what an earlier import left out is not about this one
          return;
        }
        if (!sid && res.samples.length) setSid(res.samples[0].id);
        const text = pick(`${res.opened?.length ? `ワークスペースが指している FCS を ${res.opened.length} 個開きました。` : ""}${n ? `${wsName(res.source)}から ${res.imported.length} サンプル・${n} 個のゲートと軸の変換・補正行列を取り込みました` : `この${wsName(res.source)}には、ゲートが 1 つも入っていません。${res.imported.length} サンプルに、軸の変換と補正行列だけを取り込みました`}`,
          `${res.opened?.length ? `Opened the ${plural(res.opened.length, "FCS file")} the workspace points to. ` : ""}${n ? `Imported ${plural(res.imported.length, "sample")} with ${plural(n, "gate")}, the axis transforms and the compensation matrices from the ${wsName(res.source)}` : `This ${wsName(res.source)} contains no gates. Only the axis transforms and compensation matrices were imported into ${plural(res.imported.length, "sample")}`}`)
          + (() => {  // FACSDiva: tubes without gates of their own got those of the global worksheet
            const g = res.imported.filter((s) => s.worksheet);
            return g.length ? pick(`。うち ${g.length} サンプルは、自分のゲートが無いので global worksheet「${g[0].worksheet}」のゲートを当てました`, `. ${g.length} of them have no gates of their own and got the gates of the global worksheet "${g[0].worksheet}"`) : "";
          })()
          + (res.unmatched.length ? pick(`。開いていないサンプル ${res.unmatched.length} 件は飛ばしました`, `. ${plural(res.unmatched.length, "sample")} of the workspace ${res.unmatched.length === 1 ? "is" : "are"} not open and ${res.unmatched.length === 1 ? "was" : "were"} skipped`) : "") + countsNote(res.counts, res.source);
        setNotice(text);
        setCountDiff(res.counts?.differ.length ? { notice: text, counts: res.counts, source: res.source } : null);
        if (res.hint) setError(res.hint);
        else if (res.skipped.length) setError(pick(`取り込めなかったゲート: ${res.skipped.slice(0, 5).join(" / ")}${res.skipped.length > 5 ? ` ほか ${res.skipped.length - 5} 件` : ""}`, `Gates not imported: ${res.skipped.slice(0, 5).join(" / ")}${res.skipped.length > 5 ? ` and ${res.skipped.length - 5} more` : ""}`));
        return;
      }
      if (kind === "cwb") {
        const res = await api.loadWorkspace(path);
        noteRecent(path);
        setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
        setSid(res.samples[0]?.id ?? null); setPopId(null); setSelId(null); setRev((r) => r + 1);
        if (res.missing.length) setError(pick(`見つからないデータファイル(${res.missing.length}): ${res.missing.slice(0, 5).join(", ")}${res.missing.length > 5 ? " ほか" : ""}。ゲートなどの解析は残っています。「ファイル」→「見つからないデータを探す…」で、データのあるフォルダを指定してください。`,
          `Data files not found (${res.missing.length}): ${res.missing.slice(0, 5).join(", ")}${res.missing.length > 5 ? " and more" : ""}. The analysis (gates and so on) is kept. Use File → Find missing data… to choose the folder that holds the data.`));
        else if (loadWarning(res)) setError(loadWarning(res));
        return;
      }
      const { added, presets: usedPresets, skipped } = await api.addSample(path, kind === "csvfolder");
      if (skipped?.length) setError(pick(`読み飛ばした CSV(${skipped.length}): ${skipped.map((s) => s.name).join(", ")}${added.length ? "" : "。イベントの表として読める CSV がありませんでした"}`,
        `CSV files skipped (${skipped.length}): ${skipped.map((s) => s.name).join(", ")}${added.length ? "" : ". None of the CSV files could be read as a table of events"}`));
      const presetsUsed = Object.entries(usedPresets ?? {});
      const auto = presetsUsed.map(([n, c]) => `「${n}」を ${c} サンプル`).join("、");
      if (auto) setNotice(pick(`装置の補正プリセット ${auto}に自動で適用しました(ファイル内の行列の代わり。補正行列の画面で戻せます)`,
        `Applied the instrument's compensation presets automatically: ${presetsUsed.map(([n, c]) => `"${n}" to ${c} samples`).join(", ")} (instead of the matrix in the file; this can be reverted in the compensation matrix window)`));
      const next = await api.state();
      setApp(next);
      if (added.length) { setSid(added[0].id); setPopId(null); setSelId(null); }
    } catch (e) { fail(e); }
  };

  const chNames = useMemo(() => new Set(sample
    ? [...sample.channels.map((c) => c.name), ...(sample.compensation?.detectors ?? []).map((d) => d + RAW)] : []), [sample]);
  const gatesFor = (p: PanelState, s: Sample | null = sample) =>
    s ? gatesOn(s.gates, p.popId, p.x, p.y === HIST ? null : p.y) : [];  // also the gates drawn with the axes the other way round, mirrored
  const pop = sample?.gates.find((g) => g.id === popId) ?? null;
  const sel = sample?.gates.find((g) => g.id === selId) ?? null;

  const comped = (ch: string, s: Sample | null = sample) => !!s?.compensation?.enabled && s.compensation.detectors.includes(ch);
  const axisLabel = (c: { name: string; label: string }, s: Sample | null = sample) => (comped(c.name, s) ? "Comp-" : "") + chLabel(c);
  const chOf = (name: string, s: Sample | null = sample) => s?.channels.find((c) => c.name === baseCh(name)) ?? { name: baseCh(name), label: "" };
  const nameOf = (name: string, s: Sample | null = sample) => (name.endsWith(RAW) ? pick(`補正前 ${chLabel(chOf(name, s))}`, `Uncompensated ${chLabel(chOf(name, s))}`) : axisLabel(chOf(name, s), s));
  // each detector of the compensation matrix can also be viewed uncompensated (FlowJo: show uncompensated parameters)
  const kindTitle = (s: Sample): Record<string, string> => ({
    fluoro: s.spectral ? lbl("蛍光(装置で unmix 済み)") : lbl("蛍光"), scatter: lbl("散乱光"), detector: lbl("生の検出器(スペクトル)"),
    fluoro_ols: lbl("蛍光(計算し直した値: OLS / WLS / Poisson / NNLS / AutoSpectral)"), image: lbl("イメージング指標"), pulse: lbl("パルス形状(H / W / T)"), time: lbl("時間"), other: lbl("その他"),
  });
  // raw spectral detectors, pulse shape (-H / -W / -T) and the instrument's bookkeeping columns are not offered as axes
  // unless asked for; an axis already in use (`keep`) stays selectable
  const axisGroupsOf = (s: Sample | null, keep: string[] = []): [string, { value: string; label: string }[]][] => (s ? [
    ...["scatter", "fluoro", "fluoro_ols", "detector", "image", "pulse", "time", "other"].map((k): [string, { value: string; label: string }[]] =>
      [kindTitle(s)[k], s.channels.filter((c) => c.kind === k && (allParams || keep.includes(c.name) || !isUnused(c)))
        .map((c) => ({ value: c.name, label: axisLabel(c, s) }))]),
    [lbl("補正前"), (s.compensation?.detectors ?? []).map((d) => ({ value: d + RAW, label: nameOf(d + RAW, s) }))] as [string, { value: string; label: string }[]],
  ].filter(([, opts]) => opts.length > 0) : []);

  // statistics of the selected gate (or the population shown) for the two plotted channels
  const statPop = selId ?? popId;
  const statSid = sample?.id ?? null;
  const statSig = sample ? popSignature(sample, statPop) : "";  // moving a gate changes the statistics without a redraw of everything
  useEffect(() => {
    if (!statSid || !x || !y || !chNames.has(x) || (y !== HIST && !chNames.has(y))) { setStats([]); return; }
    let stale = false;
    api.stats(statSid, x === y || y === HIST ? [x] : [x, y], statPop).then((r) => { if (!stale) setStats(r.stats); }).catch(() => { if (!stale) setStats([]); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [statSid, statPop, statSig, x, y, rev, chNames]);

  const showGate = (s: Sample, g: Gate) => {
    // free placement: if a window already shows this gate, go there instead of changing the current one
    const fits = (o: PanelState) => !g.x_channel || (o.x === g.x_channel && o.y === (g.y_channel ?? HIST));
    const mine = (o: PanelState) => o.popId === g.parent_id && (o.sid ?? sid) === s.id;
    const shown = freePanels ? panels.find((o) => mine(o) && fits(o)) ?? panels.find(mine) : null;
    if (shown) {
      setActiveId(shown.id); setSid(s.id); setSelId(g.id);
      if (!fits(shown)) updPanel(shown.id, { x: g.x_channel!, y: g.y_channel ?? HIST });
      return;
    }
    setSid(s.id); setPopId(g.parent_id); setSelId(g.id);
    if (g.x_channel) { setX(g.x_channel); setY(g.y_channel ?? HIST); } // boolean gates have no plot of their own
  };

  /** The axes to show a population with when it is reached from the tree (null = the whole sample). */
  const stepAxes = (s: Sample, id: string | null): Partial<PanelState> => {
    const g = s.gates.find((o) => o.id === id);
    const made = new Set(treeRuns(s).flatMap((r) => clusterGates(s, r).map((o) => o.id)));  // populations made from clusters are not a gating step
    const next = s.gates.find((o) => o.parent_id === id && o.x_channel && !made.has(o.id)) ?? (g?.x_channel && !made.has(g.id) ? g : null);
    return next ? { x: next.x_channel!, y: next.y_channel ?? HIST } : {};
  };

  // A row of the tree is the population itself (FlowJo): one click shows the cells inside that gate. The plot the gate
  // was drawn on (showGate) is reached with "Parent" or from the row's menu.
  const viewPop = (s: Sample, g: Gate) => {
    const shown = freePanels ? panels.find((o) => o.popId === g.id && (o.sid ?? sid) === s.id) : null;
    setSid(s.id); setSelId(g.id);
    if (shown) { setActiveId(shown.id); return; }
    // the axes of the next step: those of the first gate drawn inside this population, so its gates are on screen; a
    // population with no gate inside keeps the axes it was gated on
    // a population made from a cluster opens on the map its clustering goes with (clusterAxes: a map of the population
    // that was clustered, else the axes that population is gated with), so the cluster is seen where it lies
    const from = treeRuns(s).find((r) => clusterGates(s, r).some((o) => o.id === g.id));
    const made = !!from, tied = linkedMap(s, from);
    // The map the result is tied to comes first (linkedMap). Without one, a map already on screen is kept.
    const here = sid === s.id;
    const axes = tied ?? (made ? (here && isMap(cur) ? {} : clusterAxes(s, g.parent_id, here)) : null) ?? stepAxes(s, g.id);
    updPanel(cur.id, freePanels ? { sid: s.id, popId: g.id, ...axes } : { popId: g.id, ...axes });
  };

  // histogram overlay: the same population (by lineage) in every sample of the group
  const groupSamples = sample && app ? app.samples.filter((s) => s.id === sample.id || inGroup(s, curGroup)) : [];
  const lineageOf = (gid: string | null) => sample?.gates.find((g) => g.id === gid)?.lineage_id ?? null;
  const overlayFor = (p: PanelState, of: Sample | null = sample): OverlayItem[] | null => {
    const members = of && app ? app.samples.filter((s) => s.id === of.id || inGroup(s, curGroup)) : [];
    if (!p.overlayOn || p.y !== HIST || members.length < 2) return null;
    const lin = of?.gates.find((g) => g.id === p.popId)?.lineage_id ?? null;
    return members.flatMap((s, i) => {
      const g = lin ? s.gates.find((o) => o.lineage_id === lin) : null;
      return lin && !g ? [] : [{ sid: s.id, pop: g ? g.id : null, name: s.name, color: OVERLAY_COLORS[i % OVERLAY_COLORS.length], sig: popSignature(s, g ? g.id : null) }];
    });
  };

  // switching samples keeps the same population (matched by lineage) and the same axes, like FlowJo's sample arrows
  const goSample = (s: Sample) => {
    const selLineage = lineageOf(selId);
    if (freePanels) { // only the active plot changes its sample; the others keep theirs
      const lin = lineageOf(cur.popId);
      updPanel(cur.id, { sid: s.id, popId: lin ? s.gates.find((g) => g.lineage_id === lin)?.id ?? null : null });
      setSid(s.id);
      setSelId(selLineage ? s.gates.find((g) => g.lineage_id === selLineage)?.id ?? null : null);
      return;
    }
    const lins = panels.map((p) => lineageOf(p.popId));
    setSid(s.id);
    setPanels(panels.map((p, i) => ({ ...p, popId: lins[i] ? s.gates.find((g) => g.lineage_id === lins[i])?.id ?? null : null })));
    setSelId(selLineage ? s.gates.find((g) => g.lineage_id === selLineage)?.id ?? null : null);
  };
  const stepSample = (dir: number) => {
    const i = groupSamples.findIndex((s) => s.id === sid);
    if (i < 0 || groupSamples.length < 2) return;
    goSample(groupSamples[(i + dir + groupSamples.length) % groupSamples.length]);
  };

  const addToLayout = async (p: PanelState) => {
    try {
      const d = await loadLayout();
      const item = { id: Math.random().toString(36).slice(2, 10), lineage: lineageOf(p.popId), x: p.x, y: p.y, ...(drawn(p) === "pop" && p.cluster ? { mode: "pop", clu: p.cluster, legend: "side" as const } : { mode: drawn(p) === "pop" ? "dot" : drawn(p) }), cdf: p.cdf, smooth: smoothOf(p), overlay: p.overlayOn, caption: "" };
      await saveLayout({ ...d, items: [...d.items, item] });
      layoutChanged(item.id);
      openLayout(); // go to the layout, where the plot just landed (it is selected and scrolled to there)
      setNotice(pick(`レイアウトに追加しました(${d.items.length + 1} 枚目)。「レイアウト」ボタンでグラフの画面に戻れます。`, `Added to the layout (plot ${d.items.length + 1}). The Layout button takes you back to the graphs.`));
    } catch (e) { fail(e); }
  };
  // Free placement: drag the header, resize at the corner.
  const panelH = (w: number) => w + 130; // rough height of a panel of this width (header, axis menus, ticks)
  const placedPanels = (ps: PanelState[]): PanelState[] => {
    if (ps.every((p) => p.fx != null && p.sid)) return ps;
    const w = PANEL_W, cols = 3;
    let k = 0;
    return ps.map((p) => {
      const q = p.sid || !sid ? p : { ...p, sid };
      if (q.fx != null) return q;
      const i = k++;
      return { ...q, fx: 12 + (i % cols) * (w + 12), fy: 12 + Math.floor(i / cols) * (panelH(w) + 12), fw: w };
    });
  };
  const toggleFree = (on: boolean) => {
    setFreePanels(on);
    try { localStorage.setItem(FREE_PANELS, on ? "1" : "0"); } catch { /* storage unavailable */ }
    setPanels(on ? (ps) => placedPanels(ps.map((p) => ({ ...p, sid: sid ?? undefined }))) : (ps) => ps.map((p) => ({ ...p, popId: sampleOfPanel(p)?.id === sid ? p.popId : null })));
  };
  // every freely placed plot needs a place and a sample of its own (the sample is only known once the list has loaded)
  useEffect(() => { if (freePanels && sid && panels.some((p) => p.fx == null || !p.sid)) setPanels(placedPanels); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [freePanels, panels, sid]);
  const dragPanel = (e: React.PointerEvent, p: PanelState, mode: "move" | "resize") => {
    if (!freePanels || e.button !== 0 || (mode === "move" && (e.target as HTMLElement).closest("button, select, input, label, a"))) return;
    e.preventDefault();
    const sx = e.clientX, sy = e.clientY, bx = p.fx ?? 0, by = p.fy ?? 0, bw = p.fw ?? PANEL_W;
    const onMove = (ev: PointerEvent) => {
      const g = ev.altKey ? 1 : 10, snap = (v: number) => Math.round(v / g) * g;
      const dx = ev.clientX - sx, dy = ev.clientY - sy;
      updPanel(p.id, mode === "move" ? { fx: Math.max(0, snap(bx + dx)), fy: Math.max(0, snap(by + dy)) } : { fw: Math.max(320, Math.min(1400, snap(bw + dx))) });
    };
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", () => window.removeEventListener("pointermove", onMove), { once: true });
  };
  /** Where a new plot of this width goes: the first place that covers no other plot, looking right of `near` first, then row by row. */
  const freeSpot = (w: number, near: PanelState): { fx: number; fy: number } => {
    const h = panelH(w), gap = 12;
    const hits = (x: number, y: number) => panels.some((o) => {
      const ox = o.fx ?? 0, oy = o.fy ?? 0, ow = o.fw ?? PANEL_W;
      return x < ox + ow + gap && ox < x + w + gap && y < oy + panelH(ow) + gap && oy < y + h + gap;
    });
    const xs = [...new Set([12, ...panels.map((o) => (o.fx ?? 0) + (o.fw ?? PANEL_W) + gap)])].sort((p, q) => p - q);
    const ys = [...new Set([near.fy ?? 12, 12, ...panels.map((o) => (o.fy ?? 0) + panelH(o.fw ?? PANEL_W) + gap)])];
    const room = (document.querySelector(".center")?.clientWidth ?? 1400) - 24;
    for (const y of [ys[0], ...ys.slice(1).sort((p, q) => p - q)]) {
      for (const x of xs) if ((x === 12 || x + w <= room) && !hits(x, y)) return { fx: x, fy: y };
    }
    return { fx: 12, fy: Math.max(...panels.map((o) => (o.fy ?? 0) + panelH(o.fw ?? PANEL_W))) + gap };
  };
  /** Free placement: a double click opens the population in a window of its own (FlowJo's graph windows). */
  const openPop = (id: string | null, from?: PanelState, of?: Sample, axes: Partial<PanelState> = {}) => {
    const src = { ...(from ?? cur), ...axes };
    const target = of?.id ?? sampleOfPanel(src)?.id ?? sid ?? undefined;
    setSelId(null);
    if (!freePanels) { updPanel(src.id, { popId: id }); return; }
    if (target && target !== sid) setSid(target);
    const have = panels.find((o) => o.popId === id && (o.sid ?? sid) === target);
    if (have) { setActiveId(have.id); return; }
    if (panels.length >= MAX_PANELS) { setNotice(pick(`プロットは ${MAX_PANELS} 枚までです。今のプロットに表示しました。`, `Up to ${MAX_PANELS} plots can be open. Shown in the current plot instead.`)); updPanel(src.id, { popId: id, ...axes }); return; }
    const nid = Math.max(...panels.map((o) => o.id)) + 1;
    const { fx, fy } = freeSpot(src.fw ?? PANEL_W, src);
    setPanels([...panels, { ...src, id: nid, popId: id, sid: target, fx, fy, fw: src.fw ?? PANEL_W }]);
    setActiveId(nid);
  };
  /** One row per sample, its plots from left to right. A row that is too wide for the screen is overlapped to fit. */
  const arrangeBySample = () => {
    const room = Math.max(PANEL_W + 24, (document.querySelector(".center")?.clientWidth ?? 1400) - 24), gap = 12;
    const order = (app?.samples ?? []).map((o) => o.id);
    const rows = new Map<string, PanelState[]>();
    for (const p of panels) { const k = p.sid ?? sid ?? ""; rows.set(k, [...(rows.get(k) ?? []), p]); }
    const place = new Map<number, { fx: number; fy: number }>();
    let y = 12;
    for (const k of [...rows.keys()].sort((p, q) => order.indexOf(p) - order.indexOf(q))) {
      const row = rows.get(k)!, ws = row.map((p) => p.fw ?? PANEL_W);
      const total = ws.reduce((t, w) => t + w, 0) + gap * (row.length - 1);
      // too wide: equal steps so that the last plot ends at the right edge
      const step = total > room && row.length > 1 ? (room - ws[ws.length - 1]) / (row.length - 1) : null;
      let x = 12;
      row.forEach((p, i) => { place.set(p.id, { fx: Math.round(step === null ? x : 12 + i * step), fy: y }); x += ws[i] + gap; });
      y += Math.max(...ws.map(panelH)) + gap;
    }
    setPanels(panels.map((p) => ({ ...p, ...place.get(p.id) })));
  };
  const clickTimer = useRef(0);
  // the plot that becomes active is brought into view (a new one may open below the visible part) and blinks once
  const [flashId, setFlashId] = useState<number | null>(null);
  useEffect(() => {
    if (!freePanels) return;
    document.querySelector(`[data-panel="${activeId}"]`)?.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "smooth" });
    setFlashId(activeId);
    const t = window.setTimeout(() => setFlashId(null), 900);
    return () => window.clearTimeout(t);
  }, [activeId, freePanels, panels.length]);
  const arrangePanels = () => setPanels((ps) => placedPanels(ps.map((o) => ({ ...o, fx: undefined, fy: undefined, fw: undefined }))));

  const duplicatePanel = (p: PanelState) => {
    const id = Math.max(...panels.map((o) => o.id)) + 1;
    setPanels([...panels, { ...p, id, ...(p.fx != null ? freeSpot(p.fw ?? PANEL_W, p) : {}) }]);
    setActiveId(id);
  };
  const closePanel = (p: PanelState) => {
    const rest = panels.filter((o) => o.id !== p.id);
    setPanels(rest);
    if (activeId === p.id) setActiveId(rest[0].id);
  };

  /** The plots of the graph screen in one picture, placed as they are on the screen, each under its title. */
  const saveScreen = async (fmt: ImageFormat) => {
    const host = document.querySelector<HTMLElement>(".panels");
    if (!host || !app) throw new Error(pick("プロットがありません", "There are no plots"));
    const K = 2, HEAD = 22, PAD = 12, base = host.getBoundingClientRect();
    const boxes = panels.map((p) => ({ p, r: host.querySelector<HTMLElement>(`[data-panel="${p.id}"]`)?.getBoundingClientRect() })).filter((b) => b.r);
    if (!boxes.length) throw new Error(pick("プロットがありません", "There are no plots"));
    const W = Math.max(...boxes.map((b) => b.r!.right - base.left)) + PAD, H = Math.max(...boxes.map((b) => b.r!.bottom - base.top)) + PAD;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(W * K); canvas.height = Math.round(H * K);
    const ctx = canvas.getContext("2d")!;
    ctx.fillStyle = "#FFFFFF"; ctx.fillRect(0, 0, canvas.width, canvas.height);
    ctx.scale(K, K);
    for (const { p, r } of boxes) {
      const ps = sampleOfPanel(p) ?? sample!;
      const path: string[] = [];
      for (let g = ps.gates.find((o) => o.id === p.popId) ?? null; g; g = ps.gates.find((o) => o.id === g!.parent_id) ?? null) path.unshift(g.name);
      const pop = ps.gates.find((o) => o.id === p.popId);
      const x = r!.left - base.left, y = r!.top - base.top, w = r!.width, h = r!.height;
      ctx.fillStyle = "#1F2328"; ctx.font = "600 12px system-ui, sans-serif"; ctx.textAlign = "left"; ctx.textBaseline = "middle";
      ctx.fillText(`${[ps.name, ...(path.length ? path : [lbl("すべてのイベント")])].join(" › ")} · ${(pop ? pop.count : ps.n_events).toLocaleString("en-US")}`, x + 4, y + HEAD / 2, w - 8);
      const img = await panelRenderers.current.get(p.id)?.();
      if (!img) continue;
      const CUT = 44; // the picture's own title line (sample - population): the line above says the same and more
      const s = Math.min(w / img.width, (h - HEAD) / (img.height - CUT));
      ctx.drawImage(img, 0, CUT, img.width, img.height - CUT, x + (w - img.width * s) / 2, y + HEAD, img.width * s, (img.height - CUT) * s);
    }
    const stem = (curGroup || "plots").replace(/[^\p{L}\p{N}+._ -]+/gu, "_") + "_plots";
    const save = (blob: Blob, ext: string) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `${stem}.${ext}`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); };
    if (fmt === "png" || fmt === "jpeg") {
      const blob = await new Promise<Blob | null>((ok) => canvas.toBlob(ok, fmt === "png" ? "image/png" : "image/jpeg", 0.92));
      if (!blob) throw new Error(pick("画像を作れませんでした", "Could not create the image"));
      save(blob, fmt === "png" ? "png" : "jpg");
    } else {
      const r = await fetch("/api/layout/export", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ format: fmt, pages: [{ title: stem, image: canvas.toDataURL("image/png") }] }) });
      if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail ?? r.statusText);
      save(await r.blob(), fmt);
    }
    setNotice(pick(`画面のプロット ${boxes.length} 枚を ${fmt.toUpperCase()} で保存しました`, `Saved the ${boxes.length} plots of the screen as ${fmt.toUpperCase()}`));
  };
  const download = (url: string) => { const a = document.createElement("a"); a.href = url; a.download = ""; a.click(); };
  const applyTo = async (source: string, params: string, empty: string) => {
    try {
      const res = await json<AppState & { applied: string[]; skipped: string[] }>(`/api/samples/${source}/apply-group?${params}`, { method: "POST" });
      setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
      setRev((r) => r + 1);
      setNotice(res.applied.length ? pick(`${res.applied.length} サンプルへ適用しました${res.skipped.length ? `(親の集団かチャネルが無く除外: ${res.skipped.join(", ")})` : ""}`, `Applied to ${res.applied.length} samples${res.skipped.length ? ` (left out, without the parent population or a channel: ${res.skipped.join(", ")})` : ""}`) : empty);
    } catch (e) { fail(e); }
  };
  const onDropGroup = async (raw: string, group: string) => {
    try {
      const d = JSON.parse(raw) as { kind: "sample" | "gates"; sid: string; sids?: string[] };
      if (d.kind === "sample") { if (group !== ALL_SAMPLES) setApp(await api.setMembers(group, d.sids ?? [d.sid], true)); }
      else await applyTo(d.sid, `scope=group&group=${encodeURIComponent(group)}`, pick("そのグループにほかのサンプルがありません", "There are no other samples in that group"));
    } catch (e) { fail(e); }
  };
  const closeWorkspace = async () => {
    if (!window.confirm(pick("ワークスペースを閉じます。すべてのサンプルが外れ、保存していないゲートや設定は失われます(取り消せません)。\n元のデータのファイルと、保存済みのワークスペースのファイルは消えません。\n\n閉じますか?",
      "This closes the workspace. All samples are removed, and gates and settings that have not been saved are lost (cannot be undone).\nThe original data files and saved workspace files are not deleted.\n\nClose the workspace?"))) return;
    try {
      setApp(await api.closeWorkspace());
      setSid(null); setPopId(null); setSelId(null); setRenameAt(null); setRev((r) => r + 1);
      setNotice(pick("ワークスペースを閉じました", "The workspace was closed"));
    } catch (e) { fail(e); }
  };
  const closeSample = async (s: Sample) => {
    try { await api.removeSample(s.id); setApp(await api.state()); } catch (e) { fail(e); }
  };
  /** The rows of the tree as they are shown, top to bottom (for Shift ranges). */
  const visibleKeys = () => {
    const out: string[] = [];
    const walk = (s: Sample, parent: string | null) => {
      for (const g of s.gates) if (g.parent_id === parent) { out.push(`g:${s.id}:${g.id}`); if (!folded[`n:${g.id}`]) walk(s, g.id); }
    };
    for (const s of shownSamples) { out.push(`s:${s.id}`); if (folded[`s:${s.id}`] ?? s.id === sid) walk(s, null); }
    return out;
  };
  /** Ctrl / Cmd-click adds or removes a row, Shift-click takes the rows from the last plain click to this one.
   *  Returns true when the click was one of these (the caller then leaves the plots alone). */
  const pickRow = (e: React.MouseEvent, key: string) => {
    if (e.shiftKey) {
      const keys = visibleKeys(), a = keys.indexOf(anchor.current ?? ""), b = keys.indexOf(key);
      setMulti(a < 0 || b < 0 ? [key] : keys.slice(Math.min(a, b), Math.max(a, b) + 1));
      if (a < 0) anchor.current = key;
      window.getSelection()?.removeAllRanges();  // Shift-click also selects text in the browser
      return true;
    }
    if (e.ctrlKey || e.metaKey) {
      setMulti((m) => { const base = m.length ? m : anchor.current && anchor.current !== key ? [anchor.current] : []; return base.includes(key) ? base.filter((k) => k !== key) : [...base, key]; });
      if (!anchor.current) anchor.current = key;
      return true;
    }
    anchor.current = key;
    if (multi.length) setMulti([]);
    return false;
  };
  const multiMenu = (): MenuItem[] => {
    const sids = multi.filter((k) => k.startsWith("s:")).map((k) => k.slice(2)), gates = multiGates();
    const each = (urls: string[]) => urls.forEach((u, i) => window.setTimeout(() => download(u), i * 400));  // browsers drop downloads started at once
    return [
      ...(sids.length ? [
        ...(app?.groups ?? []).filter((g) => g.name !== ALL_SAMPLES).flatMap((g) => [
          { label: lblf("グループ「{0}」へ追加({1} サンプル)", g.name, sids.length), run: () => { api.setMembers(g.name, sids, true).then(setApp).catch(fail); } },
          { label: lblf("グループ「{0}」から外す({1} サンプル)", g.name, sids.length), run: () => { api.setMembers(g.name, sids, false).then(setApp).catch(fail); } },
        ]),
        { label: lblf("キーワードを追加・変更…({0} サンプル)", sids.length), run: () => setKwQuick({ sids }) },
        { label: lblf("FCS で書き出す({0} サンプル、全イベント)", sids.length), run: () => each(sids.map((i) => `/api/samples/${i}/export?format=fcs`)) },
        { label: lblf("CSV で書き出す({0} サンプル、全イベント)", sids.length), run: () => each(sids.map((i) => `/api/samples/${i}/export?format=csv`)) },
        { label: lblf("ワークスペースから外す({0} サンプル、取り消せません)", sids.length), danger: true, run: () => {
          if (!window.confirm(pick(`${sids.length} 個のサンプルをワークスペースから外します。そのゲートも失われます(取り消せません)。元のデータのファイルは消えません。`, `This removes ${sids.length} samples from the workspace. Their gates are lost too (cannot be undone). The original data files are not deleted.`))) return;
          (async () => { try { for (const i of sids) await api.removeSample(i); setApp(await api.state()); setMulti([]); } catch (e) { fail(e); } })();
        } },
      ] : []),
      ...(gates.length >= 2 && gates.length <= 6 && gates.every((g) => g.sample_id === gates[0].sample_id) ? [
        { label: lblf("組み合わせゲートを作る({0} 個の集団 → {1} 通り)", gates.length, 2 ** gates.length), title: pick("選んだ集団の 内 / 外 のすべての組み合わせを、ブールゲートとして作ります(同じ親の集団どうし)", "Makes every combination of inside / outside the selected populations as Boolean gates (populations with the same parent)"),
          run: () => { json<AppState & { made: number }>(`/api/samples/${gates[0].sample_id}/gates/combinations`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ gates: gates.map((g) => g.gate_id) }) })
            .then((r) => { setApp({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups, unresolved: r.unresolved }); setMulti([]); setNotice(pick(`組み合わせゲートを ${r.made} 個作りました(NOT のゲートを含む)`, `Made ${r.made} combination gates (NOT gates included)`)); }).catch(fail); } },
      ] : []),
      ...(gates.length ? [
        { label: lblf("FCS で書き出す({0} 集団)", gates.length), run: () => each(gates.map((g) => `/api/samples/${g.sample_id}/export?format=fcs&pop=${g.gate_id}`)) },
        { label: lblf("CSV で書き出す({0} 集団)", gates.length), run: () => each(gates.map((g) => `/api/samples/${g.sample_id}/export?format=csv&pop=${g.gate_id}`)) },
        { label: lblf("削除({0} 個のゲートと、その下の集団)", gates.length), danger: true, run: () => void deleteMulti() },
      ] : []),
      { label: lbl("選択を解除"), run: () => setMulti([]) },
    ];
  };
  // backgating on the main plots: populations (by lineage) shown as dots of one colour on every 2-D plot
  // the populations of a sample in tree order, for "colour by population" in the plot's display menu
  const markPops = (ps: Sample) => {
    const out: { key: string; name: string; depth: number; index: number }[] = [];
    const walk = (parent: string | null, depth: number) => ps.gates.filter((g) => g.parent_id === parent).forEach((g) => {
      out.push({ key: g.lineage_id, name: g.name, depth, index: backgate.indexOf(g.lineage_id) });
      walk(g.id, depth + 1);
    });
    walk(null, 0);
    return out;
  };
  const marksFor = (ps: Sample) => backgate.flatMap((l, i) => { const g = ps.gates.find((o) => o.lineage_id === l); return g ? [{ sid: ps.id, pop: g.id, name: g.name, color: markColor(i), sig: popSignature(ps, g.id) }] : []; });
  const reveal = (rsid: string, gid: string | null) => {
    const s = app?.samples.find((o) => o.id === rsid);
    if (!s) return;
    setFolded((prev) => {
      const next = { ...prev, [`s:${rsid}`]: true };  // the gates of that sample open
      for (let c = gid ? s.gates.find((g) => g.id === gid)?.parent_id ?? null : null; c; c = s.gates.find((g) => g.id === c)?.parent_id ?? null) delete next[`n:${c}`];
      try { localStorage.setItem("cytowb.folded", JSON.stringify(next)); } catch { /* ignore */ }
      return next;
    });
    setFlash(null);
    window.setTimeout(() => {
      const key = gid ? `g:${rsid}:${gid}` : `s:${rsid}`;
      if (document.querySelector(`[data-row="${key}"]`)) setFlash(key);
      else setNotice(pick("そのサンプルは、左で選んでいるグループの一覧にありません。グループを All Samples にすると表示できます", "That sample is not in the list of the group selected on the left. Choose All Samples to show it"));
    }, 60);
  };
  /** The axes on which the clusters of a population are shown, or null to keep the plot's axes. A map computed on the same
   *  population (the newest), else one of a population above it. A map of a population inside it (a UMAP of a subset) has no
   *  position for most of these cells, so it is not used. No such map: the axes the population is gated on, when 2-D. */
  /** The map a clustering result is tied to (runs/map), while both of its parameters are still in the sample. */
  const linkedMap = (s: Sample, r?: RunNote | null): { x: string; y: string } | null =>
    r?.map?.length === 2 && r.map.every((a) => s.channels.some((c) => c.name === a)) ? { x: r.map[0], y: r.map[1] } : null;
  const mapName = (x: string) => x.replace(/_[12]$/, "");
  const linkRun = async (s: Sample, r: { parameters: string[] }, map: string[] | null) =>
    setApp(await json<AppState>(`/api/samples/${s.id}/runs/map`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ parameters: r.parameters, map }) }));
  const clusterAxes = (s: Sample, pop: string | null, here: boolean): { x: string; y: string } | null => {
    const above = new Set<string | null>([null]);
    for (let g = s.gates.find((o) => o.id === pop); g; g = s.gates.find((o) => o.id === g!.parent_id)) above.add(g.id);
    const at = (m: RunNote) => (m.gate_id && s.gates.some((g) => g.id === m.gate_id) ? m.gate_id : null);
    const maps = runsOf(s).filter((m) => !m.k && m.parameters.length >= 2 && MAP_AXIS.test(m.parameters[0]) && above.has(at(m))).reverse();
    if (here && isMap(cur) && maps.some((m) => m.parameters.includes(cur.x) && m.parameters.includes(cur.y))) return null;
    const best = maps.find((m) => at(m) === pop) ?? maps[0];
    if (best) return { x: best.parameters[0], y: best.parameters[1] };
    const step = stepAxes(s, pop);
    return step.x && step.y && step.y !== HIST ? { x: step.x, y: step.y } : null;
  };
  // a result node of the tree: the active plot shows that result on the population it was computed on
  const openRun = (s: Sample, r: RunNote) => {
    const pop = r.gate_id && s.gates.some((g) => g.id === r.gate_id) ? r.gate_id : null;
    setSid(s.id); setSelId(null);
    if (r.k) {
      const map = linkedMap(s, r) ?? clusterAxes(s, pop, sid === s.id);
      updPanel(cur.id, { ...(freePanels ? { sid: s.id } : {}), ...(map ?? {}), popId: pop, mode: "pop", cluster: r.parameters[0] });
    } else updPanel(cur.id, { ...(freePanels ? { sid: s.id } : {}), popId: pop, x: r.parameters[0], y: r.parameters[1] });
  };
  const openRunAdvanced = (s: Sample, r: RunNote) => {
    setSid(s.id);
    setAdvStart(r.k ? { sid: s.id, cluster: r.parameters[0] } : { sid: s.id, x: r.parameters[0], y: r.parameters[1] });
    setShowAdvanced(true);
  };
  const runMenu = (s: Sample, r: RunNote): MenuItem[] => r.loose ? [
    { label: lbl("プロットで開く"), run: () => openRun(s, r) },
    { label: lbl("クラスタの結果を見る(ヒートマップ・violin・件数)"), run: () => openRunAdvanced(s, r) },
    { label: lbl("クラスタを選んで集団にする…"), run: () => askRunSubsets(s, r) },
  ] : [
    { label: lbl("プロットで開く"), run: () => openRun(s, r) },
    { label: lbl("高度な解析の結果を開く"), title: pick("高度な解析の「7. 結果」を、このサンプルとこの結果で開きます(クラスタのヒートマップ・件数・分布、地図)", "Opens \"7. Results\" of the advanced analysis on this sample and this result (cluster heat map, counts, distributions, map)"), run: () => openRunAdvanced(s, r) },
    { label: lbl("解析条件を見る / 名前を付けて残す…"), title: pick("使った細胞・項目・設定・ライブラリの版を表示します。名前を付けて残すと、計算し直しても置き換わりません。削除もここから", "Shows the cells, parameters, settings and package versions used. A result kept under a name is not replaced by the next run. Deleting is here too"), run: () => setRunInfo({ sid: s.id, run: r }) },
    ...(r.method === "flowsom" && !r.kept && !r.applied ? [
      { label: lbl("EmbedSOM の地図を作る(R)"), title: pick("この FlowSOM が学習した自己組織化マップの上に、細胞を 2 次元で並べます(R の EmbedSOM、Kratochvíl 2019)。地図と FlowSOM のクラスタが同じマップに基づくので、対応が取りやすくなります。R が使えるサーバ版だけの機能です", "Places the cells in two dimensions on the self-organising map this FlowSOM trained (R package EmbedSOM, Kratochvíl 2019). The map and the FlowSOM clusters rest on the same SOM, so they are easy to relate. Only where R is available (the server version)"), run: () => void runEmbedSom(s, r) },
    ] : []),
    ...(r.k && sid === s.id && isMap(cur) && !(linkedMap(s, r)?.x === cur.x && linkedMap(s, r)?.y === cur.y) ? [
      { label: lblf("いま表示している地図({0})に対応させる", mapName(cur.x)), title: pick("この結果と、そのクラスタから作った集団を、以後この地図で開きます。クラスタリングの計算には影響しません", "From now on this result and the populations made from its clusters open on this map. The clustering itself is not affected"), run: () => void linkRun(s, r, [cur.x, cur.y]).catch(fail) },
    ] : []),
    ...(r.k && linkedMap(s, r) ? [
      { label: lblf("地図({0})との対応を外す", mapName(linkedMap(s, r)!.x)), title: pick("対応を外すと、いま見ている地図か、同じ集団のいちばん新しい地図で開きます", "Without it, the result opens on the map being looked at, or on the newest map of the same population"), run: () => void linkRun(s, r, null).catch(fail) },
    ] : []),
    ...(r.k ? [
      { label: lblf("すべてのクラスタを集団にする({0} 個)", String(r.k)), title: pick("クラスタ 1 つにつき集団を 1 つ、この結果を計算した集団の下に作ります", "Makes one population per cluster, under the population the result was computed on"), run: () => void runSubsets(s, r, Array.from({ length: r.k! }, (_, i) => [i + 1])) },
      { label: lbl("クラスタを選んで集団にする…"), title: pick("クラスタの一覧(色・件数つき)からチェックで選び、それぞれを集団にするか、1 つの集団にまとめます", "Check clusters in a list (with colour and counts), then make one population each or merge them into one"), run: () => askRunSubsets(s, r) },
    ] : []),
  ];
  const gateMenu = (s: Sample, g: Gate, at?: { x: number; y: number; win?: Window }): MenuItem[] => [
    // not for a population made from a cluster: its "gate" is a range on the cluster number (a histogram of the numbers),
    // or their OR with no plot at all, and there is no shape to change
    ...(treeRuns(s).some((r) => clusterGates(s, r).some((o) => o.id === g.id)) ? [] : [{ label: lbl("このゲートを描いたプロットを開く"), title: pick("親の集団のプロットに、このゲートを選んだ状態で移ります(ゲートの形を直すとき)", "Goes to the parent population's plot with this gate selected (to change the gate's shape)"), run: () => showGate(s, g) }]),
    { label: lbl("この集団を開く"), run: () => { setSid(s.id); setPopId(g.id); setSelId(null); } },
    { label: lbl("名前を変更"), run: () => { setSelId(g.id); if (at) setRenameAt({ sid: s.id, gid: g.id, ...at }); else setNameFocus(g.id); } },
    { label: `${backgate.includes(g.lineage_id) ? "✓ " : ""}${lbl("集団で色分け")}`, title: pick("この集団の細胞を色つきの点で表示します。選ぶと、いまのプロットの表示方法が「集団で色分け」に変わります(色が出るのは、表示方法が「集団で色分け」のプロットだけです)。上流の集団へ移っても付いたままなので、この集団がどこにいるかを順に確かめられます。もう一度選ぶと消えます。", "Shows the cells of this population as coloured dots. Choosing it switches the current plot to the display \"Colour by population\" (the colours appear only on plots with that display). They stay when you move up to the parent populations, so you can check where this population lies. Choose it again to remove them."),
      run: () => {
        const on = !backgate.includes(g.lineage_id);
        setBackgate(on ? [...backgate, g.lineage_id] : backgate.filter((l) => l !== g.lineage_id));
        if (on && cur.y !== HIST && cur.mode !== "pop") updPanel(cur.id, { mode: "pop" });
      } },
    ...(at ? [{ label: lbl("色を変更…"), title: pick("ゲートの線・ラベル・木の印の色。ほかのサンプルにある同じゲートも同じ色になります", "Colour of the gate's line, its label and its mark in the tree. The same gate in other samples takes the same colour"), run: () => { setSelId(g.id); setColorAt({ sid: s.id, gid: g.id, ...at }); } }] : []),
    { label: lblf("このゲートだけをグループ「{0}」へコピー", curGroup), title: pick("このゲートと、その下の集団だけを、グループのほかのサンプルへコピーします。ほかのゲートは変えません", "Copies only this gate and the populations under it to the other samples of the group. Other gates are not changed"), run: () => {
      const others = (app?.samples ?? []).filter((o) => o.id !== s.id && (curGroup === ALL_SAMPLES || o.groups.includes(curGroup)));
      const have = others.filter((o) => o.gates.some((og) => og.lineage_id === g.lineage_id)).length;
      if (have > 0 && !window.confirm(pick(`グループ「${curGroup}」の ${have} サンプルに、同じゲート「${g.name}」があります。このサンプルの形で置き換えますか?(「取り消す」で戻せます)`, `${have} samples of group "${curGroup}" already have the same gate "${g.name}". Replace it with the shape from this sample? (Undo brings it back)`))) return;
      void applyTo(s.id, `scope=group&group=${encodeURIComponent(curGroup)}&gate=${g.id}`, pick("そのグループにほかのサンプルがありません", "There are no other samples in that group"));
    } },
    { label: lblf("gating tree をグループ「{0}」へ適用", curGroup), run: () => void applyTo(s.id, `scope=group&group=${encodeURIComponent(curGroup)}`, pick("そのグループにほかのサンプルがありません", "There are no other samples in that group")) },
    { label: lbl("gating tree を全サンプルへ適用"), run: () => void applyTo(s.id, "scope=all", pick("ほかのサンプルがありません", "There are no other samples")) },
    ...([[pick("次元圧縮", "Dimensionality reduction"), ["umap", "tsne", "optsne", "pacmap"]], [pick("クラスタリング", "Clustering"), ["flowsom", "leiden", "phenograph"]]] as [string, ReduceMethod[]][]).map(([group, ms]) => ({
      label: group, title: pick("この集団のイベントで計算し、結果を新しいパラメータとして追加します", "Computes on the events of this population and adds the result as new parameters"),
      sub: REDUCE_METHODS.filter(([m]) => ms.includes(m)).map(([m, t]) => ({ label: `${t}…`, run: () => setReduce({ sid: s.id, gateId: g.id, method: m }) })),
    })),
    { label: pick("書き出す(この集団)", "Export (this population)"), sub: [
      { label: pick("FCS", "FCS"), title: EXPORT_NOTE, run: () => download(`/api/samples/${s.id}/export?format=fcs&pop=${g.id}`) },
      { label: pick("CSV(全項目)", "CSV (all parameters)"), title: EXPORT_NOTE, run: () => download(`/api/samples/${s.id}/export?format=csv&pop=${g.id}`) },
      { label: pick("CSV(SCALA 用)", "CSV (for SCALA)"), title: pick("散乱光・蛍光・イメージング指標だけの CSV(SCALA の CYTOMETRY 取込み用)", "CSV with scatter, fluorescence and imaging features only (for import into SCALA's CYTOMETRY)"), run: () => download(`/api/samples/${s.id}/export?format=csv&compact=true&pop=${g.id}`) },
      { label: pick("h5ad", "h5ad"), run: () => { exportH5ad(s, g.id).then(setNotice).catch(fail); } },
    ] },
    ...(g.link_id ? [{ label: lbl("四分割ごと削除(4 つの集団)"), danger: true, run: () => { api.deleteGate(s.id, g.id, true).then(() => refresh()).catch(fail); setSelId(null); } }] : []),
    { label: g.link_id ? lbl("この集団だけ削除") : lbl("削除"), danger: true, run: () => { api.deleteGate(s.id, g.id).then(() => refresh()).catch(fail); setSelId(null); } },
  ];
  const moveInGroup = (s: Sample, dir: -1 | 1) => {
    const all = app?.samples ?? [], mates = listed, i = mates.findIndex((o) => o.id === s.id);
    const target = dir < 0 ? mates[i - 1] : mates[i + 2]; // before the previous one, or before the one after the next
    if (dir < 0 && !target) return;
    if (dir > 0 && i === mates.length - 1) return;
    // moving to the bottom of the group: after its last member, i.e. before whatever follows that member in the whole list
    const before = target ? target.id : all[all.findIndex((o) => o.id === mates[mates.length - 1].id) + 1]?.id ?? null;
    api.moveSample(s.id, before).then(setApp).catch(fail);
  };
  const sampleMenu = (s: Sample): MenuItem[] => [
    { label: lbl("上へ"), run: () => moveInGroup(s, -1) },
    { label: lbl("下へ"), run: () => moveInGroup(s, 1) },
    ...(app?.groups ?? []).filter((g) => g.name !== ALL_SAMPLES).map((g) => (s.groups.includes(g.name)
      ? { label: lblf("グループ「{0}」から外す", g.name), run: () => { api.setMembers(g.name, [s.id], false).then(setApp).catch(fail); } }
      : { label: lblf("グループ「{0}」へ追加", g.name), run: () => { api.setMembers(g.name, [s.id], true).then(setApp).catch(fail); } })),
    { label: lbl("キーワードを追加・変更…"), title: pick("このサンプルにキーワードを自由に書き込み、サンプル一覧の列に出します(例: Genotype = WT)", "Writes a free keyword on this sample and shows it as a column of the sample list (e.g. Genotype = WT)"), run: () => setKwQuick({ sids: [s.id] }) },
    { label: pick("書き出す(全イベント)", "Export (all events)"), sub: [
      { label: pick("FCS", "FCS"), title: EXPORT_NOTE, run: () => download(`/api/samples/${s.id}/export?format=fcs`) },
      { label: pick("CSV(全項目)", "CSV (all parameters)"), title: EXPORT_NOTE, run: () => download(`/api/samples/${s.id}/export?format=csv`) },
      { label: pick("CSV(全項目 + 集団の列)", "CSV (all parameters + population columns)"), title: pick("全項目の CSV に、集団ごとの列を足します(その集団に入るイベントは 1、入らないイベントは 0)", "The CSV of all parameters with one more column for every population (1 for the events in the population, 0 for the others)"), run: () => download(`/api/samples/${s.id}/export?format=csv&membership=true`) },
      { label: pick("CSV(SCALA 用)", "CSV (for SCALA)"), title: pick("散乱光・蛍光・イメージング指標だけの CSV(SCALA の CYTOMETRY 取込み用)", "CSV with scatter, fluorescence and imaging features only (for import into SCALA's CYTOMETRY)"), run: () => download(`/api/samples/${s.id}/export?format=csv&compact=true`) },
      { label: pick("h5ad", "h5ad"), run: () => { exportH5ad(s).then(setNotice).catch(fail); } },
    ] },
    ...(s.channels.some((c) => c.name === "Index Row") ? [{ label: lbl("インデックスソートのプレートを表示"), run: () => { setSid(s.id); setShowPlate(true); } }] : []),
    { label: lbl("ワークスペースから外す(取り消せません)"), danger: true, run: () => void closeSample(s) },
  ];
  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("pointerdown", close);
    window.addEventListener("keydown", close);
    const other = menu?.win && menu.win !== window ? menu.win : null;  // the menu is open in a detached panel window
    other?.addEventListener("pointerdown", close);
    other?.addEventListener("keydown", close);
    return () => {
      window.removeEventListener("pointerdown", close); window.removeEventListener("keydown", close);
      other?.removeEventListener("pointerdown", close); other?.removeEventListener("keydown", close);
    };
  }, [menu]);

  // clusters as a population: range gates on the cluster-number parameter (and their OR for several), under the population the plot shows
  const clusterPop = async (ps: Sample, panel: PanelState, ids: number[]) => {
    if (!panel.cluster) return;
    try {
      const r = await json<Sample & { shared: string[]; skipped: string[]; gate_id: string }>(`/api/samples/${ps.id}/cluster-gates`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cluster: panel.cluster, clusters: ids, parent_id: panel.popId }) });
      putSample(r);
      await afterNewGate(r);
      const g = r.gates.find((o) => o.id === r.gate_id);
      setSelId(r.gate_id);
      if (g) setNotice(pick(`集団「${g.name}」を作りました(${g.count.toLocaleString()} 件)。左の木でダブルクリックすると開き、ふつうの集団と同じようにプロットやゲートに使えます`, `Made the population "${g.name}" (${g.count.toLocaleString()} events). Double-click it in the tree on the left to open it; it works like any other population in plots and gates`));
    } catch (e) { fail(e); }
  };
  // A clustering result in the tree: its clusters as populations under the population it was computed on (FlowJo lists
  // FlowSOM's clusters there). `groups`: one population per entry; an entry with several numbers is their union.
  const [clusterDialog, setClusterDialog] = useState<{ sid: string; run: RunNote } | null>(null);
  const runSubsets = async (s: Sample, r: RunNote, groups: number[][]) => {
    const cluster = r.parameters[0], parent = r.gate_id && s.gates.some((g) => g.id === r.gate_id) ? r.gate_id : null;
    const call = (clusters: number[], union: boolean) => json<Sample & { shared: string[]; skipped: string[]; gate_id: string }>(`/api/samples/${s.id}/cluster-gates`,
      { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cluster, clusters, parent_id: parent, union }) });
    try {
      const before = new Set(s.gates.map((g) => g.id));
      const singles = groups.filter((g) => g.length === 1).map((g) => g[0]);
      let last = singles.length ? await call(singles, false) : null;
      for (const g of groups.filter((o) => o.length > 1)) last = await call(g, true);
      if (!last) return;
      putSample(last, false);
      await afterNewGate(last);
      fold(`s:${s.id}`, true); if (parent) fold(`g:${s.id}:${parent}`, true);
      const made = last.gates.filter((g) => !before.has(g.id)).length;
      setNotice(made ? pick(`${cluster} のクラスタから集団を ${made} 個作りました。ふつうの集団と同じように、プロット・統計・レイアウトに使えます(「取り消す」で戻せます)`, `Made ${made} populations from the clusters of ${cluster}. They work like any other population in plots, statistics and layouts (Undo brings it back)`)
        : pick("その集団はもうあります", "Those populations already exist"));
    } catch (e) { fail(e); }
  };
  // EmbedSOM (R): a map of the cells on the SOM of this FlowSOM run, shown coloured by the FlowSOM clusters
  const runEmbedSom = async (s: Sample, r: RunNote) => {
    const pop = r.gate_id && s.gates.some((g) => g.id === r.gate_id) ? r.gate_id : null;
    setNotice(pick("EmbedSOM: 地図を計算しています(R)…", "EmbedSOM: computing the map (R)…"));
    try {
      const res = await json<AppState & { n_events: number }>(`/api/samples/${s.id}/embedsom`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ gate_id: pop }) });
      setApp(res); setSid(s.id); setSelId(null);
      updPanel(cur.id, { ...(freePanels ? { sid: s.id } : {}), popId: pop, x: "EmbedSOM_1", y: "EmbedSOM_2", mode: "pop", cluster: r.parameters[0] });
      setNotice(pick(`EmbedSOM: ${res.n_events.toLocaleString()} イベントの地図を作り、FlowSOM のクラスタで色分けして表示しました(EmbedSOM_1 × EmbedSOM_2)`, `EmbedSOM: made the map of ${res.n_events.toLocaleString()} events and showed it coloured by the FlowSOM clusters (EmbedSOM_1 × EmbedSOM_2)`));
    } catch (e) { fail(e); }
  };
  const askRunSubsets = (s: Sample, r: RunNote) => setClusterDialog({ sid: s.id, run: r });
  const createBool = async (op: "and" | "or" | "not", ids: string[]) => {
    if (!sample) return;
    try {
      const nm = (id: string) => sample.gates.find((g) => g.id === id)?.name ?? "?";
      const name = op === "not" ? `Not ${nm(ids[0])}` : ids.map(nm).join(op === "and" ? " & " : " or ");
      const parent = sample.gates.find((g) => g.id === ids[0])?.parent_id ?? null;
      const s = await api.addGate(sample.id, { name, kind: "bool", x_channel: null, y_channel: null, parent_id: parent, op, operands: ids });
      putSample(s, false);
      await afterNewGate(s);
      setSelId(s.gates[s.gates.length - 1].id);
    } catch (e) { fail(e); }
  };

  const hasChorus = !!app?.samples.some((s) => /FACSChorus/i.test(s.keywords.CREATOR ?? s.keywords.$CREATOR ?? ""));
  const importChorus = async () => {
    try {
      const res = await api.importChorus();
      setApp({ samples: res.samples, transforms: res.transforms, synced: res.synced, groups: res.groups, unresolved: res.unresolved });
      setRev((r) => r + 1);
      const n = res.imported.reduce((a, s) => a + s.gates, 0);
      setNotice(pick(`FACSChorus のゲートを ${res.imported.length} サンプルに ${n} 個取り込みました`, `Imported ${n} FACSChorus gates into ${res.imported.length} samples`)
        + (res.approximate.length ? pick(`。近似になったもの ${res.approximate.length} 個: ${res.approximate.slice(0, 2).join(" / ")}${res.approximate.length > 2 ? " ほか" : ""}`, `. Approximated (${res.approximate.length}): ${res.approximate.slice(0, 2).join(" / ")}${res.approximate.length > 2 ? " and more" : ""}`) : ""));
      if (res.skipped.length) setError(pick(`取り込めなかったゲート: ${res.skipped.slice(0, 5).join(" / ")}${res.skipped.length > 5 ? ` ほか ${res.skipped.length - 5} 件` : ""}`, `Gates not imported: ${res.skipped.slice(0, 5).join(" / ")}${res.skipped.length > 5 ? ` and ${res.skipped.length - 5} more` : ""}`));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  // the top menus (FlowJo: File / Edit / Workspace / Tools). The most used commands also stay as buttons next to them
  const none = !app?.samples.length;
  const applyGroupTip = pick(`このサンプルのゲートを、左で選んでいるグループ「${curGroup}」の全サンプルへコピーします(各サンプルで個別に変えた形も置き換えます)`, `Copies the gates of this sample to all samples of the group selected on the left, "${curGroup}" (shapes changed on individual samples are replaced too)`);
  const topMenus: [string, MenuItem[]][] = [
    ["ファイル", [
      { label: lbl("開く / 追加…"), title: pick("FCS・CSV・フォルダ・ワークスペース(.cwb)・テンプレート(.cwt)・FlowJo のワークスペース(.wsp、FlowJo 11 の .flowjo)/ テンプレート(.wspt)/ ACS(.acs)・Gating-ML 2.0(.xml、表示中のサンプルにゲートを足します)・まとめて保存した ZIP を開きます", "Opens FCS, CSV, folders, workspaces (.cwb), templates (.cwt), FlowJo workspaces (.wsp, FlowJo 11 .flowjo) / templates (.wspt) / ACS (.acs), Gating-ML 2.0 (.xml; its gates are added to the sample on display), and ZIP files made with Save everything"), run: () => setPicker("open") },
      ...(recent.length ? [{ label: lbl("最近使ったワークスペース"), title: pick("このブラウザで最近開いた・保存したワークスペース(.cwb)です。選ぶと、いまのワークスペースを閉じてそれを開きます", "The workspaces (.cwb) opened or saved last in this browser. Choosing one closes the current workspace and opens it"),
        sub: recent.map((path) => ({ label: path.split(/[\\/]/).pop() ?? path, title: path, run: () => {
          if (app?.samples.length && !window.confirm(pick(`いまのワークスペースを閉じて、${path} を開きます。保存していない変更は自動保存に残ります。よろしいですか?`, `Close the current workspace and open ${path}? Unsaved changes stay in the autosave.`))) return;
          void onPicked(path, "cwb");
        } })) }] : []),
      ...(hasChorus ? [{ label: lbl("FACSChorus のゲートを取り込む"), title: pick("BD FACSChorus(FACSDiscover / FACSMelody)が FCS の中に記録したゲートを、開いているサンプルの gating tree に取り込みます。長方形はそのまま、多角形は Biex の軸に描かれたものだけ近似になります。自動の Saturated / Unsaturated ゲートは取り込みません", "Imports the gates that BD FACSChorus (FACSDiscover / FACSMelody) recorded in the FCS files into the gating tree of the open samples. Rectangles are taken as they are; polygons are approximated, but only those drawn on Biex axes. The automatic Saturated / Unsaturated gates are not imported"), run: () => void importChorus() }] : []),
      ...(app?.unresolved?.length ? [{ label: lblf("見つからないデータを探す…({0})", app.unresolved.length), title: pick(`ワークスペースを開いたときに見つからなかったデータファイルを、指定したフォルダとその下から、ファイル名で探します。ゲートなどの解析は残っています。\n${app.unresolved.slice(0, 8).join("\n")}`, `Searches the chosen folder and the folders below it, by file name, for the data files that were not found when the workspace was opened. The analysis (gates and so on) is kept.\n${app.unresolved.slice(0, 8).join("\n")}`), run: () => { relinking.current = true; setNotice(pick("データのあるフォルダを開いて、「このフォルダを開く」を押してください", "Open the folder that holds the data and press \"Open this folder\"")); setPicker("open"); } }] : []),
      { label: lbl("保存…"), disabled: none, title: pick("ワークスペースを保存します。保存の画面で形式を選べます(IrisFlow のワークスペース / テンプレート、FlowJo の .wsp / .wspt / .acs)", "Saves the workspace. The format is chosen in the save window (IrisFlow workspace / template, FlowJo .wsp / .wspt / .acs)"), run: () => setPicker("save") },
      { label: lbl("画像 / レポートで保存…"), disabled: none, title: pick("画面に並んでいるプロットを 1 枚にまとめて保存するか、サンプルごとのゲーティングツリー・全ゲートのプロット・統計量をレポートにまとめます(PDF / PowerPoint / PNG / JPEG)", "Saves the plots arranged on the screen as one picture, or puts each sample's gating tree, plots of all gates and statistics into a report (PDF / PowerPoint / PNG / JPEG)"), run: () => setShowReport(true) },
      { label: lbl("方法の文の下書き… (Methods)"), disabled: none, title: pick("論文の Methods 用の文の下書きを作ります。アプリとライブラリの版、蛍光補正、軸の変換、ゲーティングの木、統計量の定義、次元圧縮・クラスタリングの条件を、ワークスペースの記録からまとめます", "Drafts the text for the Methods of a paper: the versions of the app and the libraries, the compensation, the axis transforms, the gating tree, the definitions of the statistics, and the conditions of dimension reductions and clusterings, from what the workspace records"), run: () => setShowMethods(true) },
      { label: lbl("書き出しと連結… (Export / Concatenate)"), disabled: none, title: pick("表示中のグループのサンプルから、同じ集団を FCS / CSV で書き出します(ファイル名はキーワードから付けられます)。または連結して新しいサンプルにします(全部、n サンプルごと、キーワードの値ごと)", "Exports the same population from the samples of the group shown as FCS / CSV (file names can be made from keywords), or concatenates them into a new sample (all, every n samples, or per keyword value)"), run: () => setShowExport(true) },
      { label: lbl("ワークスペースをダウンロード…"), disabled: none, title: pick("ワークスペースを、この PC にダウンロードします。形式は「保存…」と同じものから選べます(IrisFlow のワークスペース / テンプレート、FlowJo の .wsp / .wspt / .acs)。IrisFlow のワークスペースにはデータのファイルは入りません。データも一緒に持ち出すときは「まとめて保存(ZIP)」か .acs を使います", "Downloads the workspace to this computer. The formats are the same as in Save… (IrisFlow workspace / template, FlowJo .wsp / .wspt / .acs). An IrisFlow workspace does not include the data files; to take the data along, use Save everything (ZIP) or .acs"), run: () => setShowDownload(true) },
      { label: lbl("まとめて保存(ZIP)"), disabled: none, title: pick("ワークスペースと、使っているデータのファイル(元データ、まとめたサンプル、UMAP やクラスタの結果)を 1 つの ZIP にまとめてダウンロードします。別の PC でも、元のファイルが無くなっても、その ZIP から再開できます", "Downloads the workspace and the data files it uses (original data, concatenated samples, UMAP and cluster results) as one ZIP. Work can be resumed from that ZIP on another PC, or after the original files are gone"), run: () => void saveBundle() },
      ...(install.downloads ? [{ label: pick("スタンドアローン版をダウンロード…", "Download the standalone version…"), title: pick("自分の PC に入れて、サーバーなしで使える版(Windows / macOS)をダウンロードします", "Downloads the version to put on your own computer and use without a server (Windows / macOS)"), run: () => setShowStandalone(true) }] : []),
      ...(me?.enabled && me.user ? [
        { label: lblf("アカウント…({0})", me.user), title: me.admin ? pick("パスワードの変更と、パスワードを忘れた人への仮のパスワードの発行", "Change the password, and issue temporary passwords to users who forgot theirs") : pick("パスワードの変更", "Change the password"), run: () => setShowAccount(true) },
        { label: lbl("ログアウト"), title: pick("このブラウザからログアウトします。データと解析はサーバーに残り、次にログインすると続きから使えます", "Logs out of this browser. The data and analysis stay on the server; log in again to continue where you left off"), run: () => void logout() },
      ] : []),
      // the other language, named in that language
      { label: lang === "ja" ? "English" : "日本語", title: lang === "ja" ? "Show menus, buttons and labels in English. Messages from the server stay in Japanese for now. The page reloads; the workspace stays as it is." : "メニュー・ボタン・ラベルを日本語で表示します。ページを読み込み直します(ワークスペースはそのままです)。", run: () => setLang(lang === "ja" ? "en" : "ja") },
      { label: lbl("ワークスペースを閉じる"), disabled: none, danger: true, title: pick("すべてのサンプルを外して、最初の画面に戻ります。保存していない変更は失われます。元のデータのファイルは消えません", "Removes all samples and returns to the start screen. Changes that have not been saved are lost. The original data files are not deleted"), run: () => void closeWorkspace() },
    ]],
    ["編集", [
      { label: lbl("取り消す (Ctrl+Z)"), disabled: none, run: () => void history("undo") },
      { label: lbl("やり直す (Ctrl+Y)"), disabled: none, run: () => void history("redo") },
    ]],
    ["ゲート", [
      { label: lbl("グループへ適用"), disabled: !sample?.gates.length, title: applyGroupTip, run: () => void applyGroup() },
      { label: lbl("全サンプルへ適用"), disabled: !sample?.gates.length, title: pick("このサンプルのゲートを、グループに関係なく全サンプルへコピーします(各サンプルで個別に変えた形も置き換えます)", "Copies the gates of this sample to all samples, regardless of group (shapes changed on individual samples are replaced too)"), run: () => void applyGroup("all") },
    ]],
    ["ツール", [
      { label: qcRun ? lbl("品質を確認中…") : lbl("品質を確認"), disabled: !listed.length || qcRun, title: pick("表示中のグループの全サンプルで、取得の品質を確認します(PeacoQC)。イベントは除外しません", "Checks the acquisition quality of all samples of the group shown (PeacoQC). No events are removed"), run: () => void checkAllQuality() },
      { label: lbl("蛍光補正の行列"), disabled: !sample?.compensation, title: sample && !sample.compensation ? pick("このサンプルには蛍光補正の行列がありません", "This sample has no compensation matrix") : pick("表示中のサンプルの補正行列を表示・編集します", "Shows and edits the compensation matrix of the sample shown"), run: () => setShowComp(true) },
      { label: sample?.compensation ? `${sample.compensation.enabled ? "✓" : "　"} ${lbl("蛍光補正を適用(表示中のサンプル)")}` : `　${lbl("蛍光補正を適用")}`, disabled: !sample?.compensation,
        title: sample?.compensation ? pick(`${sample.compensation.detectors.length} 検出器の補正行列を、表示中のサンプルに適用するかどうかを切り替えます。FCS の $SPILLOVER は読込時に自動で適用しています`, `Switches the compensation matrix of ${sample.compensation.detectors.length} detectors on or off for the sample shown. The $SPILLOVER of an FCS file is applied automatically when it is read`) : pick("このサンプルには蛍光補正の行列がありません", "This sample has no compensation matrix"),
        run: () => { if (sample?.compensation) void setCompEnabled(!sample.compensation.enabled); } },
      { label: lbl("単染色コントロールから補正行列を計算"), disabled: none, run: () => setShowWizard(true) },
      { label: lbl("補正の確認 (CompensAID)"), disabled: !sample, title: pick("補正や unmixing のあとの値を調べ、補正の誤りが疑われるマーカーの組み合わせを示します(値は変えません)", "Examines the values after compensation or unmixing and points out the marker pairs where a compensation error is suspected (the values are not changed)"), run: () => setShowCheck(true) },
      { label: lbl("スペクトル"), disabled: !sample, run: () => setShowUnmix(true) },
      { label: lbl("キーワードを表示・編集"), disabled: !sample, run: () => setShowKeywords(true) },
      { label: lbl("プレート… (Plate Editor)"), disabled: !sample, title: pick("サンプルをウェルの位置に並べて、選んだウェルにキーワードを付けます(希釈系列も)。統計量をプレートのヒートマップで見ることもできます", "Places the samples at their well positions and adds keywords to the selected wells (dilution series too). Statistics can also be viewed as a plate heat map"), run: () => setShowWells(true) },
    ]],
    ["解析", [
      { label: lbl("統計量を追加… (Add Statistic)"), disabled: !sample?.gates.length, title: sample?.gates.length ? pick("統計量・集団・パラメータを選んで、集団の下に統計量のノードを追加します", "Choose a statistic, a population and a parameter to add a statistic node under the population") : pick("先にゲートを作ってください", "Make a gate first"), run: () => setShowStat(true) },
      { label: lbl("統計テーブル"), disabled: none, run: () => setShowTable(true) },
      { label: lbl("サンプル間の比較…"), disabled: none, title: pick("ゲートで作った集団の割合や MFI を、サンプルごと・条件(群)ごとに並べて見ます。対象は左で選んでいるグループ。検定はせず、metis 用の表を書き出せます", "Shows the percentages and MFIs of gated populations side by side, per sample and per condition (group). Covers the group selected on the left. No statistical tests are run; tables for metis can be exported"), run: () => setShowGateCmp(true) },
      // the methods by kind, as in the right-click menu of a population (they compute on the population shown)
      ...([[pick("次元圧縮", "Dimensionality reduction"), ["umap", "tsne", "optsne", "pacmap"]], [pick("クラスタリング", "Clustering"), ["flowsom", "leiden", "phenograph"]]] as [string, ReduceMethod[]][]).map(([group, ms]) => ({
        label: group, disabled: !sample, title: pick("いま開いている集団で計算し、結果を新しいパラメータとして追加します(使うパラメータと設定を選ぶ画面が開きます)。集団の右クリックからも選べます", "Computes on the population shown and adds the result as new parameters (a window opens to choose the parameters and settings). Also in a population's right-click menu"),
        sub: REDUCE_METHODS.filter(([m]) => ms.includes(m)).map(([m, t]) => ({ label: `${t}…`, run: () => { if (sample) setReduce({ sid: sample.id, gateId: sample.gates.some((g) => g.id === cur.popId) ? cur.popId : null, method: m }); } })),
      })),
      { label: lbl("派生パラメータ…(比・差など)"), disabled: !sample, title: pick("ほかのパラメータから計算した値(比、差など)を、新しいパラメータとして追加します", "Adds a value computed from other parameters (a ratio, a difference, ...) as a new parameter"), run: () => setShowDerived(true) },
      { label: lbl("組み合わせゲートの図…"), disabled: !sample, title: pick("組み合わせゲート(同じ親の集団を 2〜6 個選んで右クリック)で作った集団の割合を、組み合わせごとの棒グラフと、陽性のマーカーの数の内訳で見ます", "Shows the shares of the populations made with Combination gates (select 2 to 6 populations with the same parent and right-click): bars per combination and the breakdown by number of positive markers"), run: () => setShowCombos(true) },
      { label: lbl("N × N のプロット…(パラメータの総当たり)"), disabled: !sample, title: pick("いま開いている集団について、選んだパラメータのすべての組を小さな密度プロットで並べます。升目をクリックすると、その 2 軸をメインのプロットで開きます", "Small density plots of every pair of the chosen parameters, for the population shown. Click a cell to open its two axes in the main plot"), run: () => setShowNByN(true) },
      { label: lbl("キネティクス…(時間に沿った推移)"), disabled: !sample || !sample.channels.some((c) => c.kind === "time"), title: sample && !sample.channels.some((c) => c.kind === "time") ? pick("このサンプルには Time のパラメータがありません", "This sample has no Time parameter") : pick("いま開いている集団で、パラメータの中央値を時間に沿って描きます(Ca flux など)。平滑化、基線、ピーク、曲線下面積", "Draws the median of a parameter along time for the population shown (calcium flux, ...): smoothing, baseline, peak, area under the curve"), run: () => setShowKinetics(true) },
      // the result views of the advanced analysis are of use without going through its steps: straight to them
      (() => {
        const c = !sample ? null : cur.cluster && isClusterParam(sample, cur.cluster) ? cur.cluster : isClusterParam(sample, cur.x) ? cur.x : sample.channels.map((o) => o.name).find((n) => isClusterParam(sample, n)) ?? null;
        return { label: lbl("クラスタの結果を見る…(ヒートマップ・violin・件数)"), disabled: !c, title: c ? pick(`クラスタ(${c})ごとのマーカーのヒートマップ、分布(violin)、件数を開きます。「高度な解析」の手順を進めなくても使えます`, `Opens the heat map of the markers, the distributions (violins) and the counts per cluster (${c}). No need to go through the steps of the advanced analysis`) : pick("このサンプルにクラスタリングの結果がありません", "This sample has no clustering result"),
          run: () => { if (sample && c) { setAdvStart({ sid: sample.id, cluster: c }); setShowAdvanced(true); } } };
      })(),
      { label: lbl("高度な解析(手順に沿って進める)"), disabled: !sample, title: pick("複数サンプルをまとめる、項目の選別とスケーリング、クラスタの結果と比較、バッチ補正", "Combining samples, choosing and scaling parameters, cluster results and comparison, batch correction"), run: () => setShowAdvanced(true) },
    ]],
    ["ヘルプ", [
      // the manual is on GitHub, in the language of the screen; it opens in a new tab
      { label: lbl("マニュアル(GitHub で開く)"), title: pick("マニュアルを新しいタブで開きます(インターネット接続が必要です)", "Opens the manual in a new tab (needs an internet connection)"),
        run: () => { window.open(lang === "ja" ? "https://github.com/Manabe-lab/irisflow/blob/main/docs/manual/ja/README.md" : "https://github.com/Manabe-lab/irisflow/blob/main/docs/manual/README.md", "_blank", "noopener"); } },
      { label: lbl("キー操作の一覧…"), run: () => setShowHelp(true) },
    ]],
  ];

  return (
    <div className="app">
      <header className="toolbar">
        <SidePanel id="commands" side="left" inline="tb-part" className="toolbar tb-float" title={lbl("メニュー")} floatSize={[720, 84]}
          before={<button type="button" className="lang-switch" aria-label="Language / 言語"
            title={lang === "ja" ? "Show menus, buttons and labels in English (the page reloads; the workspace stays as it is)" : "メニュー・ボタン・ラベルを日本語で表示します(ページを読み込み直します。ワークスペースはそのままです)"}
            onClick={() => setLang(lang === "ja" ? "en" : "ja")}>{lang === "ja" ? "English" : "日本語"}</button>}>
        {/* the logo belongs to the menu part and goes with it when that part floats or moves to a window */}
        <div className="brand"><img className="brand-logo" src="./logo.png" alt="" />IrisFlow</div>
        <div className="group menus" role="menubar">
          {topMenus.map(([name, items]) => (
            <button key={name} type="button" role="menuitem" aria-haspopup="menu" aria-expanded={menu?.from === name} className={menu?.from === name ? "active" : ""}
              onPointerDown={(e) => e.stopPropagation()}
              onClick={(e) => { const r = e.currentTarget.getBoundingClientRect(); setMenu(menu?.from === name ? null : { x: r.left, y: r.bottom + 2, items, from: name, win: winOf(e) }); }}
              onPointerEnter={(e) => { if (menu?.from && menu.from !== name) { const r = e.currentTarget.getBoundingClientRect(); setMenu({ x: r.left, y: r.bottom + 2, items, from: name, win: winOf(e) }); } }}>{lbl(name)}</button>
          ))}
        </div>
        <div className="sep" />
        <div className="group">
          <button type="button" onClick={() => void history("undo")} disabled={!app?.samples.length} title={lbl("取り消す (Ctrl+Z)")}>{lbl("取り消す")}</button>
          <button type="button" onClick={() => void history("redo")} disabled={!app?.samples.length} title={lbl("やり直す (Ctrl+Y / Ctrl+Shift+Z)")}>{lbl("やり直す")}</button>
          <button type="button" onClick={() => setShowTable(true)} disabled={!app?.samples.length}>{lbl("統計テーブル")}</button>
          <button type="button" aria-pressed={layoutTab} className={layoutTab ? "active" : ""} disabled={!sample}
            title={layoutWin ? pick("レイアウトは別のウィンドウに出ています。クリックでそのウィンドウを前に出します", "The layout is open in a separate window. Click to bring that window to the front") : layoutTab ? pick("グラフの画面に戻ります", "Returns to the graph screen")
              : pick("プロットを 1 枚の紙面に並べます。「サンプルと集団」から集団をドラッグして置けます。もう一度押すとグラフに戻ります", "Arranges plots on one page. Populations can be dragged there from Samples and populations. Press again to return to the graphs")}
            onClick={() => { if (layoutTab) setView("graph"); else openLayout(); }}>{lbl("レイアウト")}{layoutWin ? " ↗" : ""}</button>
        </div>
        </SidePanel>
        <div className="row-break" />
        <SidePanel id="tools" side="left" inline="tb-part" className="toolbar tb-float" title={lbl("ゲートの道具")} floatSize={[430, 96]}>
        <div className="group tools">
          {TOOLS.map(([t, name, tip]) => [t, lbl(name), lbl(tip)] as const).map(([t, label, hint]) => (
            <button key={t} type="button" className={`${tool === t ? "active" : ""}${TOOL_ICON[t] ? " icon" : ""}`} aria-label={label} aria-pressed={tool === t} title={TOOL_ICON[t] ? `${label}: ${hint}` : hint}
              onClick={() => setTool(tool === t ? "select" : t)} disabled={!sample || !toolOk(t)}>
              {TOOL_ICON[t] ? <svg viewBox="0 0 20 20" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinejoin="round" strokeLinecap="round" aria-hidden="true">{TOOL_ICON[t]}</svg> : label}
            </button>
          ))}
        </div>
        {tool === "auto" && (
          <label className="check">
            <span>{lbl("囲む範囲")}</span>
            <select aria-label={lbl("オートゲートの範囲")} value={autoLevel} onChange={(e) => setAutoLevel(Number(e.target.value))}>
              {[0.5, 0.7, 0.8, 0.9, 0.95].map((v) => <option key={v} value={v}>{Math.round(v * 100)}%</option>)}
            </select>
          </label>
        )}
        <div className="hint">{tool === "select" ? lbl(IDLE_HINT) : `${lbl(TOOLS.find(([t]) => t === tool)?.[2] ?? "")} ${lbl("(もう一度押すか Esc で道具を戻す)")}`}</div>
        </SidePanel>
      </header>

      <div className="body">
        <SidePanel id="left" side="left" className="left" title={lbl("サンプルと集団")} minWidth={kwCols.length ? Math.min(345 + kwCols.reduce((a, k) => a + kwW(k) + 6, 0), 760) : undefined}>
          <div className="fold-bar">
            <button type="button" className="fold-all" title={pick("すべてのグループと、各サンプルのゲートを開きます", "Expands all groups and the gates of every sample")} onClick={() => foldAll(true)}>{lbl("▼ すべて開く")}</button>
            <button type="button" className="fold-all" title={pick("すべてのグループをたたみます", "Collapses all groups")} onClick={() => foldAll(false)}>{lbl("▶ すべてたたむ")}</button>
            <select className="fold-all sort" aria-label={lbl("サンプルの並べ替え")} value="" disabled={!app || app.samples.length < 2}
              title={pick("表示中のグループのサンプルを並べ替えます。名前は数字を数として比べます(A2 は A10 の前)。値のないサンプルは最後。「取り消す」で戻せます", "Sorts the samples of the group shown. Numbers in names are compared as numbers (A2 before A10). Samples without a value come last. Undo restores the order")}
              onChange={(e) => { const [by, dir] = e.target.value.split("|"); if (by) api.sortSamples(by, dir === "d", curGroup === ALL_SAMPLES ? null : curGroup).then(setApp).catch(fail); }}>
              <option value="">{lbl("並べ替え…")}</option>
              <option value="name|a">{lbl("名前 ↑")}</option>
              <option value="name|d">{lbl("名前 ↓")}</option>
              <option value="date|a">{lbl("測定日時 古い順")}</option>
              <option value="date|d">{lbl("測定日時 新しい順")}</option>
              <option value="events|a">{lbl("イベント数 少ない順")}</option>
              <option value="events|d">{lbl("イベント数 多い順")}</option>
              {sortKeywords.length > 0 && <optgroup label={lbl("キーワード(サンプル間で値が違うもの)")}>
                {sortKeywords.flatMap((k) => [<option key={`${k}a`} value={`keyword:${k}|a`}>{k} ↑</option>, <option key={`${k}d`} value={`keyword:${k}|d`}>{k} ↓</option>])}
              </optgroup>}
            </select>
            <button type="button" className="fold-all" disabled={!listed.length || qcRun}
              title={pick("表示中のグループの全サンプルで、取得の品質を確認します。PeacoQC を既定の設定で蛍光の全パラメータにかけ、除外される割合で丸に色を付けます。イベントは除外しません。1 サンプルあたり数秒〜十数秒かかります", "Checks the acquisition quality of all samples of the group shown. PeacoQC is run with its default settings on all fluorescence parameters, and the circle is coloured by the percentage of events it would remove. No events are removed. Takes from a few seconds to a few tens of seconds per sample")}
              onClick={() => void checkAllQuality()}>{qcRun ? lbl("品質を確認中…") : lbl("● 品質を確認")}</button>
          </div>
          {app && app.samples.length > 0 && (
            <div className="groups-pane">
              <div className="head"><span className="grow">{lbl("グループ")}</span>
                <button type="button" className="fold-all" disabled={!sample?.gates.length} title={applyGroupTip} onClick={() => void applyGroup()}>{lbl("グループへ適用")}</button>
                <button type="button" className="fold-all" title={pick("新しいグループを作ります。1 つのサンプルを複数のグループに入れられます", "Creates a new group. A sample can be in several groups")} onClick={() => setGroupDialog({ old: null })}>{lbl("＋ グループ作成")}</button>
              </div>
              {app.groups.map((g) => (
                <div key={g.name} role="button" tabIndex={0} className={`row group-row${curGroup === g.name ? " selected" : ""}${dropGroup === g.name ? " drop" : ""}`}
                  title={g.name === ALL_SAMPLES ? pick("全サンプルが常に入っているグループです。集団をここへドラッグすると全サンプルへ適用します", "The group that always contains all samples. Drag a population here to apply it to all samples")
                    : pick("クリックでこのグループのサンプルを表示。ダブルクリックで名前・色・入れるサンプルを変更。サンプルをここへドラッグするとこのグループにも入ります(元のグループにも残ります)。集団をドラッグするとこのグループへ適用します", "Click to list the samples of this group. Double-click to change its name, colour and member samples. Drag a sample here to add it to this group as well (it stays in its original group). Drag a population here to apply it to this group")}
                  onClick={() => setCurGroup(g.name)} onDoubleClick={() => setGroupDialog({ old: g.name })}
                  onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); setCurGroup(g.name); } }}
                  onDragOver={(e) => { if (e.dataTransfer.types.includes("application/x-cytowb")) { e.preventDefault(); setDropGroup(g.name); } }}
                  onDragLeave={() => setDropGroup((v) => (v === g.name ? null : v))}
                  onDrop={(e) => { e.preventDefault(); setDropGroup(null); void onDropGroup(e.dataTransfer.getData("application/x-cytowb"), g.name); }}>
                  <span className="group-dot" style={{ background: g.color ?? "var(--muted)" }} />
                  <span className="grow strong">{g.name}</span>
                  {!!g.criteria?.length && <span className="live" title={pick(`ライブグループ: あとから追加したサンプルも、条件(${g.criteria.map((c) => `${c.field === "name" ? "サンプル名" : c.field} ${({ has: "を含む", hasnt: "を含まない", eq: "=", ne: "≠" })[c.op]} ${c.value}`).join(" かつ ")})に合えば自動で入ります`,
                    `Live group: samples added later also join automatically when they meet the criteria (${g.criteria.map((c) => `${c.field === "name" ? lbl("サンプル名") : c.field} ${({ has: lbl("を含む"), hasnt: lbl("を含まない"), eq: "=", ne: "≠" })[c.op]} ${c.value}`).join(" and ")})`)}>{lbl("ライブ")}</span>}
                  <label className="sync" title={pick("入れると、グループのゲートを 1 サンプルで動かしたとき、このグループの全サンプルが同じに動きます。切\(既定\)では、動かしたサンプルだけが変わります", "When on, moving a group gate on one sample moves it the same way on all samples of this group. When off (the default), only the sample where it was moved changes")}
                    onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => e.stopPropagation()}>
                    <input type="checkbox" aria-label={pick(`${g.name} を同期`, `Sync ${g.name}`)} checked={app.synced.includes(g.name)} onChange={(e) => void setSync(g.name, e.target.checked)} />
                    <span>{lbl("同期")}</span>
                  </label>
                  <span className="num count">{g.count}</span>
                </div>
              ))}
            </div>
          )}
          <div className="head">{searching || sampleQuery ? (
            <span className="grow sample-search">
              <input type="search" autoFocus aria-label={lbl("サンプルを検索")} placeholder={lbl("サンプルを検索(名前・キーワードの値)")} value={sampleQuery}
                title={pick("サンプル名か、キーワードの値に、入れた語をすべて含むサンプルだけを一覧に出します(空白で区切ると複数の語)。一覧の表示だけが変わり、グループの中身や「グループへ適用」の対象は変わりません。Esc で検索をやめます", "Lists only the samples whose name or keyword values contain every word typed (separate words with spaces). Only the list changes; the group and what \"apply to group\" covers stay the same. Esc ends the search")}
                onChange={(e) => setSampleQuery(e.target.value)} onBlur={() => { if (!sampleQuery) setSearching(false); }}
                onKeyDown={(e) => { if (e.key === "Escape") { setSampleQuery(""); setSearching(false); } e.stopPropagation(); }} />
              {sampleQuery && <span className="muted">{shownSamples.length} / {listed.length}</span>}
            </span>
          ) : (
            <span className="grow">{lbl("サンプルと集団")}{curGroup !== ALL_SAMPLES ? `(${curGroup})` : ""}
              {app && listed.length > 0 && <button type="button" className="search-btn" aria-label={lbl("サンプルを検索")} title={pick("サンプルを名前やキーワードの値で検索します(Ctrl+F)", "Search the samples by name or keyword value (Ctrl+F)")} onClick={() => setSearching(true)}>
                <svg viewBox="0 0 12 12" width="11" height="11" aria-hidden="true"><circle cx="5" cy="5" r="3.4" fill="none" stroke="currentColor" strokeWidth="1.4" /><line x1="7.6" y1="7.6" x2="11" y2="11" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" /></svg>
              </button>}
            </span>
          )}{kwCols.map((k) => <span key={k} className="kwcol" style={{ width: kwW(k) }} title={pick(`キーワード ${k}(「ツール」→「キーワードを表示・編集」で列を選べます。右端をドラッグすると幅が変わり、ダブルクリックで元の幅に戻ります)`, `Keyword ${k} (choose the columns in Tools → View / edit keywords. Drag the right edge to change the width, double-click it to reset)`)}><span className="kwcol-text">{k}</span><span className="kwcol-grip" onPointerDown={(e) => dragKwWidth(k, e)} onDoubleClick={() => setKwWidth(k, null)} /></span>)}<span className="pct" title={pick("親の集団に対する割合(%)", "Percentage of the parent population (%)")}>Statistic</span><span className="count" title={pick("イベントの数", "Number of events")}>#Cells</span></div>
          {app && sampleQuery && listed.length > 0 && !shownSamples.length && <div className="empty">{lbl("検索に合うサンプルがありません")}</div>}
          {app && shownSamples.map((s) => (
            <div key={s.id}>
              <div role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); (e.currentTarget as HTMLElement).click(); } }} data-row={`s:${s.id}`} className={`row sample${flash === `s:${s.id}` ? " flash" : ""}${multi.includes(`s:${s.id}`) ? " multi" : ""}${s.id === sid && popId === null && !selId ? " selected" : ""}${dropBefore === s.id ? " drop-before" : ""}`}
                onDragOver={(e) => { if (dragKind.current === "sample" && e.dataTransfer.types.includes("application/x-cytowb")) { e.preventDefault(); setDropBefore(s.id); } }}
                onDragLeave={() => setDropBefore((v) => (v === s.id ? null : v))}
                onDrop={(e) => {
                  if (dragKind.current !== "sample") return;
                  e.preventDefault(); setDropBefore(null);
                  try { // dropped on a sample: placed just above it (and into its group)
                    const d = JSON.parse(e.dataTransfer.getData("application/x-cytowb")) as { sid: string };
                    if (d.sid !== s.id) api.moveSample(d.sid, s.id).then(setApp).catch(fail);
                  } catch (err) { fail(err); }
                }}
                onDragEnd={() => { dragKind.current = null; setDropGroup(null); setDropBefore(null); }}
                draggable onDragStart={(e) => { dragKind.current = "sample"; e.dataTransfer.setData("text/plain", s.name); e.dataTransfer.setData("application/x-cytowb", JSON.stringify({ kind: "sample", sid: s.id, sids: multi.includes(`s:${s.id}`) ? multi.filter((k) => k.startsWith("s:")).map((k) => k.slice(2)) : undefined })); e.dataTransfer.setData("application/x-irisflow-pop", JSON.stringify({ sid: s.id, lineage: null })); e.dataTransfer.effectAllowed = "copyMove"; }}
                onContextMenu={(e) => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, items: multi.length > 1 && multi.includes(`s:${s.id}`) ? multiMenu() : sampleMenu(s), win: winOf(e) }); }}
                title={freePanels ? pick("クリックで、選択中のプロットをこのサンプルに切り替えます。ダブルクリックで、このサンプルのプロットを新しく開きます", "Click to switch the selected plot to this sample. Double-click to open a new plot of this sample") : undefined}
                onDoubleClick={() => { if (!freePanels) return; window.clearTimeout(clickTimer.current); openPop(null, undefined, s, stepAxes(s, null)); }}
                onClick={(e) => {
                  if (pickRow(e, `s:${s.id}`)) return;
                  if (s.id === sid) { if (!freePanels) updPanel(cur.id, { popId: null, ...stepAxes(s, null) }); setSelId(null); return; }
                  if (!freePanels) { goSample(s); return; }
                  window.clearTimeout(clickTimer.current);
                  clickTimer.current = window.setTimeout(() => goSample(s), 260);
                }}>
                <Twisty open={folded[`s:${s.id}`] ?? s.id === sid} hidden={!s.gates.length} label={s.name} onToggle={() => fold(`s:${s.id}`, !(folded[`s:${s.id}`] ?? s.id === sid))} />
                {/* FlowJo's sample badges, left of the name: marker (diamond: this sample is in a plot; solid = the selected plot),
                    properties (circle), compensation (square: filled lattice = a matrix is applied) */}
                {(() => {
                  const active = (sampleOfPanel(cur) ?? sample)?.id === s.id, shown = active || panels.some((p) => (sampleOfPanel(p) ?? sample)?.id === s.id);
                  return (
                    <span className="sbadge marker" aria-label={active ? pick(`${s.name}: 選択中のプロットに表示中`, `${s.name}: shown in the selected plot`) : shown ? pick(`${s.name}: プロットに表示中`, `${s.name}: shown in a plot`) : undefined}
                      title={active ? pick("選択中のプロットに表示しているサンプルです", "This sample is shown in the selected plot") : shown ? pick("プロットに表示しているサンプルです(そのプロットは選択中ではありません)", "This sample is shown in a plot (not the selected one)") : undefined}>
                      {shown && <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M6 1.2 10.8 6 6 10.8 1.2 6Z" fill={active ? "#0072B2" : "none"} stroke="#0072B2" strokeWidth="1.3" /></svg>}
                    </span>
                  );
                })()}
                <span role="button" tabIndex={-1} className="sbadge" aria-label={pick(`${s.name} のプロパティ`, `Properties of ${s.name}`)}
                  title={pick(`${s.quality ? `取得の品質: ${qualityLevel(s.quality)!.label}(PeacoQC で除外される割合 ${s.quality.removed_pct.toFixed(1)}%)。` : "取得の品質は未確認。"}ダブルクリック: 品質を確認し、サンプルのプロパティ(取得の情報、装置の設定、蛍光補正、キーワード)を開きます`,
                    `${s.quality ? `Acquisition quality: ${qualityLevel(s.quality)!.label} (PeacoQC would remove ${s.quality.removed_pct.toFixed(1)}% of events). ` : "Acquisition quality not checked yet. "}Double-click: check the quality and open the sample properties (acquisition information, instrument settings, compensation, keywords)`)}
                  onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => { e.stopPropagation(); setPropsOf(s.id); }}>
                  <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><circle cx="6" cy="6" r="4.6" fill={qualityLevel(s.quality)?.color ?? "none"} stroke={qualityLevel(s.quality)?.color ?? "currentColor"} strokeWidth="1.2" /></svg>
                </span>
                <span role="button" tabIndex={-1} className={`sbadge${s.compensation?.enabled ? " on" : ""}`} aria-label={pick(`${s.name} の蛍光補正: ${s.compensation?.enabled ? lbl("適用中") : lbl("未適用")}`, `Compensation of ${s.name}: ${s.compensation?.enabled ? lbl("適用中") : lbl("未適用")}`)}
                  title={s.compensation?.enabled ? pick("蛍光補正の行列を適用中。ダブルクリックで行列を表示・編集", "The compensation matrix is applied. Double-click to view / edit the matrix")
                    : s.compensation ? pick("蛍光補正の行列はありますが未適用です。ダブルクリックで行列を表示・編集", "There is a compensation matrix, but it is not applied. Double-click to view / edit the matrix") : pick("蛍光補正の行列がありません", "No compensation matrix")}
                  onClick={(e) => e.stopPropagation()} onDoubleClick={(e) => { e.stopPropagation(); if (s.compensation) { goSample(s); setShowComp(true); } else setNotice(pick(`${s.name} には蛍光補正の行列がありません`, `${s.name} has no compensation matrix`)); }}>
                  <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true">
                    <rect x="1.2" y="1.2" width="9.6" height="9.6" fill="none" stroke="currentColor" strokeWidth="1.2" />
                    {s.compensation?.enabled && <path d="M4.4 1.2v9.6M7.6 1.2v9.6M1.2 4.4h9.6M1.2 7.6h9.6" stroke="currentColor" strokeWidth="1" />}
                  </svg>
                </span>
                <span className="grow strong">{s.name}</span>
                {/* only the exception is marked: a CSV file has no keywords, no compensation matrix and no display settings of its own */}
                {s.name.toLowerCase().endsWith(".csv") && <span className="badge" title={pick("CSV から読み込んだサンプル。FCS と違い、キーワード・蛍光補正の行列・表示の設定がファイルに入っていません", "A sample read from a CSV file. Unlike FCS, the file carries no keywords, compensation matrix or display settings")}>CSV</span>}
                {/* no badge for what an analysis added (UMAP, clusters): the results have their own rows below the population */}
                {kwCols.map((k) => <span key={k} className="kwcol" style={{ width: kwW(k) }} title={`${k}: ${s.keywords[k] ?? ""}\n${pick("ダブルクリックで値を書き換えます", "Double-click to edit the value")}`}
                  onDoubleClick={(e) => { e.stopPropagation(); window.clearTimeout(clickTimer.current); setKwQuick({ sids: multi.includes(`s:${s.id}`) ? multi.filter((m) => m.startsWith("s:")).map((m) => m.slice(2)) : [s.id], key: k }); }}>{s.keywords[k] ?? ""}</span>)}
                <span className="pct" />
                <span className="num count">{fmt(s.n_events)}</span>
              </div>
              {(folded[`s:${s.id}`] ?? s.id === sid) && (
                <GateRows flash={flash} sample={s} parent={null} depth={0} selId={s.id === sid ? selId : null} popId={s.id === sid ? popId : null} multi={multi} folded={folded} onFold={(k, open) => fold(k, open ? null : true)}
                  groupColor={app?.groups.find((g) => g.name === (curGroup !== ALL_SAMPLES && s.groups.includes(curGroup) ? curGroup : s.groups[0]))?.color ?? null}
                  onClick={(g, e) => {
                    if (pickRow(e, `g:${s.id}:${g.id}`)) return;
                    window.clearTimeout(clickTimer.current);
                    if (!freePanels) { viewPop(s, g); return; } // free placement: wait, a double click opens a window of its own
                    clickTimer.current = window.setTimeout(() => viewPop(s, g), 260);
                  }}
                  onOpen={(g) => { window.clearTimeout(clickTimer.current); if (freePanels) openPop(g.id, undefined, s, stepAxes(s, g.id)); else viewPop(s, g); }}
                  onStatMenu={(e, g, i) => { e.preventDefault(); setMenu({ x: e.clientX, y: e.clientY, items: statMenu(s, g, i), win: winOf(e) }); }}
                  onRun={(r) => openRun(s, r)}
                  onRunMenu={(e, r) => setMenu({ x: e.clientX, y: e.clientY, items: runMenu(s, r), win: winOf(e) })}
                  onMenu={(e, g) => {
                    e.preventDefault();
                    if (multi.length > 1 && multi.includes(`g:${s.id}:${g.id}`)) { setMenu({ x: e.clientX, y: e.clientY, items: multiMenu(), win: winOf(e) }); return; }
                    viewPop(s, g); setMenu({ x: e.clientX, y: e.clientY, items: gateMenu(s, g, { x: e.clientX, y: e.clientY, win: winOf(e) }), win: winOf(e) });
                  }} />
              )}
            </div>
          ))}
          {app && app.samples.length > 0 && !listed.length && <div className="empty">{pick("このグループにはまだサンプルがありません。「All Samples」を選び、サンプルをこのグループの行へドラッグするか、グループをダブルクリックして選びます", "This group has no samples yet. Choose All Samples and drag samples onto this group's row, or double-click the group to choose them")}</div>}
          {!app?.samples.length && <div className="empty">{lbl("「開く / 追加」から FCS ファイルかフォルダを選んでください")}</div>}
        </SidePanel>

        <main className={`center${dropping ? " dropping" : ""}${layoutTab ? " layout-on" : ""}`}
          onDragOver={(e) => { if (hasFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; if (!dropping) setDropping(true); } }}
          onDragLeave={(e) => { if (e.currentTarget === e.target || !e.currentTarget.contains(e.relatedTarget as Node | null)) setDropping(false); }}
          onDrop={(e) => { if (hasFiles(e)) { e.preventDefault(); void onDropFiles(e.dataTransfer); } }}>
          {layoutTab && app && sample && <Layout key="tab" app={app} sample={sample} mode="tab" onReveal={reveal} onSample={(s) => putSample(s, false)} onDetach={(tab) => void detachLayout(tab)} onAttach={() => undefined} onBack={() => setView("graph")} onNotice={setNotice} />}
          {sample && (
            <div className="center-bar">
              <label className="check" title={pick("プロットを好きな位置と大きさで置きます。見出しをドラッグで移動、右下のつまみで大きさ変更(Alt でスナップなし)", "Places plots at any position and size. Drag the header to move a plot, drag the handle at the bottom right to resize it (Alt: no snapping)")}>
                <input type="checkbox" checked={freePanels} onChange={(e) => toggleFree(e.target.checked)} /><span>{lbl("プロットを自由に配置")}</span>
              </label>
              <label className="check" title={pick("生の検出器(アンミキシング前の UV1 (375)-A など)、パルス形状(検出器ごとの -H / -W / -T)、装置の管理項目(Sorted、DropId など)も軸の選択肢に出します。ふだんの解析には使わない項目です。スペクトルの画面は、この設定に関係なく生の検出器を使います", "Also offers raw detectors (before unmixing, such as UV1 (375)-A), pulse shape (-H / -W / -T of each detector) and the instrument's bookkeeping parameters (Sorted, DropId and so on) as axes. These are not used in ordinary analysis. The spectra window uses the raw detectors regardless of this setting")}>
                <input type="checkbox" checked={allParams} onChange={(e) => { setAllParams(e.target.checked); try { localStorage.setItem(ALL_PARAMS, e.target.checked ? "1" : "0"); } catch { /* storage unavailable */ } }} /><span>{lbl("解析に使わない項目も軸に出す")}</span>
              </label>
              {freePanels && <button type="button" className="crumb" title={pick("大きさを初期値に戻し、開いた順に格子へ並べます", "Resets the sizes and arranges the plots in a grid, in the order they were opened")} onClick={arrangePanels}>{lbl("整列")}</button>}
              {freePanels && <button type="button" className="crumb" title={pick("サンプルごとに 1 行にまとめ、その中でプロットを左から並べます。大きさは変えません。画面の幅に入らない行は、重ねて 1 行に収めます", "Puts the plots of each sample in one row, left to right. Sizes are not changed. A row too wide for the screen is overlapped to fit in one row")} onClick={arrangeBySample}>{lbl("サンプルごとに 1 行")}</button>}
            </div>
          )}
          {sample && panels.every((p) => p.x && p.y) ? (
            <div className={freePanels ? "panels free" : `panels n${Math.min(panels.length, 3)}`}
              style={freePanels ? { width: Math.max(...panels.map((o) => (o.fx ?? 0) + (o.fw ?? PANEL_W))) + 12, height: Math.max(...panels.map((o) => (o.fy ?? 0) + panelH(o.fw ?? PANEL_W))) + 12 } : undefined}>
              {panels.map((p) => {
                const ps = sampleOfPanel(p) ?? sample;
                const pNames = ps === sample ? chNames : new Set([...ps.channels.map((c) => c.name), ...(ps.compensation?.detectors ?? []).map((d) => d + RAW)]);
                const pGroups = axisGroupsOf(ps, [p.x, p.y]);
                const pPop = ps.gates.find((g) => g.id === p.popId) ?? null;
                const pPath: typeof ps.gates = [];  // the population and its ancestors, outermost first (as FlowJo's graph window shows them)
                for (let g = pPop; g; g = ps.gates.find((o) => o.id === g!.parent_id) ?? null) pPath.unshift(g);
                const hist = p.y === HIST;
                // a channel can disappear (e.g. recomputed unmixing switched off): wait for the axes to be reset
                const ready = pNames.has(p.x) && (hist || pNames.has(p.y));
                return (
                  <section key={p.id} data-panel={p.id} className={`panel${p.id === cur.id && panels.length > 1 ? " active" : ""}${p.id === flashId ? " flash" : ""}`}
                    style={freePanels && p.fx != null ? { left: p.fx, top: p.fy, width: p.fw } : undefined}
                    onPointerDownCapture={() => { if (p.id !== activeId) { setActiveId(p.id); if (ps.id !== sid) { setSid(ps.id); setSelId(null); } } }}>
                    <div className="panel-head" title={freePanels ? pick("ここをドラッグするとプロットを動かせます", "Drag here to move the plot") : undefined} onPointerDown={(e) => dragPanel(e, p, "move")}>
                      <button type="button" className="crumb" disabled={!pPop} onClick={() => { updPanel(p.id, { popId: pPop?.parent_id ?? null }); setSelId(p.popId); }}>{lbl("▲ 親へ")}</button>
                      <button type="button" className="crumb" aria-label={lbl("前のサンプル")} title={pick("前のサンプル(同じ集団・同じ軸のまま)", "Previous sample (same population and axes)")} disabled={groupSamples.length < 2} onClick={() => stepSample(-1)}>◀</button>
                      <button type="button" className="crumb" aria-label={lbl("次のサンプル")} title={pick("次のサンプル(同じ集団・同じ軸のまま)", "Next sample (same population and axes)")} disabled={groupSamples.length < 2} onClick={() => stepSample(1)}>▶</button>
                      <div className="grow title path" title={[ps.name, ...pPath.map((g) => g.name)].join(" › ") + ` · ${fmt(pPop ? pPop.count : ps.n_events)}`}>
                        {/* the population and its count always stay readable; the sample name and the ancestors give way first */}
                        <span className="muted shrink">{"\u200E" + [ps.name, ...pPath.slice(0, -1).map((g) => g.name)].join(" › ") + " ›\u200E"}</span>
                        <strong>{pPop ? pPop.name : lbl("すべてのイベント")}</strong>
                        <span className="muted num">· {fmt(pPop ? pPop.count : ps.n_events)}</span>
                      </div>
                      {hist ? (
                        <>
                          <select aria-label={lbl("表示方法")} className="mode" value={p.cdf ? "cdf" : "hist"} onChange={(e) => updPanel(p.id, { cdf: e.target.value === "cdf" })}>
                            <option value="hist">{lbl("ヒストグラム")}</option><option value="cdf">{lbl("累積(CDF)")}</option>
                          </select>
<MfiButton hist value={p.mfi} groups={[]} onChange={(v) => updPanel(p.id, { mfi: v ?? undefined })} />
                          {groupSamples.length > 1 && (
                            <label className="check">
                              <input type="checkbox" checked={p.overlayOn} onChange={(e) => updPanel(p.id, { overlayOn: e.target.checked })} />
                              <span>{lbl("グループを重ねる")}</span>
                            </label>
                          )}
                        </>
                      ) : (
                        <>
                          <ModeButton map={isMap(p)} value={p.mode} onChange={(v) => {
                            const mode = v as PlotMode;
                            // colouring by a parameter starts with the first one that is not on an axis
                            const first = pGroups.flatMap(([, opts]) => opts).find((o) => o.value !== p.x && o.value !== p.y)?.value;
                            updPanel(p.id, mode === "feature" && !p.color && first ? { mode, color: first } : { mode });
                          }} marks={{ pops: markPops(ps), onPop: (l) => setBackgate(backgate.includes(l) ? backgate.filter((o) => o !== l) : [...backgate, l]), onClear: () => setBackgate([]),
                            palettes: Object.entries(MARK_PALETTES).map(([key, v]) => ({ key, name: v.name, colors: v.colors })), palette: markPalette, onPalette: setMarkPalette,
                            custom: customPalette, onCustom: setCustomPalette, colorAt: markColor,
                            clusters: [...new Set([...CLUSTER_PARAMS, ...runsOf(ps).filter((r) => r.k && r.kept).flatMap((r) => r.parameters)])].filter((n) => ps.channels.some((c) => c.name === n)), cluster: p.cluster && ps.channels.some((c) => c.name === p.cluster) ? p.cluster : null, onCluster: (c) => updPanel(p.id, { cluster: c ?? undefined }),
                            under: p.under && p.under !== "dot" ? p.under : "pop", onUnder: (v) => updPanel(p.id, { under: v === "pop" ? undefined : v as PlotMode }),
                            clusterOf: { sid: ps.id, pop: p.popId }, onClusterPop: (ids) => clusterPop(ps, p, ids) }} />
                          <PlotOptionsButton mode={drawn(p)} smooth={smoothOf(p)} onSmooth={(v) => updPanel(p.id, isMap(p) ? { mapSmooth: v } : { smooth: v })} />
                          <MfiButton hist={false} value={p.mfi} groups={pGroups} onChange={(v) => updPanel(p.id, { mfi: v ?? undefined })} />
                          {p.mode === "feature" && (
                            <><select aria-label={lbl("色分けに使うパラメータ")} title={pick("このパラメータの強さで、各点を塗ります。色の範囲は、描いた細胞の 1 〜 99 パーセンタイルです", "Colours each point by the intensity of this parameter. The colour range spans the 1st to 99th percentile of the cells drawn")} value={p.color ?? ""} onChange={(e) => updPanel(p.id, { color: e.target.value })}>
                              {pGroups.map(([title, opts]) => (
                                <optgroup key={title} label={title}>{opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</optgroup>
                              ))}
                            </select>
                            <select aria-label={lbl("色分けの配色")} title={pick("色分けの配色。すべてのプロットに共通の設定です", "Colour scheme. A setting shared by all plots")} value={flook.map} onChange={(e) => setFeatureLook({ map: e.target.value })}>
                              {Object.entries(FEATURE_MAPS).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
                            </select>
                            <select aria-label={lbl("点を描く順番")} title={pick("点を描く順番。ランダム: 重なった場所の色が、そこにいる細胞の割合を表します。高い値を上に: 少数の陽性細胞が目立ちます(実際より多く見えます)。低い値を上に: その逆。すべてのプロットに共通の設定です", "Order in which the points are drawn. Random: where points overlap, the colour reflects the proportions of the cells there. High values on top: a few positive cells stand out (they look more numerous than they are). Low values on top: the opposite. A setting shared by all plots")} value={flook.order} onChange={(e) => setFeatureLook({ order: e.target.value })}>
                              {FEATURE_ORDERS.map(([k, name]) => <option key={k} value={k}>{lblf("順番: {0}", lbl(name))}</option>)}
                            </select></>
                          )}
                          {(drawn(p) === "contour" || drawn(p) === "zebra") && (
                            <><select aria-label={lbl("等高線のレベル")} title={pick("等高線の間隔。10% ではいちばん外の線がイベントの 90% を、2% では 98% を囲み、その外はドットになります。すべてのプロットに共通の設定で、ゲートや統計の数値は変わりません", "Spacing of the contour lines. At 10% the outermost line encloses 90% of the events, at 2% it encloses 98%; events outside it are drawn as dots. A setting shared by all plots; it does not change gates or statistics")} value={cstep} onChange={(e) => setContourStep(Number(e.target.value))}>
                              {CONTOUR_STEPS.map((n) => <option key={n} value={n}>{n}%</option>)}
                            </select>
                            <select aria-label={lbl("等高線の平滑化")} title={pick("等高線を引く前の平滑化の強さ。強くすると、まばらな場所でも線がつながり、ドットが減ります。小さな集団は丸くなります。すべてのプロットに共通の設定で、ゲートや統計の数値は変わりません", "Strength of the smoothing applied before the contours are drawn. Stronger smoothing joins the lines in sparse areas too, so fewer dots remain; small populations become rounder. A setting shared by all plots; it does not change gates or statistics")} value={cblur} onChange={(e) => setContourBlur(Number(e.target.value))}>
                              {CONTOUR_BLURS.map(([r, name]) => <option key={r} value={r}>{lblf("平滑化: {0}", lbl(name))}</option>)}
                            </select></>
                          )}
                        </>
                      )}
                      <button type="button" className="crumb" aria-label={lbl("レイアウトへ追加")} title={pick("このプロットをレイアウトに追加する", "Add this plot to the layout")} onClick={() => void addToLayout(p)}>{lbl("レイアウトへ")}</button>
                      <button type="button" className="crumb" aria-label={lbl("プロットを複製")} title={pick("同じ集団のプロットをもう 1 枚開く(別の軸で見るため)", "Open another plot of the same population (to view it on other axes)")} disabled={panels.length >= MAX_PANELS} onClick={() => duplicatePanel(p)}>{lbl("複製")}</button>
                      {panels.length > 1 && <button type="button" className="crumb" aria-label={lbl("プロットを閉じる")} title={pick("このプロットを閉じる", "Close this plot")} onClick={() => closePanel(p)}>✕</button>}
                    </div>
                    <div className="plot-row">
                    {/* the Y parameter is chosen at the left of the plot, written bottom to top (FlowJo). The native
                        select lies invisibly over the vertical label only (not the whole height of the plot), so its list opens next
                        to the label */}
                    <div className="axis-y vert" title={pick(`Y 軸: ${hist ? "Histogram" : nameOf(p.y, ps)}(クリックで変更)`, `Y axis: ${hist ? "Histogram" : nameOf(p.y, ps)} (click to change)`)}>
                      {!hist && <button type="button" className="tbtn" aria-label={lbl("Y 軸の変換")} title={pick(`Y 軸(${nameOf(p.y, ps)})の変換: クリックで種類を選ぶ、または「軸をカスタマイズ」を開く`, `Transform of the Y axis (${nameOf(p.y, ps)}): click to choose the kind, or to open Customize Axis`)}
                        onPointerDown={(e) => e.stopPropagation()} onClick={(e) => tMenu(e, p.y, ps, p.popId, `ty${p.id}`)}>T</button>}
                      <div className="vbox">
                      <span className="vlabel" aria-hidden="true"><span>◂</span><span className="vtext">{hist ? "Histogram" : nameOf(p.y, ps)}</span></span>
                      <label><select aria-label={lbl("Y 軸のパラメータ")} value={p.y} onChange={(e) => updPanel(p.id, pickAxis(p, "y", e.target.value, ps))}>
                        <option value={HIST}>Histogram</option>
                        {pGroups.map(([title, opts]) => (
                          <optgroup key={title} label={title}>{opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</optgroup>
                        ))}
                      </select></label>
                      </div>
                    </div>
                    {ready && <Plot onRender={(fn) => { if (fn) panelRenderers.current.set(p.id, fn); else panelRenderers.current.delete(p.id); }} sample={ps} popId={p.popId} x={p.x} y={hist ? null : p.y} mode={drawn(p)} colorBy={p.color ?? null} colorLabel={p.color ? nameOf(p.color, ps) : undefined} clusterBy={p.cluster && ps.channels.some((c) => c.name === p.cluster) ? p.cluster : null} look={LEGEND_BELOW} onClusters={p.cluster ? (groups) => runSubsets(ps, { parameters: [p.cluster!], gate_id: p.popId } as RunNote, groups) : undefined} clusterColor={markColor} clusterLook={`${markPalette}|${customPalette.join("")}`} mfiChannel={mfiChannelOf(hist, p.x, p.mfi)} cdf={p.cdf} smooth={smoothOf(p)} autoLevel={autoLevel} onMessage={setNotice} overlay={overlayFor(p, ps)} gates={gatesFor(p, ps)} selectedId={selId}
                      marks={backgate.length && p.mode === "pop" ? marksFor(ps) : undefined /* only where "colour by population" is the chosen display */}
                      tool={p.id === cur.id && toolFits(tool, hist) ? tool : "select"} rev={rev} accent={ACCENT} onToolOff={() => setTool("select")}
                      title={`${ps.name} - ${pPop ? pPop.name : lbl("すべてのイベント")}`}
                      xLabel={nameOf(p.x, ps)} yLabel={hist ? lbl("件数") : nameOf(p.y, ps)}
                      onSelect={setSelId} onOpen={(id) => openPop(id, p)}
                      onMenu={(e, id) => { const g = ps.gates.find((o) => o.id === id); if (!g) return; setSelId(id); const at = { x: e.clientX, y: e.clientY, win: winOf(e) }; setMenu({ ...at, items: gateMenu(ps, g, at) }); }}
                      onCreate={(kind, verts) => void createGate(p, kind, verts)} onTiming={onTiming}
                      onCommit={(id, verts) => { const g = gatesFor(p, ps).find((o) => o.id === id); return commitGate(id, g?.flipped ? flipVerts(g.kind, verts) : verts); }}
                      onLabel={(id, offset) => { if (gatesFor(p, ps).find((o) => o.id === id)?.flipped) offset = [offset[1], offset[0]]; api.patchGate(ps.id, id, { label_offset: offset }).then((r) => putSample(r, false)).catch(fail); }} />}
                    </div>
                    <div className="axis-x">
                      <label>X <select value={p.x} onChange={(e) => updPanel(p.id, pickAxis(p, "x", e.target.value, ps))}>
                        {pGroups.map(([title, opts]) => (
                          <optgroup key={title} label={title}>{opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}</optgroup>
                        ))}
                      </select></label>
                      <button type="button" className="tbtn" aria-label={lbl("X 軸の変換")} title={pick(`X 軸(${nameOf(p.x, ps)})の変換: クリックで種類を選ぶ、または「軸をカスタマイズ」を開く`, `Transform of the X axis (${nameOf(p.x, ps)}): click to choose the kind, or to open Customize Axis`)}
                        onPointerDown={(e) => e.stopPropagation()} onClick={(e) => tMenu(e, p.x, ps, p.popId, `tx${p.id}`)}>T</button>
                      {!hist && (
                        <button type="button" className="tbtn swap" aria-label={lbl("X 軸と Y 軸を入れ替える")} title={pick("X 軸と Y 軸のパラメータを入れ替えます。ゲートも向きを入れ替えて表示され、そのまま編集できます(Curly Quad を除く)", "Swaps the parameters of the X and Y axes. Gates are shown mirrored and can be edited there too (not a Curly Quad)")}
                          onPointerDown={(e) => e.stopPropagation()} onClick={() => updPanel(p.id, { x: p.y, y: p.x })}>⇄</button>
                      )}
                      {!hist && drawn(p) === "pseudo" && (
                        <button type="button" className="cmap" aria-label={lbl("カラーマップ")} style={{ background: colormapGradient(cmapNow) }}
                          title={pick(`配色: ${COLORMAPS[cmapNow].label}(左 = イベントが少ない、右 = 多い)。クリックで変更。すべてのプロットに共通で、このブラウザに記憶され、レイアウトや PNG にも使われます`, `Colour map: ${COLORMAPS[cmapNow].label} (left = few events, right = many). Click to change. Shared by all plots, remembered in this browser, and also used for layouts and PNGs`)}
                          onPointerDown={(e) => e.stopPropagation()}
                          onClick={(e) => {
                            const r = e.currentTarget.getBoundingClientRect(), keys = Object.keys(COLORMAPS);
                            setMenu(menu?.from === `cmap${p.id}` ? null : { x: r.left, y: r.top - keys.length * 30 - 14, from: `cmap${p.id}`,
                              items: keys.map((k) => ({ label: `${k === cmapNow ? "✓" : "　"} ${COLORMAPS[k].label}`, bar: colormapGradient(k), run: () => colormap.set(k) })) });
                          }} />
                      )}
                    </div>
                    {freePanels && <div className="panel-resize" aria-label={lbl("プロットの大きさを変える")} onPointerDown={(e) => dragPanel(e, p, "resize")} />}
                  </section>
                );
              })}
            </div>
          ) : (
            <div className="empty big start">
              <img src="./wordmark.png" alt="IrisFlow" />
              <div><strong>{lbl("ここにファイルやフォルダをドラッグ & ドロップ")}</strong>{pick("すると開きます(FCS、CSV、それらを入れた ZIP、「まとめて保存」の ZIP、ワークスペース、FlowJo の .wsp / .wspt / .flowjo / .acs)", " to open them (FCS, CSV, ZIPs containing them, ZIPs made with Save everything, workspaces, FlowJo .wsp / .wspt / .flowjo / .acs)")}</div>
              <div>{lbl("または「開く / 追加」から選んでください")}</div>
              {localUploads && <div className="start-note">{pick(<>この PC で使っている場合: ドロップしたファイルは写しが作られます({localUploads})。大きなデータや多数のファイルは、「開く / 追加」から場所を選ぶと、写しを作らずにその場で読むので、速く、容量も使いません。</>,
                <>When used on this PC: dropped files are copied ({localUploads}). For large data or many files, choose the location with Open / Add instead: the files are then read in place without a copy, which is faster and uses no extra disk space.</>)}</div>}
            </div>
          )}
          {sample && (
            // FlowJo's Graph Window keeps "Active Gate" and "Statistics" folded under the graph; here they are docked
            // at the bottom of the plot area and belong to the selected plot
            <div className="dock" onPointerDown={(e) => e.stopPropagation()}>
              <div className="dock-bar">
                <button type="button" className={`dock-tab${dockOpen.gate && sel ? " on" : ""}`} aria-expanded={dockOpen.gate && !!sel} disabled={!sel}
                  title={sel ? pick("選択中のゲートの名前、数値での範囲、件数、統計量の追加、ブールゲート、削除", "Name, numeric range and count of the selected gate; adding statistics, Boolean gates, deletion") : pick("プロットかツリーでゲートを選ぶと使えます", "Available once a gate is selected in a plot or in the tree")}
                  onClick={() => setDock("gate", !dockOpen.gate)}>
                  {dockOpen.gate && sel ? "▾" : "▸"} {lbl("選択中のゲート (Active Gate)")}{sel ? <>: <strong>{sel.name}</strong> · {fmt(sel.count)}({pct(sel.pct_parent)})</> : ""}
                </button>
                <button type="button" className={`dock-tab${dockOpen.stats ? " on" : ""}`} aria-expanded={dockOpen.stats} disabled={!stats.length}
                  onClick={() => setDock("stats", !dockOpen.stats)}>
                  {dockOpen.stats ? "▾" : "▸"} {lbl("統計量 (Statistics)")}: {sel ? sel.name : pop ? pop.name : lbl("すべてのイベント")}
                </button>
                <button type="button" className={`dock-tab${dockOpen.gallery ? " on" : ""}`} aria-expanded={dockOpen.gallery}
                  title={pick("選択中のプロットを、グループの全サンプル(またはすべてのパラメータ)について小さく並べます", "Small copies of the selected plot for every sample of the group (or for every parameter)")}
                  onClick={() => setDock("gallery", !dockOpen.gallery)}>
                  {dockOpen.gallery ? "▾" : "▸"} {lbl("ギャラリー (Graph Gallery)")}
                </button>
              </div>
              <div className="dock-bodies">
              {(dockOpen.gate || nameFocus === sel?.id) && sel && (
                <div className="dock-body gate block">
              <label className="field"><span>{lbl("名前")}</span>
                <input key={sel.id} defaultValue={sel.name} aria-label={lbl("ゲートの名前")}
                  ref={(el) => { if (el && nameFocus === sel.id) { el.focus(); el.select(); setNameFocus(null); } }}
                  onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
                  onBlur={(e) => { const name = e.target.value.trim(); if (name && name !== sel.name) void patchSelected({ name }); }} />
              </label>
              <div className="stat"><span>{lbl("種類")}</span><span>{lbl(sel.curly ? KIND_LABEL.curly : KIND_LABEL[sel.kind])}</span></div>
              {sel.kind === "bool" && sel.op && (
                <div className="stat"><span>{lbl("定義")}</span><span>
                  {sel.op === "not" ? "NOT " : ""}{sel.operands.map((o) => sample.gates.find((g) => g.id === o)?.name ?? "?").join(` ${OP_LABEL[sel.op]} `)}
                </span></div>
              )}
              {(sel.kind === "range" || sel.kind === "rect" || (sel.kind === "quad" && sel.vertices.length === 1)) && (() => {
                // numeric entry in data units (FlowJo: manual gates)
                const OPEN = 1e37;
                const [bd, lo, hi] = [pick("の境界", "boundary"), pick("下限", "lower limit"), pick("上限", "upper limit")];
                const fields: [string, number, number][] = sel.kind === "quad"
                  ? [[`${sel.x_channel} ${bd}`, 0, 0], [`${sel.y_channel} ${bd}`, 0, 1]]
                  : sel.kind === "range"
                    ? [[`${sel.x_channel} ${lo}`, 0, 0], [`${sel.x_channel} ${hi}`, 1, 0]]
                    : [[`${sel.x_channel} ${lo}`, 0, 0], [`${sel.x_channel} ${hi}`, 1, 0], [`${sel.y_channel} ${lo}`, 0, 1], [`${sel.y_channel} ${hi}`, 1, 1]];
                const sorted = sel.kind === "quad" ? sel.vertices.slice(0, 1) : [0, 1].map((i) => [0, 1].map((ax) =>
                  (i === 0 ? Math.min : Math.max)(sel.vertices[0][ax], sel.vertices[1][ax])));
                return fields.map(([label, vi, ax]) => {
                  const v = sorted[vi][ax];
                  const open = Math.abs(v) > OPEN;
                  return (
                    <label key={label} className="param">
                      <span>{label}</span>
                      <input type="number" aria-label={label} key={`${sel.id}-${v}`} defaultValue={open ? "" : +v.toPrecision(7)} placeholder={open ? lbl("制限なし") : ""}
                        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
                        onBlur={(e) => {
                          const nv = e.target.valueAsNumber;
                          if (!Number.isFinite(nv) || nv === v) return;
                          const next = sorted.map((row) => [...row]);
                          next[vi][ax] = nv;
                          void commitRaw(sel.id, next);
                        }} />
                    </label>
                  );
                });
              })()}
              {sel.kind === "quad" && sel.curly
                ? <Help>{pick("カーリー四分割です。交点の左と下はまっすぐ、右と上への境界は曲線です。動かせるのは交点だけで、曲がり方は決まっています(表示上の軸の長さを 1 として、交点からの距離の 2 乗 × 0.255。cytolib と同じ定義)。曲線は表示上の座標で決まるので、軸の変換を変えると境界も変わります。FlowJo の結果と完全には一致しません。",
                  "A curly quad. Left of and below the crossing point the borders are straight; the borders to the right and upwards are curves. Only the crossing point can be moved; the curvature is fixed (with the displayed axis length taken as 1: the square of the distance from the crossing point × 0.255, the same definition as in cytolib). The curves are defined in display coordinates, so changing the axis transform also changes the borders. The result does not match FlowJo's exactly.")}</Help>
                : sel.kind === "quad" && (sel.vertices.length === 5
                ? <>
                  <Help>{pick("スパイダーです。腕の端の丸いハンドルをドラッグすると、腕を 1 本ずつ傾けられます。", "A spider. Drag the round handles at the ends of the arms to tilt the arms one at a time.")}</Help>
                  <button type="button" className="plain" title={pick("腕をまっすぐで直交した形に戻し、ふつうの四分割にします(腕は傾けられなくなります)", "Makes the arms straight and perpendicular again, turning it into an ordinary quad (the arms can no longer be tilted)")} onClick={() => void commitRaw(sel.id, [sel.vertices[0]])}>{lbl("四分割に戻す(腕を直交に)")}</button>
                </>
                : <>
                  <Help>{pick("四分割です。腕はまっすぐで直交したままで、動かせるのは交点だけです。腕を傾けたいときは、スパイダーに変えてください。", "A quad. The arms stay straight and perpendicular, and only the crossing point can be moved. To tilt the arms, change it to a spider.")}</Help>
                  <button type="button" className="plain" title={pick("腕の端にハンドルを出し、腕を 1 本ずつ傾けられるようにします。集団は変わりません", "Shows handles at the ends of the arms so that each arm can be tilted. The populations do not change")} onClick={() => void toSpider(sel)}>{lbl("スパイダーに変える(腕を傾ける)")}</button>
                </>)}
              <div className="stat"><span>{lbl("件数")}</span><span className="num">{fmt(sel.count)}</span></div>
              <div className="stat"><span>{lbl("親に対する割合")}</span><span className="num">{pct(sel.pct_parent)}</span></div>
              <div className="stat"><span>{lbl("全体に対する割合")}</span><span className="num">{pct(sel.pct_total)}</span></div>
              {groupSamples.length > 1 && (sel.linked === 0 || sel.detached) && (
                <>
                  {sel.linked === 0 && !sel.detached && <div className="stat"><span>{lbl("グループのゲート")}</span><span>{lbl("まだこのサンプルだけ")}</span></div>}
                  <button type="button" className="plain apply-group" title={pick("このサンプルのゲート全体を、左で選んでいるグループの全サンプルへコピーします(各サンプルで個別に変えた形も置き換えます)", "Copies all gates of this sample to all samples of the group selected on the left (shapes changed on individual samples are replaced too)")}
                    onClick={() => void applyTo(sample.id, `scope=group&group=${encodeURIComponent(curGroup)}`, pick("そのグループにほかのサンプルがありません", "There are no other samples in that group"))}>{pick(<>グループ「{curGroup}」の全サンプルへ適用({groupSamples.length - 1})</>, <>Apply to all samples of group &quot;{curGroup}&quot; ({groupSamples.length - 1})</>)}</button>
                </>
              )}
              {(sel.linked > 0 || sel.detached) && (
                <>
                  <div className="stat"><span>{lbl("グループのゲート")}</span><span>{sel.detached ? pick("このサンプルだけの形", "Shape for this sample only") : pick(`ほか ${sel.linked} サンプルと同じ`, `Same as ${sel.linked} other samples`)}</span></div>
                  {sel.detached ? (
                    <>
                      <button type="button" className="plain" onClick={() => void patchSelected({ detached: false })}>{lbl("グループのゲートに戻す")}</button>
                      <div className="note">{pick("この形をグループ全体へ反映するには、上の「全サンプルへ適用」ボタンを押します。", "To apply this shape to the whole group, press the \"Apply to all samples\" button above.")}</div>
                    </>
                  ) : (
                    <div className="note">{app?.synced.some((g) => inGroup(sample, g))
                      ? pick("このグループは同期中です。ここで動かすと、同期中のグループの全サンプルが同じに動きます(個別に変えてあったゲートも揃います)。新しく描いたゲートも、グループの全サンプルに作られます。",
                        "This group is synchronised. Moving the gate here moves it the same way on all samples of the synchronised group (gates that were changed individually are made the same too). Newly drawn gates are also made on all samples of the group.")
                      : pick("ここで動かすと、このサンプルだけが変わります。全体へ反映するには「グループへ適用」、常に揃えるにはグループの行の「同期」を入れます。",
                        "Moving the gate here changes this sample only. To apply it to all samples, use \"Apply to group\"; to keep them the same at all times, turn on \"Sync\" in the group's row.")}</div>
                  )}
                </>
              )}
              <div className="label sub">{lbl("統計量を木に追加")}
                <button type="button" className="plain" style={{ marginLeft: 8 }} title={pick("件数や割合(Freq. of)も含め、統計量・集団・パラメータを選んで続けて追加する窓を開きます", "Opens a window to choose statistics, populations and parameters, counts and frequencies (Freq. of) included, and add them one after another")} onClick={() => setShowStat(true)}>{lbl("窓で追加…")}</button>
              </div>
              <div className="bool-row">
                <select aria-label={lbl("追加する統計量")} value={nodeStat} onChange={(e) => setNodeStat(e.target.value)}>
                  {CHANNEL_STATS.map(([k, v]) => <option key={k} value={k}>{lbl(v)}</option>)}
                </select>
                <select aria-label={lbl("統計量のチャネル")} value={sample.channels.some((c) => c.name === nodeCh) ? nodeCh : x} onChange={(e) => setNodeCh(e.target.value)}>
                  {offered(sample, allParams, [nodeCh, x]).map((c) => <option key={c.name} value={c.name}>{c.name}</option>)}
                </select>
                <button type="button" className="plain" onClick={() => void patchSelected({
                  stat_nodes: [...sel.stat_nodes, { stat: nodeStat, channel: sample.channels.some((c) => c.name === nodeCh) ? nodeCh : x }] })}>{lbl("追加")}</button>
              </div>
              {sel.stat_values.map((v, i) => (
                <div key={`${v.stat}-${v.channel}`} className="stat">
                  <span>{statLabel(v)}</span>
                  <span className="num">{statValue(v, num)}{" "}
                    <button type="button" className="x" aria-label={pick(`${statLabel(v)} を外す`, `Remove ${statLabel(v)}`)}
                      onClick={() => void patchSelected({ stat_nodes: sel.stat_nodes.filter((_, j) => j !== i) })}>✕</button>
                  </span>
                </div>
              ))}
              <div className="label sub">{lbl("ブールゲートを作る")}</div>
              <div className="bool-row">
                <button type="button" className="plain" onClick={() => void createBool("not", [sel.id])}>NOT</button>
                {(() => {
                  const sibs = sample.gates.filter((g) => g.parent_id === sel.parent_id && g.id !== sel.id);
                  const other = sibs.some((g) => g.id === boolWith) ? boolWith : sibs[0]?.id ?? "";
                  return sibs.length > 0 && (
                    <>
                      <select aria-label={lbl("組み合わせる集団")} value={other} onChange={(e) => setBoolWith(e.target.value)}>
                        {sibs.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                      </select>
                      <button type="button" className="plain" onClick={() => void createBool("and", [sel.id, other])}>AND</button>
                      <button type="button" className="plain" onClick={() => void createBool("or", [sel.id, other])}>OR</button>
                    </>
                  );
                })()}
              </div>
              <button type="button" className="danger" onClick={() => void deleteSelected()}>{lbl("ゲートを削除")}</button>
                </div>
              )}
              {dockOpen.stats && stats.length > 0 && (
                <div className="dock-body block">
              <table className="stats">
                <thead><tr><th />{stats.map((r) => <th key={r.channel}>{r.channel.endsWith(RAW) ? pick(`${baseCh(r.channel)}(補正前)`, `${baseCh(r.channel)} (uncompensated)`) : r.channel}</th>)}</tr></thead>
                <tbody>
                  <tr><td>{lbl("中央値")}</td>{stats.map((r) => <td key={r.channel}>{num(r.median)}</td>)}</tr>
                  <tr><td>{lbl("平均")}</td>{stats.map((r) => <td key={r.channel}>{num(r.mean)}</td>)}</tr>
                  <tr><td>{lbl("幾何平均")}</td>{stats.map((r) => <td key={r.channel}>{num(r.geomean)}</td>)}</tr>
                  <tr><td>{lbl("最頻値")}</td>{stats.map((r) => <td key={r.channel}>{num(r.mode)}</td>)}</tr>
                  <tr><td>CV (%)</td>{stats.map((r) => <td key={r.channel}>{num(r.cv)}</td>)}</tr>
                  <tr><td>{lbl("ロバスト CV (%)")}</td>{stats.map((r) => <td key={r.channel}>{num(r.robust_cv)}</td>)}</tr>
                  <tr><td>rSD</td>{stats.map((r) => <td key={r.channel}>{num(r.rsd)}</td>)}</tr>
                  <tr><td>rCV (%)</td>{stats.map((r) => <td key={r.channel}>{num(r.rcv)}</td>)}</tr>
                </tbody>
              </table>
              <Help>{pick("補正後の線形値、全イベントで計算。ロバスト CV はパーセンタイルの幅 ÷ 中央値、rSD と rCV は FACSDiva の定義(rSD = MAD × 1.4826、rCV = rSD ÷ 中央値 × 100)です。幾何平均は軸の変換空間での平均を線形値に戻した値、最頻値は表示中の軸を 256 分割したヒストグラムで最も高いビンの中心値です。",
                "Compensated linear values, computed on all events. Robust CV is the percentile width ÷ median; rSD and rCV follow FACSDiva's definitions (rSD = MAD × 1.4826, rCV = rSD ÷ median × 100). The geometric mean is the mean in the transformed space of the axis, converted back to a linear value; the mode is the centre of the highest bin of a 256-bin histogram of the displayed axis.")}</Help>
                </div>
              )}
              </div>
              {dockOpen.gallery && (() => {
                const gs = sampleOfPanel(cur) ?? sample;
                const members = app ? app.samples.filter((s) => s.id === gs.id || inGroup(s, curGroup)) : [gs];
                const params = axisGroupsOf(gs, [cur.x]).filter(([t]) => t !== lbl("補正前") && t !== lbl("時間")).flatMap(([, opts]) => opts);
                return (
                  <div className="dock-body gallery-body">
                    {cur.x ? <Gallery samples={members} sample={gs} popId={cur.popId} x={cur.x} y={cur.y === HIST ? null : cur.y} mode={cur.mode} smooth={smoothOf(cur)} colorBy={cur.mode === "feature" && cur.color ? cur.color : null} mfi={cur.mfi} keywords={kwCols} params={params} rev={rev}
                      onSample={goSample} onAxis={(ax) => updPanel(cur.id, { x: ax })} /> : null}
                  </div>
                );
              })()}
            </div>
          )}
        </main>

      </div>

      <footer className="status">
        <span>{lbl("プロット取得")} {timing.grid.toFixed(0)} ms</span>
        <span>{lbl("ゲート確定")} {timing.commit.toFixed(0)} ms</span>
        <span>{lbl("ドラッグ中の最大計算")} {timing.frame.toFixed(1)} ms</span>
        {notice && <button type="button" className="notice" onClick={() => setNotice(null)}>{notice} ✕</button>}
        {notice && countDiff && countDiff.notice === notice && <button type="button" className="notice-more" onClick={() => setShowCountDiff(true)}>{pick(`差のあるゲート ${countDiff.counts.differ.length} 個を一覧で見る`, `List the ${countDiff.counts.differ.length} gates that differ`)}</button>}
        {error && <button type="button" className="error" onClick={() => setError(null)}>{error} ✕</button>}
      </footer>

      {showComp && sample?.compensation && (
        <CompEditor sample={sample} onClose={() => setShowComp(false)}
          onApply={async (matrix, scope) => { const r = await api.setCompensation(sample.id, { matrix, scope, group: curGroup }); await refresh(); return r.changed.length; }}
          onApplied={async () => { await refresh(); return 1; }}
          onImport={async (text, scope) => { const r = await api.importCompensation(sample.id, text, scope); await refresh(); return r.changed.length; }} />
      )}
      {showWizard && app && sample && (
        <CompWizard app={app} popName={sample.gates.find((g) => g.id === (selId ?? popId))?.name ?? null}
          onState={(s) => { setApp(s); setRev((r) => r + 1); }} onNotice={setNotice} onClose={() => setShowWizard(false)} />
      )}
      {reduce && app && (() => {
        const rs = app.samples.find((o) => o.id === reduce.sid);
        if (!rs) return null;
        const name = REDUCE_METHODS.find(([k]) => k === reduce.method)![1];
        return (
          <ReduceDialog sample={rs} gateId={reduce.gateId} method={reduce.method} onClose={() => setReduce(null)}
            onState={(s) => { setApp(s); setRev((r) => r + 1); }}
            onDone={(r) => {
              const pop = reduce.gateId;
              setReduce(null); setSid(rs.id); setSelId(null);
              if (r.n_clusters) {
                // show the clusters at once: the active plot is coloured by cluster number. A map stays a map; from other
                // axes (a right click in the tree has just opened the gate's own plot) it goes to the sample's map, if it has one
                const map = clusterAxes(rs, pop, true);
                updPanel(cur.id, { ...(freePanels ? { sid: rs.id } : {}), ...(map ?? {}), popId: pop, mode: "pop", cluster: r.parameters[0] });
                // the result is tied to the map it is shown on (the one on screen, else the newest map of the population):
                // it and the populations made from its clusters open there from now on (the run's menu changes it)
                const on = map ?? (isMap(cur) ? { x: cur.x, y: cur.y } : null);
                if (on && MAP_AXIS.test(on.x) && MAP_AXIS.test(on.y)) void linkRun(rs, r, [on.x, on.y]).catch(fail);
                setNotice(pick(`${name}: ${r.n_events.toLocaleString()} イベントを ${r.n_clusters} クラスタに分け${r.auto_k ? "(R の FlowSOM が自動で決めた数。目安です)" : ""}、いまのプロットをクラスタで色分けしました(表示方法「集団で色分け」→ クラスタ ${r.parameters[0]}。${pop ? "集団の外は灰色。" : ""}ヒートマップや件数、クラスタの名前付けは「解析」→「クラスタの結果を見る…」)`,
                  `${name}: split ${r.n_events.toLocaleString()} events into ${r.n_clusters} clusters${r.auto_k ? " (number chosen by R's FlowSOM; a guide)" : ""} and coloured the current plot by cluster (display "Colour by population" → cluster ${r.parameters[0]}${pop ? "; grey outside the population" : ""}). Heat map, counts and naming the clusters: Analysis → Cluster results…`));
              } else {
                // show the new map at once: the active plot switches to that population and the two new axes
                updPanel(cur.id, freePanels ? { sid: rs.id, popId: pop, x: r.parameters[0], y: r.parameters[1] } : { popId: pop, x: r.parameters[0], y: r.parameters[1] });
                setNotice(pick(`${name}: ${r.n_events.toLocaleString()} イベントで計算し、プロットを ${r.parameters.join(" × ")} に切り替えました(軸の選択肢の「その他」にあります)`,
                  `${name}: computed on ${r.n_events.toLocaleString()} events; the plot now shows ${r.parameters.join(" × ")} (under "Other" in the axis choices)`));
              }
            }} />
        );
      })()}
      {runInfo && app && (() => {
        const rs = app.samples.find((o) => o.id === runInfo.sid);
        return rs ? <RunInfo sample={rs} run={runInfo.run} onState={(s) => { setApp(s); setRev((r) => r + 1); }} onNotice={setNotice} onClose={() => setRunInfo(null)} /> : null;
      })()}
      {showAdvanced && app && sample && (
        <Advanced app={app} sample={(advStart && app.samples.find((o) => o.id === advStart.sid)) || sample} start={advStart ?? undefined} onState={(s) => { setApp(s); setRev((r) => r + 1); }} onNotice={setNotice} onClose={() => { setShowAdvanced(false); setAdvStart(null); }}
          onShow={(id, ax, ay) => {
            // show the new embedding at once: the active plot switches to that sample, all events, the two new axes
            setShowAdvanced(false); setAdvStart(null); setSid(id); setSelId(null);
            updPanel(cur.id, freePanels ? { sid: id, popId: null, x: ax, y: ay } : { popId: null, x: ax, y: ay });
          }}
          onOpenPop={(id, gid) => {
            // a population made of clusters: back to the gating screen with the active plot on that population
            setShowAdvanced(false); setAdvStart(null); setSid(id); setSelId(gid);
            updPanel(cur.id, freePanels ? { sid: id, popId: gid } : { popId: gid });
          }} />
      )}
      {menu && createPortal(
        // in the window the right click happened in: a side panel may live in a window of its own
        <div className="ctx-menu" role="menu" style={{ left: Math.max(0, Math.min(menu.x, (menu.win ?? window).innerWidth - 260)), top: Math.max(0, Math.min(menu.y, (menu.win ?? window).innerHeight - menu.items.length * 30 - 12)) }}
          onPointerDown={(e) => e.stopPropagation()}>
          {menu.items.map((it) => it.sub ? (
            <div key={it.label} className={`ctx-sub${subOpen === it.label ? " open" : ""}${menu.x + 440 > (menu.win ?? window).innerWidth ? " flip" : ""}`}>
              <button type="button" role="menuitem" aria-haspopup="menu" aria-expanded={subOpen === it.label} title={it.title} onClick={() => setSubOpen(subOpen === it.label ? null : it.label)}>{it.label}<span className="ctx-arrow" aria-hidden="true">▸</span></button>
              <div className="ctx-menu ctx-submenu" role="menu" aria-label={it.label}>
                {it.sub.map((c) => <button key={c.label} type="button" role="menuitem" disabled={c.disabled} title={c.title} onClick={() => { setMenu(null); setSubOpen(null); c.run?.(); }}>{c.label}</button>)}
              </div>
            </div>
          ) : (
            <button key={it.label} type="button" role="menuitem" className={it.danger ? "danger" : ""} disabled={it.disabled} title={it.title} onClick={() => { setMenu(null); it.run?.(); }}>{it.bar && <span className="swatch" style={{ background: it.bar }} />}{it.label}</button>
          ))}
        </div>, (menu.win ?? window).document.body)}
      {colorAt && (() => {
        const cs = app?.samples.find((o) => o.id === colorAt.sid), cg = cs?.gates.find((o) => o.id === colorAt.gid);
        if (!cs || !cg) return null;
        const w = colorAt.win ?? window;
        const set = (c: string) => {
          if (c.toLowerCase() === cg.color.toLowerCase()) return;
          putSample({ ...cs, gates: cs.gates.map((o) => (o.id === cg.id ? { ...o, color: c } : o)) }, false);
          api.patchGate(cs.id, cg.id, { color: c }).then(() => refresh()).catch((e) => { putSample(cs, false); fail(e); });
        };
        return createPortal(
          <>
            <div className="color-pop-back" onPointerDown={() => setColorAt(null)} />
            <div className="rename-pop color-pop" role="dialog" aria-label={lbl("ゲートの色を変更")} style={{ left: Math.max(4, Math.min(colorAt.x, w.innerWidth - 330)), top: Math.max(4, Math.min(colorAt.y, w.innerHeight - 48)) }}
              onPointerDown={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Escape" || e.key === "Enter") { e.stopPropagation(); setColorAt(null); } }}>
              <span>{lbl("色")}</span>
              {GATE_COLORS.map((c) => <button key={c} type="button" className={`swatch-btn${c.toLowerCase() === cg.color.toLowerCase() ? " on" : ""}`} style={{ background: c }} aria-label={c} title={c} onClick={() => set(c)} />)}
              <input type="color" aria-label={lbl("ほかの色")} title={lbl("ほかの色")} value={cg.color} onChange={(e) => set(e.target.value)} />
              <button type="button" autoFocus onClick={() => setColorAt(null)}>{lbl("閉じる")}</button>
            </div>
          </>, w.document.body);
      })()}
      {renameAt && (() => {
        const rs = app?.samples.find((o) => o.id === renameAt.sid), rg = rs?.gates.find((o) => o.id === renameAt.gid), w = renameAt.win ?? window;
        if (!rs || !rg) return null;
        const fresh = renameAt.fresh;
        const done = (name: string | null, show = false) => {
          setRenameAt(null);
          const next = name?.trim();
          if (name === null && fresh) {  // FlowJo: Cancel in the naming prompt deletes the gate that was just drawn
            api.deleteGate(rs.id, rg.id).then(() => refresh()).catch(fail);
            setSelId(null);
            return;
          }
          const after = () => { if (show && fresh) openPop(rg.id, fresh, rs); };
          if (next && next !== rg.name) {
            // show the new name at once; the server's answer follows (and puts the old name back if it refuses)
            putSample({ ...rs, gates: rs.gates.map((o) => (o.id === rg.id ? { ...o, name: next } : o)) }, false);
            api.patchGate(rs.id, rg.id, { name: next }).then((r) => { putSample(r, false); after(); }).catch((e) => { putSample(rs, false); fail(e); });
          } else after();
        };
        const typed = () => (w.document.querySelector(".rename-pop input") as HTMLInputElement | null)?.value ?? rg.name;
        return createPortal(
          <div className={`rename-pop${fresh ? " fresh" : ""}`} role="dialog" aria-label={fresh ? pick("ゲートに名前を付ける", "Name the gate") : pick("ゲートの名前を変更", "Rename the gate")} style={{ left: Math.max(4, Math.min(renameAt.x, w.innerWidth - (fresh ? 430 : 270))), top: Math.max(4, Math.min(renameAt.y, w.innerHeight - 48)) }}
            onPointerDown={(e) => e.stopPropagation()}>
            <span>{lbl("名前")}</span>
            <input key={rg.id} defaultValue={rg.name} aria-label={fresh ? lbl("ゲートの名前") : lbl("ゲートの新しい名前")} autoFocus onFocus={(e) => e.target.select()}
              onKeyDown={(e) => { if (e.key === "Enter") done((e.target as HTMLInputElement).value); else if (e.key === "Escape") { e.stopPropagation(); done(null); } }}
              onBlur={fresh ? undefined : (e) => done(e.target.value)} />
            {fresh && <>
              <button type="button" className="primary" title={pick("この名前でゲートを作ります(Enter)", "Makes the gate with this name (Enter)")} onClick={() => done(typed())}>OK</button>
              <button type="button" title={pick("今描いたゲートを消します(Esc)", "Deletes the gate just drawn (Esc)")} onClick={() => done(null)}>{lbl("キャンセル")}</button>
              <button type="button" title={pick("この名前でゲートを作り、その集団をこのプロットに表示します", "Makes the gate with this name and shows its population in this plot")} onClick={() => done(typed(), true)}>{lbl("表示")}</button>
            </>}
          </div>, w.document.body);
      })()}
      {showDerived && sample && app && <DerivedDialog sample={sample} group={app.samples.filter((o) => o.id === sample.id || inGroup(o, curGroup))} groupName={curGroup}
        onState={(st) => { setApp(st); setRev((r) => r + 1); }} onNotice={setNotice} onClose={() => setShowDerived(false)} />}
      {showCombos && sample && <CombosDialog sample={sample} group={curGroup === ALL_SAMPLES ? null : curGroup} keywords={[...new Set(groupSamples.flatMap((o) => Object.keys(o.keywords)))].filter((k) => !k.startsWith("$") && !k.startsWith("CYTOWB_")).sort()} onClose={() => setShowCombos(false)} />}
      {showKinetics && sample && (() => { const kp = sample.gates.find((g) => g.id === cur.popId) ?? null;
        return <KineticsDialog sample={sample} popId={kp?.id ?? null} popName={kp?.name ?? lbl("すべてのイベント")} channel={cur.y !== HIST && cur.y ? cur.y : cur.x} onClose={() => setShowKinetics(false)} />; })()}
      {clusterDialog && (() => { const cs = app?.samples.find((o) => o.id === clusterDialog.sid), r = clusterDialog.run; if (!cs) return null;
        const have = clusterGates(cs, r).filter((g) => g.kind === "range").map((g) => Math.round(((g.vertices[0]?.[0] ?? 0) + (g.vertices[1]?.[0] ?? 0)) / 2));
        return <ClusterDialog sid={cs.id} pop={r.gate_id && cs.gates.some((g) => g.id === r.gate_id) ? r.gate_id : null} cluster={r.parameters[0]} have={have} names={clusterNames(cs, r.parameters[0])}
          title={`${r.label ? `${r.label}: ` : ""}${RUN_NAME[r.method] ?? r.method}${r.population ? ` (${r.population})` : ""}`} onMake={(groups) => runSubsets(cs, r, groups)} onClose={() => setClusterDialog(null)} />; })()}
      {groupDialog && app && (
        <GroupDialog app={app} old={groupDialog.old} onState={(next, name) => { setApp(next); setCurGroup(name ?? ALL_SAMPLES); }} onClose={() => setGroupDialog(null)} />
      )}
      {propsOf && app?.samples.some((o) => o.id === propsOf) && (
        <SampleProperties sample={app.samples.find((o) => o.id === propsOf)!} onSample={putSample} onState={(st) => { setApp(st); setRev((r) => r + 1); }} onClose={() => setPropsOf(null)}
          groups={app.groups.filter((g) => g.name !== ALL_SAMPLES)} onMember={(group, on) => { api.setMembers(group, [propsOf], on).then(setApp).catch(fail); }}
          onKeywords={() => { const o = app.samples.find((q) => q.id === propsOf)!; setPropsOf(null); goSample(o); setShowKeywords(true); }}
          onMatrix={() => { const o = app.samples.find((q) => q.id === propsOf)!; setPropsOf(null); goSample(o); setShowComp(true); }} />
      )}
      {showGateCmp && app && <GateCompare app={app} group={curGroup} members={listed} rev={rev} onClose={() => setShowGateCmp(false)}
        onKeyword={async (s, key, value) => { try { setApp(await json<AppState>(`/api/samples/${s.id}/keywords`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key, value: value.trim() || null }) })); } catch (e) { fail(e); } }} />}
      {showWells && app && <PlateDialog app={app} members={groupSamples.length ? groupSamples : app.samples} onState={setApp} onNotice={setNotice} onClose={() => setShowWells(false)} />}
      {showExport && app && <ExportDialog app={app} members={groupSamples.length ? groupSamples : app.samples} onState={setApp} onNotice={setNotice} onClose={() => setShowExport(false)} />}
      {showCountDiff && countDiff && <CountDiffDialog counts={countDiff.counts} source={countDiff.source} onClose={() => setShowCountDiff(false)} />}
      {showStandalone && <StandaloneDialog version={install.version} onClose={() => setShowStandalone(false)} />}
      {showDownload && <DownloadDialog sampleId={sample?.id ?? null} sampleName={sample?.name ?? null} onClose={() => setShowDownload(false)}
        onDone={(notice, notes) => {
          setNotice(notice);
          if (notes.length) setError(pick(`書き出せなかったもの(${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` ほか ${notes.length - 5} 件` : ""}`, `Not exported (${notes.length}): ${notes.slice(0, 5).join(" / ")}${notes.length > 5 ? ` and ${notes.length - 5} more` : ""}`));
        }} />}
      {kwQuick && app && app.samples.some((o) => kwQuick.sids.includes(o.id)) && (
        <KeywordQuick targets={app.samples.filter((o) => kwQuick.sids.includes(o.id))} all={app.samples} initialKey={kwQuick.key} columns={kwCols} onColumns={setKwCols} onState={setApp} onClose={() => setKwQuick(null)} />
      )}
      {showKeywords && sample && (
        <KeywordEditor sample={sample} members={groupSamples} columns={kwCols} onColumns={setKwCols} onState={setApp} onNotice={setNotice} onClose={() => setShowKeywords(false)} />
      )}
      {layoutWin && !layoutWin.closed && app && sample && createPortal(
        <Layout key="window" app={app} sample={sample} mode="window" onReveal={reveal} onSample={(s) => putSample(s, false)} onDetach={() => undefined} onAttach={attachLayout} onNotice={setNotice} />, layoutWin.document.body)}
      {axisOf && app && app.transforms[axisOf.channel] && (() => {
        const s = app.samples.find((o) => o.id === axisOf.sid);
        if (!s) return null;
        return (
          <AxisDialog app={app} sample={s} popId={s.gates.some((g) => g.id === axisOf.popId) ? axisOf.popId : null}
            popName={s.gates.find((g) => g.id === axisOf.popId)?.name ?? lbl("すべてのイベント")} channel={axisOf.channel}
            onApply={async (spec, channels) => {
              const [first, ...also] = [axisOf.channel, ...channels.filter((c) => c !== axisOf.channel)].filter((c) => channels.includes(c));
              setApp(await api.setTransform(first, spec, also)); setRev((r) => r + 1);
              setNotice(pick(`${channels.length} 個のパラメータの軸を変更しました(「取り消す」で戻せます)`, `Changed the axes of ${channels.length} parameters (Undo brings them back)`));
            }}
            onClose={() => setAxisOf(null)} />
        );
      })()}
      {showStat && sample && sample.gates.length > 0 && (
        <StatDialog sample={sample} gateId={selId ?? popId} defaultChannel={x}
          channels={offered(sample, allParams, [x]).map((c) => ({ name: c.name, label: c.label }))}
          onAdd={async (g, node) => { putSample(await api.patchGate(sample.id, g.id, { stat_nodes: [...g.stat_nodes, node] }), false); }}
          onClose={() => setShowStat(false)} />
      )}
      {showAccount && me?.enabled && me.user && <AccountDialog me={me} onClose={() => setShowAccount(false)} />}
      {showHelp && <HelpDialog onClose={() => setShowHelp(false)} />}
      {showNByN && app && sample && <NByN sample={sample} popId={sample.gates.some((g) => g.id === cur.popId) ? cur.popId : null} onShow={(nx, ny) => { updPanel(cur.id, { x: nx, y: ny }); setShowNByN(false); }} onClose={() => setShowNByN(false)} />}
      {showMethods && app && <MethodsDialog sample={sample} groupName={curGroup} onNotice={setNotice} onClose={() => setShowMethods(false)} />}
      {showReport && app && sample && (
        <ReportDialog sample={sample} groupName={curGroup} groupSamples={groupSamples} panels={panels.length} onScreen={saveScreen} onNotice={setNotice} onClose={() => setShowReport(false)} />
      )}
      {showCheck && app && sample && (
        <CompCheck sample={sample} popId={selId ?? popId} onClose={() => setShowCheck(false)}
          onShow={(ax, ay) => { setShowCheck(false); updPanel(cur.id, { x: ax, y: ay }); }} />
      )}
      {showUnmix && app && sample && (
        <Unmix app={app} sample={sample} popId={selId ?? popId} onState={(s) => { setApp(s); setRev((r) => r + 1); }} onNotice={setNotice} onClose={() => setShowUnmix(false)}
          onShow={(ax, ay) => { setShowUnmix(false); updPanel(cur.id, { x: ax, y: ay }); }} />
      )}
      {showTable && app && <StatsTable app={app} sample={sample} onClose={() => setShowTable(false)} />}
      {showPlate && sample && sample.channels.some((c) => c.name === "Index Row") && <IndexPlate sample={sample} popId={selId ?? popId} onClose={() => setShowPlate(false)} />}
      {picker && <FilePicker mode={picker} onCancel={() => { relinking.current = false; setPicker(null); }} onPick={onPicked} />}
    </div>
  );
}
