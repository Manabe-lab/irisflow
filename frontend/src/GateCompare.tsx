import { useEffect, useMemo, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** Samples side by side for the gated populations of a group: the share (or count, or a statistic of one
 *  parameter) of every population in every sample, grouped by condition (a keyword), and the tables for the
 *  metis apps that do the statistics. No test is computed here. */

interface CSample { id: string; name: string; condition: string; column: string; n: number }
interface Row { lineage: string; path: string; name: string; depth: number; values: (number | null)[] }
interface Result { measure: string; channel: string; condition_key: string; samples: CSample[]; rows: Row[]; conditions: string[] }
const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#8A9199"];
const MEASURES: [string, string][] = [["freq_parent", "親に対する割合(%)"], ["freq_total", "全イベントに対する割合(%)"], ["count", "イベント数"],
  ["median", "中央値 (MFI)"], ["mean", "平均"], ["geomean", "幾何平均"]];
const needsChannel = (m: string) => m === "median" || m === "mean" || m === "geomean";
const fmt = (v: number) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : Math.abs(v) >= 10 ? v.toFixed(1) : Math.abs(v) >= 1 ? v.toFixed(2) : v.toPrecision(2));
const median = (a: number[]) => { const s = [...a].sort((x, y) => x - y); return s.length % 2 ? s[(s.length - 1) / 2] : (s[s.length / 2 - 1] + s[s.length / 2]) / 2; };

