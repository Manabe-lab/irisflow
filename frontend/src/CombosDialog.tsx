import { useEffect, useState } from "react";
import { lbl, pick } from "./i18n";
import { MARK_PALETTES } from "./palettes";
import type { Sample } from "./types";

interface Row { id: string; name: string; value: string; parent: number; counts: number[]; pct: (number | null)[]; degree: (number | null)[] }
interface Result {
  sets: { key: string; label: string }[]; key: string; parent_name: string; markers: string[];
  combos: { name: string; on: boolean[] }[]; keyword: string; samples: Row[];
  groups: { value: string; n: number; pct: (number | null)[]; degree: (number | null)[] }[];
}
const COLORS = MARK_PALETTES.tab10.colors;
const DEGREE = ["#D0D7DE", "#9ECAE1", "#4292C6", "#08519C", "#6A51A3", "#3F007D", "#1B0033"];  // 0, 1, 2 ... positive markers
const pctText = (v: number | null) => (v === null ? "–" : `${v.toFixed(v < 1 ? 2 : 1)}%`);

/** Figures for combination gates (combos.py; the display follows SPICE): the share of the parent population in
 *  every combination of positive / negative markers - a bar per group of samples (their mean) with a dot per
 *  sample - and the share having 0, 1, 2 ... positive markers. */
