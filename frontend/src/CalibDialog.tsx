import { useEffect, useRef, useState } from "react";
import { lbl, pick } from "./i18n";
import type { AppState } from "./types";

interface Point { lineage: string; value: number | null }
interface FitPoint { lineage: string; name: string; value: number | null; intensity: number | null; n: number; fitted: number | null; deviation: number | null }
export interface Calibration {
  id: string; name: string; unit: string; sample_id: string; channel: string; stat: "median" | "geomean" | "mean"; points: Point[];
  fit?: { slope: number; intercept: number; r2: number; n: number; lo: number; hi: number; value_lo: number; value_hi: number; points: FitPoint[] } | null;
  error?: string | null;
}
const STATS: [Calibration["stat"], string][] = [["median", lbl("中央値")], ["geomean", lbl("幾何平均")], ["mean", lbl("平均")]];
const num = (v: number | null | undefined) => (v === null || v === undefined ? "" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : Math.abs(v) >= 10 ? v.toFixed(1) : v.toPrecision(3));

/** Bead calibration (MESF, ABC): the populations of a bead sample are given the values assigned by the maker; the
 *  server fits log10(value) = slope x log10(intensity) + intercept (calibration.py, scipy.stats.linregress).
 *  Columns of a statistics table (built from a list) can then be converted with it. */
