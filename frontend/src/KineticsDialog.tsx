import { useEffect, useState } from "react";
import { lbl, pick } from "./i18n";
import type { Sample } from "./types";

interface Result {
  sample: string; channel: string; bins: number; window: number; n_events: number;
  t: number[]; n: number[]; median: (number | null)[]; smooth: (number | null)[];
  metrics: { b0: number; b1: number; baseline: number; curve: string; peak: number | null; peak_time: number | null; rise: number | null; auc: number | null } | null;
}

/** "Nice" tick positions between lo and hi (1, 2 or 5 times a power of ten apart). */
function ticks(lo: number, hi: number, want = 5): number[] {
  const span = hi - lo || 1, raw = span / want, mag = 10 ** Math.floor(Math.log10(raw)), f = raw / mag;
  const step = (f < 1.5 ? 1 : f < 3.5 ? 2 : f < 7.5 ? 5 : 10) * mag;
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v);
  return out;
}
const num = (v: number | null) => (v === null ? "–" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : Math.abs(v) >= 10 ? v.toFixed(1) : v.toPrecision(3));

/** Kinetics (FlowJo: Kinetics platform): the median of a parameter along the acquisition time of the population,
 *  with a moving average, and the baseline, peak and area once a baseline interval is given (kinetics.py). */
