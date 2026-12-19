import { useState } from "react";
import { Help } from "./Help";
import type { Gate, Sample, StatNode } from "./types";
import { lbl, pick } from "./i18n";

/** FlowJo's "Add Statistic" window: pick a statistic, a population and a parameter, press Add; the window stays
 *  open so that further statistics can be added one after the other. */

// labels pass through lbl() here, once at module load (the language is fixed for the page), so every file that shows them gets the language of the screen
export const CHANNEL_STATS: [string, string][] = [
  ["median", lbl("中央値 (Median)")], ["mean", lbl("平均 (Mean)")], ["geomean", lbl("幾何平均 (Geometric Mean)")], ["mode", lbl("最頻値 (Mode)")],
  ["sd", "SD"], ["cv", "CV"], ["robust_cv", lbl("ロバスト CV (Robust CV)")], ["mad", "MAD"], ["rsd", "rSD(FACSDiva)"], ["rcv", "rCV(FACSDiva)"],
];
export const FREE_STATS: [string, string][] = [
  ["count", lbl("件数 (Count)")], ["freq_parent", lbl("親に対する割合 (Freq. of Parent)")], ["freq_grandparent", lbl("祖父母に対する割合 (Freq. of Grandparent)")],
  ["freq_total", lbl("全体に対する割合 (Freq. of Total)")], ["freq_of", lbl("上流の集団に対する割合 (Freq. of …)")],
];
const SHORT: Record<string, string> = {
  median: lbl("中央値"), mean: lbl("平均"), geomean: lbl("幾何平均"), mode: lbl("最頻値"), sd: "SD", cv: "CV", robust_cv: lbl("ロバスト CV"), mad: "MAD", rsd: "rSD", rcv: "rCV",
  count: lbl("件数"), freq_parent: lbl("親に対する割合"), freq_grandparent: lbl("祖父母に対する割合"), freq_total: lbl("全体に対する割合"),
};
export const isFreeStat = (stat: string) => FREE_STATS.some(([k]) => k === stat);
/** Text of a statistic node, as shown in the tree. */
export const pctLabel = (p?: number | null) => (p == null ? lbl("パーセンタイル") : pick(`${p} パーセンタイル`, `${p}th percentile`));
export const statLabel = (v: { stat: string; channel: string; of_name?: string | null; amount?: number | null }) =>
  v.stat === "percentile" ? `${pctLabel(v.amount)} : ${v.channel}` : v.stat === "abs_count" ? pick(`絶対数(ビーズ ${v.of_name ?? "?"})`, `Absolute count (beads ${v.of_name ?? "?"})`) : v.stat === "stain_index" ? pick(`Stain Index : ${v.channel}(陰性 ${v.of_name ?? "?"})`, `Stain Index : ${v.channel} (negative ${v.of_name ?? "?"})`) : v.stat === "freq_of" ? pick(`${v.of_name ?? "?"} に対する割合`, `Frequency of ${v.of_name ?? "?"}`) : isFreeStat(v.stat) ? SHORT[v.stat] : `${SHORT[v.stat] ?? v.stat} : ${v.channel}`;
export const statValue = (v: { stat: string; value: number | null }, num: (n: number | null) => string) =>
  v.value === null ? "–" : v.stat === "abs_count" ? v.value.toLocaleString("en-US", { maximumSignificantDigits: 4 }) : v.stat === "count" ? v.value.toLocaleString("en-US") : v.stat.startsWith("freq_") ? `${v.value.toFixed(v.value < 1 ? 2 : 1)}%` : num(v.value);

