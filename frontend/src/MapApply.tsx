import { useEffect, useState } from "react";
import { json } from "./api";
import { Help } from "./Help";
import type { AppState } from "./types";
import { pick } from "./i18n";

/** A trained FlowSOM map applied to other samples: every cell goes to its nearest node of the map and takes that
 *  node's metacluster, so that cluster numbers mean the same in every sample (FlowSOM's NewData). The map is kept
 *  when FlowSOM is computed, here or from a plot. */
interface MapInfo {
  id: string; created: string; sample_id: string; sample: string; population: string | null; channels: string[]; blocked: string | null;
  n_clusters: number; nodes: number; xdim: number; ydim: number; scaled: boolean; scale?: string | null;
}
interface Row { sample_id: string; sample: string; n?: number; far?: number; far_pct?: number; skipped?: string }

export function MapApply({ app, busy, guard, onState, onNotice, onDone }: {
  app: AppState; busy: boolean; guard(text: string, fn: () => Promise<void>): Promise<void>;
  onState(s: AppState): void; onNotice(t: string): void; onDone(): void;
}) {
  const [maps, setMaps] = useState<MapInfo[] | null>(null);
  const [mid, setMid] = useState("");
  const [on, setOn] = useState<Record<string, boolean>>({});
  const [rows, setRows] = useState<Row[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    json<{ maps: MapInfo[] }>("/api/derive/maps").then((r) => { setMaps(r.maps); setMid((m) => m || r.maps[r.maps.length - 1]?.id || ""); }).catch((e) => setError(String(e)));
  }, []);
  const map = maps?.find((m) => m.id === mid) ?? null;
  const others = app.samples.filter((s) => s.id !== map?.sample_id);
  const chosen = others.filter((s) => on[s.id]);
  // a sample can take the map when it has the map's parameters and, for a map of one population, that population
  const lacks = (sid: string) => {
    const s = app.samples.find((o) => o.id === sid)!;
    const miss = (map?.channels ?? []).filter((c) => !s.channels.some((o) => o.name === c));
    if (miss.length) return pick(`項目がありません: ${miss.join(", ")}`, `Missing parameters: ${miss.join(", ")}`);
    if (map?.population && !s.gates.some((g) => g.name === map.population)) return pick(`集団「${map.population}」がありません`, `No population "${map.population}"`);
    return null;
  };
  const run = () => guard(pick("マップを当てはめています…", "Applying the map…"), async () => {
    setError(null);
    const r = await json<AppState & { rows: Row[] }>(`/api/derive/maps/${mid}/apply`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sample_ids: chosen.map((s) => s.id) }) });
    onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
    setRows(r.rows);
    const done = r.rows.filter((o) => !o.skipped).length;
    onNotice(pick(`${done} サンプルにマップを当てはめ、パラメータ FlowSOM(メタクラスタ)と FlowSOM_node(ノード)を書きました${r.rows.length > done ? `(${r.rows.length - done} サンプルは飛ばしました)` : ""}`,
      `Applied the map to ${done} sample${done === 1 ? "" : "s"}: the parameters FlowSOM (metacluster) and FlowSOM_node (node) were written${r.rows.length > done ? ` (${r.rows.length - done} skipped)` : ""}`));
    onDone();
  });

  if (!maps) return <div className="note">{error ?? pick("読み込み中…", "Loading…")}</div>;
  if (!maps.length) return (
    <div className="note">{pick("保存されている FlowSOM のマップがありません。先に、代表にするサンプル(または集団)で FlowSOM を計算してください。プロットの集団の右クリック「クラスタリング ▸ FlowSOM…」でも、この画面の手順 6 でも、計算するとマップが保存されます。",
      "There is no stored FlowSOM map. First compute FlowSOM on the sample (or population) that is to serve as the reference: from a population's right-click menu (Clustering ▸ FlowSOM…) or in step 6 of this screen. The map is stored when FlowSOM is computed.")}</div>
  );
  return (
    <>
      <Help>{pick(<>
        代表のサンプルで学習した FlowSOM のマップに、ほかのサンプルの細胞を割り当てます。各細胞は最も近いノードに入り、そのノードのメタクラスタの番号を受け取ります(FlowSOM の NewData と同じ処理)。
        クラスタ番号の意味がサンプルの間で共通になるので、クラスタの割合をサンプル間で比べられます。
        入力は学習のときと同じ作り方です: 同じ項目を使い、変換とスケーリングの基準(中央値・MAD など)は学習に使ったデータの値をそのまま使います。同じパネル・同じ前処理のサンプルに使ってください。
        「遠い細胞」は、割り当て先のノードからの距離が、学習データでの「中央値 + 4 × MAD」を超えた細胞です(FlowSOM の TestOutliers の規則)。多いサンプルは、代表のサンプルに無い集団を含むか、染色や測定の条件が違う可能性があります。
      </>, <>
        Assigns the cells of other samples to a FlowSOM map trained on a reference sample. Every cell goes to its nearest node and takes that node's metacluster (what FlowSOM's NewData does).
        Cluster numbers then mean the same in every sample, so cluster proportions can be compared between samples.
        The input is built as in training: the same parameters, and the transform and scaling values (median, MAD, ...) of the training data, unchanged. Use it for samples with the same panel and preparation.
        "Far cells" lie farther from their node than "median + 4 × MAD" of the training cells of that node (FlowSOM's TestOutliers rule). A sample with many of them may contain a population the reference lacks, or differ in staining or acquisition.
      </>)}</Help>
      <div className="unmix-row">
        <label className="check"><span>{pick("マップ", "Map")}</span>
          <select aria-label={pick("当てはめるマップ", "Map to apply")} value={mid} onChange={(e) => { setMid(e.target.value); setRows(null); }}>
            {maps.map((m) => <option key={m.id} value={m.id}>{m.sample}{m.population ? ` › ${m.population}` : ""}({m.created.replace("T", " ")})</option>)}
          </select>
        </label>
        {map && <span className="note">{pick(`${map.xdim} × ${map.ydim} = ${map.nodes} ノード、${map.n_clusters} メタクラスタ、${map.channels.length} 項目、入力 = ${map.scaled ? "変換とスケーリング(高度な解析)" : "表示の値"}`,
          `${map.xdim} × ${map.ydim} = ${map.nodes} nodes, ${map.n_clusters} metaclusters, ${map.channels.length} parameters, input = ${map.scaled ? "transformed and scaled (advanced analysis)" : "display values"}`)}</span>}
      </div>
      {map && <div className="note">{pick("使う項目: ", "Parameters: ")}{map.channels.join(", ")}</div>}
      {map?.blocked && <div className="wiz-msg warn">{map.blocked}</div>}
      {map && !map.blocked && (
        <>
          <div className="unmix-row">
            <span className="label">{pick(`当てはめるサンプル(${chosen.length} / ${others.length})`, `Samples to assign (${chosen.length} / ${others.length})`)}</span>
            <button type="button" className="plain" disabled={busy} onClick={() => setOn(Object.fromEntries(others.filter((s) => !lacks(s.id)).map((s) => [s.id, true])))}>{pick("使えるものをすべて選ぶ", "Select all that fit")}</button>
            <button type="button" className="plain" disabled={busy} onClick={() => setOn({})}>{pick("すべて外す", "Clear all")}</button>
          </div>
          <div className="adv-chans map-samples" role="group" aria-label={pick("当てはめるサンプル", "Samples to assign")}>
            {others.map((s) => { const why = lacks(s.id); return (
              <label key={s.id} className="check" title={why ?? `${s.n_events.toLocaleString()} ${pick("イベント", "events")}`}>
                <input type="checkbox" disabled={busy || !!why} checked={!!on[s.id] && !why} onChange={(e) => setOn((p) => ({ ...p, [s.id]: e.target.checked }))} />
                <span className={why ? "muted" : ""}>{s.name}{why ? ` ― ${why}` : ""}</span>
              </label>
            ); })}
            {!others.length && <span className="note">{pick("ほかのサンプルがありません。", "There are no other samples.")}</span>}
          </div>
          <div className="unmix-row">
            <button type="button" className="plain" disabled={busy || !chosen.length} onClick={() => void run()}>{pick(`${chosen.length} サンプルに当てはめる`, `Assign ${chosen.length} sample${chosen.length === 1 ? "" : "s"}`)}</button>
            {map.population && <span className="note">{pick(`各サンプルの集団「${map.population}」の細胞だけを割り当てます(集団の外は 0)。`, `Only the cells of the population "${map.population}" of each sample are assigned (0 outside it).`)}</span>}
          </div>
        </>
      )}
      {error && <div className="modal-error">{error}</div>}
      {rows && (
        <div className="table-wrap">
          <table className="grid-table">
            <thead><tr><th>{pick("サンプル", "Sample")}</th><th>{pick("割り当てた細胞", "Cells assigned")}</th><th>{pick("遠い細胞", "Far cells")}</th><th>%</th></tr></thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.sample_id}>
                  <td>{r.sample}</td>
                  {r.skipped ? <td colSpan={3} className="muted">{pick("飛ばしました: ", "Skipped: ")}{r.skipped}</td>
                    : <><td className="num">{r.n!.toLocaleString()}</td><td className="num">{r.far!.toLocaleString()}</td><td className="num">{r.far_pct!.toFixed(1)}</td></>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
