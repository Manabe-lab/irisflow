import { useEffect, useMemo, useRef, useState } from "react";
import { CHANNEL_STATS, FREE_STATS, isFreeStat, pctLabel, statLabel } from "./StatDialog";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";
import { clusterParamsOf } from "./palettes";
import { NO_GRAPH, TableGraph, type GraphDef } from "./TableGraph";
import { CalibDialog, type Calibration } from "./CalibDialog";

const STATS: [string, string][] = [
  ["median", lbl("中央値")], ["mean", lbl("平均")], ["geomean", lbl("幾何平均")], ["mode", lbl("最頻値")],
  ["cv", "CV"], ["robust_cv", lbl("ロバスト CV")], ["sd", "SD"], ["mad", "MAD"], ["rsd", "rSD"], ["rcv", "rCV"],
];

type Row = (string | number | null)[];
type Fmt = { kind: "sd"; mean: number; sd: number } | { kind: "range"; name: string; min: number; max: number };
interface Range { name: string; min: number; max: number } // FlowJo's Expected Range
interface Summary { label: string; values: (number | null)[] }  // a row under the table: each column over the samples
interface Table { columns: string[]; rows: Row[]; ids?: string[]; calib?: Record<string, { name: string; unit: string; lo: number; hi: number }>; heat?: string[]; format?: Record<string, Fmt>; control?: number | null; summary?: Summary[]; parts?: { title: string; rows: Row[]; control?: number | null; summary?: Summary[] }[] } // parts: one table per keyword value (iteration) // heat: titles of the columns marked for the heat map (table from a list)
/** One column of a table built from a list (FlowJo's Table Editor: one row of the editor). */
interface TableCol { id: string; lineage: string | null; stat: string; channel: string; of: string | null; amount?: number | null; name: string; heat: boolean; sd: boolean; range: string; calib?: string }  // calib: id of a bead calibration that converts the value (MESF, ABC)
const DND = "application/x-irisflow-stat"; // a population or statistic node dragged from the list: { lineage, stat, channel, of }
interface Formula { name: string; expr: string }
/** Table definition; stored on the server and saved in the workspace file. */
interface TableDef { id: string; name: string; iterate: string; ranges: Range[]; sdall: boolean; mode: "auto" | "list"; cols: TableCol[]; stats: string[]; channels: string[]; keywords: string[]; hidden: string[]; group: string; heat: boolean; formulas: Formula[];
  clusters?: { cluster: string; lineage: string | null; count: boolean; pct: boolean }[];
  summary?: string[];  // rows under the table: mean, sd, cv, median, min, max of each column
  control?: string;
  graph?: GraphDef | null }  // the graph of the table: columns against a numeric keyword (titration, dose-response)   // id of the control sample; formulas refer to its values as k1, k2, ...  // columns from a cluster parameter: every cluster, as a count and / or a share of the population

const SUMMARY: [string, string][] = [["mean", lbl("平均")], ["sd", "SD"], ["cv", "CV(%)"], ["median", lbl("中央値")], ["min", lbl("最小")], ["max", lbl("最大")]];

export const cell = (v: string | number | null) => {
  if (v === null) return "";
  if (typeof v === "string") return v;
  if (Number.isInteger(v)) return v.toLocaleString("en-US");
  const a = Math.abs(v);
  return a >= 1000 ? Math.round(v).toLocaleString("en-US") : a >= 10 ? v.toFixed(1) : a >= 0.1 ? v.toFixed(2) : v.toPrecision(3);
};