export function StatDialog({ sample, gateId, channels, defaultChannel, onAdd, onClose }: {
  sample: Sample; gateId: string | null; channels: { name: string; label: string }[]; defaultChannel: string;
  onAdd(gate: Gate, node: StatNode): Promise<void>; onClose(): void;
}) {
  const [stat, setStat] = useState("median");
  const [pop, setPop] = useState(gateId ?? sample.gates[0]?.id ?? "");
  const [channel, setChannel] = useState(channels.some((c) => c.name === defaultChannel) ? defaultChannel : channels[0]?.name ?? "");
  const [of, setOf] = useState("");
  const [amount, setAmount] = useState("");
  const [pct, setPct] = useState("95");
  const [done, setDone] = useState<string[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const gate = sample.gates.find((g) => g.id === pop) ?? null;
  const path = (g: Gate) => { const out = [g.name]; for (let p = sample.gates.find((o) => o.id === g.parent_id); p; p = sample.gates.find((o) => o.id === p!.parent_id)) out.unshift(p.name); return out.join(" › "); };
  const ancestors: Gate[] = [];
  for (let p = gate && sample.gates.find((o) => o.id === gate.parent_id); p; p = sample.gates.find((o) => o.id === p!.parent_id)) ancestors.push(p);
  const ref = ancestors.find((a) => a.lineage_id === of) ?? ancestors[0] ?? null;
  const abs = stat === "abs_count";
  const beadsN = Number(amount);
  const free = isFreeStat(stat) || abs;
  const isPct = stat === "percentile", pctN = Number(pct);
  // Stain Index: this population is the positive one; the negative one is any other population of the sample
  const si = stat === "stain_index";
  const pair = si || abs;
  const others = sample.gates.filter((g) => g.id !== pop);
  const neg = others.find((g) => g.lineage_id === of) ?? others[0] ?? null;
  const blocked = !gate ? pick("集団を選んでください", "Choose a population") : pair && !neg ? pick("相手にする別の集団がありません", "There is no other population to compare with") : abs && !(Number.isFinite(beadsN) && beadsN > 0) ? pick("ビーズの数(または濃度)を、0 より大きい数で入れてください", "Enter the number (or concentration) of beads, above 0") : stat === "freq_of" && !ref ? pick("この集団より上に集団がありません(「全体に対する割合」を使ってください)", "There is no population above this one (use \"Freq. of Total\")")
    : stat === "freq_grandparent" && !ancestors.length ? pick("すべてのイベントから直接ゲートした集団には、祖父母がありません", "A population gated directly on all events has no grandparent") : !free && !channel ? pick("パラメータを選んでください", "Choose a parameter")
    : isPct && !(pct.trim() !== "" && Number.isFinite(pctN) && pctN > 0 && pctN < 100) ? pick("パーセンタイルは 0 より大きく 100 より小さい数で入れてください", "Enter the percentile as a number above 0 and below 100") : null;
  const add = async () => {
    if (!gate || blocked) return;
    const node: StatNode = abs ? { stat, channel: "", of: neg!.lineage_id, amount: beadsN } : si ? { stat, channel, of: neg!.lineage_id } : free ? { stat, channel: "", of: stat === "freq_of" ? ref!.lineage_id : null } : isPct ? { stat, channel, of: null, amount: pctN } : { stat, channel, of: null };
    if (gate.stat_nodes.some((n) => n.stat === node.stat && n.channel === node.channel && (n.of ?? null) === (node.of ?? null) && (!isPct || n.amount === node.amount))) { setError(pick("この集団には、同じ統計量がすでにあります", "This population already has the same statistic")); return; }
    setBusy(true);
    try {
      await onAdd(gate, node);
      setDone((d) => [`${gate.name}: ${statLabel({ ...node, of_name: pair ? neg?.name : ref?.name })}`, ...d]); setError(null);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal stat-dialog" role="dialog" aria-label={lbl("統計量を追加")}>
        <div className="modal-head">{pick("統計量を追加 (Add Statistic)", "Add Statistic")}: {sample.name}</div>
        <div className="stat-dialog-body">
          <label className="field"><span>{lbl("統計量 (Statistic)")}</span>
            <select aria-label={lbl("統計量")} value={stat} onChange={(e) => { setStat(e.target.value); setError(null); }}>
              <optgroup label={lbl("パラメータの値")}>{CHANNEL_STATS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}<option value="percentile">{lbl("パーセンタイル (Percentile)")}</option></optgroup>
              <optgroup label={lbl("件数と割合")}>{FREE_STATS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</optgroup>
              <optgroup label={lbl("2 つの集団の比較")}><option value="stain_index">Stain Index</option><option value="abs_count">{lbl("絶対数(カウントビーズ)")}</option></optgroup>
            </select>
          </label>
          <label className="field"><span>{si ? lbl("陽性の集団 (Positive)") : lbl("集団 (Population)")}</span>
            <select aria-label={lbl("集団")} value={pop} onChange={(e) => { setPop(e.target.value); setError(null); }}>
              {sample.gates.map((g) => <option key={g.id} value={g.id}>{path(g)}</option>)}
            </select>
          </label>
          {!free && (
            <label className="field"><span>{lbl("パラメータ (Parameter)")}</span>
              <select aria-label={lbl("パラメータ")} value={channel} onChange={(e) => setChannel(e.target.value)}>
                {channels.map((c) => <option key={c.name} value={c.name}>{c.label ? `${c.name} :: ${c.label}` : c.name}</option>)}
              </select>
            </label>
          )}
          {isPct && (
            <label className="field"><span>{lbl("何パーセンタイルか")}</span>
              <input aria-label={lbl("何パーセンタイルか")} inputMode="decimal" value={pct} placeholder={pick("例: 95", "e.g. 95")} onChange={(e) => { setPct(e.target.value); setError(null); }} />
            </label>
          )}
          {isPct && <div className="note">{pick("その集団の全イベントを値の小さい順に並べたとき、下から数えてこの割合の位置にある値です(50 は中央値と同じ)。補正後の線形の値で計算します。ちょうどの位置にイベントが無いときは、前後の 2 つの値の間を直線で補います(numpy.percentile の既定)。",
            "The value below which this percentage of the events of the population lies (50 is the median), on the compensated linear values. When no event sits exactly at that position, the value is interpolated linearly between the two nearest ones (the default of numpy.percentile).")}</div>}
          {pair && others.length > 0 && (
            <label className="field"><span>{abs ? lbl("ビーズの集団 (Beads)") : lbl("陰性の集団 (Negative)")}</span>
              <select aria-label={abs ? lbl("ビーズの集団") : lbl("陰性の集団")} value={neg?.lineage_id ?? ""} onChange={(e) => setOf(e.target.value)}>
                {others.map((g) => <option key={g.id} value={g.lineage_id}>{path(g)}</option>)}
              </select>
            </label>
          )}
          {abs && (
            <label className="field"><span>{lbl("ビーズの数または濃度")}</span>
              <input aria-label={lbl("ビーズの数または濃度")} inputMode="decimal" value={amount} placeholder={pick("例: 50000", "e.g. 50000")} onChange={(e) => { setAmount(e.target.value); setError(null); }} />
            </label>
          )}
          {abs && <div className="note">{pick("絶対数 = この集団の件数 ÷ ビーズの集団の件数 × 入れた数。チューブに加えたビーズの個数を入れると、チューブ中の細胞数になります。サンプル中のビーズの濃度(個/µL)を入れると、細胞の濃度(個/µL)になります。ビーズの集団は、この集団の上流でなくてかまいません(散乱光で別に囲んだ集団など)。",
            "Absolute count = events of this population ÷ events of the bead population × the number entered. Enter the number of beads added to the tube to get the number of cells in the tube, or the concentration of the beads in the sample (per µL) to get the concentration of the cells (per µL). The bead population need not be above this one (for example, a separate gate on scatter).")}</div>}
          {si && <div className="note">{pick("Stain Index =(陽性の中央値 − 陰性の中央値)÷(2 × 陰性の rSD)。補正後の線形の値で計算します。rSD は統計量「rSD」と同じ定義(1.4826 × MAD)です。",
            "Stain Index = (median of the positive − median of the negative) ÷ (2 × rSD of the negative), on the compensated linear values. rSD is defined as the statistic \"rSD\" (1.4826 × MAD).")}</div>}
          {stat === "freq_of" && ancestors.length > 0 && (
            <label className="field"><span>{lbl("どの集団に対する割合か")}</span>
              <select aria-label={lbl("割合の相手の集団")} value={ref?.lineage_id ?? ""} onChange={(e) => setOf(e.target.value)}>
                {ancestors.map((a) => <option key={a.id} value={a.lineage_id}>{a.name}</option>)}
              </select>
            </label>
          )}
          {(blocked || error) && <div className="modal-error">{error ?? blocked}</div>}
          {done.length > 0 && <div className="note">{pick("追加しました: ", "Added: ")}{done.slice(0, 6).join(" / ")}{done.length > 6 ? pick(` ほか ${done.length - 6} 個`, ` and ${done.length - 6} more`) : ""}</div>}
          <Help>{pick(<>
            「追加」を押すと、選んだ集団の下に統計量のノードができます。窓は開いたままなので、集団やパラメータを変えて続けて追加できます。
            追加した統計量はこのサンプルだけのものです(黒い字)。ノードを右クリックして「グループへコピー」を選ぶと、グループのほかのサンプルにも付き、グループの色になります。
            値は補正後の線形値・その集団の全イベントで計算します。割合は「その集団の件数 ÷ 相手の集団の件数 × 100」です。
          </>, <>
            Pressing "Add" creates a statistic node under the chosen population. The window stays open, so you can change the population or parameter and add more.
            An added statistic belongs to this sample only (black text). Right-click the node and choose "Copy this statistic to group …" to add it to the other samples of the group as well; it then takes the group's colour.
            Values are computed on compensated linear values, using all events of the population. A frequency is "count of the population ÷ count of the reference population × 100".
          </>)}</Help>
        </div>
        <div className="modal-foot">
          <button type="button" onClick={onClose}>{lbl("閉じる")}</button>
          <button type="button" className="primary" disabled={busy || !!blocked} onClick={() => void add()}>{lbl("追加 (Add)")}</button>
        </div>
      </div>
    </div>
  );
}
