import { useEffect, useState } from "react";
import { clusterColorNow } from "./palettes";
import { lbl, pick } from "./i18n";

/** Clusters of a result as a list with check boxes: the chosen ones become populations, one each or all of them
 *  together. Opened from the right-click menu of a result row in the tree. */
export function ClusterDialog(p: { sid: string; pop: string | null; cluster: string; title: string; have: number[]; names?: Record<number, string>;
  onMake(groups: number[][]): Promise<void>; onClose(): void }) {
  const [rows, setRows] = useState<{ cluster: number; n: number }[] | null>(null);
  const [error, setError] = useState("");
  const [on, setOn] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let stale = false;
    fetch(`/api/samples/${p.sid}/clusters?cluster=${encodeURIComponent(p.cluster)}${p.pop ? `&pop=${encodeURIComponent(p.pop)}` : ""}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then((d: { rows: { cluster: number; n: number }[] }) => { if (!stale) setRows(d.rows.filter((r) => r.cluster >= 1).sort((a, b) => a.cluster - b.cluster)); })
      .catch((e: Error) => { if (!stale) { setRows([]); setError(e.message); } });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const total = (rows ?? []).reduce((a, r) => a + r.n, 0);
  const color = clusterColorNow().color;
  const picked = [...on].sort((a, b) => a - b);
  const make = (groups: number[][]) => { setBusy(true); void p.onMake(groups).then(p.onClose).finally(() => setBusy(false)); };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) p.onClose(); }}>
      <div className="modal cluster-dialog" role="dialog" aria-label={lbl("クラスタを選んで集団にする")}>
        <div className="modal-head">{lbl("クラスタを選んで集団にする")} · {p.title}</div>
        <div className="modal-note">{pick("集団にしたいクラスタにチェックを入れて、下のボタンを押します。「それぞれ集団にする」はクラスタ 1 つにつき集団を 1 つ、「1 つの集団にまとめる」は選んだクラスタを合わせた集団を 1 つ作ります。集団は木の、この結果の行の下に並びます。",
          "Check the clusters you want and press a button below. \"One population each\" makes one population per cluster; \"Merge into one population\" makes a single population of all the chosen clusters together. The populations appear in the tree below this result.")}</div>
        {error && <div className="modal-error">{error}</div>}
        <div className="cluster-list">
          {!rows ? <div className="modal-note">{pick("クラスタを数えています…", "Counting the clusters…")}</div> : (
            <table>
              <thead><tr>
                <th><input type="checkbox" aria-label={lbl("すべて選ぶ")} checked={rows.length > 0 && on.length === rows.length} onChange={(e) => setOn(e.target.checked ? rows.map((r) => r.cluster) : [])} /></th>
                <th>{lbl("クラスタ")}</th><th className="num">{lbl("イベント数")}</th><th className="num">%</th><th />
              </tr></thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.cluster} className={on.includes(r.cluster) ? "on" : ""} onClick={() => setOn((o) => (o.includes(r.cluster) ? o.filter((c) => c !== r.cluster) : [...o, r.cluster]))}>
                    <td><input type="checkbox" aria-label={pick(`クラスタ ${r.cluster}`, `Cluster ${r.cluster}`)} checked={on.includes(r.cluster)} readOnly /></td>
                    <td><span className="chip" style={{ background: color(r.cluster - 1) }} />{r.cluster}{p.names?.[r.cluster] ? ` ${p.names[r.cluster]}` : ""}</td>
                    <td className="num">{r.n.toLocaleString("en-US")}</td>
                    <td className="num">{total ? ((100 * r.n) / total).toFixed(1) : "–"}</td>
                    <td className="note">{p.have.includes(r.cluster) ? lbl("集団あり") : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
        <div className="modal-foot">
          <span className="grow note">{picked.length ? pick(`${picked.length} 個を選択: ${picked.join(", ")}`, `${picked.length} chosen: ${picked.join(", ")}`) : lbl("クラスタを選んでください")}</span>
          <button type="button" className="btn" onClick={p.onClose}>{lbl("閉じる")}</button>
          <button type="button" className="btn" disabled={busy || picked.length < 2} title={pick("選んだクラスタを合わせた集団を 1 つ作ります", "Makes a single population of all the chosen clusters together")} onClick={() => make([picked])}>{lbl("1 つの集団にまとめる")}</button>
          <button type="button" className="primary" disabled={busy || !picked.length} title={pick("選んだクラスタ 1 つにつき集団を 1 つ作ります", "Makes one population for each chosen cluster")} onClick={() => make(picked.map((c) => [c]))}>{lbl("それぞれ集団にする")}</button>
        </div>
      </div>
    </div>
  );
}
