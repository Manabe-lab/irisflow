import { useMemo, useRef } from "react";
import { lbl, pick } from "./i18n";
import type { AppState } from "./types";

/** Graph of a statistics table: which keyword runs along X, which columns are drawn, what splits the lines. */
export interface GraphDef { x: string; ys: string[]; series: string; xlog: boolean; ylog: boolean }
export const NO_GRAPH: GraphDef = { x: "", ys: [], series: "", xlog: true, ylog: false };
const GROUP = "\u0000group"; // series: the group column of the table

type Row = (string | number | null)[];
// Okabe-Ito colours (told apart with colour-vision deficiencies), black last
const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#7A6F00", "#000000"];

/** The number a keyword value stands for: "0.5", "0.5 µg/mL" -> 0.5; a dilution "1:200" or "1/200" -> 0.005. With
 *  the rest of the text (the unit), so that mixed units can be pointed out. */
export function keywordNumber(v: string | undefined | null): { value: number; unit: string } | null {
  if (v === undefined || v === null) return null;
  const t = String(v).trim().replace(/,(?=\d{3}\b)/g, "");
  const ratio = /^(\d*\.?\d+)\s*[:/]\s*(\d*\.?\d+)$/.exec(t);
  if (ratio) { const b = Number(ratio[2]); return b > 0 ? { value: Number(ratio[1]) / b, unit: ":" } : null; }
  const m = /^([-+]?\d*\.?\d+(?:[eE][-+]?\d+)?)\s*(.*)$/.exec(t);
  if (!m) return null;
  const value = Number(m[1]);
  return Number.isFinite(value) ? { value, unit: m[2].trim() } : null;
}

function linTicks(lo: number, hi: number, want = 5): number[] {
  const span = hi - lo || 1, raw = span / want, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag;
  const step = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * mag;
  const out = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : Number(v.toPrecision(12)));
  return out;
}
const num = (v: number) => {
  if (v === 0) return "0";
  const a = Math.abs(v);
  if (a >= 1e6 || a < 1e-4) return v.toExponential(1).replace("e+", "e");
  return a >= 1000 ? Math.round(v).toLocaleString("en-US") : String(Number(v.toPrecision(3)));
};

interface Axis { lo: number; hi: number; log: boolean; ticks: number[]; minor: number[]; at(v: number): number }
/** An axis over the values, 0..1 along it. Log: whole decades are labelled when the values span one or more. */
function axis(vals: number[], log: boolean): Axis {
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (log) {
    let a = Math.log10(lo), b = Math.log10(hi);
    const pad = (b - a || 0.3) * 0.06; a -= pad; b += pad;
    const decades: number[] = [], minor: number[] = [];
    for (let e = Math.floor(a); e <= Math.ceil(b); e++) {
      if (e >= a && e <= b) decades.push(10 ** e);
      for (const k of [2, 3, 4, 5, 6, 7, 8, 9]) { const m = Math.log10(k) + e; if (m >= a && m <= b) minor.push(k * 10 ** e); }
    }
    // less than two decades in sight: label 2 and 5 in between as well; hardly any of those either: round values
    let ticks = decades.length >= 2 ? decades : [...decades, ...minor.filter((m) => { const d = Number(m.toExponential(0)[0]); return d === 2 || d === 5; })].sort((p, q) => p - q);
    if (ticks.length < 3) ticks = linTicks(10 ** a, 10 ** b).filter((v) => v > 0);
    return { lo: 10 ** a, hi: 10 ** b, log, ticks, minor: decades.length ? minor : [], at: (v) => (Math.log10(v) - a) / (b - a) };
  }
  const pad = (hi - lo || Math.abs(hi) || 1) * 0.06;
  const zero = lo >= 0 && lo - pad < 0; // do not run below zero for values that are never negative
  lo = zero ? 0 : lo - pad; hi += pad;
  return { lo, hi, log, ticks: linTicks(lo, hi), minor: [], at: (v) => (v - lo) / (hi - lo) };
}

interface Point { x: number; ys: (number | null)[]; series: string; sample: string }

/** Titration and dose-response graph (no curve is fitted): the chosen columns of the statistics table against a
 *  numeric keyword of the samples. Every sample is a dot; the line runs through the mean of the dots at each X. */