export function CalibDialog({ app, onClose }: { app: AppState; onClose(): void }) {
  const [list, setList] = useState<Calibration[] | null>(null);
  const [cur, setCur] = useState("");
  const [error, setError] = useState("");
  const seq = useRef(0);
  useEffect(() => { fetch("/api/calibrations").then((r) => r.json()).then((d: Calibration[]) => { setList(d); setCur(d[0]?.id ?? ""); }).catch((e) => setError(String(e))); }, []);
  const store = async (next: Calibration[], pickLast = false) => {
    const mine = ++seq.current;
    setList(next);
    try {
      const r = await fetch("/api/calibrations", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(next.map(({ id, name, unit, sample_id, channel, stat, points }) => ({ id, name, unit, sample_id, channel, stat, points }))) });
      if (!r.ok) { setError((await r.json()).detail?.toString() ?? r.statusText); return; }
      const out = (await r.json()) as Calibration[];
      if (mine !== seq.current) return;
      setList(out); setError("");
      if (pickLast) setCur(out[out.length - 1]?.id ?? "");
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const c = list?.find((o) => o.id === cur) ?? list?.[0] ?? null;
  const upd = (patch: Partial<Calibration>) => list && c && void store(list.map((o) => (o.id === c.id ? { ...o, ...patch } : o)));
  const bead = app.samples.find((s) => s.id === c?.sample_id) ?? null;
  const chans = (bead?.channels ?? []).filter((ch) => ch.kind !== "time" && ch.kind !== "scatter");
  /** Every population of the bead sample is listed; those with a value make the line. */
  const pointsFor = (sid: string, old: Point[]): Point[] => (app.samples.find((s) => s.id === sid)?.gates ?? []).map((g) => ({ lineage: g.lineage_id, value: old.find((o) => o.lineage === g.lineage_id)?.value ?? null }));
  const add = () => {
    if (!list) return;
    // the likely bead sample: one with "bead" in its name, else the first with populations
    const s = app.samples.find((o) => /bead|ビーズ|mesf|quanti/i.test(o.name) && o.gates.length) ?? app.samples.find((o) => o.gates.length) ?? app.samples[0];
    const ch = s?.channels.find((o) => o.kind === "fluoro" || o.kind === "fluoro_ols")?.name ?? "";
    void store([...list, { id: "", name: pick(`検量線 ${list.length + 1}`, `Calibration ${list.length + 1}`), unit: "MESF", sample_id: s?.id ?? "", channel: ch, stat: "median", points: s ? pointsFor(s.id, []) : [] }], true);
  };
  const path = (lin: string) => {
    const walk = (id: string | null): string => { const g = bead?.gates.find((o) => o.id === id); return g ? (g.parent_id ? `${walk(g.parent_id)}/${g.name}` : g.name) : ""; };
    return walk(bead?.gates.find((o) => o.lineage_id === lin)?.id ?? null);
  };
  // rows: every population of the bead sample, with what the server computed for it
  const rows = (bead?.gates ?? []).map((g) => ({ lineage: g.lineage_id, value: c?.points.find((o) => o.lineage === g.lineage_id)?.value ?? null, fit: c?.fit?.points.find((o) => o.lineage === g.lineage_id) ?? null }));
  const setValue = (lin: string, text: string) => {
    if (!c || !bead) return;
    const t = text.trim().replace(/,/g, ""), v = t === "" ? null : Number(t);
    if (v !== null && !Number.isFinite(v)) return;
    const pts = pointsFor(bead.id, c.points).map((o) => (o.lineage === lin ? { ...o, value: v } : o));
    if ((c.points.find((o) => o.lineage === lin)?.value ?? null) !== v || pts.length !== c.points.length) upd({ points: pts });
  };

  // the line and the beads, both axes logarithmic
  let chart = null;
  const f = c?.fit;
  if (f) {
    const used = f.points.filter((o) => o.value !== null && o.intensity !== null && o.intensity > 0);
    const W = 360, H = 250, L = 58, R = 12, T = 10, B = 40;
    const lx = used.map((o) => Math.log10(o.intensity as number)), ly = used.map((o) => Math.log10(o.value as number));
    const px = (Math.max(...lx) - Math.min(...lx)) * 0.12 || 0.3, x0 = Math.min(...lx) - px, x1 = Math.max(...lx) + px;
    const yAt = (x: number) => f.intercept + f.slope * x;
    const yAll = [...ly, yAt(x0), yAt(x1)], py = (Math.max(...yAll) - Math.min(...yAll)) * 0.06 || 0.3, y0 = Math.min(...yAll) - py, y1 = Math.max(...yAll) + py;
    const X = (v: number) => L + ((v - x0) / (x1 - x0)) * (W - L - R), Y = (v: number) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
    const decades = (a: number, b: number) => { const out = []; for (let e = Math.ceil(a); e <= Math.floor(b); e++) out.push(e); return out; };
    const pow = (e: number) => (e >= 0 && e <= 6 ? (10 ** e).toLocaleString("en-US") : `1e${e}`);
    chart = (
      <svg className="calib-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={lbl("検量線の図")}>
        <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="#fff" stroke="#8B949E" />
        {decades(y0, y1).map((e) => <g key={`y${e}`}><line x1={L} x2={W - R} y1={Y(e)} y2={Y(e)} stroke="#EEF1F4" /><text x={L - 6} y={Y(e) + 4} fontSize={11} textAnchor="end" fill="#5B6570">{pow(e)}</text></g>)}
        {decades(x0, x1).map((e) => <g key={`x${e}`}><line x1={X(e)} x2={X(e)} y1={T} y2={H - B} stroke="#EEF1F4" /><text x={X(e)} y={H - B + 15} fontSize={11} textAnchor="middle" fill="#5B6570">{pow(e)}</text></g>)}
        <line data-fit x1={X(x0)} y1={Y(yAt(x0))} x2={X(x1)} y2={Y(yAt(x1))} stroke="#0072B2" strokeWidth={1.6} />
        {used.map((o, i) => <circle key={o.lineage} cx={X(lx[i])} cy={Y(ly[i])} r={4} fill="#D55E00" stroke="#fff"><title>{`${o.name}\n${num(o.intensity)} → ${num(o.value)}`}</title></circle>)}
        <text x={(L + W - R) / 2} y={H - 6} fontSize={12} textAnchor="middle" fill="#1F2328">{pick(`蛍光強度(${c!.channel})`, `Intensity (${c!.channel})`)}</text>
        <text transform={`translate(13 ${(T + H - B) / 2}) rotate(-90)`} fontSize={12} textAnchor="middle" fill="#1F2328">{c!.unit}</text>
      </svg>
    );
  }

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide calib" role="dialog" aria-label={lbl("検量線(MESF / ABC)")}>
        <div className="layout-tabs" role="tablist" aria-label={lbl("検量線の一覧")}>
          <strong>{lbl("検量線(MESF / ABC)")}</strong>
          {(list ?? []).map((o) => <button key={o.id} type="button" role="tab" aria-selected={o.id === c?.id} className={o.id === c?.id ? "on" : ""} onClick={() => setCur(o.id)}>{o.name}</button>)}
          <button type="button" disabled={!list || !app.samples.length} onClick={add}>{lbl("＋ 新規")}</button>
          <button type="button" disabled={!c} onClick={() => { if (list && c && window.confirm(pick(`検量線「${c.name}」を削除します。これを使っている表の列は計算できなくなります。よろしいですか?`, `Delete calibration "${c.name}"? Table columns that use it can no longer be computed.`))) void store(list.filter((o) => o.id !== c.id)); }}>{lbl("削除")}</button>
        </div>
        {error && <div className="modal-error">{error}</div>}
        {list && !c && <div className="modal-note calib-empty">{pick("検量線はまだありません。「＋ 新規」で作ります。先に、ビーズのサンプルで、ピークごとの集団をゲートで作っておいてください(ヒストグラムの範囲ゲートなど)。",
          "There is no calibration yet. \"+ New\" makes one. First gate one population per peak in the bead sample (interval gates on a histogram, for example).")}</div>}
        {c && (
          <>
            <div className="kinetics-controls">
              <label><span>{lbl("名前")}</span><input key={`n${c.id}`} aria-label={lbl("検量線の名前")} defaultValue={c.name} onBlur={(e) => { const v = e.target.value.trim(); if (v && v !== c.name) upd({ name: v }); else e.target.value = c.name; }} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} /></label>
              <label title={pick("換算後の値の呼び名です。列の見出しと方法の文に出ます(MESF、ABC、PE molecules など)", "What the converted values are called; it appears in column titles and in the Methods text (MESF, ABC, PE molecules ...)")}><span>{lbl("単位")}</span>
                <input key={`u${c.id}`} aria-label={lbl("検量線の単位")} list="calib-units" className="unit" defaultValue={c.unit} onBlur={(e) => { const v = e.target.value.trim(); if (v && v !== c.unit) upd({ unit: v }); else e.target.value = c.unit; }} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} />
                <datalist id="calib-units"><option value="MESF" /><option value="ABC" /><option value="PE molecules" /></datalist></label>
              <label><span>{lbl("ビーズのサンプル")}</span>
                <select aria-label={lbl("ビーズのサンプル")} value={c.sample_id} onChange={(e) => { const s = app.samples.find((o) => o.id === e.target.value); upd({ sample_id: e.target.value, points: pointsFor(e.target.value, []), channel: s?.channels.some((o) => o.name === c.channel) ? c.channel : s?.channels.find((o) => o.kind === "fluoro" || o.kind === "fluoro_ols")?.name ?? "" }); }}>
                  {!bead && <option value={c.sample_id}>{lbl("(このサンプルはありません)")}</option>}
                  {app.samples.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select></label>
              <label><span>{lbl("パラメータ")}</span>
                <select aria-label={lbl("検量線のパラメータ")} value={c.channel} onChange={(e) => upd({ channel: e.target.value })}>
                  {!chans.some((o) => o.name === c.channel) && <option value={c.channel}>{c.channel}</option>}
                  {chans.map((o) => <option key={o.name} value={o.name}>{o.label ? `${o.label} : ${o.name}` : o.name}</option>)}
                </select></label>
              <label title={pick("ビーズの各集団の蛍光強度として使う統計量です。換算する表の列も、同じ統計量でなければなりません", "The statistic taken as the intensity of each bead population. A table column converted with this calibration has to be the same statistic")}><span>{lbl("統計量")}</span>
                <select aria-label={lbl("検量線の統計量")} value={c.stat} onChange={(e) => upd({ stat: e.target.value as Calibration["stat"] })}>{STATS.map(([k, label]) => <option key={k} value={k}>{label}</option>)}</select></label>
            </div>
            <div className="calib-body">
              <div className="calib-points">
                {bead && !rows.length && <div className="modal-error">{pick("このサンプルには集団がありません。ビーズのピークごとに集団をゲートで作ってください。", "This sample has no populations. Gate one population per bead peak.")}</div>}
                {!!rows.length && (
                  <table className="grid-table">
                    <thead><tr><th>{lbl("ビーズの集団")}</th><th>{lbl("イベント数")}</th><th>{pick(`蛍光強度(${STATS.find(([k]) => k === c.stat)?.[1]})`, `Intensity (${STATS.find(([k]) => k === c.stat)?.[1]})`)}</th>
                      <th title={pick("ビーズの添付文書にある値(MESF、ABC など)。空欄の集団は検量線に使いません。ブランクのビーズは空欄のままにします", "The value from the sheet of the beads (MESF, ABC ...). Populations left empty are not used. Leave the blank bead empty")}>{pick(`表示値(${c.unit})`, `Assigned value (${c.unit})`)}</th>
                      <th title={pick("検量線でこの集団の蛍光強度を換算した値", "The intensity of this population converted with the line")}>{lbl("検量線の値")}</th><th title={pick("100 ×(検量線の値 − 表示値)÷ 表示値", "100 × (value of the line − assigned value) / assigned value")}>{lbl("ずれ(%)")}</th></tr></thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.lineage}>
                          <td className="calib-pop" title={path(r.lineage)}>{bead?.gates.find((o) => o.lineage_id === r.lineage)?.name}</td><td className="num">{r.fit ? r.fit.n.toLocaleString("en-US") : ""}</td><td className="num">{num(r.fit?.intensity)}</td>
                          <td><input key={`${c.id}:${r.lineage}:${r.value}`} className="calib-value" inputMode="decimal" aria-label={pick(`${path(r.lineage)} の表示値`, `Assigned value of ${path(r.lineage)}`)} defaultValue={r.value ?? ""}
                            onBlur={(e) => setValue(r.lineage, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }} /></td>
                          <td className="num">{r.value !== null ? num(r.fit?.fitted) : ""}</td><td className="num">{r.fit?.deviation === null || r.fit?.deviation === undefined ? "" : `${r.fit.deviation >= 0 ? "+" : ""}${r.fit.deviation.toFixed(1)}`}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
                {c.error && <div className="wiz-msg warn calib-msg">{c.error}</div>}
                {f && (
                  <div className="calib-fit" aria-label={lbl("検量線の式")}>
                    <div>log10({c.unit}) = <strong>{f.slope.toPrecision(5)}</strong> × log10({pick("蛍光強度", "intensity")}) {f.intercept < 0 ? "−" : "+"} <strong>{Math.abs(f.intercept).toPrecision(5)}</strong></div>
                    <div>R² = {f.r2.toFixed(4)} · {pick(`ビーズ ${f.n} 集団`, `${f.n} bead populations`)} · {pick("ビーズの範囲", "span of the beads")}: {num(f.value_lo)} – {num(f.value_hi)} {c.unit}</div>
                  </div>
                )}
              </div>
              <div className="calib-plot">{chart}</div>
            </div>
            <div className="modal-note">{pick(<>検量線は、表示値を入れたビーズの集団について、log10(表示値) を log10(蛍光強度) に最小二乗法で直線に当てはめたものです(scipy.stats.linregress)。蛍光強度は補正後の線形の値です。ブランクのビーズは検量線に入れません。細胞の値は同じ式で換算します。0 以下の蛍光強度は換算できず、空欄になります。<strong>ビーズと細胞は、同じ機器の設定(電圧・補正)で取ったものを使ってください。</strong>換算した列を作るには、統計テーブルを「列を選ぶ」にして、同じパラメータ・同じ統計量の列の「換算」でこの検量線を選びます。ビーズの範囲の外の値(外挿)は、表で斜体になります。</>,
              <>The line is fitted by ordinary least squares to log10(assigned value) against log10(intensity) of the bead populations that have a value (scipy.stats.linregress). Intensities are compensated linear values. The blank bead stays out of the line. Values of cells are converted with the same equation; an intensity of 0 or below cannot be converted and stays empty. <strong>Use beads and cells acquired with the same instrument settings (voltages, compensation).</strong> For a converted column, set the statistics table to "Choose columns" and pick this calibration under "Convert" in a column of the same parameter and statistic. Values outside the span of the beads (extrapolated) are shown in italics in the table.</>)}</div>
          </>
        )}
        <div className="modal-foot"><span className="grow" /><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
