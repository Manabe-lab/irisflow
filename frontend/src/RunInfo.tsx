// The conditions of one analysis result (a row below a population in the tree), spelled out, and keeping the result
// under a name of its own so that the next run of the same method does not replace it.
import { useState } from "react";
import { json } from "./api";
import { lbl, pick } from "./i18n";
import { PARAM, label } from "./Advanced";
import type { AppState, Sample } from "./types";

export interface RunNote {
  method: string; gate_id: string | null; population: string | null; parameters: string[]; n: number; k: number | null;
  applied?: boolean; created?: string; label?: string; kept?: boolean; channels?: string[]; settings?: Record<string, number>;
  seed?: number | null; versions?: Record<string, string>; auto_k?: boolean; map_from?: string;
  map?: string[];  // a clustering result: the two axes of the map it is tied to (opens with the result and its cluster populations)
  loose?: boolean;  // made up by the tree for cluster populations whose result has no record (a file from elsewhere, an older version): only the parameter is known
  prep?: { rows: { name: string; transform?: string | null; cofactor?: number | null }[]; scale?: string | null; clip?: number | null; block?: boolean; pca?: number | null; harmony?: string | null };
}
export const RUN_NAME: Record<string, string> = { umap: "UMAP", tsne: "t-SNE", optsne: "opt-SNE", pacmap: "PaCMAP", embedsom: "EmbedSOM", flowsom: "FlowSOM", phenograph: "PhenoGraph", leiden: "Leiden", flowmeans: "flowMeans", spade: "SPADE" };
const LIB_NOTE: Record<string, [string, string]> = {
  umap: ["umap-learn の UMAP(距離はユークリッド)", "UMAP of umap-learn (Euclidean distance)"],
  tsne: ["openTSNE の t-SNE", "t-SNE of openTSNE"],
  optsne: ["著者の Multicore-opt-SNE(Barnes-Hut、theta 0.5、学習率 = イベント数 ÷ 12、終わりは自動)", "The authors' Multicore-opt-SNE (Barnes-Hut, theta 0.5, learning rate = events ÷ 12, stops by itself)"],
  embedsom: ["R の EmbedSOM(同じ集団の FlowSOM が学習したマップの上に配置。設定はパッケージの既定値)", "EmbedSOM (R), placed on the map trained by the FlowSOM of the same population; the package's defaults"],
  pacmap: ["pacmap の PaCMAP(距離はユークリッド、近傍探索は faiss)", "PaCMAP of pacmap (Euclidean distance, neighbours found with faiss)"],
  flowsom: ["flowsom(自己組織化マップ → メタクラスタ)", "flowsom (self-organising map, then metaclusters)"],
  phenograph: ["PhenoGraph(k 近傍グラフ → Louvain)", "PhenoGraph (k-nearest-neighbour graph, then Louvain)"],
  leiden: ["scanpy の近傍グラフ → Leiden(PCA なし)", "scanpy's neighbour graph, then Leiden (no PCA)"],
  flowmeans: ["R の flowMeans", "flowMeans (R)"], spade: ["R の SPADE", "SPADE (R)"],
};
const SCALE: Record<string, [string, string]> = { robust_mad: ["ロバスト z スコア(中央値 / MAD)", "robust z-score (median / MAD)"], robust_iqr: ["ロバスト z スコア(中央値 / IQR)", "robust z-score (median / IQR)"], standard: ["z スコア(平均 / 標準偏差)", "z-score (mean / standard deviation)"] };