export function KineticsDialog(p: { sample: Sample; popId: string | null; popName: string; channel: string; onClose(): void }) {
  const chans = p.sample.channels.filter((c) => c.kind !== "time");
  const [channel, setChannel] = useState(chans.some((c) => c.name === p.channel) ? p.channel : chans[0]?.name ?? "");
  const [bins, setBins] = useState(100);
  const [win, setWin] = useState(1);
  const [b0, setB0] = useState("");
  const [b1, setB1] = useState("");
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const base = b0.trim() !== "" && b1.trim() !== "" && Number.isFinite(Number(b0)) && Number.isFinite(Number(b1));
  const query = `channel=${encodeURIComponent(channel)}${p.popId ? `&pop=${encodeURIComponent(p.popId)}` : ""}&bins=${bins}&window=${win}${base ? `&b0=${Number(b0)}&b1=${Number(b1)}` : ""}`;
  useEffect(() => {
    if (!channel) return;
    let stale = false;
    fetch(`/api/samples/${p.sample.id}/kinetics?${query}`)
      .then(async (r) => (r.ok ? r.json() : Promise.reject(new Error((await r.json()).detail ?? r.statusText))))
      .then((d: Result) => { if (!stale) { setRes(d); setError(""); } })
      .catch((e: Error) => { if (!stale) { setError(e.message); } });
    return () => { stale = true; };
  }, [p.sample.id, query, channel]);

  const W = 720, H = 320, L = 64, R = 16, T = 14, B = 40;
  let chart = null;
  if (res) {
    const ys = [...res.median, ...res.smooth].filter((v): v is number => v !== null);
    const t0 = res.t[0] - (res.t[1] - res.t[0]) / 2, t1 = res.t[res.t.length - 1] + (res.t[1] - res.t[0]) / 2;
    const pad = (Math.max(...ys) - Math.min(...ys) || 1) * 0.06, y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
    const X = (t: number) => L + ((t - t0) / (t1 - t0)) * (W - L - R), Y = (v: number) => T + (1 - (v - y0) / (y1 - y0)) * (H - T - B);
    const line = (vals: (number | null)[]) => { let d = "", pen = false; vals.forEach((v, i) => { if (v === null) { pen = false; return; } d += `${pen ? "L" : "M"}${X(res.t[i]).toFixed(1)},${Y(v).toFixed(1)}`; pen = true; }); return d; };
    const m = res.metrics;
    chart = (
      <svg className="kinetics-chart" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={pick(`${res.channel} の時間に沿った中央値`, `Median of ${res.channel} along time`)}>
        <rect x={L} y={T} width={W - L - R} height={H - T - B} fill="#fff" stroke="#C9D1D9" />
        {m && <rect x={X(Math.max(m.b0, t0))} y={T} width={Math.max(0, X(Math.min(m.b1, t1)) - X(Math.max(m.b0, t0)))} height={H - T - B} fill="#0F766E" opacity={0.08}><title>{lbl("基線の区間")}</title></rect>}
        {ticks(y0, y1).map((v) => <g key={`y${v}`}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke="#EEF1F4" /><text x={L - 6} y={Y(v) + 4} fontSize={11} textAnchor="end" fill="#5B6570">{num(v)}</text></g>)}
        {ticks(t0, t1, 8).map((v) => <g key={`x${v}`}><line x1={X(v)} x2={X(v)} y1={H - B} y2={H - B + 4} stroke="#8B949E" /><text x={X(v)} y={H - B + 16} fontSize={11} textAnchor="middle" fill="#5B6570">{num(v)}</text></g>)}
        {m && <line x1={L} x2={W - R} y1={Y(m.baseline)} y2={Y(m.baseline)} stroke="#0F766E" strokeDasharray="4 3" />}
        {res.window > 1 ? <>
          {res.median.map((v, i) => v === null ? null : <circle key={i} cx={X(res.t[i])} cy={Y(v)} r={1.6} fill="#8B949E" />)}
          <path d={line(res.smooth)} fill="none" stroke="#2B4CBF" strokeWidth={2} />
        </> : <path d={line(res.median)} fill="none" stroke="#2B4CBF" strokeWidth={1.6} />}
        {m && m.peak !== null && m.peak_time !== null && <circle cx={X(m.peak_time)} cy={Y(m.peak)} r={4.5} fill="none" stroke="#D55E00" strokeWidth={2}><title>{lbl("ピーク")}</title></circle>}
        <text x={(L + W - R) / 2} y={H - 6} fontSize={12} textAnchor="middle" fill="#1F2328">{lbl("時間(秒)")}</text>
        <text transform={`translate(14 ${(T + H - B) / 2}) rotate(-90)`} fontSize={12} textAnchor="middle" fill="#1F2328">{pick(`${res.channel} の中央値`, `Median of ${res.channel}`)}</text>
      </svg>
    );
  }
  const m = res?.metrics ?? null;
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) p.onClose(); }}>
      <div className="modal kinetics-dialog" role="dialog" aria-label={lbl("キネティクス")}>
        <div className="modal-head">{lbl("キネティクス")} · {p.sample.name} › {p.popName}{res ? ` · ${res.n_events.toLocaleString("en-US")}` : ""}</div>
        <div className="kinetics-controls">
          <label><span>{lbl("パラメータ")}</span>
            <select aria-label={lbl("キネティクスのパラメータ")} value={channel} onChange={(e) => setChannel(e.target.value)}>
              {chans.map((c) => <option key={c.name} value={c.name}>{c.label ? `${c.label} : ${c.name}` : c.name}</option>)}
            </select></label>
          <label><span>{lbl("区間の数")}</span>
            <select aria-label={lbl("区間の数")} value={bins} onChange={(e) => setBins(Number(e.target.value))}>{[25, 50, 100, 200, 400].map((b) => <option key={b} value={b}>{b}</option>)}</select></label>
          <label title={pick("区間の中央値を、前後の区間と平均してなめらかにします(移動平均)", "Averages each interval median with its neighbours (moving average)")}><span>{lbl("平滑化(移動平均)")}</span>
            <select aria-label={lbl("平滑化の幅")} value={win} onChange={(e) => setWin(Number(e.target.value))}>
              <option value={1}>{lbl("なし")}</option>{[3, 5, 9, 15].map((w) => <option key={w} value={w}>{pick(`${w} 区間`, `${w} intervals`)}</option>)}
            </select></label>
          <label title={pick("刺激を入れる前の区間を秒で指定します。入れると、基線・ピーク・曲線下面積を計算します", "The interval before the stimulus, in seconds. With it, the baseline, the peak and the area are computed")}><span>{lbl("基線の区間(秒)")}</span>
            <span className="pair"><input aria-label={lbl("基線の開始(秒)")} className="num" value={b0} placeholder="0" onChange={(e) => setB0(e.target.value)} /> – <input aria-label={lbl("基線の終了(秒)")} className="num" value={b1} placeholder="30" onChange={(e) => setB1(e.target.value)} /></span></label>
        </div>
        {error && <div className="modal-error">{error}</div>}
        <div className="kinetics-body">{chart}</div>
        {m && (
          <table className="kinetics-metrics">
            <tbody>
              <tr><th>{lbl("基線")}</th><td>{num(m.baseline)}</td><th>{lbl("ピーク")}</th><td>{num(m.peak)}</td><th>{lbl("ピークの時刻(秒)")}</th><td>{num(m.peak_time)}</td></tr>
              <tr><th>{lbl("ピーク − 基線")}</th><td>{num(m.rise)}</td><th>{lbl("曲線下面積(値 × 秒)")}</th><td>{num(m.auc)}</td><th /><td /></tr>
            </tbody>
          </table>
        )}
        <div className="modal-note">{pick("時間を等しい幅の区間に分け、区間ごとに補正後の線形の値の中央値を出します(5 イベント未満の区間は空)。基線は基線の区間にある中央値の平均、ピークは基線のあとの最大値、面積は、基線のあとの線と基線の差を台形則で足したものです(基線より下の部分は負として入ります)。平滑化を入れているときは、ピークと面積は平滑化した線で計算します。モデルの当てはめや検定はしていません。",
          "The time is cut into intervals of equal width; each shows the median of the compensated linear values (intervals with fewer than 5 events stay empty). The baseline is the mean of the interval medians in the baseline interval, the peak the highest value after it, the area the difference between the line and the baseline after it, summed by the trapezoidal rule (parts below the baseline count as negative). With smoothing on, the peak and the area use the smoothed line. No model is fitted and nothing is tested.")}</div>
        <div className="modal-foot">
          <span className="grow" />
          <a className="btn" href={`/api/samples/${p.sample.id}/kinetics?${query}&format=csv`} download="kinetics.csv">CSV</a>
          <button type="button" className="btn" onClick={p.onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
