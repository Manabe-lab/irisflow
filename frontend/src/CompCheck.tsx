import { useEffect, useMemo, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import type { Sample } from "./types";
import { lbl, pick } from "./i18n";

interface Segment { segment: number; events: number | null; ssi: number | null; min: number | null; max: number | null }
interface Pair { primary_neg: number | null; primary_pos: number | null; secondary_cut: number | null; segments: Segment[]; message: string | null }
interface Result {
  channels: string[]; matrix: (number | null)[][]; flagged: { primary: string; secondary: string; ssi: number }[]; pairs: Record<string, Pair>;
  threshold: number; events: number; events_sent: number; events_used: number; margins: boolean; segments: number; min_events: number; version: string;
}

const SETS: [string, string, RegExp | null][] = [
  ["plain", "補正した値 / 装置の値", null], ["ols", "計算し直した値 (OLS)", / \(OLS\)$/], ["wls", "計算し直した値 (WLS)", / \(WLS\)$/],
  ["as", "計算し直した値 (AutoSpectral)", / \(AutoSpectral\)$/], ["poisson", "計算し直した値 (Poisson)", / \(Poisson\)$/], ["nnls", "計算し直した値 (NNLS)", / \(NNLS\)$/],
];

/** CompensAID (Olsman et al. 2026): looks for compensation / unmixing errors in the population shown. Nothing is changed. */
export function CompCheck({ sample, popId, onClose, onShow }: {
  sample: Sample; popId: string | null; onClose(): void;
  onShow(x: string, y: string): void;  // close and show the pair in the main plot
}) {
  const popName = sample.gates.find((g) => g.id === popId)?.name ?? lbl("すべてのイベント");
  const fluor = useMemo(() => sample.channels.filter((c) => (c.kind === "fluoro" || c.kind === "fluoro_ols") && !/-[HW]$/.test(c.name) && !/^AF \(AutoSpectral\)$/.test(c.name)), [sample]);
  const sets = SETS.filter(([, , re]) => fluor.some((c) => (re ? re.test(c.name) : c.kind === "fluoro")));
  const [set, setSet] = useState(sets[0]?.[0] ?? "plain");
  const inSet = useMemo(() => {
    const re = SETS.find(([id]) => id === set)?.[2] ?? null;
    return fluor.filter((c) => (re ? re.test(c.name) : c.kind === "fluoro" && (!sample.compensation || sample.compensation.detectors.includes(c.name) || !!c.label)));
  }, [fluor, set, sample]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  // default: the stained parameters (those with a marker name), or all of the set when none carries one
  useEffect(() => {
    const named = inSet.filter((c) => c.label.trim());
    setPicked(new Set((named.length >= 2 ? named : inSet).map((c) => c.name)));
  }, [inSet]);
  const [segments, setSegments] = useState(4);
  const [minEvents, setMinEvents] = useState(50);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [res, setRes] = useState<Result | null>(null);
  const [available, setAvailable] = useState<boolean | null>(null);
  const [sel, setSel] = useState<[number, number] | null>(null);  // [secondary row, primary column]
  useEffect(() => {
    json<{ r: { packages: Record<string, string | null> } }>("/api/capabilities").then((c) => setAvailable(!!c.r.packages.CompensAID && !!c.r.packages.PeacoQC)).catch(() => setAvailable(false));
  }, []);

  const label = (name: string) => { const c = sample.channels.find((o) => o.name === name); return c?.label.trim() ? `${c.label.trim()} : ${name}` : name; };
  const run = async () => {
    setBusy(true); setError(null); setSel(null);
    try {
      setRes(await json<Result>("/api/compcheck", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ sample_id: sample.id, gate_id: popId, channels: inSet.filter((c) => picked.has(c.name)).map((c) => c.name), segments, min_events: minEvents }) }));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const color = (v: number | null) => v === null ? undefined : v < (res?.threshold ?? -1) ? "rgba(214, 39, 40, 0.75)" : v < 0 ? `rgba(214, 39, 40, ${Math.min(0.45, -v * 0.45)})` : `rgba(0, 114, 178, ${Math.min(0.35, v * 0.12)})`;
  const pair = res && sel ? res.pairs[`${res.channels[sel[1]]}|${res.channels[sel[0]]}`] : null;
  const fmt = (v: number | null) => v === null ? "–" : Math.abs(v) >= 1000 ? v.toFixed(0) : v.toPrecision(3);

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label={lbl("補正の確認")}>
        <div className="modal-head">{lbl("補正の確認 (CompensAID)")}</div>
        <div className="unmix-body">
          <Help>{pick(<>
            蛍光補正や unmixing が終わった値を調べ、補正の誤りが疑われるマーカーの組み合わせを示します(Olsman ら 2026、Cytometry A 109:124 の R パッケージ CompensAID)。値は変えません。
            組み合わせごとに、2 つ目のマーカーが陰性のイベントを 1 つ目のマーカーの陰性と陽性に分け、陽性を明るさで等分します。
            区間ごとに SSI =(区間の中央値 − 陰性の中央値)÷(2 × 陰性の標準偏差)を 2 つ目のマーカーで計算し、最も明るい区間の SSI が −1 より小さい組に印を付けます。
            1 つ目のマーカーが明るいほど 2 つ目が下がる、つまり引きすぎ(過補正)の形を探す指標です。
            原著での感度は、従来型の機種で 0.96、スペクトル型で 0.74 です。誤って印が付くこともあるので、印の付いた組はプロットで確かめてください。
            手順はパッケージの説明書どおりです: 従来型の機種では上限・下限に張り付いたイベントを除き、logicle 変換(flowCore の estimateLogicle)をしてから計算します。
          </>, <>
            Examines values after compensation or unmixing and shows the marker combinations in which a compensation error is suspected (the R package CompensAID, Olsman et al. 2026, Cytometry A 109:124). The values are not changed.
            For each combination, the events negative for the second marker are split into negative and positive for the first marker, and the positives are divided into equal segments by brightness.
            For each segment, SSI = (median of the segment − median of the negatives) ÷ (2 × standard deviation of the negatives) is computed on the second marker, and pairs in which the SSI of the brightest segment is below −1 are flagged.
            It is an index that looks for the pattern in which the second marker goes down as the first gets brighter, that is, overcompensation.
            The sensitivity in the original paper is 0.96 on conventional instruments and 0.74 on spectral ones. Pairs can also be flagged wrongly, so check flagged pairs on a plot.
            The procedure follows the package's documentation: on conventional instruments, events stuck at the upper or lower limit are removed and the logicle transform (estimateLogicle of flowCore) is applied before the computation.
          </>)}</Help>
          {available === false && <div className="note">{pick("この環境には R の CompensAID が入っていません(サーバー版の機能です)。", "R's CompensAID is not installed in this environment (a feature of the server version).")}</div>}
          {error && <div className="modal-error">{error}</div>}
          <div className="unmix-add">
            <div className="note">{lbl("対象:")} <strong>{sample.name} › {popName}</strong>{pick("(細胞のゲートを選んでから開くと、破片や凝集を除いて調べられます。20 万イベントを超えるときは無作為に 20 万を使います)", " (open this with a cell gate selected to leave out debris and aggregates; above 200,000 events, a random 200,000 are used)")}</div>
            <div className="unmix-row">
              {sets.length > 1 && (
                <label className="check"><span>{lbl("値")}</span>
                  <select aria-label={lbl("調べる値")} value={set} onChange={(e) => { setSet(e.target.value); setRes(null); }}>
                    {sets.map(([id, text]) => <option key={id} value={id}>{lbl(text)}</option>)}
                  </select>
                </label>
              )}
              <label className="check"><span>{lbl("区間の数")}</span>
                <input type="number" aria-label={lbl("区間の数")} min={2} max={10} value={segments} style={{ minWidth: 0, width: 60 }} onChange={(e) => setSegments(Number(e.target.value))} /></label>
              <label className="check"><span>{lbl("区間あたりの最小イベント数")}</span>
                <input type="number" aria-label={lbl("区間あたりの最小イベント数")} min={10} value={minEvents} style={{ minWidth: 0, width: 70 }} onChange={(e) => setMinEvents(Number(e.target.value))} /></label>
              <span className="note">{pick("(既定は 4 と 50。パッケージの既定値です)", "(defaults 4 and 50, the package defaults)")}</span>
            </div>
            <div className="unmix-list" role="group" aria-label={lbl("調べるパラメータ")}>
              {inSet.map((c) => (
                <label key={c.name} className="check">
                  <input type="checkbox" checked={picked.has(c.name)} onChange={(e) => { const n = new Set(picked); if (e.target.checked) n.add(c.name); else n.delete(c.name); setPicked(n); }} />
                  <span>{label(c.name)}</span>
                </label>
              ))}
            </div>
            <div className="unmix-row">
              <button type="button" className="plain" disabled={busy || !available || picked.size < 2} onClick={() => void run()}>
                {busy ? pick("計算中…(パラメータが多いと数分かかります)", "Computing… (takes a few minutes with many parameters)")
                  : pick(`確認する(${picked.size} パラメータ、${picked.size * (picked.size - 1)} 組)`, `Check (${picked.size} parameters, ${picked.size * (picked.size - 1)} pairs)`)}
              </button>
            </div>
          </div>
          {res && (
            <>
              <div className="note">{pick(<>
                {res.events_used.toLocaleString()} イベントで計算{res.events > res.events_sent ? `(${res.events.toLocaleString()} から無作為に ${res.events_sent.toLocaleString()} を抽出)` : ""}
                {res.margins ? `・上限・下限のイベント ${(res.events_sent - res.events_used).toLocaleString()} を除外` : ""}・CompensAID {res.version}
              </>, <>
                Computed on {res.events_used.toLocaleString()} events{res.events > res.events_sent ? ` (${res.events_sent.toLocaleString()} drawn at random from ${res.events.toLocaleString()})` : ""}
                {res.margins ? ` · ${(res.events_sent - res.events_used).toLocaleString()} events at the upper or lower limit removed` : ""} · CompensAID {res.version}
              </>)}</div>
              <div className="unmix-add" role="note" aria-label={lbl("印の付いた組")}>
                <div className="label">{res.flagged.length ? pick(`補正の誤りが疑われる組: ${res.flagged.length}`, `Pairs with a suspected compensation error: ${res.flagged.length}`)
                  : pick("印の付いた組はありません(SSI が −1 より小さい組は無し)", "No flagged pairs (no pair with an SSI below −1)")}</div>
                {res.flagged.map((f) => (
                  <div key={f.primary + "|" + f.secondary} className="unmix-row">
                    <span>⚠ <strong>{label(f.primary)}</strong> {lbl("が明るいと")} <strong>{label(f.secondary)}</strong> {pick(<>が下がる(SSI {f.ssi.toFixed(2)})</>, <>goes down (SSI {f.ssi.toFixed(2)})</>)}</span>
                    <button type="button" className="plain" onClick={() => onShow(f.primary, f.secondary)}>{lbl("プロットで見る")}</button>
                  </div>
                ))}
              </div>
              <div className="label">{pick("SSI の表(列 = 1 つ目のマーカー、行 = 2 つ目のマーカー。最も明るい区間の値。セルを押すと区間ごとの値を表示)", "SSI table (column = first marker, row = second marker; value of the brightest segment; click a cell for the values per segment)")}</div>
              <div className="table-wrap sim">
                <table className="grid-table">
                  <thead><tr><th>{lbl("2 つ目 ＼ 1 つ目")}</th>{res.channels.map((c, j) => <th key={c} title={label(c)}>{j + 1}</th>)}</tr></thead>
                  <tbody>
                    {res.matrix.map((row, i) => (
                      <tr key={i}>
                        <td>{i + 1}. {label(res.channels[i])}</td>
                        {row.map((v, j) => (
                          <td key={j} className="num" style={{ background: color(v), color: v === null ? "#B0B6BD" : undefined, cursor: i === j ? undefined : "pointer",
                            outline: sel && sel[0] === i && sel[1] === j ? "2px solid #1F2933" : undefined }}
                            title={i === j ? undefined : `${label(res.channels[j])} → ${label(res.channels[i])}`} onClick={() => { if (i !== j) setSel([i, j]); }}>
                            {i === j ? "" : v === null ? "–" : v.toFixed(2)}
                          </td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {sel && pair && (
                <div className="unmix-add">
                  <div className="unmix-row">
                    <span className="label">{label(res.channels[sel[1]])} → {label(res.channels[sel[0]])}</span>
                    <button type="button" className="plain" onClick={() => onShow(res.channels[sel[1]], res.channels[sel[0]])}>{lbl("プロットで見る")}</button>
                  </div>
                  <div className="note">{pick(<>
                    1 つ目のマーカーの陰性: {fmt(pair.primary_neg)} 以下、陽性: {fmt(pair.primary_pos)} 以上・2 つ目のマーカーの陰性: {fmt(pair.secondary_cut)} 以下(補正後の値)
                    {pair.message ? `・${pair.message.replace("Merged segments:", "区間をまとめました:").replace("No positive/negative population", "陽性または陰性の集団が足りません")}` : ""}
                  </>, <>
                    First marker negative: ≤ {fmt(pair.primary_neg)}, positive: ≥ {fmt(pair.primary_pos)} · second marker negative: ≤ {fmt(pair.secondary_cut)} (compensated values)
                    {pair.message ? ` · ${pair.message}` : ""}
                  </>)}</div>
                  <table className="grid-table">
                    <thead><tr><th>{lbl("区間")}</th><th>{lbl("1 つ目のマーカーの範囲")}</th><th>{lbl("イベント")}</th><th>SSI</th></tr></thead>
                    <tbody>
                      {pair.segments.map((g) => (
                        <tr key={g.segment}><td>{g.segment}</td><td>{g.min === null ? "–" : pick(`${fmt(g.min)} 〜 ${fmt(g.max)}`, `${fmt(g.min)} – ${fmt(g.max)}`)}</td>
                          <td className="num">{g.events?.toLocaleString() ?? "–"}</td><td className="num">{g.ssi === null ? "–" : g.ssi.toFixed(2)}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
        <div className="modal-foot"><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