export function GateCompare({ app, group, members, rev, onKeyword, onClose }: {
  app: AppState; group: string; members: Sample[]; rev: number; onKeyword(s: Sample, key: string, value: string): Promise<void>; onClose(): void;
}) {
  const [measure, setMeasure] = useState("freq_parent");
  const [channel, setChannel] = useState("");
  const [key, setKey] = useState("Condition");
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  // keywords worth grouping by: those with 2 or more values among the samples, fewer values than samples
  const keys = useMemo(() => {
    const vals = new Map<string, Set<string>>();
    for (const s of members) for (const [k, v] of Object.entries(s.keywords)) { if (!vals.has(k)) vals.set(k, new Set()); vals.get(k)!.add(String(v)); }
    const good = [...vals.entries()].filter(([k, v]) => v.size >= 2 && v.size < members.length && !/^\$P\d|^P\d+[A-Z]|^\$(BEGIN|END|TOT|BTIM|ETIM)/.test(k)).map(([k]) => k).sort();
    return ["Condition", ...good.filter((k) => k !== "Condition")];
  }, [members]);
  const chans = useMemo(() => (members[0]?.channels ?? []).filter((c) => members.every((s) => s.channels.some((o) => o.name === c.name))), [members]);
  const chan = chans.some((c) => c.name === channel) ? channel : chans.find((c) => c.kind.startsWith("fluor") || c.label)?.name ?? chans[0]?.name ?? "";
  const q = `group=${encodeURIComponent(group)}&key=${encodeURIComponent(key)}&measure=${measure}${needsChannel(measure) ? `&channel=${encodeURIComponent(chan)}` : ""}`;
  const kw = members.map((s) => `${s.id}:${s.keywords[key] ?? ""}`).join("|");
  useEffect(() => {
    let stale = false;
    json<Result>(`/api/compare/gates?${q}`).then((r) => { if (!stale) { setRes(r); setError(null); } })
      .catch((e) => { if (!stale) { setRes(null); setError(e instanceof Error ? e.message : String(e)); } });
    return () => { stale = true; };
  }, [q, kw, rev]);
  const groups = res ? [...res.conditions, ...(res.samples.some((s) => !s.condition) ? [""] : [])] : [];
  const order = res ? groups.flatMap((g) => res.samples.map((s, j) => ({ s, j })).filter(({ s }) => s.condition === g)) : [];
  const colorOf = (g: string) => (g ? COLORS[groups.indexOf(g) % COLORS.length] : "#8A9199");
  const W = Math.max(150, 46 + groups.length * 34), H = 118, L = 38, B = 18;
  const unit = measure.startsWith("freq") ? "%" : "";
  const label = MEASURES.find(([k]) => k === measure)?.[1] ?? measure;
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide gate-compare" role="dialog" aria-label={lbl("サンプル間の比較")}>
        <div className="modal-head">{lbl("サンプル間の比較")}{pick(<>(グループ「{group}」、{members.length} サンプル)</>, <> (group "{group}", {members.length} samples)</>)}</div>
        <div className="modal-body">
          <div className="note">{pick("ゲートで作った集団ごとに、サンプルの値を条件(群)ごとに並べます。ここでは検定はしません。表を書き出して、metis の比較アプリで検定してください。",
            "For each gated population, the values of the samples are shown side by side by condition (group). No tests are run here. Export the tables and run the tests in the comparison apps of metis.")}</div>
          <Help>{pick(<>
            値は統計テーブルと同じものです(割合は親の集団または全イベントに対する割合、MFI は補正後の値の中央値など)。集団は、グループへ適用した同じゲートどうしをサンプル間で対応させます。
            検定の単位はサンプルです。割合の比較は、metis の「Ratio/composition comparison」に「イベント数」の表を読み込ませます(その場合は、足すと全体になる集団の組、たとえば四分割の 4 つを選んでください。親子の集団を一緒に入れると重複して数えます)。
            MFI の比較は「DE (proportion / non-count)」に読み込ませます。条件は下の表に直接入力できます(サンプルのキーワードとして保存されます)。
          </>, <>
            The values are the same as in the Table Editor (frequencies of the parent population or of all events; MFI = median of the compensated values, etc.). Populations are matched between samples through the same gates applied to the group.
            {" "}The unit of the tests is the sample. To compare frequencies, load the "Event count" table into metis's "Ratio/composition comparison" (in that case choose a set of populations that add up to the whole, e.g. the 4 quadrants of a quad gate; including a parent together with its children counts events twice).
            {" "}To compare MFIs, load it into "DE (proportion / non-count)". The conditions can be typed straight into the table below (they are saved as keywords of the samples).
          </>)}</Help>
          <div className="unmix-row">
            <label className="check"><span>{lbl("値")}</span>
              <select aria-label={lbl("比較する値")} value={measure} onChange={(e) => setMeasure(e.target.value)}>{MEASURES.map(([k, t]) => <option key={k} value={k}>{lbl(t)}</option>)}</select>
            </label>
            {needsChannel(measure) && (
              <select aria-label={lbl("比較するパラメータ")} value={chan} onChange={(e) => setChannel(e.target.value)}>
                {chans.map((c) => <option key={c.name} value={c.name}>{c.label ? `${c.label} : ${c.name}` : c.name}</option>)}
              </select>
            )}
            <label className="check" title={pick("群を表すキーワード。値がサンプル間で異なるキーワードから選べます", "The keyword that defines the groups. Choose from the keywords whose values differ between samples")}><span>{lbl("条件のキーワード")}</span>
              <select aria-label={lbl("条件のキーワード")} value={key} onChange={(e) => setKey(e.target.value)}>{keys.map((k) => <option key={k} value={k}>{k}</option>)}</select>
            </label>
            {res && res.rows.length > 0 && (
              <>
                <a className="plain-link" href={`/api/compare/gates?${q}&table=values`} download title={pick("行 = 集団、列 = サンプル(列名は 条件 + 番号)。metis の比較アプリ用", "Rows = populations, columns = samples (column names = condition + number). For the comparison apps of metis")}>{lbl("この値の表 (CSV)")}</a>
                <a className="plain-link" href={`/api/compare/gates?${q}&table=samples`} download title={pick("列の名前と元のサンプル名、条件の対応表", "Table matching the column names to the source sample names and conditions")}>{lbl("サンプルの表")}</a>
              </>
            )}
          </div>
          {error && <div className="modal-error">{error}</div>}
          {res && (
            <>
              <div className="label">{lblf("サンプルと条件({0} サンプル、条件 {1} 種類)", res.samples.length, res.conditions.length)}</div>
              <div className="table-wrap wiz-samples batch-samples">
                <table className="grid-table">
                  <thead><tr><th>{lbl("サンプル")}</th><th>{lbl("イベント")}</th><th>{key}</th><th>{lbl("表での列名")}</th></tr></thead>
                  <tbody>
                    {res.samples.map((s) => {
                      const own = app.samples.find((o) => o.id === s.id);
                      return (
                        <tr key={s.id}>
                          <td>{s.name}</td><td className="num">{s.n.toLocaleString()}</td>
                          <td>{own ? <input aria-label={pick(`${s.name} の ${key}`, `${key} of ${s.name}`)} defaultValue={own.keywords[key] ?? ""} key={own.keywords[key] ?? ""} placeholder={lbl("未入力")}
                            onBlur={(e) => { if (e.target.value.trim() !== (own.keywords[key] ?? "")) void onKeyword(own, key, e.target.value); }} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} /> : s.condition}</td>
                          <td><span className="swatch" style={{ background: colorOf(s.condition) }} />{s.column}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {!res.rows.length && <div className="wiz-msg warn">{pick("このグループのサンプルにゲートがありません。ゲートを描いて「グループへ適用」してから開いてください。",
                "The samples of this group have no gates. Draw gates, use \"Apply to group\", then open this again.")}</div>}
              {res.rows.length > 0 && !res.conditions.length && <div className="wiz-msg warn">{pick(`条件がまだ入力されていません。上の表の「${key}」に、群の名前(例: CTRL、HFD)を入れてください。`,
                `No conditions have been entered yet. Enter group names (e.g. CTRL, HFD) in the "${key}" column of the table above.`)}</div>}
              {res.conditions.length > 0 && Math.min(...res.conditions.map((g) => res.samples.filter((s) => s.condition === g).length)) < 3 &&
                <div className="wiz-msg warn">{pick("サンプルが 3 つ未満の条件があります。群間の検定には、各条件に 3 サンプル以上あることが望まれます。",
                  "Some conditions have fewer than 3 samples. For tests between groups, at least 3 samples per condition are desirable.")}</div>}
              {res.rows.length > 0 && (
                <>
                  <div className="label">{pick(<>集団ごとの{lbl(label)}{res.channel ? `(${res.channel})` : ""}。点 1 つが 1 サンプル、横の位置と色が条件、短い横線が条件ごとの中央値</>,
                    <>{lbl(label)} per population{res.channel ? ` (${res.channel})` : ""}. One point = one sample; horizontal position and colour = condition; short horizontal line = median of the condition</>)}</div>
                  <div className="cmp-grid">
                    {res.rows.map((r) => {
                      const nums = r.values.filter((v): v is number => v !== null);
                      const top = Math.max(...nums, 1e-9) * 1.1, low = Math.min(0, ...nums);
                      const y = (v: number) => 6 + (1 - (v - low) / (top - low)) * (H - B - 6);
                      return (
                        <figure key={r.lineage} title={r.path}>
                          <figcaption>{r.name}</figcaption>
                          <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={pick(`${r.path} の${label}`, `${lbl(label)} of ${r.path}`)}>
                            <line x1={L} x2={W - 4} y1={y(low)} y2={y(low)} stroke="#8A9199" />
                            <text x={L - 4} y={y(low) + 3} fontSize={9} textAnchor="end" fill="#5B6570">{low === 0 ? "0" : fmt(low)}</text>
                            {nums.length > 0 && <text x={L - 4} y={y(top / 1.1) + 3} fontSize={9} textAnchor="end" fill="#5B6570">{fmt(top / 1.1)}</text>}
                            {groups.map((g, gi) => {
                              const cx = L + ((gi + 0.5) / groups.length) * (W - L - 4);
                              const vals = res.samples.map((s, j) => ({ s, v: r.values[j] })).filter((o): o is { s: CSample; v: number } => o.s.condition === g && o.v !== null);
                              return (
                                <g key={g || "none"}>
                                  {vals.length > 0 && <line x1={cx - 10} x2={cx + 10} y1={y(median(vals.map((o) => o.v)))} y2={y(median(vals.map((o) => o.v)))} stroke={colorOf(g)} strokeWidth={2} />}
                                  {vals.map(({ s, v }, n) => <circle key={s.id} cx={cx + ((n % 5) - 2) * 3.2} cy={y(v)} r={3} fill={colorOf(g)} opacity={0.8}><title>{`${s.name}(${s.column}): ${fmt(v)}${unit}`}</title></circle>)}
                                  <text x={cx} y={H - 5} fontSize={9} textAnchor="middle" fill="#5B6570">{(g || lbl("(未入力)")).slice(0, 7)}</text>
                                </g>
                              );
                            })}
                          </svg>
                        </figure>
                      );
                    })}
                  </div>
                  <div className="label">{lbl("表(列は条件の順)")}</div>
                  <div className="table-wrap adv-heat">
                    <table className="grid-table">
                      <thead><tr><th>{lbl("集団")}</th>{order.map(({ s }) => <th key={s.id} title={s.name} style={{ borderBottom: `3px solid ${colorOf(s.condition)}` }}>{s.column}</th>)}</tr></thead>
                      <tbody>
                        {res.rows.map((r) => {
                          const nums = r.values.filter((v): v is number => v !== null), top = Math.max(...nums.map(Math.abs), 1e-9);
                          return (
                            <tr key={r.lineage}><td title={r.path} style={{ paddingLeft: 6 + r.depth * 12 }}>{r.name}</td>
                              {order.map(({ s, j }) => { const v = r.values[j]; return <td key={s.id} className="num" style={v === null ? undefined : { background: `rgba(0,114,178,${(0.05 + 0.6 * (Math.abs(v) / top)).toFixed(3)})` }}>{v === null ? "" : fmt(v)}</td>; })}
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                </>
              )}
            </>
          )}
        </div>
        <div className="modal-foot"><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
