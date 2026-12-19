import { useEffect, useRef, useState } from "react";
import { api, json } from "./api";
import { qualityLevel } from "./types";
import type { AppState, Sample, TimeMedians } from "./types";
import { lbl, lblf, pick } from "./i18n";

const KIND: Record<string, string> = { scatter: "散乱光", fluoro: "蛍光", fluoro_ols: "蛍光(計算し直した値)", detector: "検出器(スペクトル)", pulse: "パルス形状", image: "イメージング", time: "時間", other: "その他" };
const kw = (s: Sample, ...names: string[]) => { for (const n of names) { const v = (s.keywords[n] ?? "").trim(); if (v) return v; } return "—"; };

const pct = (v: number | null) => (v === null ? "—" : `${v.toFixed(1)}%`);

/** FlowJo's sample "Properties" (the circle badge): the acquisition quality check, acquisition summary, instrument
 * settings per parameter, compensation, and access to the keywords. Opening it runs the quality check once
 * (PeacoQC with its defaults on all fluorescence parameters; nothing is removed from the sample). */
export function SampleProperties({ sample, groups, onMember, onSample, onState, onKeywords, onMatrix, onClose }: {
  sample: Sample; groups: { name: string; color: string | null }[]; onMember(group: string, on: boolean): void;
  onSample(s: Sample): void; onState(s: AppState): void; onKeywords(): void; onMatrix(): void; onClose(): void;
}) {
  const comp = sample.compensation;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const check = async () => {
    setBusy(true); setError(null);
    try { onSample(await api.checkQuality(sample.id)); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const started = useRef(false);
  useEffect(() => { if (!started.current && !sample.quality) { started.current = true; void check(); } }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const [tm, setTm] = useState<TimeMedians | null>(null);
  useEffect(() => { let on = true; api.timeMedians(sample.id).then((r) => { if (on) setTm(r); }).catch(() => undefined); return () => { on = false; }; }, [sample.id]);
  const q = sample.quality, level = qualityLevel(q);
  const rows: [string, string][] = [
    ["ファイル", sample.path],
    ["イベント数", sample.n_events.toLocaleString()],
    ["機種", kw(sample, "$CYT")], ["シリアル", kw(sample, "$CYTSN")],
    ["測定日", kw(sample, "$DATE")], ["開始 – 終了", `${kw(sample, "$BTIM")} – ${kw(sample, "$ETIM")}`],
    ["測定者", kw(sample, "$OP")], ["施設", kw(sample, "$INST")],
    ["取得ソフト", kw(sample, "CREATOR", "$SYS")], ["チューブ / 検体", kw(sample, "TUBE NAME", "$SMNO", "$SRC")],
  ];
  // rewriting a label ($PnS): by default on every sample that has the parameter, since a panel is the same for all of them
  const [labelAll, setLabelAll] = useState(true);
  const setLabel = async (channel: string, label: string | null) => {
    setError(null);
    try { onState(await json<AppState>("/api/labels", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ channel, label, samples: labelAll ? [] : [sample.id] }) })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const edited = sample.file_labels ?? {};
  const anyV = sample.channels.some((c) => c.voltage), anyG = sample.channels.some((c) => c.gain);
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal props" role="dialog" aria-label={lbl("サンプルのプロパティ")}>
        <div className="modal-head">{lbl("プロパティ")} · {sample.name}</div>
        <div className="props-body">
          <div className="label">{lbl("入っているグループ")}</div>
          <div className="props-line groups">
            <label className="check" title={pick("すべてのサンプルが入っています", "Contains all samples")}><input type="checkbox" checked disabled /><span>All Samples</span></label>
            {groups.map((g) => (
              <label key={g.name} className="check">
                <input type="checkbox" aria-label={pick(`グループ ${g.name}`, `Group ${g.name}`)} checked={sample.groups.includes(g.name)} onChange={(e) => onMember(g.name, e.target.checked)} />
                <span style={g.color ? { color: g.color, fontWeight: 600 } : undefined}>{g.name}</span>
              </label>
            ))}
            {!groups.length && <span className="muted">{pick("ほかのグループはまだありません(左の「＋ グループ作成」)", "No other groups yet (\"＋ New group\" on the left)")}</span>}
          </div>
          <div className="label">{lbl("取得の品質(時間に沿った安定性)")}</div>
          <div className="props-line">
            {busy ? <span>{pick("PeacoQC で確認中…(イベント数によって数秒〜数十秒)", "Checking with PeacoQC… (a few seconds to a few tens of seconds, depending on the number of events)")}</span>
              : q && level ? <span><span className="quality-dot" style={{ background: level.color }} />{level.label}{pick(":除外される割合 ", ": fraction that would be removed ")}{pct(q.removed_pct)}</span>
              : <span>{error ?? lbl("未確認")}</span>}
            {!busy && <button type="button" onClick={() => void check()}>{q ? lbl("もう一度確認") : lbl("確認する")}</button>}
          </div>
          {q && !busy && (
            <div className="modal-note">
              {pick(<>
              {q.method} {q.version ?? ""} を既定設定で、蛍光の {q.channels} パラメータに実行した結果です(イベントは除外していません)。
              内訳: Isolation Tree {pct(q.it_pct)}、MAD {pct(q.mad_pct)}、連続区間 {pct(q.consecutive_pct)}。
              色の境目(5% / 15% / 30%)は Irisflow の目安で、PeacoQC や FlowJo の基準ではありません。実際に除外するには「高度な解析」の PeacoQC を使います。
              </>, <>
              Result of {q.method} {q.version ?? ""} with its default settings on {q.channels} fluorescence parameters (no events have been removed).
              Breakdown: Isolation Tree {pct(q.it_pct)}, MAD {pct(q.mad_pct)}, consecutive bins {pct(q.consecutive_pct)}.
              The colour boundaries (5% / 15% / 30%) are Irisflow's guide, not criteria of PeacoQC or FlowJo. To actually remove events, use PeacoQC under "Advanced analysis".
              </>)}
              {error && <span className="modal-error"> {error}</span>}
            </div>
          )}
          {tm && tm.bins >= 2 && tm.channels.length > 0 && (<>
            <div className="label">{lbl("取得順に見た各パラメータの中央値(Medians of Parameters vs. Time)")}</div>
            <div className="tm-strip">
              {tm.channels.map((c) => {
                const W = 120, H = 64, n = c.medians.length, SPAN = 0.1, y = (v: number) => H - 2 - Math.min(1, Math.max(0, (v - c.overall + SPAN) / (2 * SPAN))) * (H - 4); // window: the overall median ± 10% of the plot axis, the same for every parameter
                const pts = c.medians.map((v, i) => `${((i + 0.5) / n * W).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
                return (
                  <figure key={c.name} className="tm-cell" title={pick(`${c.name}${c.label ? ` · ${c.label}` : ""}:${n} 区間の中央値。点線はサンプル全体の中央値。縦はプロットと同じ軸の、全体の中央値 ± 10% の範囲`,
                    `${c.name}${c.label ? ` · ${c.label}` : ""}: medians of ${n} bins. The dotted line is the median of the whole sample. Vertically, the overall median ± 10% on the same axis as the plot`)}>
                    <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={pick(`${c.name} の中央値の推移`, `Median of ${c.name} over the acquisition`)}>
                      <line x1="0" x2={W} y1={y(c.overall)} y2={y(c.overall)} className="tm-ref" />
                      <polyline points={pts} className="tm-line" />
                    </svg>
                    <figcaption>{c.label || c.name}</figcaption>
                  </figure>
                );
              })}
            </div>
            <div className="modal-note">{pick(<>
              イベントを取得順に {tm.bins} 区間(各 約 {Math.round(tm.n_events / tm.bins).toLocaleString()} イベント)に分け、区間ごとの中央値を線で結んでいます。
              {tm.x.length ? `横は取得開始からの時間(${tm.x[0].toFixed(1)} 〜 ${tm.x[tm.x.length - 1].toFixed(1)} 秒)の順、` : "このファイルには使える Time が無いので横はイベントの順、"}
              縦はプロットと同じ軸(補正と軸の変換を反映)で、点線(サンプル全体の中央値)の上下に軸の長さの 10% ずつを表示しています(どのパラメータも同じ拡大率)。線が点線から外れたり段差があれば、その時点で取得が乱れています。判定の線は引いていません。
            </>, <>
              The events are split in acquisition order into {tm.bins} bins (about {Math.round(tm.n_events / tm.bins).toLocaleString()} events each), and the medians of the bins are joined by a line.
              {tm.x.length ? `Horizontally in order of time from the start of acquisition (${tm.x[0].toFixed(1)} – ${tm.x[tm.x.length - 1].toFixed(1)} s); ` : "This file has no usable Time, so horizontally in event order; "}
              vertically on the same axis as the plot (with compensation and the axis transform applied), showing 10% of the axis length above and below the dotted line (the median of the whole sample), at the same magnification for every parameter. Where the line leaves the dotted line or steps, the acquisition was disturbed at that point. No pass/fail line is drawn.
            </>)}</div>
          </>)}
          <div className="label">{lbl("取得")}</div>
          <table className="grid-table kw"><tbody>
            {rows.map(([k, v]) => <tr key={k}><th>{lbl(k)}</th><td>{v}</td></tr>)}
          </tbody></table>
          <div className="label">{lbl("蛍光補正")}</div>
          <div className="props-line">
            {comp ? <span>{comp.enabled ? lbl("適用中") : lbl("行列はあるが未適用")}{lblf("({0} 検出器)", comp.detectors.length)}</span>
              : <span>{sample.spectral ? lbl("補正行列なし(スペクトルのアンミックス済みデータ)") : lbl("補正行列なし")}</span>}
            {comp && <button type="button" onClick={onMatrix}>{lbl("行列を表示・編集")}</button>}
          </div>
          <div className="label">{lblf("パラメータと装置の設定({0})", sample.channels.length)}</div>
          <div className="props-line">
            <span className="muted">{pick("ラベル($PnS)は書き換えられます。ファイルは変わらず、ワークスペースに保存されます。", "The labels ($PnS) can be rewritten. The file is not changed; the labels are saved in the workspace.")}</span>
            <label className="check"><input type="checkbox" checked={labelAll} onChange={(e) => setLabelAll(e.target.checked)} /><span>{lbl("同じパラメータを持つすべてのサンプルに適用")}</span></label>
          </div>
          <div className="table-wrap">
            <table className="grid-table">
              <thead><tr><th>{lbl("名前($PnN)")}</th><th>{lbl("ラベル($PnS)")}</th><th>{lbl("種類")}</th>{anyV && <th>{lbl("電圧($PnV)")}</th>}{anyG && <th>{lbl("ゲイン($PnG)")}</th>}<th>{lbl("レンジ($PnR)")}</th></tr></thead>
              <tbody>
                {sample.channels.map((c) => (
                  <tr key={c.name}><td>{c.name}</td>
                    <td className="lbl-cell">{c.voltage === undefined ? c.label : (<>
                      <input key={`${c.name}|${c.label}`} className={c.name in edited ? "edited" : ""} aria-label={pick(`${c.name} のラベル`, `Label of ${c.name}`)} defaultValue={c.label}
                        title={c.name in edited ? pick(`書き換えたラベルです。ファイルのラベル: ${edited[c.name] || "(なし)"}`, `Rewritten label. Label in the file: ${edited[c.name] || "(none)"}`) : pick("ラベルを書き換えられます(ファイルは変わりません)", "The label can be rewritten (the file is not changed)")}
                        onBlur={(e) => { const v = e.target.value.trim().replace(/\s+/g, " "); if (v !== c.label) void setLabel(c.name, v); }}
                        onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); else if (e.key === "Escape") { e.currentTarget.value = c.label; e.currentTarget.blur(); } }} />
                      {c.name in edited && <button type="button" className="plain" aria-label={pick(`${c.name} のラベルをファイルのものに戻す`, `Put the label of ${c.name} back to that of the file`)} title={lbl("ファイルのラベルに戻す")} onClick={() => void setLabel(c.name, null)}>↺</button>}
                    </>)}</td><td>{lbl(KIND[c.kind] ?? c.kind)}</td>{anyV && <td className="num">{c.voltage}</td>}{anyG && <td className="num">{c.gain}</td>}<td className="num">{c.range.toLocaleString()}</td></tr>
                ))}
              </tbody>
            </table>
          </div>
          {!anyV && !anyG && <div className="modal-note">{pick("このファイルには検出器の電圧・ゲイン($PnV / $PnG)が記録されていません。", "This file does not record the detector voltages or gains ($PnV / $PnG).")}</div>}
        </div>
        <div className="modal-foot">
          <button type="button" onClick={onKeywords}>{lblf("キーワードを表示・編集({0})", Object.keys(sample.keywords).length)}</button>
          <button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