export function CombosDialog(p: { sample: Sample; group: string | null; keywords: string[]; onClose(): void }) {
  const [key, setKey] = useState("");
  const [keyword, setKeyword] = useState("");
  const [hideNeg, setHideNeg] = useState(true);
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState("");
  const query = `${key ? `key=${encodeURIComponent(key)}&` : ""}${p.group ? `group=${encodeURIComponent(p.group)}&` : ""}${keyword ? `keyword=${encodeURIComponent(keyword)}` : ""}`;
  useEffect(() => {
    let stale = false;
    fetch(`/api/samples/${p.sample.id}/combinations?${query}`)
      .then(async (r) => (r.ok ? r.json() : Promise.reject(new Error((await r.json()).detail ?? r.statusText))))
      .then((d: Result) => { if (!stale) { setRes(d); setError(""); } })
      .catch((e: Error) => { if (!stale) { setRes(null); setError(e.message); } });
    return () => { stale = true; };
  }, [p.sample.id, query]);

  let chart = null, degrees = null;
  if (res && res.samples.length) {
    const n = res.markers.length;
    const idx = res.combos.map((_, i) => i).filter((i) => !hideNeg || res.combos[i].on.some(Boolean));
    const groups = res.groups, G = groups.length;
    const colW = Math.max(26, Math.min(64, 14 * G + 10)), L = 30 + Math.max(...res.markers.map((m) => m.length)) * 7.5, R = 12, T = 12, PH = 220, rowH = 16;
    const W = L + idx.length * colW + R, H = T + PH + 10 + n * rowH + 8;
    const top = Math.max(1e-9, ...idx.flatMap((i) => res.samples.map((s) => s.pct[i] ?? 0)));
    const step = [0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 25, 50].find((s) => top / s <= 5) ?? 50, yMax = Math.ceil(top / step) * step;
    const Y = (v: number) => T + (1 - v / yMax) * PH;
    const gi = (value: string) => groups.findIndex((g) => g.value === value);
    chart = (
      <svg className="combos-chart" style={{ width: W, maxWidth: "none" }} viewBox={`0 0 ${W} ${H}`} role="img" aria-label={lbl("組み合わせごとの割合")}>
        {Array.from({ length: Math.round(yMax / step) + 1 }, (_, k) => k * step).map((v) => (
          <g key={v}><line x1={L} x2={W - R} y1={Y(v)} y2={Y(v)} stroke={v === 0 ? "#8B949E" : "#EEF1F4"} /><text x={L - 6} y={Y(v) + 4} fontSize={11} textAnchor="end" fill="#5B6570">{+v.toFixed(2)}</text></g>
        ))}
        <text x={12} y={T + PH / 2} fontSize={11} fill="#5B6570" textAnchor="middle" transform={`rotate(-90 12 ${T + PH / 2})`}>{pick(`${res.parent_name} に対する割合(%)`, `% of ${res.parent_name}`)}</text>
        {idx.map((i, c) => {
          const x0 = L + c * colW + 5, bw = (colW - 10) / G;
          return (
            <g key={i}>
              {groups.map((g, k) => g.pct[i] !== null && (
                <rect key={k} x={x0 + k * bw} y={Y(g.pct[i]!)} width={Math.max(1, bw - 1)} height={Y(0) - Y(g.pct[i]!)} fill={COLORS[k % COLORS.length]} opacity={0.55}>
                  <title>{`${res.combos[i].name}${g.value ? ` · ${g.value}` : ""}: ${pick("平均", "mean")} ${pctText(g.pct[i])} (n = ${g.n})`}</title>
                </rect>
              ))}
              {res.samples.map((s) => s.pct[i] !== null && (
                <circle key={s.id} cx={x0 + (gi(s.value) + 0.5) * bw} cy={Y(s.pct[i]!)} r={s.id === p.sample.id ? 3.2 : 2.4} fill={s.id === p.sample.id ? "#1F2328" : "#fff"} stroke="#1F2328" strokeWidth={1}>
                  <title>{`${s.name}: ${res.combos[i].name} ${pctText(s.pct[i])} (${s.counts[i].toLocaleString("en-US")} / ${s.parent.toLocaleString("en-US")})`}</title>
                </circle>
              ))}
              {res.combos[i].on.map((on, m) => (
                <circle key={m} cx={L + c * colW + colW / 2} cy={T + PH + 10 + m * rowH + rowH / 2} r={5} fill={on ? "#1F2328" : "#fff"} stroke={on ? "#1F2328" : "#C9D1D9"}><title>{`${res.markers[m]}${on ? "+" : "−"}`}</title></circle>
              ))}
            </g>
          );
        })}
        {res.markers.map((m, k) => <text key={m} x={L - 6} y={T + PH + 10 + k * rowH + rowH / 2 + 4} fontSize={11.5} textAnchor="end" fill="#1F2328">{m}</text>)}
      </svg>
    );
    degrees = (
      <table className="combos-degree">
        <tbody>
          {groups.map((g, k) => (
            <tr key={g.value}>
              <th><span className="sw" style={{ background: COLORS[k % COLORS.length] }} />{g.value || lbl("すべてのサンプル")} <span className="muted">(n = {g.n})</span></th>
              <td>
                <div className="combos-stack">
                  {g.degree.map((v, d) => v !== null && v > 0 && <span key={d} style={{ width: `${v}%`, background: DEGREE[d] }} title={pick(`陽性 ${d} 個: ${pctText(v)}`, `${d} positive: ${pctText(v)}`)} />)}
                </div>
              </td>
              <td className="num">{g.degree.map((v, d) => <span key={d}><i className="sw" style={{ background: DEGREE[d] }} />{d}: {pctText(v)}</span>)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    );
  }

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) p.onClose(); }}>
      <div className="modal combos-dialog" role="dialog" aria-label={lbl("組み合わせゲートの図")}>
        <div className="modal-head">{lbl("組み合わせゲートの図")} · {p.group ?? lbl("すべてのサンプル")}{res ? pick(` · ${res.samples.length} サンプル`, ` · ${res.samples.length} samples`) : ""}</div>
        <div className="kinetics-controls">
          {res && res.sets.length > 1 && (
            <label><span>{lbl("組み合わせゲートの一式")}</span>
              <select aria-label={lbl("組み合わせゲートの一式")} value={res.key} onChange={(e) => setKey(e.target.value)}>{res.sets.map((s) => <option key={s.key} value={s.key}>{s.label}</option>)}</select></label>
          )}
          <label title={pick("選んだキーワードの値ごとにサンプルをまとめ、棒を平均にします", "Puts the samples together by the value of the keyword; the bars are their means")}><span>{lbl("サンプルをまとめるキーワード")}</span>
            <select aria-label={lbl("サンプルをまとめるキーワード")} value={keyword} onChange={(e) => setKeyword(e.target.value)}>
              <option value="">{lbl("まとめない(全サンプルで 1 つ)")}</option>{p.keywords.map((k) => <option key={k} value={k}>{k}</option>)}
            </select></label>
          <label className="check-inline"><span>&nbsp;</span><span className="pair"><input type="checkbox" checked={hideNeg} onChange={(e) => setHideNeg(e.target.checked)} />{lbl("すべて陰性の組み合わせを図から外す")}</span></label>
        </div>
        {error && <div className="modal-error">{error}</div>}
        {res && !res.samples.length && <div className="modal-error">{lbl("このグループに、組み合わせゲートの一式がそろったサンプルがありません")}</div>}
        <div className="combos-body">{chart}</div>
        {degrees && <div className="combos-sub">{lbl("陽性のマーカーの数の内訳")}</div>}
        {degrees}
        <div className="modal-note">{pick("棒はサンプルの割合の平均、点は 1 サンプル(黒く塗った点はいま開いているサンプル)です。割合は、組み合わせゲートの件数 ÷ 親の集団の件数 × 100 です。検定はしていません。内訳は、陽性のマーカーが 0 個、1 個、2 個…のイベントの割合(親の集団に対する割合の平均)です。",
          "A bar is the mean of the samples' percentages, a dot one sample (the filled dot is the sample that is open). A percentage is the count of the combination gate ÷ the count of the parent population × 100. Nothing is tested. The breakdown gives the share of events with 0, 1, 2 … positive markers (mean of the percentages of the parent).")}</div>
        <div className="modal-foot">
          <span className="grow" />
          <a className="btn" href={`/api/samples/${p.sample.id}/combinations?${query}${query && !query.endsWith("&") ? "&" : ""}format=csv`} download="combinations.csv">CSV</a>
          <button type="button" className="btn" onClick={p.onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
