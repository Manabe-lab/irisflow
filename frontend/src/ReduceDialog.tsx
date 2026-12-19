import { useEffect, useMemo, useState } from "react";
import { json } from "./api";
import { isMarker, label, PARAM, Progress, type Methods } from "./Advanced";
import { Help } from "./Help";
import type { AppState, Sample } from "./types";
import { lbl, pick } from "./i18n";

/** FlowJo-style entry to dimensionality reduction and clustering: the method is chosen first (from the menu or
 *  the population's right-click menu), then this window asks for the parameters to use and the settings of that
 *  one method, and the computation runs on the chosen population. The computation itself is the same as in the
 *  high-dimensional analysis screen ("computed on display values"). */
export type ReduceMethod = "umap" | "tsne" | "optsne" | "pacmap" | "flowsom" | "leiden" | "phenograph";
export const REDUCE_METHODS: [ReduceMethod, string][] = [["umap", "UMAP"], ["tsne", "t-SNE"], ["optsne", "opt-SNE"], ["pacmap", "PaCMAP"], ["flowsom", "FlowSOM"], ["leiden", "Leiden"], ["phenograph", "PhenoGraph"]];
const ABOUT: Record<ReduceMethod, [string, string]> = {
  umap: ["umap-learn(McInnes 2018)。似た細胞が近くに来るように 2 次元の地図を作り、UMAP_1 / UMAP_2 の 2 つのパラメータを追加します。", "umap-learn (McInnes 2018). Makes a two-dimensional map on which similar cells lie close together, and adds the two parameters UMAP_1 / UMAP_2."],
  tsne: ["openTSNE。2 次元の地図を作り、tSNE_1 / tSNE_2 の 2 つのパラメータを追加します。学習率は openTSNE の自動設定(イベント数 ÷ exaggeration。最初の 250 回は ÷ 12、その後はイベント数そのまま。Belkina 2019 の考え方)。FlowJo の opt-SNE と同じ実装ではないので、地図の形は一致しません。", "openTSNE. Makes a two-dimensional map and adds the two parameters tSNE_1 / tSNE_2. The learning rate is openTSNE's automatic setting (number of events ÷ exaggeration: ÷ 12 for the first 250 iterations, the number of events afterwards; after Belkina 2019). It is not the same implementation as FlowJo's opt-SNE, so the maps will not look identical."],
  optsne: ["opt-SNE(Belkina 2019、著者のプログラム Multicore-opt-SNE)。t-SNE の学習率をイベント数に合わせ(イベント数 ÷ 12)、early exaggeration の終わりと計算の終わりを、KL ダイバージェンスの変化を見て自動で決めます。optSNE_1 / optSNE_2 の 2 つのパラメータを追加します。反復回数は上限です(その前に自動で止まります)。途中の進み具合は表示されません。", "opt-SNE (Belkina 2019, the authors' program Multicore-opt-SNE). Sets the learning rate of t-SNE from the number of events (events ÷ 12) and finds the end of the early exaggeration and of the run from the change of the KL divergence. Adds the two parameters optSNE_1 / optSNE_2. The number of iterations is an upper limit (the run stops by itself before it). No progress is shown while it runs."],
  pacmap: ["PaCMAP(Wang 2021、著者のパッケージ pacmap)。2 次元の地図を作り、PaCMAP_1 / PaCMAP_2 の 2 つのパラメータを追加します。近くの点・中くらいの距離の点・遠くの点の 3 種類の対を使い、局所の構造と全体の配置の両方を保つことをねらった方法です。設定はパッケージの既定値です。", "PaCMAP (Wang 2021, the authors' package pacmap). Makes a two-dimensional map and adds the two parameters PaCMAP_1 / PaCMAP_2. It uses three kinds of pairs (near, mid-near and far points), aiming to keep both the local structure and the overall arrangement. The settings are the package's defaults."],
  flowsom: ["FlowSOM(Van Gassen 2015、Python 版)。自己組織化マップで細胞を分け、クラスタ番号のパラメータ FlowSOM を追加します。", "FlowSOM (Van Gassen 2015, Python version). Clusters the cells with a self-organising map and adds the cluster number as the parameter FlowSOM."],
  leiden: ["Leiden(Traag 2019)。近傍グラフから細胞を分け、クラスタ番号のパラメータ Leiden を追加します。scanpy の設定のまま(sc.pp.neighbors → sc.tl.leiden、PCA なし)。resolution を上げるとクラスタが細かくなります。PhenoGraph と同じ系統の方法で、ずっと速く終わります。", "Leiden (Traag 2019). Clusters the cells on a neighbour graph and adds the cluster number as the parameter Leiden. Scanpy's settings as they are (sc.pp.neighbors → sc.tl.leiden, no PCA). A higher resolution gives finer clusters. The same family of methods as PhenoGraph, and much faster."],
  phenograph: ["PhenoGraph(Levine 2015)。近傍グラフから細胞を分け、クラスタ番号のパラメータ PhenoGraph を追加します。時間がかかります(目安: 5 万イベントで約 1 分、イベント数にほぼ比例)。急ぐときは Leiden を使ってください。", "PhenoGraph (Levine 2015). Clusters the cells on a neighbour graph and adds the cluster number as the parameter PhenoGraph. It is slow (roughly 1 minute for 50,000 events, growing about in proportion to the number of events); use Leiden when speed matters."],
};
type Result = AppState & { path: string; parameters: string[]; n_clusters: number | null; n_events: number; auto_k?: { k: number; version: string } | null };