export function RunInfo({ sample, run, onState, onNotice, onClose }: { sample: Sample; run: RunNote; onState(s: AppState): void; onNotice(t: string): void; onClose(): void }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const method = RUN_NAME[run.method] ?? run.method;
  const title = run.label ? `${run.label}(${method})` : method;
  const send = async (what: "keep" | "drop") => {
    setBusy(true); setError(null);
    try {
      const r = await json<AppState>(`/api/samples/${sample.id}/runs/${what}`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ parameters: run.parameters, name }) });
      onState(r);
      onNotice(what === "keep" ? pick(`結果を「${name.trim()}」として残しました。${method} を計算し直しても、この結果は置き換わりません`, `Kept the result as "${name.trim()}". Computing ${method} again will not replace it`)
        : pick(`結果「${title}」を削除しました`, `Deleted the result "${title}"`));
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const row = (k: string, v: React.ReactNode) => <tr><th scope="row">{k}</th><td>{v}</td></tr>;
  const p = run.prep;
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="modal run-info" role="dialog" aria-label={pick("解析条件", "Analysis conditions")}>
        <div className="modal-head">{pick("解析条件", "Analysis conditions")}: {title}</div>
        <div className="modal-body">
          <table className="run-info-table">
            <tbody>
              {row(pick("方法", "Method"), <>{method}{LIB_NOTE[run.method] ? ` — ${pick(...LIB_NOTE[run.method])}` : ""}{run.applied ? pick(`(${run.map_from ?? "別のサンプル"} で学習したマップを当てはめた結果)`, ` (a map trained on ${run.map_from ?? "another sample"}, applied)`) : ""}</>)}
              {row(pick("サンプル", "Sample"), sample.name)}
              {row(pick("計算した細胞", "Cells used"), pick(`${run.population ?? "すべてのイベント"}(${run.n.toLocaleString()} イベント)`, `${run.population ?? "All events"} (${run.n.toLocaleString()} events)`))}
              {run.channels && row(pick(`使った項目(${run.channels.length})`, `Parameters used (${run.channels.length})`), run.channels.map((c) => label(sample, c)).join("、"))}
              {row(pick("入力の値", "Input values"), p
                ? <>{pick("高度な解析の準備: ", "Guided preparation: ")}{pick(...(SCALE[p.scale ?? ""] ?? [p.scale ?? "", p.scale ?? ""]))}{pick(`、クリップ ±${p.clip}`, `, clipped at ±${p.clip}`)}{p.block ? pick("、ブロックの重み付けあり", ", block weighting") : ""}
                    {p.pca ? pick(`、PCA ${p.pca} 成分`, `, PCA ${p.pca} components`) : pick("、PCA なし", ", no PCA")}{p.harmony ? pick(`、Harmony(${p.harmony})`, `, Harmony (${p.harmony})`) : ""}
                    <div className="run-info-rows">{p.rows.map((r) => `${r.name}: ${r.transform ?? ""}${r.cofactor != null ? ` (${pick("係数", "cofactor")} ${r.cofactor})` : ""}`).join(" / ")}</div></>
                : pick("プロットの表示の値(各項目の軸の変換をかけた 0〜1 の値。項目ごとのスケーリングなし、PCA なし)", "The display values of the plots (0 to 1 after each parameter's axis transform; no per-parameter scaling, no PCA)"))}
              {run.settings && row(pick("設定", "Settings"), Object.entries(run.settings).map(([k, v]) => `${lbl(PARAM[k] ?? k)} = ${v}`).join("、") + (run.auto_k ? pick("(クラスタ数は自動で選んだ値)", " (the number of clusters was chosen automatically)") : ""))}
              {run.k != null && row(pick("得られたクラスタ", "Clusters found"), String(run.k))}
              {run.map?.length === 2 && row(pick("対応させた地図", "Map it opens on"), run.map.join(" × "))}
              {run.seed != null && row(pick("乱数の種", "Seed"), String(run.seed))}
              {run.versions && Object.keys(run.versions).length > 0 && row(pick("ライブラリ", "Packages"), Object.entries(run.versions).map(([k, v]) => `${k} ${v}`).join("、"))}
              {row(pick("書いたパラメータ", "Parameters written"), run.parameters.join("、"))}
              {run.created && row(pick("計算した日時", "Computed"), run.created.replace("T", " "))}
            </tbody>
          </table>
          {!run.channels && <div className="note">{pick("この結果は、解析条件を記録するようになる前に計算したものです。条件を残すには計算し直してください。", "This result was computed before conditions were recorded. Compute it again to record them.")}</div>}
          {!run.kept && (
            <div className="run-info-keep">
              <div className="note">{pick(`${method} を計算し直すと、この結果は新しい結果で置き換わります。設定を変えて比べたいときは、先に名前を付けて残してください。`, `Computing ${method} again replaces this result. To compare settings, keep it under a name first.`)}</div>
              <label className="check"><span>{pick("名前", "Name")}</span>
                <input type="text" value={name} maxLength={40} placeholder={pick("例: UMAP_n30", "e.g. UMAP_n30")} onChange={(e) => setName(e.target.value)} /></label>
              <button type="button" disabled={busy || !name.trim()} onClick={() => void send("keep")}>{pick("この名前で残す", "Keep under this name")}</button>
            </div>
          )}
          {error && <div className="modal-error">{error}</div>}
        </div>
        <div className="modal-foot">
          <button type="button" className="danger" disabled={busy} onClick={() => { if (window.confirm(pick(`結果「${title}」を削除しますか?パラメータ ${run.parameters.join(", ")} がサンプルから消えます。元に戻せません。`, `Delete the result "${title}"? The parameters ${run.parameters.join(", ")} are removed from the sample. This cannot be undone.`))) void send("drop"); }}>{pick("この結果を削除", "Delete this result")}</button>
          <button type="button" disabled={busy} onClick={onClose}>{pick("閉じる", "Close")}</button>
        </div>
      </div>
    </div>
  );
}