export function StatsTable({ app, sample, onClose }: { app: AppState; sample?: Sample | null; onClose(): void }) {
  const channels = useMemo(() => {
    const seen = new Map<string, string>();
    for (const s of app.samples) for (const c of s.channels) if ((c.kind === "fluoro" || c.kind === "fluoro_ols") && !seen.has(c.name)) seen.set(c.name, c.label);
    return [...seen.entries()];
  }, [app]);
  // keywords worth a column: those whose value differs between samples, plus the acquisition date
  const keywords = useMemo(() => {
    const all = new Set<string>();
    for (const s of app.samples) for (const k of Object.keys(s.keywords)) all.add(k);
    return [...all].filter((k) => k === "$DATE" || new Set(app.samples.map((s) => s.keywords[k] ?? "")).size > 1).sort();
  }, [app]);
  const groups = useMemo(() => app.groups.slice(1).map((g) => g.name), [app]);  // without "All Samples" (= すべて)
  // populations by lineage, labelled by path, in tree order of the first sample that has them
  const pops = useMemo(() => {
    const seen = new Map<string, string>();
    for (const s of app.samples) {
      const path = (id: string | null): string => {
        const g = s.gates.find((o) => o.id === id);
        return g ? (g.parent_id ? `${path(g.parent_id)}/${g.name}` : g.name) : "";
      };
      for (const g of s.gates) if (!seen.has(g.lineage_id)) seen.set(g.lineage_id, path(g.id));
    }
    return [...seen.entries()];
  }, [app]);

  // several tables (FlowJo: add, duplicate and remove tables); the one last looked at is remembered in this browser
  const [defs, setDefs] = useState<TableDef[] | null>(null);
  const [cur, setCur] = useState(() => { try { return localStorage.getItem("irisflow.table") ?? ""; } catch { return ""; } });
  const [renaming, setRenaming] = useState<string | null>(null);
  const [table, setTable] = useState<Table | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Formula>({ name: "", expr: "" });
  const [graphing, setGraphing] = useState(false);
  // bead calibrations (MESF, ABC): edited in their own window; a column of a table from a list can be converted with one
  const [calibs, setCalibs] = useState<Calibration[]>([]);
  const [calibrating, setCalibrating] = useState(false);
  const [calibSeq, setCalibSeq] = useState(0);
  useEffect(() => { fetch("/api/calibrations").then((r) => r.json()).then(setCalibs).catch(() => undefined); }, [calibSeq]);
  const seq = useRef(0);
  const def = defs?.find((d) => d.id === cur) ?? defs?.[0] ?? null;
  const choose = (id: string) => { setCur(id); try { localStorage.setItem("irisflow.table", id); } catch { /* ignore */ } };
  const setDef = (fn: (d: TableDef) => TableDef) => setDefs((ds) => ds && ds.map((o) => (o.id === (def?.id ?? "") ? fn(o) : o)));
  const started = (d: TableDef): TableDef => (d.stats.length || d.formulas.length || d.channels.length || d.mode === "list" ? d : { ...d, stats: ["median"] });

  useEffect(() => {
    fetch("/api/tabledefs").then((r) => r.json()).then((ds: TableDef[]) => setDefs(ds.map(started))).catch((e) => setError(String(e)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const addTable = async (copy: boolean) => {
    if (!def) return;
    const r = await fetch("/api/tabledefs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(copy ? { copy_of: def.id } : {}) });
    if (!r.ok) { setError(pick("表を追加できませんでした", "The table could not be added")); return; }
    const out = (await r.json()) as { id: string; tables: TableDef[] };
    setDefs(out.tables.map(started)); choose(out.id);
  };
  const deleteTable = async () => {
    if (!def || !window.confirm(pick(`表「${def.name}」の定義を削除します。元に戻せません。よろしいですか?`, `Delete the definition of table "${def.name}"? This cannot be undone.`))) return;
    const r = await fetch(`/api/tabledefs/${def.id}`, { method: "DELETE" });
    if (!r.ok) { setError(pick("表を削除できませんでした", "The table could not be deleted")); return; }
    const ds = ((await r.json()) as TableDef[]).map(started);
    setDefs(ds); choose(ds[0].id);
  };

  // cluster parameters of the samples (FlowSOM, Leiden, ... and results kept under a name), for the cluster columns
  const clusterParams = useMemo(() => [...new Set(app.samples.flatMap((s) => clusterParamsOf(s)))].filter((n) => !n.endsWith("_node")), [app]);
  const [cdraft, setCdraft] = useState({ cluster: "", lineage: "", count: false, pct: true });

  // store the definition, then build the table from it
  useEffect(() => {
    if (!def) return;
    const mine = ++seq.current;
    (async () => {
      try {
        await fetch(`/api/tabledef?id=${def.id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(def) });
        const r = await fetch(`/api/table?saved=true&id=${def.id}`);
        if (mine !== seq.current) return;
        if (!r.ok) { setError((await r.json()).detail ?? r.statusText); return; }
        setTable(await r.json());
        setError(null);
      } catch (e) { if (mine === seq.current) setError(e instanceof Error ? e.message : String(e)); }
    })();
  }, [def, calibSeq]);

  const upd = (patch: Partial<TableDef>) => setDef((d) => ({ ...d, ...patch }));
  const toggle = (key: "stats" | "channels" | "keywords" | "hidden", v: string) =>
    def && upd({ [key]: def[key].includes(v) ? def[key].filter((o) => o !== v) : [...def[key], v] });

  // heat map: each numeric column is shaded from its smallest to its largest value
  const range = useMemo(() => {
    if (!table) return [];
    return table.columns.map((_, j) => {
      const vals = table.rows.map((r) => r[j]).filter((v): v is number => typeof v === "number");
      return vals.length > 1 ? [Math.min(...vals), Math.max(...vals)] : null;
    });
  }, [table]);
  /** Look of one cell: heat map, distance from the column mean in SD (more than 1 SD light, more than 2 SD strong;
   *  above the mean orange, below blue), or outside its expected range (red, bold). */
  const shade = (v: string | number | null, j: number): React.CSSProperties | undefined => {
    if (typeof v !== "number" || !table) return undefined;
    const cal = table.calib?.[table.columns[j]];
    if (cal && (v < cal.lo || v > cal.hi)) return { fontStyle: "italic", color: "#8a6500" };  // outside the span of the beads: extrapolated
    const f = table.format?.[table.columns[j]];
    if (f?.kind === "sd") {
      const z = (v - f.mean) / f.sd, a = Math.abs(z);
      return a > 1 ? { background: `rgba(${z > 0 ? "213, 94, 0" : "0, 114, 178"}, ${a > 2 ? 0.5 : 0.18})`, fontWeight: a > 2 ? 700 : undefined } : undefined;
    }
    if (f?.kind === "range") return v < f.min || v > f.max ? { color: "#B00020", fontWeight: 700, background: "rgba(176, 0, 32, 0.08)" } : undefined;
    const r = range[j];
    const on = def?.mode === "list" ? !!table.heat?.includes(table.columns[j]) : !!def?.heat && !["全イベント数", "Total events"].includes(table.columns[j]);
    if (!on || !r || r[1] === r[0]) return undefined;
    return { background: `rgba(15, 118, 110, ${(0.08 + 0.5 * (v - r[0]) / (r[1] - r[0])).toFixed(3)})` };
  };
  const [newRange, setNewRange] = useState({ name: "", min: "", max: "" });

  // ---- table from a list of columns: populations and statistic nodes are dragged in from the tree of one sample ----
  const [treeSid, setTreeSid] = useState(sample?.id ?? app.samples[0]?.id ?? "");
  const tree = app.samples.find((o) => o.id === treeSid) ?? app.samples[0] ?? null;
  const list = def?.mode === "list";
  const cols = def?.cols ?? [];
  const popName = (lin: string | null) => (lin === null ? lbl("すべてのイベント") : pops.find(([l]) => l === lin)?.[1] ?? lbl("(この集団はありません)"));
  const addCol = (c: Pick<TableCol, "lineage" | "stat" | "channel" | "of" | "amount">) => {
    if (!def) return;
    if (cols.some((o) => o.lineage === c.lineage && o.stat === c.stat && o.channel === c.channel && o.of === c.of && (o.amount ?? null) === (c.amount ?? null) && !o.name)) return; // already a column
    upd({ cols: [...cols, { ...c, id: Math.random().toString(36).slice(2, 10), name: "", heat: false, sd: false, range: "" }] });
  };
  const setCol = (id: string, patch: Partial<TableCol>) => upd({ cols: cols.map((o) => (o.id === id ? { ...o, ...patch } : o)) });
  const moveCol = (i: number, d: number) => { const next = [...cols]; [next[i], next[i + d]] = [next[i + d], next[i]]; upd({ cols: next }); };
  const dragStart = (e: React.DragEvent, c: Pick<TableCol, "lineage" | "stat" | "channel" | "of" | "amount">) => { e.dataTransfer.setData(DND, JSON.stringify(c)); e.dataTransfer.effectAllowed = "copy"; };
  /** The populations above one, nearest first, in the sample of the tree (for "Freq. of"). */
  const above = (lin: string | null): [string, string][] => {
    const out: [string, string][] = [];
    let g = tree?.gates.find((o) => o.lineage_id === lin);
    while (g?.parent_id) { g = tree!.gates.find((o) => o.id === g!.parent_id); if (g) out.push([g.lineage_id, g.name]); }
    return out;
  };
  const depth = (g: Sample["gates"][number]) => { let k = 0, q = g.parent_id; while (q) { k++; q = tree?.gates.find((o) => o.id === q)?.parent_id ?? null; } return k; };
  const saveHtml = () => {
    if (!table) return;
    const esc = (t: string) => t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]!);
    const tr = (r: Row) => `<tr>${r.map((v, j) => { const st = shade(v, j), css = st ? [st.background ? `background:${String(st.background)}` : "", st.color ? `color:${st.color}` : "", st.fontWeight ? "font-weight:700" : ""].filter(Boolean).join(";") : ""; return `<td${typeof v === "number" ? ' class="n"' : ""}${css ? ` style="${css}"` : ""}>${esc(cell(v))}</td>`; }).join("")}</tr>`;
    const headRow = `<thead><tr>${table.columns.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>`;
    const foot = (sm?: Summary[]) => (sm?.length ? `<tfoot>${sm.map((r) => `<tr>${r.values.map((v, j) => (j === 1 ? `<th>${esc(r.label)}</th>` : `<td class="n">${v === null ? "" : esc(cell(v))}</td>`)).join("")}</tr>`).join("")}</tfoot>` : "");
    const body = (table.parts?.length ? table.parts : [{ title: "", rows: table.rows, summary: table.summary }]).map((p) => `${p.title ? `<h2>${esc(p.title)}</h2>` : ""}<table>${headRow}<tbody>\n${p.rows.map(tr).join("\n")}\n</tbody>${foot(p.summary)}</table>`).join("\n");
    const html = `<!doctype html>\n<html lang="ja"><head><meta charset="utf-8"><title>statistics</title><style>body{font-family:system-ui,sans-serif;margin:24px;color:#1F2328}table{border-collapse:collapse;font-size:13px}th,td{padding:5px 10px;border:1px solid #d0d7de;white-space:nowrap}th{background:#f3f4f6;text-align:left}td.n{text-align:right;font-variant-numeric:tabular-nums}h2{font-size:15px;margin:18px 0 6px}tfoot td,tfoot th{background:#f8f9fa;border-top:2px solid #afb8c1}</style></head><body>${body}</body></html>\n`;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([html], { type: "text/html" })); a.download = "statistics.html"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };

  return (
    <>
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label={lbl("統計テーブル")}>
        <div className="layout-tabs" role="tablist" aria-label={lbl("表の一覧")}>
          <strong>{lbl("統計テーブル")}</strong>
          {(defs ?? []).map((d) => renaming === d.id
            ? <input key={d.id} aria-label={lbl("表の名前")} autoFocus defaultValue={d.name} onBlur={(e) => { const n = e.target.value.trim(); setRenaming(null); if (n && n !== d.name) setDefs((ds) => ds && ds.map((o) => (o.id === d.id ? { ...o, name: n } : o))); }}
                onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); else if (e.key === "Escape") setRenaming(null); }} />
            : <button key={d.id} type="button" role="tab" aria-selected={d.id === def?.id} className={d.id === def?.id ? "on" : ""} title={pick("ダブルクリックで名前を変えられます", "Double-click to rename")}
                onClick={() => choose(d.id)} onDoubleClick={() => { choose(d.id); setRenaming(d.id); }}>{d.name}</button>)}
          <button type="button" disabled={!def} onClick={() => void addTable(false)}>{lbl("＋ 新規")}</button>
          <button type="button" disabled={!def} onClick={() => void addTable(true)}>{lbl("複製")}</button>
          <button type="button" disabled={!def} onClick={() => void deleteTable()}>{lbl("削除")}</button>
        </div>
        {def && (
          <div className="table-opts">
            <div className="chips">
              <span className="label">{lbl("表の作り方")}</span>
              <label className="check"><input type="radio" name="tblmode" checked={!list} onChange={() => upd({ mode: "auto" })} /><span>{lbl("自動(すべての集団 × 選んだ統計量)")}</span></label>
              <label className="check"><input type="radio" name="tblmode" checked={list} onChange={() => upd({ mode: "list" })} /><span>{lbl("列を選ぶ(FlowJo の Table Editor)")}</span></label>
              <button type="button" className="plain calib-open" title={pick("ビーズから検量線を作り、蛍光強度を分子数(MESF、ABC)に換算します。換算した列は「列を選ぶ」の表で作れます", "Makes a calibration line from beads to convert intensities to molecules per cell (MESF, ABC). Converted columns are made in a table with \"Choose columns\"")} onClick={() => setCalibrating(true)}>{lbl("検量線(MESF / ABC)…")}</button>
            </div>
            {list && tree && (
              <div className="tbl-edit">
                <div className="tbl-tree" aria-label={lbl("集団と統計量")}>
                  <select aria-label={lbl("一覧のサンプル")} value={tree.id} onChange={(e) => setTreeSid(e.target.value)}>
                    {app.samples.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                  </select>
                  <div className="tt-row" draggable onDragStart={(e) => dragStart(e, { lineage: null, stat: "count", channel: "", of: null })}
                    onDoubleClick={() => addCol({ lineage: null, stat: "count", channel: "", of: null })}>{lbl("すべてのイベント")}</div>
                  {tree.gates.map((g) => (
                    <div key={g.id}>
                      <div className="tt-row" style={{ paddingLeft: 8 + (depth(g) + 1) * 12 }} draggable title={pick("集団: 親に対する割合の列になります(統計量は右で変えられます)", "Population: becomes a Freq. of Parent column (the statistic can be changed at the right)")}
                        onDragStart={(e) => dragStart(e, { lineage: g.lineage_id, stat: "freq_parent", channel: "", of: null })}
                        onDoubleClick={() => addCol({ lineage: g.lineage_id, stat: "freq_parent", channel: "", of: null })}>{g.name}</div>
                      {g.stat_values.map((v, i) => (
                        <div key={i} className="tt-row tt-stat" style={{ paddingLeft: 8 + (depth(g) + 2) * 12 }} draggable title={lbl("統計ノード")}
                          onDragStart={(e) => dragStart(e, { lineage: g.lineage_id, stat: v.stat, channel: v.channel, of: v.of ?? null, amount: v.amount ?? null })}
                          onDoubleClick={() => addCol({ lineage: g.lineage_id, stat: v.stat, channel: v.channel, of: v.of ?? null, amount: v.amount ?? null })}>Σ {statLabel(v)}</div>
                      ))}
                    </div>
                  ))}
                </div>
                <div className="tbl-cols" aria-label={lbl("表の列")} onDragOver={(e) => { if (e.dataTransfer.types.includes(DND)) e.preventDefault(); }}
                  onDrop={(e) => { const raw = e.dataTransfer.getData(DND); if (!raw) return; e.preventDefault(); try { addCol(JSON.parse(raw)); } catch { /* not ours */ } }}>
                  <div className="tbl-cols-head">
                    <span className="label">{lbl("表の列(上から順に、表の左から並びます)")}</span>
                    <button type="button" className="plain" disabled={!cols.length} onClick={() => upd({ cols: cols.map((o) => ({ ...o, heat: !cols.every((c) => c.heat), sd: false, range: "" })) })}>{cols.length && cols.every((c) => c.heat) ? lbl("ヒートマップをすべて外す") : lbl("すべてヒートマップ")}</button>
                  </div>
                  {cols.length === 0 && <div className="muted tbl-hint">{pick("左の一覧から、集団や統計ノード(Σ)をここへドラッグするか、ダブルクリックしてください。1 行が表の 1 列になります。", "Drag populations or statistic nodes (Σ) from the list at the left to here, or double-click them. Each row becomes one column of the table.")}</div>}
                  {cols.map((c, i) => {
                    const up = above(c.lineage);
                    const pctOpt = [["percentile", lbl("パーセンタイル")] as [string, string]];
                    const stats = c.lineage === null ? [FREE_STATS[0], ...CHANNEL_STATS, ...pctOpt] : [...FREE_STATS, ...CHANNEL_STATS, ...pctOpt, ...(c.stat === "stain_index" ? [["stain_index", "Stain Index"] as [string, string]] : []), ...(c.stat === "abs_count" ? [["abs_count", lbl("絶対数(ビーズ)")] as [string, string]] : [])];  // a Stain Index or an absolute count comes in from its node of the tree (it needs a second population)
                    const n = `列 ${i + 1} `, ne = `column ${i + 1}`;
                    return (
                      <div key={c.id} className="tbl-col">
                        <button type="button" aria-label={pick(`${n}を上へ`, `Move ${ne} up`)} disabled={i === 0} onClick={() => moveCol(i, -1)}>▲</button>
                        <button type="button" aria-label={pick(`${n}を下へ`, `Move ${ne} down`)} disabled={i === cols.length - 1} onClick={() => moveCol(i, 1)}>▼</button>
                        <span className="tbl-pop" title={popName(c.lineage)}>{popName(c.lineage)}</span>
                        <select aria-label={pick(`${n}の統計量`, `Statistic of ${ne}`)} value={c.stat} onChange={(e) => { const st = e.target.value; setCol(c.id, { calib: "", stat: st, channel: isFreeStat(st) ? "" : c.channel || channels[0]?.[0] || "", of: st === "freq_of" ? c.of ?? up[0]?.[0] ?? null : null, amount: st === "percentile" ? 95 : null }); }}>
                          {stats.map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                        </select>
                        {!isFreeStat(c.stat) && c.stat !== "abs_count" && (
                          <select aria-label={pick(`${n}のパラメータ`, `Parameter of ${ne}`)} value={c.channel} onChange={(e) => setCol(c.id, { channel: e.target.value, calib: "" })}>
                            {!channels.some(([name]) => name === c.channel) && <option value={c.channel}>{c.channel}</option>}
                            {channels.map(([name, label]) => <option key={name} value={name}>{label ? `${label} : ${name}` : name}</option>)}
                          </select>
                        )}
                        {c.stat === "percentile" && (
                          <input key={`p${c.amount}`} className="tbl-pct" aria-label={pick(`${n}のパーセンタイル`, `Percentile of ${ne}`)} title={pctLabel(c.amount)} inputMode="decimal" defaultValue={c.amount ?? ""}
                            onBlur={(e) => { const v = Number(e.target.value); if (e.target.value.trim() !== "" && Number.isFinite(v) && v > 0 && v < 100) { if (v !== c.amount) setCol(c.id, { amount: v }); } else e.target.value = String(c.amount ?? ""); }}
                            onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                        )}
                        {(c.calib || calibs.some((o) => o.channel === c.channel && o.stat === c.stat)) && (
                          <select aria-label={pick(`${n}の換算`, `Conversion of ${ne}`)} title={pick("ビーズの検量線で、蛍光強度を分子数(MESF、ABC)に換算します。同じパラメータ・同じ統計量で作った検量線が選べます", "Converts the intensity to molecules per cell (MESF, ABC) with a bead calibration. Calibrations made with the same parameter and statistic can be chosen")} value={c.calib ?? ""} onChange={(e) => setCol(c.id, { calib: e.target.value })}>
                            <option value="">{lbl("(換算しない)")}</option>
                            {c.calib && !calibs.some((o) => o.id === c.calib) && <option value={c.calib}>{lbl("(この検量線はありません)")}</option>}
                            {calibs.filter((o) => o.channel === c.channel && o.stat === c.stat).map((o) => <option key={o.id} value={o.id}>→ {o.unit}({o.name})</option>)}
                          </select>
                        )}
                        {c.stat === "freq_of" && (
                          <select aria-label={pick(`${n}の相手の集団`, `Reference population of ${ne}`)} value={c.of ?? ""} onChange={(e) => setCol(c.id, { of: e.target.value || null })}>
                            {up.length === 0 && <option value="">{lbl("(上の集団がありません)")}</option>}
                            {up.map(([lin, name]) => <option key={lin} value={lin}>{name}</option>)}
                          </select>
                        )}
                        <input aria-label={pick(`${n}の列名`, `Name of ${ne}`)} placeholder={lbl("列名(空欄なら自動)")} defaultValue={c.name} onBlur={(e) => { if (e.target.value.trim() !== c.name) setCol(c.id, { name: e.target.value.trim() }); }}
                          onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                        <select aria-label={pick(`${n}の書式`, `Format of ${ne}`)} title={pick("この列のセルの色付け: ヒートマップ(最小〜最大)、SD(列の平均から 1 SD・2 SD を超えた値)、期待される範囲(範囲外を赤字)", "Colouring of the cells of this column: heat map (minimum to maximum), SD (values more than 1 SD or 2 SD from the column mean), expected range (values outside it in red)")}
                          value={c.sd ? "sd" : c.range ? `r:${c.range}` : c.heat ? "heat" : ""}
                          onChange={(e) => { const v = e.target.value; setCol(c.id, { heat: v === "heat", sd: v === "sd", range: v.startsWith("r:") ? v.slice(2) : "" }); }}>
                          <option value="">{lbl("色なし")}</option><option value="heat">{lbl("ヒートマップ")}</option><option value="sd">{lbl("SD(平均からのずれ)")}</option>
                          {def.ranges.map((r) => <option key={r.name} value={`r:${r.name}`}>{pick(`範囲: ${r.name}`, `Range: ${r.name}`)}</option>)}
                          {c.range && !def.ranges.some((r) => r.name === c.range) && <option value={`r:${c.range}`}>{pick(`範囲: ${c.range}(未定義)`, `Range: ${c.range} (not defined)`)}</option>}
                        </select>
                        <button type="button" aria-label={pick(`${n}を削除`, `Remove ${ne}`)} onClick={() => upd({ cols: cols.filter((o) => o.id !== c.id) })}>✕</button>
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
            {list && (
              <div>
                <div className="label">{pick("期待される範囲 (Expected Ranges) ― 名前・最小・最大を登録し、列の「書式」で選びます。範囲の外の値が赤い太字になります", "Expected Ranges ― enter a name, minimum and maximum, then choose the range in the \"Format\" of a column. Values outside the range are shown in bold red")}</div>
                {def.ranges.map((r) => (
                  <div key={r.name} className="formula">
                    <span className="fname">{r.name}</span><code>{r.min} {pick("〜", "to")} {r.max}</code>
                    <button type="button" className="x" aria-label={pick(`範囲 ${r.name} を削除`, `Delete range ${r.name}`)} onClick={() => upd({ ranges: def.ranges.filter((o) => o.name !== r.name) })}>✕</button>
                  </div>
                ))}
                <form className="formula" onSubmit={(e) => {
                  e.preventDefault();
                  const name = newRange.name.trim(), lo = Number(newRange.min), hi = Number(newRange.max);
                  if (!name || newRange.min.trim() === "" || newRange.max.trim() === "" || !Number.isFinite(lo) || !Number.isFinite(hi) || lo > hi) { setError(pick("範囲は、名前と、最小 ≦ 最大 の数値で入力してください", "Enter a range as a name and numbers with minimum ≤ maximum")); return; }
                  upd({ ranges: [...def.ranges.filter((o) => o.name !== name), { name, min: lo, max: hi }] });
                  setNewRange({ name: "", min: "", max: "" });
                }}>
                  <input aria-label={lbl("範囲の名前")} placeholder={lbl("名前(例: CD4 %)")} value={newRange.name} onChange={(e) => setNewRange({ ...newRange, name: e.target.value })} />
                  <input aria-label={lbl("範囲の最小")} placeholder={lbl("最小")} value={newRange.min} onChange={(e) => setNewRange({ ...newRange, min: e.target.value })} />
                  <input aria-label={lbl("範囲の最大")} placeholder={lbl("最大")} value={newRange.max} onChange={(e) => setNewRange({ ...newRange, max: e.target.value })} />
                  <button type="submit" className="plain">{lbl("追加")}</button>
                </form>
              </div>
            )}
            {!list && <>
            <div>
              <div className="label">{lbl("統計量")}</div>
              <div className="chips">
                {STATS.map(([k, label]) => (
                  <label key={k} className="check"><input type="checkbox" checked={def.stats.includes(k)} onChange={() => toggle("stats", k)} /><span>{label}</span></label>
                ))}
              </div>
            </div>
            <div>
              <div className="label">{lbl("チャネル(選ぶと各集団の統計量の列が加わります)")}</div>
              <div className="chips">
                {channels.map(([name, label]) => (
                  <label key={name} className="check"><input type="checkbox" checked={def.channels.includes(name)} onChange={() => toggle("channels", name)} /><span>{label ? `${label} : ${name}` : name}</span></label>
                ))}
              </div>
            </div>
            {pops.length > 0 && (
              <div>
                <div className="label">{lbl("集団(チェックを外すと表から除く)")}</div>
                <div className="chips">
                  {pops.map(([lin, label]) => (
                    <label key={lin} className="check"><input type="checkbox" checked={!def.hidden.includes(lin)} onChange={() => toggle("hidden", lin)} /><span>{label}</span></label>
                  ))}
                </div>
              </div>
            )}
            </>}
            <div className="chips">
              {groups.length > 0 && (
                <label className="check"><span>{lbl("グループ")}</span>
                  <select aria-label={lbl("表にするグループ")} value={def.group} onChange={(e) => upd({ group: e.target.value })}>
                    <option value="">{lbl("すべて")}</option>{groups.map((g) => <option key={g} value={g}>{g}</option>)}
                  </select>
                </label>
              )}
              {keywords.length > 0 && (
                <label className="check" title={pick("選んだキーワードの値ごとに、表を分けます(FlowJo の Iteration)。Excel では値ごとのシートになります", "Splits the table by the values of the chosen keyword (FlowJo: Iteration). In Excel each value gets its own sheet")}><span>{lbl("表を分ける")}</span>
                  <select aria-label={lbl("表を分けるキーワード")} value={def.iterate} onChange={(e) => upd({ iterate: e.target.value })}>
                    <option value="">{lbl("分けない")}</option>
                    {!keywords.includes(def.iterate) && def.iterate && <option value={def.iterate}>{def.iterate}</option>}
                    {keywords.map((k) => <option key={k} value={k}>{lblf("{0} の値ごと", k)}</option>)}
                  </select>
                </label>
              )}
              {!list && <label className="check"><input type="checkbox" checked={def.heat} onChange={(e) => upd({ heat: e.target.checked })} /><span>{lbl("ヒートマップ(列ごとに最小〜最大で色付け)")}</span></label>}
              {!list && <label className="check" title={pick("列の平均から 1 SD を超えた値を薄く、2 SD を超えた値を濃く太字で色付けします(平均より上は橙、下は青。SD は標本標準偏差)。ヒートマップより優先します", "Values more than 1 SD from the column mean are shaded lightly, values more than 2 SD strongly and in bold (above the mean orange, below blue; SD is the sample standard deviation). Takes precedence over the heat map")}><input type="checkbox" checked={def.sdall} onChange={(e) => upd({ sdall: e.target.checked })} /><span>{lbl("SD で色分け(平均 ± 1 SD / ± 2 SD)")}</span></label>}
            </div>
            <div className="chips">
              <span className="label" title={pick("表の下に、列ごとにサンプルをまとめた行を足します(FlowJo の Mean / SD の行)。空のセルは除いて計算します。SD は標本標準偏差(n − 1 で割る)、CV = 100 × SD ÷ 平均 です。表を分けているときは、分けた表ごとに計算します。保存するファイルにも入ります", "Adds rows under the table that summarise each column over the samples (FlowJo: the Mean / SD rows). Empty cells are left out. SD is the sample standard deviation (divided by n − 1); CV = 100 × SD ÷ mean. When the table is split, every part gets its own rows. The rows are also written to the saved files")}>{lbl("要約の行(表の下)")}</span>
              {SUMMARY.map(([k, label]) => (
                <label key={k} className="check"><input type="checkbox" aria-label={pick(`要約の行: ${label}`, `Summary row: ${label}`)} checked={(def.summary ?? []).includes(k)} onChange={() => upd({ summary: (def.summary ?? []).includes(k) ? (def.summary ?? []).filter((o) => o !== k) : [...(def.summary ?? []), k] })} /><span>{label}</span></label>
              ))}
            </div>
            {keywords.length > 0 && (
              <div>
                <div className="label">{lbl("キーワード列(サンプル間で値が異なるもの)")}</div>
                <div className="chips">
                  {keywords.map((k) => (
                    <label key={k} className="check"><input type="checkbox" checked={def.keywords.includes(k)} onChange={() => toggle("keywords", k)} /><span>{k}</span></label>
                  ))}
                </div>
              </div>
            )}
            {clusterParams.length > 0 && (
              <div>
                <div className="label" title={pick("クラスタリングの結果(FlowSOM など)から、クラスタごとの列を作ります。割合は、選んだ集団のイベントのうち、そのクラスタに入るものの割合です。クラスタに付けた名前が列名に出ます。集団を作る必要はありません", "Columns for every cluster of a clustering result (FlowSOM, ...). The share is the part of the chosen population's events that fall in the cluster. Names given to clusters appear in the titles. No populations need to be made")}>{lbl("クラスタの列(クラスタごとの割合・件数)")}</div>
                {(def.clusters ?? []).map((c, i) => (
                  <div key={i} className="formula">
                    <span className="fname">{c.cluster}</span><code>{c.lineage ? pops.find(([l]) => l === c.lineage)?.[1] ?? "?" : lbl("すべてのイベント")} · {[c.pct ? "%" : "", c.count ? lbl("件数") : ""].filter(Boolean).join(" + ")}</code>
                    <button type="button" className="x" aria-label={pick(`クラスタの列 ${c.cluster} を削除`, `Delete the cluster columns of ${c.cluster}`)} onClick={() => upd({ clusters: (def.clusters ?? []).filter((_, j) => j !== i) })}>✕</button>
                  </div>
                ))}
                <form className="formula" onSubmit={(e) => {
                  e.preventDefault();
                  const c = cdraft.cluster || clusterParams[0];
                  if (!cdraft.pct && !cdraft.count) return;
                  upd({ clusters: [...(def.clusters ?? []), { cluster: c, lineage: cdraft.lineage || null, count: cdraft.count, pct: cdraft.pct }] });
                }}>
                  <select aria-label={lbl("クラスタのパラメータ")} value={cdraft.cluster || clusterParams[0]} onChange={(e) => setCdraft({ ...cdraft, cluster: e.target.value })}>
                    {clusterParams.map((c) => <option key={c} value={c}>{c}</option>)}
                  </select>
                  <select aria-label={lbl("割合を出す集団")} value={cdraft.lineage} onChange={(e) => setCdraft({ ...cdraft, lineage: e.target.value })}>
                    <option value="">{lbl("すべてのイベント")}</option>
                    {pops.map(([l, path]) => <option key={l} value={l}>{path}</option>)}
                  </select>
                  <label className="check"><input type="checkbox" checked={cdraft.pct} onChange={(e) => setCdraft({ ...cdraft, pct: e.target.checked })} /><span>%</span></label>
                  <label className="check"><input type="checkbox" checked={cdraft.count} onChange={(e) => setCdraft({ ...cdraft, count: e.target.checked })} /><span>{lbl("件数")}</span></label>
                  <button type="submit" className="plain">{lbl("追加")}</button>
                </form>
              </div>
            )}
            <div>
              <div className="label">{lbl("数式の列(列は見出しの c1, c2, … で指定。例: c6 / c4 * 100)")}</div>
              <div className="chips">
                <label className="check" title={pick("対照のサンプルを選ぶと、数式の中でそのサンプルの値を k1, k2, … と書けます(番号は列の c1, c2, … と同じ)。例: c6 / k6 = 対照に対する比、c6 - k6 = 対照との差。FlowJo の Define as Control に当たります", "With a control sample chosen, a formula can refer to its values as k1, k2, … (numbered like the columns c1, c2, …). E.g. c6 / k6 = the ratio to the control, c6 - k6 = the difference from it. FlowJo: Define as Control")}><span>{lbl("対照のサンプル")}</span>
                  <select aria-label={lbl("対照のサンプル")} value={def.control ?? ""} onChange={(e) => upd({ control: e.target.value })}>
                    <option value="">{lbl("(なし)")}</option>
                    {def.control && !app.samples.some((o) => o.id === def.control) && <option value={def.control}>{lbl("(このサンプルはありません)")}</option>}
                    {app.samples.filter((o) => !def.group || o.groups.includes(def.group)).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
                  </select>
                </label>
                <span className="muted">{pick("対照の値は k1, k2, … で指定(例: c6 / k6)", "Refer to the values of the control as k1, k2, … (e.g. c6 / k6)")}</span>
              </div>
              {def.formulas.map((f, i) => (
                <div key={i} className="formula">
                  <span className="fname">{f.name}</span><code>{f.expr}</code>
                  <button type="button" className="x" aria-label={pick(`数式 ${f.name} を削除`, `Delete formula ${f.name}`)} onClick={() => upd({ formulas: def.formulas.filter((_, j) => j !== i) })}>✕</button>
                </div>
              ))}
              <form className="formula" onSubmit={(e) => {
                e.preventDefault();
                if (!draft.name.trim() || !draft.expr.trim()) return;
                upd({ formulas: [...def.formulas, { name: draft.name.trim(), expr: draft.expr.trim() }] });
                setDraft({ name: "", expr: "" });
              }}>
                <input aria-label={lbl("数式の列名")} placeholder={lbl("列名")} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} />
                <input aria-label={lbl("数式")} placeholder="c6 / c4 * 100" value={draft.expr} onChange={(e) => setDraft({ ...draft, expr: e.target.value })} />
                <button type="submit" className="plain">{lbl("追加")}</button>
              </form>
            </div>
          </div>
        )}
        {error && <div className="modal-error">{error}</div>}
        <div className="table-wrap">
          {table && (table.parts?.length ? table.parts : [{ title: "", rows: table.rows, control: table.control, summary: table.summary }]).map((part) => (
            <div key={part.title} className="tbl-part">
              {part.title && <h4>{part.title}</h4>}
              <table className="grid-table">
                <thead><tr>{table.columns.map((c, j) => <th key={c}><span className="cnum">c{j + 1}</span>{c}</th>)}</tr></thead>
                <tbody>
                  {part.rows.map((r, i) => (
                    <tr key={i} className={i === part.control ? "ctrl" : ""}>{r.map((v, j) => <td key={j} className={typeof v === "number" ? "num" : ""} style={shade(v, j)}>{cell(v)}{j === 1 && i === part.control && <span className="ctrl-tag">{lbl("対照")}</span>}</td>)}</tr>
                  ))}
                </tbody>
                {!!part.summary?.length && (
                  <tfoot>
                    {part.summary.map((r) => (
                      <tr key={r.label}>{r.values.map((v, j) => (j === 1 ? <th key={j} scope="row">{r.label}</th> : <td key={j} className="num">{v === null ? "" : cell(v)}</td>))}</tr>
                    ))}
                  </tfoot>
                )}
              </table>
            </div>
          ))}
        </div>
        <div className="modal-foot">
          <span className="note grow">{pick("この表の定義はワークスペースに保存されます。統計量は補正後の線形値で計算しています。", "The definition of this table is saved in the workspace. Statistics are computed on compensated linear values.")}</span>
          <button type="button" className="btn" disabled={!table || !def} title={pick("表の列を、数値のキーワード(濃度・希釈・時間など)に対して折れ線で描きます(タイトレーション・用量反応)", "Draws columns of the table as lines against a numeric keyword such as concentration, dilution or time (titration, dose-response)")} onClick={() => setGraphing(true)}>{lbl("グラフ…")}</button>
          <a className="btn" href={`/api/table?saved=true&format=txt&id=${def?.id ?? ""}`} download="statistics.txt" title={lbl("タブ区切りのテキスト")}>{lbl("テキストを保存")}</a>
          <button type="button" className="btn" disabled={!table} title={pick("ヒートマップ・SD・範囲の色も残ります", "Keeps the heat map, SD and range colours")} onClick={saveHtml}>{lbl("HTML を保存")}</button>
          <a className="btn" href={`/api/table?saved=true&format=csv&id=${def?.id ?? ""}`} download="statistics.csv">{lbl("CSV を保存")}</a>
          <a className="btn" href={`/api/table?saved=true&format=xlsx&id=${def?.id ?? ""}`} download="statistics.xlsx">{lbl("Excel を保存")}</a>
          <button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
    {calibrating && <CalibDialog app={app} onClose={() => { setCalibrating(false); setCalibSeq((k) => k + 1); }} />}
    {graphing && table && def && (
      <TableGraph app={app} name={def.name} columns={table.columns} rows={table.rows} ids={table.ids ?? []} skip={[...def.keywords, def.iterate]}
        graph={def.graph ?? NO_GRAPH} onChange={(g) => upd({ graph: g })} onClose={() => setGraphing(false)} />
    )}
    </>
  );
}