export function ReduceDialog({ sample, gateId, method, onState, onDone, onClose }: {
  sample: Sample; gateId: string | null; method: ReduceMethod;
  onState(s: AppState): void; onDone(r: { parameters: string[]; n_clusters: number | null; n_events: number; path: string; auto_k?: { k: number; version: string } | null }): void; onClose(): void;
}) {
  const name = REDUCE_METHODS.find(([k]) => k === method)![1];
  const gate = sample.gates.find((g) => g.id === gateId) ?? null;
  const n = gate ? gate.count : sample.n_events;
  // The parameters offered here are the ordinary ones of a flow experiment: compensated (or unmixed) fluorescence, and
  // the scatter parameters, which start unchecked. Raw spectral detectors, pulse shapes, imaging features, time and
  // the parameters added by an analysis are left to the high-dimensional analysis screen, where each parameter's
  // transform and scaling can be chosen.
  // Parameters that cannot be computed for this population are not offered, only named (null = not known yet).
  const [unusable, setUnusable] = useState<{ channel: string; n: number; of: number; log: boolean }[] | null>(null);
  useEffect(() => {
    setUnusable(null);
    json<{ unusable: { channel: string; n: number; of: number; log: boolean }[] }>(`/api/samples/${sample.id}/unusable${gateId ? `?pop=${encodeURIComponent(gateId)}` : ""}`)
      .then((r) => setUnusable(r.unusable)).catch(() => setUnusable([]));  // the server checks again when it computes
  }, [sample.id, gateId]);
  // The values unmixed again in the application are the same dyes as the instrument's: one set is offered at a time.
  const all = useMemo(() => sample.channels.filter((c) => isMarker(sample, c.name)), [sample]);
  const setOf = (c: { name: string; kind: string }) => (c.kind === "fluoro_ols" ? / \(([^()]+)\)$/.exec(c.name)?.[1] ?? "OLS" : "");
  const sets = useMemo(() => [...new Set(all.map(setOf))], [all]);
  const [picked, setPicked] = useState<string | null>(null);
  const shown = picked !== null && sets.includes(picked) ? picked : sets.includes("") ? "" : sets.includes("OLS") ? "OLS" : sets[0] ?? "";
  const out = useMemo(() => new Set((unusable ?? []).map((u) => u.channel)), [unusable]);
  const fluors = useMemo(() => all.filter((c) => setOf(c) === shown && !out.has(c.name)).map((c) => c.name), [all, shown, out]);
  const scatters = useMemo(() => sample.channels.filter((c) => c.kind === "scatter" && !out.has(c.name)).map((c) => c.name), [sample, out]);
  const markers = useMemo(() => [...fluors, ...scatters], [fluors, scatters]);
  const left = (unusable ?? []).filter((u) => all.some((c) => c.name === u.channel && setOf(c) === shown) || sample.channels.some((c) => c.name === u.channel && c.kind === "scatter"));
  const setName = (k: string) => (k ? pick(`アプリで計算し直した値 (${k})`, `Unmixed again in the application (${k})`) : sample.spectral ? pick("装置で unmix 済みの値", "Unmixed by the instrument") : pick("補正後の値", "Compensated"));
  const on = (c: string) => chans[c] ?? fluors.includes(c);
  const [chans, setChans] = useState<Record<string, boolean>>({});
  const [params, setParams] = useState<Record<string, string>>({});
  const [seed, setSeed] = useState("0");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // FlowSOM: the number of clusters chosen by the R FlowSOM package (only where R has it: the server version)
  const [flowsomR, setFlowsomR] = useState(false);
  const [autoK, setAutoK] = useState(true);  // the default where R can do it (user's decision 2026-12-09)
  const [maxK, setMaxK] = useState("30");
  useEffect(() => {
    if (method !== "flowsom") return;
    json<{ r: { packages: Record<string, string | null> } }>("/api/capabilities").then((c) => setFlowsomR(!!c.r.packages.FlowSOM)).catch(() => setFlowsomR(false));
  }, [method]);
  const auto = method === "flowsom" && autoK && flowsomR;
  useEffect(() => {
    json<Methods>("/api/derive/methods").then((m) => setParams(Object.fromEntries(Object.entries(m[method]?.params ?? {}).map(([k, v]) => [k, String(v)])))).catch((e) => setError(String(e)));
  }, [method]);
  const selected = markers.filter(on);
  const setAll = (on: boolean) => setChans(Object.fromEntries(markers.map((c) => [c, on])));
  const slow = n > (method === "flowsom" ? 2_000_000 : method === "umap" || method === "pacmap" || method === "leiden" ? 100_000 : 50_000);
  const bad = Object.values(params).some((v) => v.trim() === "" || !Number.isFinite(Number(v)));
  const run = async () => {
    setBusy(true); setError(null);
    try {
      const r = await json<Result>("/api/derive/run", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
        sample_id: sample.id, method, channels: selected, gate_id: gate?.id ?? null, seed: Number(seed) || 0,
        params: Object.fromEntries(Object.entries(params).map(([k, v]) => [k, Number(v)])),
        auto_k: auto ? Number(maxK) || 30 : 0,
      }) });
      onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
      onDone(r);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  };

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="modal reduce-dialog" role="dialog" aria-label={name}>
        <div className="modal-head">{name}: {sample.name}</div>
        <div className="reduce-body">
          <div className="reduce-target">
            <span className="muted">{pick("対象の集団", "Population")}</span> <strong>{gate ? gate.name : pick("すべてのイベント", "All events")}</strong>
            <span className="num"> · {n.toLocaleString()} {pick("イベント", "events")}</span>
          </div>
          <div className="reduce-row">
            {Object.keys(params).map((k) => (
              <label key={k} className="check"><span>{lbl(PARAM[k] ?? k)}</span><input aria-label={lbl(PARAM[k] ?? k)} className="num" disabled={busy || (k === "n_clusters" && auto)} value={params[k]} onChange={(e) => setParams((p) => ({ ...p, [k]: e.target.value }))} /></label>
            ))}
            {method === "flowsom" && flowsomR && (
              <>
                <label className="check" title={pick("R の FlowSOM と同じ方法です。SOM の格子点を 2 から上限までの各クラスタ数でコンセンサスクラスタリングし、クラスタ内平方和の折れ線の曲がり角を選びます。少なめに出やすく、条件で変わるので目安として使い、細かく見たいときは 20〜30 を手で指定して後でまとめてください",
                  "The same method as R's FlowSOM: the SOM nodes are consensus-clustered for each number of clusters from 2 up to the maximum, and the elbow of the within-cluster sum of squares curve is chosen. It tends to give too few clusters and changes with the conditions, so use it as a guide; for a finer view, set 20–30 by hand and merge clusters afterwards")}>
                  <input type="checkbox" disabled={busy} checked={autoK} onChange={(e) => setAutoK(e.target.checked)} /><span>{pick("クラスタ数を自動で決める(R、目安)", "Choose the number of clusters automatically (R, a guide)")}</span>
                </label>
                {autoK && <label className="check"><span>{pick("上限", "Maximum")}</span><input aria-label={pick("クラスタ数の上限", "Maximum number of clusters")} className="num" disabled={busy} value={maxK} onChange={(e) => setMaxK(e.target.value)} /></label>}
              </>
            )}
            <label className="check" title={pick("同じ値なら、同じデータで同じ結果になります", "The same value gives the same result on the same data")}><span>{pick("乱数の種", "Random seed")}</span><input aria-label={pick("乱数の種", "Random seed")} className="num" disabled={busy} value={seed} onChange={(e) => setSeed(e.target.value)} /></label>
          </div>
          <div className="reduce-row">
            <span className="label">{pick(`使うパラメータ(${selected.length} / ${markers.length})`, `Parameters to use (${selected.length} / ${markers.length})`)}</span>
            <button type="button" className="plain" disabled={busy} onClick={() => setAll(true)}>{pick("すべて選ぶ", "Select all")}</button>
            <button type="button" className="plain" disabled={busy} onClick={() => setAll(false)}>{pick("すべて外す", "Clear all")}</button>
          </div>
          {sets.length > 1 && (
            <div className="reduce-row">
              <label>{pick("蛍光の値", "Fluorescence values")}{" "}
                <select value={shown} disabled={busy} onChange={(ev) => setPicked(ev.target.value)}>{sets.map((k) => <option key={k} value={k}>{setName(k)}</option>)}</select></label>
            </div>
          )}
          {([[sets.length > 1 || sample.spectral ? pick("蛍光", "Fluorescence") : pick("蛍光(補正後)", "Fluorescence (compensated)"), fluors], [pick("散乱光", "Scatter"), scatters]] as [string, string[]][]).filter(([, cs]) => cs.length > 0).map(([title, cs]) => (
            <div key={title} className="reduce-group">
              <div className="muted">{title}</div>
              <div className="adv-chans" role="group" aria-label={title}>
                {cs.map((c) => (
                  <label key={c} className="check"><input type="checkbox" disabled={busy} checked={on(c)} onChange={(e) => setChans((p) => ({ ...p, [c]: e.target.checked }))} /><span>{label(sample, c)}</span></label>
                ))}
              </div>
            </div>
          ))}
          {left.length > 0 && (
            <div className="note reduce-left">
              {pick("計算に使えないので出していない項目: ", "Not offered because they cannot be computed: ")}
              {left.map((u) => `${label(sample, u.channel)}${u.log ? pick(`(log の軸で 0 以下の値が ${u.n.toLocaleString()} / ${u.of.toLocaleString()} 個)`, ` (log axis, ${u.n.toLocaleString()} of ${u.of.toLocaleString()} values are 0 or less)`) : pick(`(数値でない値が ${u.n.toLocaleString()} 個)`, ` (${u.n.toLocaleString()} values are not numbers)`)}`).join(pick("、", ", "))}
              {left.some((u) => u.log) && pick("。プロットの軸の「T」で Biex に変えると使えます。", ". They can be used after changing the axis to Biex with \"T\" at the plot axis.")}
            </div>
          )}
          {unusable && !markers.length && <span className="note">{pick("蛍光や散乱光のパラメータがありません。", "There are no fluorescence or scatter parameters.")}</span>}
          {slow && !busy && <div className="wiz-msg warn">{pick(`この集団は ${n.toLocaleString()} イベントあります。${name} は時間がかかるので、「解析」→「高度な解析」の手順 1 で間引いてから計算することを勧めます。`,
            `This population has ${n.toLocaleString()} events. ${name} will take a long time; downsampling first (step 1 of Analysis → Advanced analysis) is recommended.`)}</div>}
          {busy && <Progress text={pick(`${name} を計算しています…`, `Computing ${name}…`)} />}
          <Help>{pick(<>
            {ABOUT[method][0]}
            {" "}入力は、どの項目も「いまの軸に表示している値」です(蛍光は補正後の値を Biex などの変換に通したもの、散乱光は既定では線形のまま)。項目ごとの標準化はしないので、軸の上で広がりの大きい項目ほど結果に効きます。散乱光は既定で外してあり、入れると細胞の大きさや粒度でも分かれます。ゲートに使った生死判定の色素などは外してください。
            {" "}項目ごとに変換やスケーリングを選ぶとき、スペクトルの生の検出器やイメージングの項目を使うときは、「解析」→「高度な解析」を使ってください。
            {gate && <>{" "}計算するのはこの集団のイベントだけです。集団の外のイベントは、新しいパラメータの値が 0 になります({method === "umap" || method === "tsne" || method === "optsne" || method === "pacmap" ? "地図では軸の端に並びます" : "0 = 対象外"})。</>}
            {" "}元の FCS は書き換えず、パラメータを足した写しに切り替えます。同じ方法をもう一度計算すると、前の結果を置き換えます。
          </>, <>
            {ABOUT[method][1]}
            {" "}The input of every parameter is the value as shown on its axis now (fluorescence: compensated and passed through Biex or another transform; scatter: linear by default). The parameters are not standardised, so those spread more widely on their axes weigh more. Scatter is unchecked by default; with it, the cells also separate by size and granularity. Leave out dyes already used for gating, such as a viability dye.
            {" "}To choose a transform or scaling per parameter, or to use raw spectral detectors or imaging features, use Analysis → Advanced analysis.
            {gate && <>{" "}Only the events of this population are used. Events outside it get the value 0 in the new parameters ({method === "umap" || method === "tsne" || method === "optsne" || method === "pacmap" ? "they line up at the edge of the map" : "0 = not included"}).</>}
            {" "}The original FCS file is not modified; the sample switches to a copy with the added parameters. Computing the same method again replaces the earlier result.
          </>)}</Help>
          {error && <div className="modal-error">{error}</div>}
        </div>
        <div className="modal-foot">
          <button type="button" disabled={busy} onClick={onClose}>{pick("閉じる", "Close")}</button>
          <button type="button" className="primary" disabled={busy || !unusable || !selected.length || bad || !Object.keys(params).length} onClick={() => void run()}>{pick("計算", "Calculate")}</button>
        </div>
      </div>
    </div>
  );
}
