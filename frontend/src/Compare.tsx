import { useEffect, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** Comparison of groups after clustering a merged sample: the share of every cluster in every sample, grouped
 *  by condition, and the tables for the metis apps that do the statistics. No test is computed here. */

interface CSample { id: number; name: string; column: string; condition: string; batch: string; n: number }
interface Result { cluster: string; clusters: number[]; samples: CSample[]; counts: number[][]; percent: number[][]; channels: string[]; conditions: string[]; min_events: number }
const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#8A9199"];

export function Compare({ app, target, cluster, clusterable, setCluster, channels, onKeyword, rev }: {
  app: AppState; target: Sample; cluster: string; clusterable: string[]; setCluster(c: string): void; channels: string[];
  onKeyword(s: Sample, key: string, value: string): Promise<void>; rev: number;
}) {
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const clusters = clusterable.filter((n) => n !== "SampleID");
  const use = clusters.includes(cluster) ? cluster : clusters[0] ?? "";
  const kw = app.samples.map((s) => `${s.name}:${s.keywords.Condition ?? ""}:${s.keywords.Batch ?? ""}`).join("|");
  const q = `cluster=${encodeURIComponent(use)}&${channels.map((c) => `channel=${encodeURIComponent(c)}`).join("&")}`;
  useEffect(() => {
    if (!use) { setRes(null); setError(null); return; }
    let stale = false;
    json<Result>(`/api/samples/${target.id}/compare?${q}`).then((r) => { if (!stale) { setRes(r); setError(null); } })
      .catch((e) => { if (!stale) { setRes(null); setError(e instanceof Error ? e.message : String(e)); } });
    return () => { stale = true; };
  }, [target.id, q, kw, rev]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!target.channels.some((c) => c.name === "SampleID")) return <div className="note">{pick("比較は、複数のサンプルをまとめたサンプルで行います。手順 1 で 2 つ以上のサンプルを選んで計算してください(「サンプル」で、まとめたサンプルを選び直すこともできます)。",
    "The comparison is done on a sample that merges several samples. Choose 2 or more samples in step 1 and compute (a merged sample can also be chosen again under \"Sample\").")}</div>;
  if (!use) return <div className="note">{pick("クラスタ番号のパラメータがありません。「6. 計算」でクラスタリングを実行してください。", "There is no cluster parameter. Run a clustering in \"6. Compute\".")}</div>;
  const groups = res ? [...res.conditions, ...(res.samples.some((s) => !s.condition) ? [""] : [])] : [];
  const order = res ? groups.flatMap((g) => res.samples.map((s, j) => ({ s, j })).filter(({ s }) => s.condition === g)) : [];
  const colorOf = (g: string) => (g ? COLORS[groups.indexOf(g) % COLORS.length] : "#8A9199");
  const W = 150, H = 110, L = 30, B = 18;
  const link = (table: string) => `/api/samples/${target.id}/compare?${q}&table=${table}`;
  return (
    <>
      <div className="note">{pick("まとめたサンプルの中で、元のサンプルごとに各クラスタの割合を出し、条件(群)ごとに並べます。ここでは検定はしません。下の表を書き出して、metis の比較アプリで検定してください。",
        "Within the merged sample, the share of each cluster is computed for each source sample and shown by condition (group). No tests are run here. Export the tables below and run the tests in the comparison apps of metis.")}</div>
      <Help>{pick(<>
        割合は「そのサンプルのイベントのうち、そのクラスタに入った割合」です。手順 1 でサンプルごとのイベント数を間引いた場合は、間引いたあとの数です。
        検定の単位はサンプルです(細胞 1 個ずつではありません)。割合の比較は、metis の「Ratio/composition comparison」(Beta-binomial、Dirichlet、Propeller など)に「カウントの表」を読み込ませてください。行がクラスタ、列がサンプルで、列の合計がそのサンプルの全イベント数になっています。列の名前は「条件 + 番号」にしてあるので、metis が群を自動で読み取ります。
        マーカーの強さ(クラスタ内の中央値)の比較は、「中央値の表」を metis の「DE (proportion / non-count)」に読み込ませてください。{res ? `${res.min_events} イベント未満のクラスタとサンプルの組は、中央値を空欄にしています。` : ""}
        条件は下の表に直接入力できます(「バッチ補正」のタブと共通で、サンプルのキーワードとして保存されます)。
      </>, <>
        The share is "the fraction of the sample's events that fall in the cluster". If the number of events per sample was downsampled in step 1, the counts are those after downsampling.
        {" "}The unit of the tests is the sample (not the individual cell). To compare shares, load the "Table of counts" into metis's "Ratio/composition comparison" (Beta-binomial, Dirichlet, Propeller etc.). Rows are clusters and columns are samples; each column sums to all events of that sample. The column names are "condition + number", so metis reads the groups automatically.
        {" "}To compare marker intensities (medians within the clusters), load the "Table of medians" into metis's "DE (proportion / non-count)".{res ? ` Medians are left empty for cluster–sample pairs with fewer than ${res.min_events} events.` : ""}
        {" "}The conditions can be typed straight into the table below (shared with the "Batch correction" tab and saved as keywords of the samples).
      </>)}</Help>
      {error && <div className="modal-error">{error}</div>}
      <div className="unmix-row">
        <label className="check"><span>{lbl("クラスタ")}</span>
          <select aria-label={lbl("比較するクラスタのパラメータ")} value={use} onChange={(e) => setCluster(e.target.value)}>{clusters.map((n) => <option key={n} value={n}>{n}</option>)}</select>
        </label>
        {res && (
          <>
            <a className="plain-link" href={link("counts")} download title={pick("metis の Ratio/composition comparison 用(行 = クラスタ、列 = サンプル、値 = イベント数)", "For metis's Ratio/composition comparison (rows = clusters, columns = samples, values = event counts)")}>{lbl("カウントの表")}</a>
            <a className="plain-link" href={link("percent")} download>{lbl("割合の表(%)")}</a>
            <a className="plain-link" href={link("medians")} download title={pick("metis の DE (proportion / non-count) 用(行 = クラスタ × マーカー、列 = サンプル、値 = 中央値)", "For metis's DE (proportion / non-count) (rows = cluster × marker, columns = samples, values = medians)")}>{lblf("中央値の表({0} 項目)", channels.length)}</a>
            <a className="plain-link" href={link("samples")} download title={pick("列の名前と元のサンプル名、条件、バッチの対応表", "Table matching the column names to the source sample names, conditions and batches")}>{lbl("サンプルの表")}</a>
          </>
        )}
      </div>
      {res && (
        <>
          <div className="label">{lblf("サンプルと条件({0} サンプル、条件 {1} 種類)", res.samples.length, res.conditions.length)}</div>
          <div className="table-wrap wiz-samples batch-samples">
            <table className="grid-table">
              <thead><tr><th>ID</th><th>{lbl("サンプル")}</th><th>{lbl("イベント")}</th><th>{lbl("条件(Condition)")}</th><th>{lbl("バッチ(Batch)")}</th><th>{lbl("表での列名")}</th></tr></thead>
              <tbody>
                {res.samples.map((s) => {
                  const own = app.samples.find((o) => o.name === s.name);
                  return (
                    <tr key={s.id}>
                      <td className="num">{s.id}</td><td>{s.name}</td><td className="num">{s.n.toLocaleString()}</td>
                      {(["Condition", "Batch"] as const).map((k) => (
                        <td key={k}>{own ? <input aria-label={pick(`${s.name} の${k === "Condition" ? "条件" : "バッチ"}`, `${k === "Condition" ? "Condition" : "Batch"} of ${s.name}`)} defaultValue={own.keywords[k] ?? ""} key={own.keywords[k] ?? ""} placeholder={lbl("未入力")}
                          onBlur={(e) => void onKeyword(own, k, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} /> : <span className="muted">{lbl("(元のサンプルが開かれていません)")}</span>}</td>
                      ))}
                      <td><span className="swatch" style={{ background: colorOf(s.condition) }} />{s.column}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {!res.conditions.length && <div className="wiz-msg warn">{pick("条件がまだ入力されていません。上の表の「条件」に、群の名前(例: CTRL、HFD)を入れてください。",
            "No conditions have been entered yet. Enter group names (e.g. CTRL, HFD) in the \"Condition\" column of the table above.")}</div>}
          {res.conditions.length > 0 && Math.min(...res.conditions.map((g) => res.samples.filter((s) => s.condition === g).length)) < 3 &&
            <div className="wiz-msg warn">{pick("サンプルが 3 つ未満の条件があります。群間の検定には、各条件に 3 サンプル以上あることが望まれます。",
              "Some conditions have fewer than 3 samples. For tests between groups, at least 3 samples per condition are desirable.")}</div>}
          <div className="label">{lbl("クラスタごとの割合(%)。点 1 つが 1 サンプル、横の位置と色が条件、短い横線が条件ごとの中央値")}</div>
          <div className="cmp-grid">
            {res.clusters.map((k, i) => {
              const row = res.percent[i], top = Math.max(...row, 1e-9) * 1.1;
              const y = (v: number) => 6 + (1 - v / top) * (H - B - 6);
              return (
                <figure key={k}>
                  <figcaption>{res.cluster} {k}</figcaption>
                  <svg viewBox={`0 0 ${W} ${H}`} width={W} height={H} role="img" aria-label={pick(`${res.cluster} ${k} の割合`, `Share of ${res.cluster} ${k}`)}>
                    <line x1={L} x2={W - 4} y1={y(0)} y2={y(0)} stroke="#8A9199" />
                    <text x={L - 4} y={y(0) + 3} fontSize={9} textAnchor="end" fill="#5B6570">0</text>
                    <text x={L - 4} y={y(top / 1.1) + 3} fontSize={9} textAnchor="end" fill="#5B6570">{(top / 1.1).toFixed(top / 1.1 < 10 ? 1 : 0)}</text>
                    {groups.map((g, gi) => {
                      const cx = L + ((gi + 0.5) / groups.length) * (W - L - 4);
                      const vals = res.samples.map((s, j) => ({ s, v: row[j] })).filter(({ s }) => s.condition === g);
                      const sorted = vals.map((o) => o.v).sort((a, b) => a - b);
                      const med = sorted.length ? (sorted.length % 2 ? sorted[(sorted.length - 1) / 2] : (sorted[sorted.length / 2 - 1] + sorted[sorted.length / 2]) / 2) : 0;
                      return (
                        <g key={g || "none"}>
                          {vals.length > 0 && <line x1={cx - 10} x2={cx + 10} y1={y(med)} y2={y(med)} stroke={colorOf(g)} strokeWidth={2} />}
                          {vals.map(({ s, v }, n) => <circle key={s.id} cx={cx + ((n % 5) - 2) * 3.2} cy={y(v)} r={3} fill={colorOf(g)} opacity={0.8}><title>{`${s.name}(${s.column}): ${v.toFixed(2)}%`}</title></circle>)}
                          <text x={cx} y={H - 5} fontSize={9} textAnchor="middle" fill="#5B6570">{(g || lbl("(未入力)")).slice(0, 8)}</text>
                        </g>
                      );
                    })}
                  </svg>
                </figure>
              );
            })}
          </div>
          <div className="label">{lbl("割合の表(%、列は条件の順)")}</div>
          <div className="table-wrap adv-heat">
            <table className="grid-table">
              <thead><tr><th>{res.cluster}</th>{order.map(({ s }) => <th key={s.id} title={s.name} style={{ borderBottom: `3px solid ${colorOf(s.condition)}` }}>{s.column}</th>)}</tr></thead>
              <tbody>
                {res.clusters.map((k, i) => {
                  const top = Math.max(...res.percent[i], 1e-9);
                  return <tr key={k}><td>{k}</td>{order.map(({ s, j }) => <td key={s.id} className="num" style={{ background: `rgba(0,114,178,${(0.05 + 0.6 * (res.percent[i][j] / top)).toFixed(3)})` }} title={pick(`${res.counts[i][j].toLocaleString()} イベント`, `${res.counts[i][j].toLocaleString()} events`)}>{res.percent[i][j].toFixed(2)}</td>)}</tr>;
                })}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