export function TableGraph(p: { app: AppState; name: string; columns: string[]; rows: Row[]; ids: string[]; skip: string[]; graph: GraphDef; onChange(g: GraphDef): void; onClose(): void }) {
  const svgRef = useRef<SVGSVGElement | null>(null);
  const samples = useMemo(() => p.ids.map((id) => p.app.samples.find((s) => s.id === id) ?? null), [p.ids, p.app]);
  // keywords: those with a number for two or more different values (X), and those with more than one value (lines)
  const { xKeys, sKeys } = useMemo(() => {
    const all = new Set<string>();
    for (const s of samples) if (s) for (const k of Object.keys(s.keywords)) all.add(k);
    const xs: string[] = [], ss: string[] = [];
    for (const k of [...all].sort()) {
      const vals = samples.map((s) => s?.keywords[k] ?? "");
      if (new Set(vals).size > 1) ss.push(k);
      if (new Set(vals.map((v) => keywordNumber(v)?.value).filter((v) => v !== undefined)).size > 1) xs.push(k);
    }
    const likely = /conc|dilut|dose|titr|time|濃度|希釈|用量|時間/i;
    xs.sort((a, b) => Number(likely.test(b)) - Number(likely.test(a)));
    return { xKeys: xs, sKeys: ss };
  }, [samples]);
  const yCols = useMemo(() => p.columns.map((c, j) => [c, j] as [string, number]).filter(([c, j]) => j >= 2 && !p.skip.includes(c) && p.rows.some((r) => typeof r[j] === "number")), [p.columns, p.rows, p.skip]);

  const g = p.graph;
  const xk = xKeys.includes(g.x) ? g.x : xKeys[0] ?? "";
  const ys = g.ys.filter((y) => yCols.some(([c]) => c === y));
  const shownYs = ys.length ? ys : yCols.slice(0, 1).map(([c]) => c);
  const series = g.series === GROUP || sKeys.includes(g.series) ? g.series : "";
  const set = (patch: Partial<GraphDef>) => p.onChange({ ...g, x: xk, ys: shownYs, series, ...patch });

  const { points, units, noX } = useMemo(() => {
    const out: Point[] = [], un = new Set<string>();
    let miss = 0;
    const cols = shownYs.map((y) => p.columns.indexOf(y));
    p.rows.forEach((r, i) => {
      const s = samples[i];
      const n = s && xk ? keywordNumber(s.keywords[xk]) : null;
      if (!s || !n) { miss++; return; }
      un.add(n.unit);
      out.push({ x: n.value, ys: cols.map((j) => (typeof r[j] === "number" ? (r[j] as number) : null)), sample: s.name,
        series: series === GROUP ? String(r[0] ?? "") : series ? s.keywords[series] ?? "" : "" });
    });
    return { points: out, units: [...un], noX: miss };
  }, [p.rows, p.columns, samples, xk, shownYs.join("\u0000"), series]); // eslint-disable-line react-hooks/exhaustive-deps
  const names = useMemo(() => [...new Set(points.map((o) => o.series))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true })), [points]);
  const color = (s: string) => COLORS[names.indexOf(s) % COLORS.length];
  const none = pick("(なし)", "(none)");

  // ---- the figure: one panel per column, two across, the legend on the right ----
  const PW = 430, PH = 300, L = 62, R = 14, T = 26, B = 46, LEG = series ? 150 : 0;
  const across = Math.min(2, shownYs.length || 1), down = Math.ceil((shownYs.length || 1) / across);
  const W = across * PW + LEG, H = down * PH;
  const shown = points.filter((o) => !g.xlog || o.x > 0);
  const xNon = points.length - shown.length;
  let yNon = 0;
  const xa = shown.length ? axis(shown.map((o) => o.x), g.xlog) : null;
  const panels = xa ? shownYs.map((title, k) => {
    const ox = (k % across) * PW, oy = Math.floor(k / across) * PH;
    const pts = shown.filter((o) => o.ys[k] !== null && (!g.ylog || (o.ys[k] as number) > 0));
    yNon += shown.filter((o) => o.ys[k] !== null).length - pts.length;
    if (!pts.length) return <text key={title} x={ox + PW / 2} y={oy + PH / 2} fontSize={12} textAnchor="middle" fill="#5B6570">{title}: {pick("描ける値がありません", "no values to draw")}</text>;
    const ya = axis(pts.map((o) => o.ys[k] as number), g.ylog);
    const X = (v: number) => ox + L + xa.at(v) * (PW - L - R), Y = (v: number) => oy + T + (1 - ya.at(v)) * (PH - T - B);
    return (
      <g key={title} data-panel={title}>
        <rect x={ox + L} y={oy + T} width={PW - L - R} height={PH - T - B} fill="#fff" stroke="#8B949E" />
        {ya.ticks.map((v) => <g key={`y${v}`}><line x1={ox + L} x2={ox + PW - R} y1={Y(v)} y2={Y(v)} stroke="#EEF1F4" /><text x={ox + L - 6} y={Y(v) + 4} fontSize={11} textAnchor="end" fill="#5B6570">{num(v)}</text></g>)}
        {ya.minor.map((v) => <line key={`ym${v}`} x1={ox + L - 3} x2={ox + L} y1={Y(v)} y2={Y(v)} stroke="#8B949E" />)}
        {xa.ticks.map((v) => <g key={`x${v}`}><line x1={X(v)} x2={X(v)} y1={oy + PH - B} y2={oy + PH - B + 5} stroke="#8B949E" /><text x={X(v)} y={oy + PH - B + 17} fontSize={11} textAnchor="middle" fill="#5B6570">{num(v)}</text></g>)}
        {xa.minor.map((v) => <line key={`xm${v}`} x1={X(v)} x2={X(v)} y1={oy + PH - B} y2={oy + PH - B + 3} stroke="#8B949E" />)}
        {names.map((s) => {
          const mine = pts.filter((o) => o.series === s);
          const at = [...new Set(mine.map((o) => o.x))].sort((a, b) => a - b);
          const mean = at.map((x) => { const v = mine.filter((o) => o.x === x).map((o) => o.ys[k] as number); return [x, v.reduce((a, b) => a + b, 0) / v.length]; });
          return (
            <g key={s} data-series={s}>
              {mean.length > 1 && <path d={mean.map(([x, v], i) => `${i ? "L" : "M"}${X(x).toFixed(1)},${Y(v).toFixed(1)}`).join("")} fill="none" stroke={color(s)} strokeWidth={1.8} />}
              {mine.map((o, i) => <circle key={i} cx={X(o.x)} cy={Y(o.ys[k] as number)} r={3.4} fill={color(s)} stroke="#fff" strokeWidth={0.8}><title>{`${o.sample}${s ? ` · ${s}` : ""}\n${xk} = ${num(o.x)}\n${title} = ${num(o.ys[k] as number)}`}</title></circle>)}
            </g>
          );
        })}
        <text x={ox + L + (PW - L - R) / 2} y={oy + 16} fontSize={12} fontWeight={600} textAnchor="middle" fill="#1F2328">{title.length > 58 ? `…${title.slice(-57)}` : title}</text>
        <text x={ox + L + (PW - L - R) / 2} y={oy + PH - 8} fontSize={12} textAnchor="middle" fill="#1F2328">{xk}</text>
      </g>
    );
  }) : null;

  const text = () => {
    const svg = svgRef.current!.cloneNode(true) as SVGSVGElement;
    svg.setAttribute("xmlns", "http://www.w3.org/2000/svg"); svg.setAttribute("width", String(W)); svg.setAttribute("height", String(H));
    return new XMLSerializer().serializeToString(svg);
  };
  const save = (blob: Blob, ext: string) => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = `${p.name || "graph"}.${ext}`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  const savePng = () => {
    const url = URL.createObjectURL(new Blob([text()], { type: "image/svg+xml" })), img = new Image();
    img.onload = () => {
      const c = document.createElement("canvas"); c.width = W * 2; c.height = H * 2;
      const ctx = c.getContext("2d")!; ctx.fillStyle = "#fff"; ctx.fillRect(0, 0, c.width, c.height); ctx.drawImage(img, 0, 0, c.width, c.height);
      URL.revokeObjectURL(url);
      c.toBlob((b) => b && save(b, "png"), "image/png");
    };
    img.src = url;
  };
  const sorted = [...points].sort((a, b) => names.indexOf(a.series) - names.indexOf(b.series) || a.x - b.x || a.sample.localeCompare(b.sample));
  const seriesTitle = series === GROUP ? lbl("グループ") : series;
  const saveCsv = () => {
    const esc = (v: string | number | null) => (v === null ? "" : typeof v === "number" ? String(v) : /[",\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
    const lines = [[...(series ? [seriesTitle] : []), xk, lbl("サンプル"), ...shownYs], ...sorted.map((o) => [...(series ? [o.series] : []), o.x, o.sample, ...o.ys])];
    save(new Blob(["﻿" + lines.map((r) => r.map(esc).join(",")).join("\n") + "\n"], { type: "text/csv" }), "csv");
  };

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) p.onClose(); }}>
      <div className="modal wide tgraph" role="dialog" aria-label={lbl("統計テーブルのグラフ")}>
        <div className="modal-head">{pick("グラフ(タイトレーション・用量反応)", "Graph (titration, dose-response)")} · {p.name}</div>
        {!xKeys.length ? (
          <div className="modal-error">{pick("数値の入ったキーワードがありません。濃度・希釈・時間などを、サンプルのキーワードとして入れてください(キーワードの編集、またはプレートの画面の希釈系列)。値が 2 種類以上あるキーワードが横軸に選べます。",
            "No keyword holds numbers. Enter the concentration, dilution or time as a keyword of the samples (the keyword editor, or the dilution series of the plate view). A keyword with two or more different values can be chosen for the X axis.")}</div>
        ) : !yCols.length ? (
          <div className="modal-error">{pick("表に数値の列がありません。統計テーブルに統計量の列を足してください。", "The table has no numeric column. Add statistic columns to the statistics table.")}</div>
        ) : (
          <>
            <div className="kinetics-controls">
              <label title={pick("値が数値のキーワードです。「0.5 µg/mL」のように単位が付いていれば先頭の数だけを読み、「1:200」「1/200」は割った値(0.005)にします", "Keywords whose values are numbers. With a unit, as in \"0.5 µg/mL\", only the leading number is read; \"1:200\" and \"1/200\" become the quotient (0.005)")}><span>{lbl("横軸(キーワード)")}</span>
                <select aria-label={lbl("横軸のキーワード")} value={xk} onChange={(e) => set({ x: e.target.value })}>{xKeys.map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
              <label><span>{lbl("横軸の目盛り")}</span>
                <select aria-label={lbl("横軸の目盛り")} value={g.xlog ? "log" : "lin"} onChange={(e) => set({ xlog: e.target.value === "log" })}><option value="log">{lbl("対数")}</option><option value="lin">{lbl("線形")}</option></select></label>
              <label><span>{lbl("縦軸の目盛り")}</span>
                <select aria-label={lbl("縦軸の目盛り")} value={g.ylog ? "log" : "lin"} onChange={(e) => set({ ylog: e.target.value === "log" })}><option value="lin">{lbl("線形")}</option><option value="log">{lbl("対数")}</option></select></label>
              <label title={pick("選んだキーワード(またはグループ)の値ごとに、線を分けて色を変えます", "One line and colour per value of the chosen keyword (or group)")}><span>{lbl("線を分ける")}</span>
                <select aria-label={lbl("線を分けるキーワード")} value={series} onChange={(e) => set({ series: e.target.value })}>
                  <option value="">{lbl("分けない")}</option><option value={GROUP}>{lbl("グループ")}</option>
                  {sKeys.filter((k) => k !== xk).map((k) => <option key={k} value={k}>{k}</option>)}
                </select></label>
            </div>
            <div className="tgraph-ys">
              <span className="label">{pick("縦軸(表の列。列ごとに 1 枚)", "Y axis (columns of the table; one panel each)")}</span>
              <div className="chips">
                {yCols.map(([c]) => (
                  <label key={c} className="check"><input type="checkbox" aria-label={pick(`縦軸: ${c}`, `Y axis: ${c}`)} checked={shownYs.includes(c)}
                    onChange={() => set({ ys: shownYs.includes(c) ? shownYs.filter((o) => o !== c) : yCols.map(([o]) => o).filter((o) => o === c || shownYs.includes(o)) })} /><span>{c}</span></label>
                ))}
              </div>
            </div>
            <div className="tgraph-body">
              {(units.length > 1 || noX > 0 || xNon > 0 || yNon > 0) && (
                <div className="wiz-msg warn">
                  {units.length > 1 && <div>{pick(`注意: 「${xk}」の値に付いている文字がそろっていません(${units.map((u) => u || "なし").join("、")})。数だけを読んでいるので、単位が混ざっていると位置がずれます。`, `Note: the text after the numbers of "${xk}" is not the same everywhere (${units.map((u) => u || "none").join(", ")}). Only the number is read, so mixed units end up in the wrong place.`)}</div>}
                  {noX > 0 && <div>{pick(`「${xk}」に数値がない ${noX} サンプルは描いていません。`, `${noX} sample(s) without a number in "${xk}" are not drawn.`)}</div>}
                  {xNon > 0 && <div>{pick(`横軸が対数なので、0 以下の ${xNon} サンプルは描いていません。`, `The X axis is logarithmic, so ${xNon} sample(s) at 0 or below are not drawn.`)}</div>}
                  {yNon > 0 && <div>{pick(`縦軸が対数なので、0 以下の ${yNon} 個の値は描いていません。`, `The Y axis is logarithmic, so ${yNon} value(s) at 0 or below are not drawn.`)}</div>}
                </div>
              )}
              <svg ref={svgRef} className="tgraph-chart" viewBox={`0 0 ${W} ${H}`} style={{ maxWidth: W }} fontFamily="system-ui, sans-serif" role="img" aria-label={pick(`${xk} に対する統計量のグラフ`, `Statistics against ${xk}`)}>
                <rect x={0} y={0} width={W} height={H} fill="#fff" />
                {panels}
                {!!series && <g data-legend>
                  <text x={W - LEG + 8} y={T + 10} fontSize={11} fill="#5B6570">{seriesTitle}</text>
                  {names.map((s, i) => <g key={s}><line x1={W - LEG + 8} x2={W - LEG + 26} y1={T + 28 + i * 18} y2={T + 28 + i * 18} stroke={color(s)} strokeWidth={1.8} /><circle cx={W - LEG + 17} cy={T + 28 + i * 18} r={3.4} fill={color(s)} /><text x={W - LEG + 32} y={T + 32 + i * 18} fontSize={11.5} fill="#1F2328">{(s || none).length > 18 ? `${(s || none).slice(0, 17)}…` : s || none}</text></g>)}
                </g>}
              </svg>
              <table className="grid-table tgraph-table">
                <thead><tr>{series && <th>{seriesTitle}</th>}<th>{xk}</th><th>{lbl("サンプル")}</th>{shownYs.map((y) => <th key={y}>{y}</th>)}</tr></thead>
                <tbody>{sorted.map((o, i) => <tr key={i}>{series && <td>{o.series || none}</td>}<td className="num">{num(o.x)}</td><td>{o.sample}</td>{o.ys.map((v, j) => <td key={j} className="num">{v === null ? "" : num(v)}</td>)}</tr>)}</tbody>
              </table>
            </div>
            <div className="modal-note">{pick("点は 1 サンプルです。線は、同じ横軸の値にあるサンプルの平均(算術平均)を結んでいます。曲線の当てはめ(EC50 など)は行っていません。値は統計テーブルの列そのままです。この設定は表の定義と一緒にワークスペースに保存されます。",
              "Each dot is one sample. The line joins the arithmetic mean of the samples at the same X value. No curve is fitted (no EC50 and the like). The values are those of the columns of the statistics table. These settings are saved in the workspace with the definition of the table.")}</div>
          </>
        )}
        <div className="modal-foot">
          <span className="grow" />
          <button type="button" className="btn" disabled={!panels} onClick={saveCsv}>{lbl("CSV を保存")}</button>
          <button type="button" className="btn" disabled={!panels} onClick={() => save(new Blob([text()], { type: "image/svg+xml" }), "svg")}>{lbl("SVG を保存")}</button>
          <button type="button" className="btn" disabled={!panels} onClick={savePng}>{lbl("PNG を保存")}</button>
          <button type="button" className="primary" onClick={p.onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
