import { useEffect, useMemo, useRef, useState } from "react";
import { Guided, STEPS } from "./Guided";
import { Compare } from "./Compare";
import { MapApply } from "./MapApply";
import { exportH5ad } from "./h5ad";
import { Help } from "./Help";
import { offered as offeredParams, showAllParams } from "./params";
import { json } from "./api";
import { clusterNames } from "./palettes";
import { FEATURE_MAPS, FEATURE_ORDERS, featureColor, featureGradient, featureLook, featureOrder, onFeatureLook, setFeatureLook } from "./geometry";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

type Method = "umap" | "tsne" | "optsne" | "pacmap" | "flowsom" | "phenograph" | "leiden" | "flowmeans" | "spade" | "peacoqc" | "flowai";
interface Caps { r: { available: boolean; version: string | null; packages: Record<string, string | null> }; python: Record<string, boolean> }
export type Methods = Record<string, { outputs: string[]; params: Record<string, number> }>;
interface Row { cluster: number; n: number; pct: number; median: number[]; scaled: number[]; z: number[] }
interface Summary { cluster: string; channels: string[]; rows: Row[]; row_order: number[]; col_order: number[]; sources: { id: number; name: string; population: string; n: number }[];
  tree?: { edges: number[][]; xy: number[][] } | null } // SPADE: the tree of the clusters and a place for each
interface Dist { channel: string; grid: number[]; rows: { cluster: number; n: number; q1: number; median: number; q3: number; lo: number; hi: number; density: number[] | null }[] }

type Cofactors = Record<string, { value: number; source: string }>;
interface MemResult { cluster: string; channels: string[]; clusters: number[]; cofactors: number[]; version: string; scores: number[][] }
const COF_LOW = 5, COF_HIGH = 5000; // outside this range an estimate is flagged for a look (a working rule, not a published one)
const memColor = (v: number) => (v >= 0 ? `rgba(213, 94, 0, ${(Math.min(v, 10) / 10 * 0.8).toFixed(3)})` : `rgba(0, 114, 178, ${(Math.min(-v, 10) / 10 * 0.8).toFixed(3)})`);
const put = <T,>(url: string, data: unknown) => json<T>(url, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const post = <T,>(url: string, data: unknown) => json<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const METHOD: Record<Method, string> = { umap: "UMAP(次元圧縮)", tsne: "t-SNE(次元圧縮)", optsne: "opt-SNE(次元圧縮)", pacmap: "PaCMAP(次元圧縮)", flowsom: "FlowSOM(クラスタリング)", phenograph: "PhenoGraph(クラスタリング)", leiden: "Leiden(クラスタリング)", flowmeans: "flowMeans(クラスタリング、R)", spade: "SPADE(クラスタリング、R)", peacoqc: "PeacoQC(取得の品質チェック、R)", flowai: "flowAI(取得の品質チェック、R)" };
const R_PACKAGE: Partial<Record<Method, string>> = { peacoqc: "PeacoQC", flowai: "flowAI" };  // quality checks, run by /api/derive/qc
const R_NEEDS: Partial<Record<Method, string>> = { ...R_PACKAGE, flowmeans: "flowMeans", spade: "spade" };  // every method that needs an R package
export const PARAM: Record<string, string> = { n_neighbors: "近傍の数", min_dist: "最小距離", perplexity: "perplexity", end: "終了の定数(大きいほど長く計算)", MN_ratio: "中距離の対の比 (MN_ratio)", FP_ratio: "遠い対の比 (FP_ratio)", n_iter: "反復回数", n_clusters: "クラスタ数", downsample_pct: "間引いて残す割合(%)", xdim: "SOM の幅", ydim: "SOM の高さ", k: "近傍の数 k", resolution: "resolution" };
const PALETTE = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#B22222", "#2E8B57", "#8B6914",
  "#4169E1", "#FF7F50", "#6B8E23", "#C71585", "#708090", "#20B2AA", "#9932CC", "#CD853F", "#3CB371", "#DC143C"];
const color = (c: number) => (c <= 0 ? "#B0B6BD" : PALETTE[(c - 1) % PALETTE.length]);
const fmt = (v: number) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : v.toFixed(1));
const heat = (t: number) => `rgba(0, 114, 178, ${(0.06 + 0.8 * t).toFixed(3)})`;
// z-score colours as in SCALA's heat map (navy - white - firebrick3), symmetric around 0; t = z / max|z| in -1 .. 1
const NAVY = [0, 0, 128], FIRE = [205, 38, 38];
const heatZ = (t: number) => { const to = t < 0 ? NAVY : FIRE, a = Math.min(1, Math.abs(t)); return `rgb(${to.map((c) => Math.round(255 + (c - 255) * a)).join(",")})`; };
export const isMarker = (s: Sample, name: string) => {
  const c = s.channels.find((o) => o.name === name);
  return !!c && (c.kind === "fluoro" || c.kind === "fluoro_ols") && (s.compensation ? s.compensation.detectors.includes(name) || !!c.label : true) && !/-[HW]$/.test(name);
};
/** The markers checked at first: one value per fluorochrome. Values unmixed again in the application stand for the same
 *  dyes as the instrument's, so they are left unchecked; where a file has no others, only the OLS ones are checked. */
export const presetMarkers = (s: Sample, markers: string[]) => {
  const again = new Set(s.channels.filter((c) => c.kind === "fluoro_ols").map((c) => c.name));
  const own = markers.filter((n) => !again.has(n));
  if (own.length) return own;
  const ols = markers.filter((n) => n.endsWith(" (OLS)"));
  return ols.length ? ols : markers;
};
export const label = (s: Sample, name: string) => { const l = s.channels.find((c) => c.name === name)?.label; return l ? `${l} : ${name}` : name; };

/** Scatter of the plot subsample coloured by cluster number. */
function ClusterMap({ sid, pop, x, y, cluster, rev, focus }: { sid: string; pop: string; x: string; y: string; cluster: string; rev: number; focus: number | null }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const S = 420;
  useEffect(() => {
    let stale = false;
    fetch(`/api/samples/${sid}/cluster-points?x=${encodeURIComponent(x)}&y=${encodeURIComponent(y)}&cluster=${encodeURIComponent(cluster)}${pop}`)
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(r.statusText)))).then((buf) => {
        const ctx = ref.current?.getContext("2d");
        if (stale || !ctx) return;
        const p = new Float32Array(buf);
        ctx.clearRect(0, 0, S, S);
        for (const pass of focus === null ? [0] : [0, 1]) {
          for (let i = 0; i < p.length; i += 3) {
            const hit = focus === null || p[i + 2] === focus;
            if ((pass === 1) !== (focus !== null && hit)) continue;
            ctx.fillStyle = hit ? color(p[i + 2]) : "#D8DCE0";
            ctx.fillRect(p[i] * S - 1, (1 - p[i + 1]) * S - 1, 2, 2);
          }
        }
      }).catch(() => undefined);
    return () => { stale = true; };
  }, [sid, pop, x, y, cluster, rev, focus]);
  return <canvas ref={ref} className="adv-map" width={S} height={S} role="img" aria-label={lbl("クラスタで色分けした散布図")} />;
}

/** One small map per parameter, coloured by that parameter (like Seurat's FeaturePlot). */
function FeatureMaps({ sid, pop, x, y, channels, labelOf, rev }: { sid: string; pop: string; x: string; y: string; channels: string[]; labelOf(c: string): string; rev: number }) {
  const [data, setData] = useState<{ p: Float32Array; ranges: number[][]; channels: string[] } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [size, setSize] = useState(220);
  const [look, setLook] = useState(featureLook);
  useEffect(() => onFeatureLook(() => setLook(featureLook())), []);
  const key = channels.join("|");
  useEffect(() => {
    if (!channels.length) { setData(null); return; }
    let stale = false;
    fetch(`/api/samples/${sid}/feature-points?x=${encodeURIComponent(x)}&y=${encodeURIComponent(y)}&${channels.map((c) => `channel=${encodeURIComponent(c)}`).join("&")}${pop}`)
      .then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail);
        const ranges = JSON.parse(r.headers.get("X-Ranges") ?? "[]") as number[][];
        const p = new Float32Array(await r.arrayBuffer());
        if (!stale) { setData({ p, ranges, channels }); setErr(null); }
      }).catch((e) => { if (!stale) { setData(null); setErr(e instanceof Error ? e.message : String(e)); } });
    return () => { stale = true; };
  }, [sid, pop, x, y, key, rev]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!channels.length) return <div className="note">{pick("下の「表に使うパラメータ」で項目を選ぶと、項目ごとの地図が出ます。", "Choose parameters under \"Parameters for the table\" below to get one map per parameter.")}</div>;
  return (
    <>
      <div className="unmix-row">
        <label className="check"><span>{lbl("大きさ")}</span>
          <select aria-label={lbl("項目ごとの地図の大きさ")} value={size} onChange={(e) => setSize(Number(e.target.value))}><option value={160}>{lbl("小")}</option><option value={220}>{lbl("中")}</option><option value={320}>{lbl("大")}</option></select>
        </label>
        <select aria-label={lbl("色分けの配色")} title={pick("色分けの配色。プロットの「パラメータで色分け」と共通の設定です", "Colour scheme. The same setting as \"colour by parameter\" in the plots")} value={look.map} onChange={(e) => setFeatureLook({ map: e.target.value })}>
          {Object.entries(FEATURE_MAPS).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
        </select>
        <select aria-label={lbl("点を描く順番")} title={pick("点を描く順番。ランダム: 重なった場所の色が、そこにいる細胞の割合を表します。高い値を上に: 少数の陽性細胞が目立ちます(実際より多く見えます)。低い値を上に: その逆", "Order in which the points are drawn. Random: where points overlap, the colour reflects the proportions of the cells there. High values on top: a few positive cells stand out (they look more numerous than they are). Low values on top: the reverse")} value={look.order} onChange={(e) => setFeatureLook({ order: e.target.value })}>
          {FEATURE_ORDERS.map(([k, name]) => <option key={k} value={k}>{lblf("順番: {0}", lbl(name))}</option>)}
        </select>
        <span className="feat-ramp" aria-hidden="true" style={{ background: featureGradient(look.map) }} /><span className="note">{lbl("低い → 高い(各項目の 1〜99 パーセンタイル)")}</span>
      </div>
      {err && <div className="wiz-msg bad">{err}</div>}
      {data && (
        <div className="feat-grid">
          {data.channels.map((c, j) => <FeatureMap key={c} p={data.p} stride={2 + data.channels.length} col={2 + j} size={size} title={labelOf(c)} range={data.ranges[j]} />)}
        </div>
      )}
    </>
  );
}

function FeatureMap({ p, stride, col, size, title, range }: { p: Float32Array; stride: number; col: number; size: number; title: string; range: number[] }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [look, setLook] = useState(featureLook);
  useEffect(() => onFeatureLook(() => setLook(featureLook())), []);
  useEffect(() => {
    const ctx = ref.current?.getContext("2d");
    if (!ctx) return;
    const n = p.length / stride;
    ctx.clearRect(0, 0, size, size);
    const d = size >= 300 ? 2 : 1.5;
    const lut = Array.from({ length: 256 }, (_, i) => `rgb(${featureColor(look.map, i / 255).join(",")})`);
    // the order the dots are drawn in is the same setting as in the plots (random unless chosen)
    for (const i of featureOrder(n, (k) => p[k * stride + col], look.order)) {
      ctx.fillStyle = lut[Math.min(255, Math.max(0, Math.round(p[i * stride + col] * 255)))];
      ctx.fillRect(p[i * stride] * size - d / 2, (1 - p[i * stride + 1]) * size - d / 2, d, d);
    }
  }, [p, stride, col, size, look]);
  return (
    <figure title={pick(`${title}: 色の範囲 ${fmt(range[0])} 〜 ${fmt(range[1])}(補正後の線形値)`, `${title}: colour range ${fmt(range[0])} to ${fmt(range[1])} (compensated linear values)`)}>
      <figcaption>{title}</figcaption>
      <canvas ref={ref} width={size} height={size} role="img" aria-label={pick(`${title} で色分けした地図`, `Map coloured by ${title}`)} />
    </figure>
  );
}

/** All chosen parameters at once: one row per parameter, one violin per cluster (a stacked violin plot). */
function StackedViolins({ sid, pop, cluster, channels, order, chanOrder, labelOf, rev, onPick }: {
  sid: string; pop: string; cluster: string; channels: string[]; order: number[] | null; chanOrder: number[] | null; labelOf(c: string): string; rev: number; onPick(c: string): void;
}) {
  const [items, setItems] = useState<Dist[] | null>(null);
  const key = channels.join("|");
  useEffect(() => {
    if (!channels.length) { setItems(null); return; }
    let stale = false;
    json<{ items: Dist[] }>(`/api/samples/${sid}/distributions-all?cluster=${encodeURIComponent(cluster)}&${channels.map((c) => `channel=${encodeURIComponent(c)}`).join("&")}${pop}`)
      .then((r) => { if (!stale) setItems(r.items); }).catch(() => { if (!stale) setItems(null); });
    return () => { stale = true; };
  }, [sid, pop, cluster, key, rev]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!items?.length) return null;
  const n = items[0].rows.length;
  const cols = order && order.length === n ? order : items[0].rows.map((_, i) => i);
  const rowsIdx = chanOrder && chanOrder.length === items.length ? chanOrder : items.map((_, i) => i);
  const L = 150, w = Math.max(26, Math.min(46, 900 / n)), h = 46, T = 4, B = 20;
  const W = L + n * w + 6, H = T + items.length * h + B;
  return (
    <svg className="adv-stack" viewBox={`0 0 ${W} ${H}`} style={{ width: Math.min(W, 1200) }} role="img" aria-label={lbl("クラスタ別・項目別の分布")}>
      {rowsIdx.map((ri, r) => {
        const d = items[ri], top = T + r * h;
        // every row uses its own range: from the lowest to the highest whisker of the clusters
        const lo = Math.min(...d.rows.map((o) => o.lo)), hi = Math.max(...d.rows.map((o) => o.hi)), span = hi > lo ? hi - lo : 1;
        const y = (v: number) => top + h - 3 - (Math.min(1, Math.max(0, (v - lo) / span))) * (h - 7);
        return (
          <g key={d.channel}>
            <line x1={L} x2={W - 6} y1={top + h - 0.5} y2={top + h - 0.5} stroke="#E3E6EA" />
            <text x={L - 8} y={top + h / 2 + 4} fontSize={11} textAnchor="end" fill="#1F2328" style={{ cursor: "pointer" }} onClick={() => onPick(d.channel)}><title>{pick("クリックすると、この項目の詳しい分布を下に表示します", "Click to show the detailed distribution of this parameter below")}</title>{labelOf(d.channel)}</text>
            {cols.map((ci, k) => {
              const o = d.rows[ci], cx = L + k * w + w / 2, half = w / 2 - 2;
              if (!o.density) return <line key={o.cluster} x1={cx - 4} x2={cx + 4} y1={y(o.median)} y2={y(o.median)} stroke={color(o.cluster)} strokeWidth={2} />;
              const pts = o.density.map((v, i) => [v, d.grid[i]] as const).filter(([, g]) => g >= lo && g <= hi);
              if (pts.length < 2) return <line key={o.cluster} x1={cx - 4} x2={cx + 4} y1={y(o.median)} y2={y(o.median)} stroke={color(o.cluster)} strokeWidth={2} />;
              const path = [...pts.map(([v, g], i) => `${i ? "L" : "M"}${(cx + v * half).toFixed(1)},${y(g).toFixed(1)}`), ...[...pts].reverse().map(([v, g]) => `L${(cx - v * half).toFixed(1)},${y(g).toFixed(1)}`), "Z"].join("");
              return <g key={o.cluster}><path d={path} fill={color(o.cluster)} opacity={0.75} /><line x1={cx - 3} x2={cx + 3} y1={y(o.median)} y2={y(o.median)} stroke="#fff" strokeWidth={1.5} /></g>;
            })}
          </g>
        );
      })}
      {cols.map((ci, k) => <text key={ci} x={L + k * w + w / 2} y={H - 6} fontSize={10} textAnchor="middle" fill="#5B6570">{items[0].rows[ci].cluster}</text>)}
    </svg>
  );
}

/** Violin with a box (quartiles, 1.5 x IQR whiskers) per cluster, display scale. */
function Violins({ d }: { d: Dist }) {
  const w = 44, H = 200, W = Math.max(d.rows.length * w, 120), L = 6;
  const y = (v: number) => 6 + (1 - v) * (H - 26);
  return (
    <svg className="adv-violin" viewBox={`0 0 ${W + L} ${H}`} style={{ width: Math.min(W + L, 1000) }} role="img" aria-label={pick(`${d.channel} の分布`, `Distribution of ${d.channel}`)}>
      {d.rows.map((r, i) => {
        const cx = L + i * w + w / 2, half = w / 2 - 4;
        const path = r.density ? [...r.density.map((v, k) => `${k ? "L" : "M"}${(cx + v * half).toFixed(1)},${y(d.grid[k]).toFixed(1)}`),
          ...r.density.map((_, k, a) => { const j = a.length - 1 - k; return `L${(cx - a[j] * half).toFixed(1)},${y(d.grid[j]).toFixed(1)}`; }), "Z"].join("") : "";
        return (
          <g key={r.cluster}>
            {path && <path d={path} fill={color(r.cluster)} opacity={0.35} />}
            <line x1={cx} x2={cx} y1={y(r.hi)} y2={y(r.lo)} stroke={color(r.cluster)} strokeWidth={1} />
            <rect x={cx - 4} width={8} y={y(r.q3)} height={Math.max(1, y(r.q1) - y(r.q3))} fill={color(r.cluster)} />
            <line x1={cx - 5} x2={cx + 5} y1={y(r.median)} y2={y(r.median)} stroke="#fff" strokeWidth={1.5} />
            <text x={cx} y={H - 6} fontSize={10} textAnchor="middle" fill="#5B6570">{r.cluster}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** What a long computation is doing: stage, a bar (animated when the library cannot say how far it is) and the time so far. */
export function Progress({ text }: { text: string }) {
  const [p, setP] = useState<{ stage?: string; fraction?: number | null; elapsed?: number }>({});
  const [t0] = useState(() => Date.now());
  const [, tick] = useState(0);
  useEffect(() => {
    const id = window.setInterval(() => {
      tick((n) => n + 1);
      fetch("/api/progress").then((r) => (r.ok ? r.json() : {})).then(setP).catch(() => undefined);
    }, 700);
    return () => window.clearInterval(id);
  }, []);
  const sec = Math.round(p.elapsed ?? (Date.now() - t0) / 1000);
  const known = typeof p.fraction === "number";
  return (
    <div className="adv-busy" role="status">
      <div><strong>{text}</strong></div>
      <div>{p.stage ?? ""} <span className="muted num">· {pick(`${sec >= 60 ? `${Math.floor(sec / 60)} 分 ${sec % 60} 秒` : `${sec} 秒`}経過`, `${sec >= 60 ? `${Math.floor(sec / 60)} min ${sec % 60} s` : `${sec} s`} elapsed`)}{known ? ` · ${Math.round(100 * p.fraction!)}%` : ""}</span></div>
      <div className={`adv-bar${known ? "" : " unknown"}`} role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={known ? Math.round(100 * p.fraction!) : undefined}>
        <span style={known ? { width: `${100 * p.fraction!}%` } : undefined} />
      </div>
    </div>
  );
}

/** Concatenation, dimensionality reduction / clustering, and a look at the clusters. */
interface BatchEval {
  method: string; samples: number; files: number;
  evaluation: { emd_reduction?: number | null; mad_score?: number | null; version?: string; clusters?: number; batches?: string[]; events?: number; emd_comparisons?: number; error?: string } | null;
  testCv: { n_clus: number; cv: (number | null)[] }[] | null;
  nClus?: number;    // CytoNorm: the number of clusters chosen (0 = no clustering)
  cvOnly?: boolean;  // testCV alone, nothing was corrected
}

/** The result of the last batch correction in numbers: cyCombine's EMD reduction and MAD score (any method), and
 *  for CytoNorm the CV of the clusters over the training files (testCV). Nothing here is computed by this app. */
function BatchEvalBox({ e }: { e: BatchEval }) {
  const ev = e.evaluation;
  const num = (v: number | null | undefined) => (v === null || v === undefined ? "―" : v.toFixed(2));
  const limit = Math.sqrt(Math.max(e.files, 1));
  return (
    <div className="batch-eval" role="group" aria-label={lbl("補正の評価")}>
      <div className="label">{e.cvOnly ? <>{lbl("クラスタ分けの確認")}{pick(<>({e.method}。補正はしていません)</>, <> ({e.method}; nothing was corrected)</>)}</> : <>{lbl("補正の評価")}{pick(<>({e.method}、{e.samples} サンプル)</>, <> ({e.method}, {e.samples} samples)</>)}</>}</div>
      {!e.cvOnly && e.nClus === 0 && <div className="note">{pick("クラスタ分けなし(QuantileNorm.train / QuantileNorm.normalize、全イベントをまとめて分位点で合わせる)で補正しました。細胞の種類ごとに違うずれは補正されません。",
        "Corrected without clustering (QuantileNorm.train / QuantileNorm.normalize: the quantiles of all events together are aligned). Shifts that differ between cell types are not corrected.")}</div>}
      {ev && ev.error && <div className="note"><span className="warn">{pick("評価は計算できませんでした(補正後のサンプルは追加済みです): ", "The evaluation could not be computed (the corrected samples have been added): ")}{ev.error}</span></div>}
      {ev && !ev.error && (
        <>
          <table className="batch-eval-table">
            <tbody>
              <tr><th>{lbl("EMD の減少 (EMD reduction)")}</th><td className="num">{num(ev.emd_reduction)}</td>
                <td>{pick("バッチ間の分布の差が、補正でどれだけ減ったか。1 に近いほど差が消えた、0 は変化なし、負は差が広がった",
                  "How much the correction reduced the differences in distribution between batches. Closer to 1 = the differences were removed, 0 = no change, negative = the differences grew")}</td></tr>
              <tr><th>{lbl("MAD スコア (MAD score)")}</th><td className="num">{num(ev.mad_score)}</td>
                <td>{pick("クラスタ・バッチごとのばらつき(MAD)が、補正でどれだけ変わったか。0 に近いほど、元のばらつき(生物学的な差)を保っている",
                  "How much the correction changed the spread (MAD) within each cluster and batch. Closer to 0 = the original spread (biological differences) is preserved")}</td></tr>
            </tbody>
          </table>
          {pick(
            <div className="note">
              cyCombine {ev.version} の evaluate_emd / evaluate_mad(パッケージの既定: 区間の幅 0.1、補正前後とも EMD が 2 未満の組は除く)。{ev.batches?.length} バッチ・{ev.events?.toLocaleString("en-US")} イベント、
              補正後のデータの 8 × 8 の SOM({ev.clusters} 区画)ごとに、補正したパラメータ(arcsinh 変換後)をバッチの組で比べた {ev.emd_comparisons} 組。
              2 つは合わせて見ます: EMD の減少が大きくても MAD スコアが大きいなら、バッチの差と一緒に本来の差も消している疑いがあります。どの値なら十分かの決まった基準はありません(方法や設定どうしを同じデータで比べるための値です)。
            </div>,
            <div className="note">
              evaluate_emd / evaluate_mad of cyCombine {ev.version} (package defaults: bin width 0.1; pairs with an EMD below 2 both before and after correction are excluded). {ev.batches?.length} batches, {ev.events?.toLocaleString("en-US")} events;
              {" "}{ev.emd_comparisons} comparisons of the corrected parameters (after arcsinh transformation) between pairs of batches, within each node of an 8 × 8 SOM of the corrected data ({ev.clusters} nodes).
              {" "}Read the two together: a large EMD reduction with a large MAD score suggests that real differences were removed along with the batch differences. There is no established threshold for what value is good enough (the values are for comparing methods or settings on the same data).
            </div>)}
        </>
      )}
      {e.testCv && (
        <>
          <table className="batch-eval-table">
            <thead><tr><th>CytoNorm testCV</th><th>{lbl("クラスタ数")}</th><th>{lbl("CV の最大")}</th><th>{lbl("CV が 1.5 を超えたクラスタ")}</th><th>{lbl("2 を超えたクラスタ")}</th></tr></thead>
            <tbody>
              {e.testCv.map((t) => {
                const v = t.cv.filter((x): x is number => x !== null);
                return (
                  <tr key={t.n_clus}><th>{t.n_clus === (e.nClus ?? 10) ? (e.cvOnly ? lbl("(いま選んでいる設定)") : lbl("(補正に使った設定)")) : ""}</th><td className="num">{t.n_clus}</td><td className="num">{v.length ? Math.max(...v).toFixed(2) : "―"}</td>
                    <td className="num">{v.filter((x) => x > 1.5).length}</td><td className="num">{v.filter((x) => x > 2).length}</td></tr>
                );
              })}
            </tbody>
          </table>
          {pick(
            <div className="note">
              学習に使った {e.files} ファイルのあいだで、各クラスタの割合がどれだけばらつくか(CV = 標準偏差 / 平均)。CytoNorm は「最初のクラスタ分けはバッチの影響を受けない」ことを前提にしており、
              パッケージの説明は、CV が 1.5 や 2 を超えるクラスタがあるときは、クラスタ数を減らすかクラスタ分けを省くことを勧めています(上の「クラスタ数」で選べます。自動では変えません)。
              {limit < 2 && <span className="warn"> ファイルが {e.files} つのとき、CV は最大でも {limit.toFixed(2)}(1 つのファイルにしか無いクラスタの値)なので、{limit < 1.5 ? "1.5 も 2 も" : "2 は"}超えません。最大値に近いクラスタがあるかで見てください。</span>}
            </div>,
            <div className="note">
              How much the share of each cluster varies between the {e.files} files used for training (CV = standard deviation / mean). CytoNorm assumes that the initial clustering is not affected by batch;
              {" "}the package documentation recommends reducing the number of clusters or leaving out the clustering when some clusters have a CV above 1.5 or 2 (choose it with "Number of clusters" above; it is not changed automatically).
              {limit < 2 && <span className="warn"> With {e.files} files the CV can be at most {limit.toFixed(2)} (the value for a cluster present in one file only), so it cannot exceed {limit < 1.5 ? "either 1.5 or 2" : "2"}. Look for clusters close to this maximum instead.</span>}
            </div>)}
        </>
      )}
    </div>
  );
}

export function Advanced({ app, sample, start, onState, onNotice, onClose, onShow, onOpenPop }: {
  app: AppState; sample: Sample;
  start?: { cluster?: string; x?: string; y?: string };  // open on "7. Results" with this cluster parameter / these map axes (from a result node of the tree)
  onState(s: AppState): void; onNotice(t: string): void; onClose(): void;
  onShow(sampleId: string, x: string, y: string): void;  // close and show these two parameters in the plot
  onOpenPop(sampleId: string, gateId: string): void;  // close and open this population in the plot
}) {
  const [tab, setTab] = useState<"guide" | "run" | "view" | "batch" | "compare" | "map">(start ? "view" : "guide");
  const [step, setStep] = useState(0);
  // opened on a result (Analysis menu, a result row of the tree): the result views alone, as a tool of their own.
  // They need only a cluster parameter or a map, not the steps; the steps come back with one button.
  const [solo, setSolo] = useState(!!start);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [rev, setRev] = useState(0);
  // run / view
  const [sid, setSid] = useState(sample.id);
  const [method, setMethod] = useState<Method>("umap");
  const [methods, setMethods] = useState<Methods | null>(null);
  const [params, setParams] = useState<Record<string, string>>({});
  const [seed, setSeed] = useState("0");
  const [autoK, setAutoK] = useState(true);  // FlowSOM: the number of clusters is chosen automatically by default, where R can do it
  const [maxK, setMaxK] = useState("30");
  const [chans, setChans] = useState<Record<string, boolean>>({});
  const [cluster, setCluster] = useState(start?.cluster ?? "");
  const [mx, setMx] = useState(start?.x ?? ""); const [my, setMy] = useState(start?.y ?? "");
  const [vch, setVch] = useState("");
  const [treeCh, setTreeCh] = useState("");  // SPADE tree: the parameter whose median colours the nodes ("" = cluster colours)
  const [sum, setSum] = useState<Summary | null>(null);
  const [dist, setDist] = useState<Dist | null>(null);
  const [focus, setFocus] = useState<number | null>(null);
  const [picked, setPicked] = useState<number[]>([]);  // clusters ticked in the table, to make a population of
  const [cof, setCof] = useState<Cofactors>({});
  const [cofText, setCofText] = useState<Record<string, string>>({});
  const [memRes, setMemRes] = useState<MemResult | null>(null);
  const [cond, setCond] = useState<Record<number, "A" | "B" | "">>({});
  const [batchKey, setBatchKey] = useState("Batch");
  const [bmethod, setBmethod] = useState<"cycombine" | "cytonorm_aggregate" | "cytonorm" | "gaussnorm">("cycombine");
  const [gnPop, setGnPop] = useState("");
  const [gnLms, setGnLms] = useState(2);
  const [keepCond, setKeepCond] = useState(true);
  const [normMethod, setNormMethod] = useState<"scale" | "rank">("scale");
  const [bEval, setBEval] = useState<BatchEval | null>(null); // how the last batch correction did
  const [cnClus, setCnClus] = useState(10); // CytoNorm: FlowSOM metaclusters of the model (package default 10); 0 = no clustering
  const [defCof, setDefCof] = useState("");
  const [brole, setBrole] = useState<Record<string, "ref" | "target" | "">>({});
  const [heatMode, setHeatMode] = useState<"z" | "minmax">("z");
  const [reorder, setReorder] = useState(true);
  const takeCof = (c: Cofactors) => { setCof(c); setCofText(Object.fromEntries(Object.entries(c).map(([k, v]) => [k, String(Math.round(v.value * 10) / 10)]))); };
  useEffect(() => { json<{ cofactors: Cofactors }>("/api/derive/cofactors").then((r) => takeCof(r.cofactors)).catch(() => undefined); }, []);

  const [caps, setCaps] = useState<Caps | null>(null);
  useEffect(() => {
    json<Methods>("/api/derive/methods").then(setMethods).catch((e) => setError(String(e)));
    json<Caps>("/api/capabilities").then(setCaps).catch(() => undefined);
  }, []);
  // R is optional (server installs): its methods are listed only where the package is installed
  const offered = (Object.keys(METHOD) as Method[]).filter((m) => !R_NEEDS[m] || !!caps?.r.packages[R_NEEDS[m]!]);
  const target = app.samples.find((s) => s.id === sid) ?? sample;
  const added = useMemo(() => { try { return JSON.parse(target.keywords.CYTOWB_PARAMETERS ?? "[]") as string[]; } catch { return []; } }, [target]);
  const markers = useMemo(() => target.channels.map((c) => c.name).filter((n) => isMarker(target, n)), [target]);
  const preset = useMemo(() => new Set(presetMarkers(target, markers)), [target, markers]);
  const selected = markers.filter((n) => chans[n] ?? preset.has(n));
  // maps kept under a name of their own (see RunInfo) are coordinates too, not cluster numbers
  const keptMaps = useMemo(() => { try { return (JSON.parse(target.keywords.CYTOWB_RUNS ?? "[]") as { k: number | null; parameters: string[] }[]).filter((r) => !r.k).flatMap((r) => r.parameters); } catch { return []; } }, [target]);
  const clusterable = added.filter((n) => !/^(UMAP|tSNE|optSNE|PaCMAP|EmbedSOM)_\d$/.test(n) && !keptMaps.includes(n));
  const axes = offeredParams(target, showAllParams(), [mx, my]).map((c) => c.name);
  // a result computed on one population (from the plot side) is shown for that population: the other events hold 0, not a cluster
  const viewRun = useMemo(() => {
    try {
      const runs = JSON.parse(target.keywords.CYTOWB_RUNS ?? "[]") as { gate_id: string | null; population: string | null; parameters: string[] }[];
      const r = runs.find((o) => o.parameters.includes(cluster)) ?? (cluster ? undefined : runs.find((o) => o.parameters.includes(mx)));
      return r && r.gate_id && target.gates.some((g) => g.id === r.gate_id) ? r : null;
    } catch { return null; }
  }, [target, cluster, mx]);
  const popQ = viewRun ? `&pop=${encodeURIComponent(viewRun.gate_id!)}` : "";

  // defaults that follow the sample: cluster parameter, map axes, violin channel
  useEffect(() => {
    setCluster((c) => (clusterable.includes(c) ? c : clusterable.find((n) => n !== "SampleID") ?? clusterable[0] ?? ""));
    const emb = added.includes("UMAP_1") ? ["UMAP_1", "UMAP_2"] : added.includes("tSNE_1") ? ["tSNE_1", "tSNE_2"] : added.includes("optSNE_1") ? ["optSNE_1", "optSNE_2"] : added.includes("PaCMAP_1") ? ["PaCMAP_1", "PaCMAP_2"] : added.includes("EmbedSOM_1") ? ["EmbedSOM_1", "EmbedSOM_2"] : markers.slice(0, 2);
    setMx((v) => (axes.includes(v) ? v : emb[0] ?? "")); setMy((v) => (axes.includes(v) ? v : emb[1] ?? ""));
    setVch((v) => (markers.includes(v) ? v : markers[0] ?? ""));
  }, [target.id, added.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (methods) setParams(Object.fromEntries(Object.entries(methods[method]?.params ?? {}).map(([k, v]) => [k, String(v)]))); }, [method, methods]);

  useEffect(() => {
    if (tab !== "view" || !cluster || !selected.length) { setSum(null); return; }
    let stale = false;
    json<Summary>(`/api/samples/${target.id}/clusters?cluster=${encodeURIComponent(cluster)}&${selected.map((c) => `channel=${encodeURIComponent(c)}`).join("&")}${popQ}`)
      .then((r) => { if (!stale) { setSum(r); setError(null); } }).catch((e) => { if (!stale) { setSum(null); setError(e instanceof Error ? e.message : String(e)); } });
    return () => { stale = true; };
  }, [tab, target.id, cluster, popQ, selected.join("|"), rev]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (tab !== "view" || !cluster || !vch) { setDist(null); return; }
    let stale = false;
    json<Dist>(`/api/samples/${target.id}/distributions?cluster=${encodeURIComponent(cluster)}&channel=${encodeURIComponent(vch)}${popQ}`)
      .then((r) => { if (!stale) setDist(r); }).catch(() => { if (!stale) setDist(null); });
    return () => { stale = true; };
  }, [tab, target.id, cluster, popQ, vch, rev]);

  const guard = async (what: string, fn: () => Promise<void>) => {
    setBusy(what); setError(null);
    try { await fn(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(null);
  };
  const run = () => guard(pick(`${METHOD[method]} を計算しています…(イベント数によっては数分かかります)`, `Computing ${lbl(METHOD[method])}… (this can take several minutes, depending on the number of events)`), async () => {
    if (R_PACKAGE[method]) {
      const q = await post<AppState & { path: string; n_removed: number; removed_pct: number; version: string | null; package: string }>(`/api/derive/qc/${method}`, { sample_id: target.id, channels: selected });
      onState({ samples: q.samples, transforms: q.transforms, synced: q.synced, groups: q.groups });
      onNotice(pick(`${q.package} ${q.version ?? ""}: ${q.n_removed.toLocaleString()} イベント(${q.removed_pct.toFixed(1)}%)を除外と判定しました。パラメータ ${q.package}(1 = 残す)と集団「${q.package} good」を追加: ${q.path}`,
        `${q.package} ${q.version ?? ""}: ${q.n_removed.toLocaleString()} events (${q.removed_pct.toFixed(1)}%) were flagged for removal. Added the parameter ${q.package} (1 = keep) and the population "${q.package} good": ${q.path}`));
      setRev((v) => v + 1);
      return;
    }
    const r = await post<AppState & { path: string; parameters: string[]; n_clusters: number | null; auto_k: { k: number; version: string } | null }>("/api/derive/run", {
      sample_id: target.id, method, channels: selected, params: Object.fromEntries(Object.entries(params).map(([k, v]) => [k, Number(v)])), seed: Number(seed) || 0,
      auto_k: method === "flowsom" && autoK && caps?.r.packages.FlowSOM ? Number(maxK) || 30 : 0,
    });
    onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
    onNotice(pick(`${r.n_clusters ? "" : `プロットを ${r.parameters.join(" × ")} に切り替えました。`}パラメータ ${r.parameters.join(", ")} を追加しました(軸の選択肢の「その他」にあります)${r.n_clusters ? `(${r.n_clusters} クラスタ${r.auto_k ? `。R の FlowSOM ${r.auto_k.version} が上限 ${Number(maxK) || 30} の中から選んだ数で、目安です` : ""})` : ""}: ${r.path}`,
      `${r.n_clusters ? "" : `The plot now shows ${r.parameters.join(" × ")}. `}Added the parameters ${r.parameters.join(", ")} (under "Other" in the axis choices)${r.n_clusters ? ` (${r.n_clusters} clusters${r.auto_k ? `; a number chosen by FlowSOM ${r.auto_k.version} in R with a maximum of ${Number(maxK) || 30}, to be taken as a guide` : ""})` : ""}: ${r.path}`));
    setRev((v) => v + 1);
    if (r.n_clusters) { setCluster(r.parameters[0]); setTab("view"); } else { setMx(r.parameters[0]); setMy(r.parameters[1]); onShow(target.id, r.parameters[0], r.parameters[1]); }
  });
  const estimate = () => guard(pick("flowVS で cofactor を推定しています…(1 パラメータあたり 1 分ほどかかります)", "Estimating cofactors with flowVS… (about 1 minute per parameter)"), async () => {
    const r = await post<{ estimated: Record<string, number | null>; cofactors: Cofactors }>("/api/derive/cofactors/estimate", { sample_id: target.id, channels: selected });
    takeCof(r.cofactors);
    const failed = Object.entries(r.estimated).filter(([, v]) => v === null).map(([k]) => k);
    onNotice(failed.length ? pick(`flowVS: ${failed.join(", ")} は推定できませんでした。値を入力してください`, `flowVS: no estimate for ${failed.join(", ")}. Please enter a value`)
      : pick(`flowVS で ${selected.length} パラメータの cofactor を推定しました`, `Estimated the cofactors of ${selected.length} parameters with flowVS`));
  });
  const saveCof = async (ch: string) => {
    const v = Number(cofText[ch]);
    if (!(v > 0)) { setCofText((p) => ({ ...p, [ch]: cof[ch] ? String(cof[ch].value) : "" })); return; }
    if (cof[ch]?.value === v) return;
    try { takeCof((await put<{ cofactors: Cofactors }>("/api/derive/cofactors", { cofactors: { [ch]: v } })).cofactors); setMemRes(null); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const runMem = () => guard(pick("MEM を計算しています…", "Computing MEM…"), async () => {
    setMemRes(await post<MemResult>("/api/derive/mem", { sample_id: target.id, cluster, channels: selected }));
  });
  const runTrex = () => guard(pick("T-REX を計算しています…", "Computing T-REX…"), async () => {
    const idsOf = (w: "A" | "B") => Object.entries(cond).filter(([, v]) => v === w).map(([k]) => Number(k));
    const r = await post<AppState & { path: string; n_per_condition: number; n_ge95: number; n_le5: number; k: number }>("/api/derive/trex", { sample_id: target.id, x: mx, y: my, group_a: idsOf("A"), group_b: idsOf("B") });
    onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
    onNotice(pick(`T-REX(各条件 ${r.n_per_condition.toLocaleString()} イベント、k = ${r.k}): B が 95% 以上の領域 ${r.n_ge95.toLocaleString()}、A が 95% 以上の領域 ${r.n_le5.toLocaleString()} イベント。パラメータ TREX(0〜100 = 近傍のうち条件 B の割合、−1 = 対象外)を追加しました`,
      `T-REX (${r.n_per_condition.toLocaleString()} events per condition, k = ${r.k}): ${r.n_ge95.toLocaleString()} events in regions with ≥ 95% B, ${r.n_le5.toLocaleString()} events in regions with ≥ 95% A. Added the parameter TREX (0–100 = share of condition B among the neighbours, −1 = not included)`));
    setRev((v) => v + 1);
  });
  const batchKeys = [...new Set(["Batch", ...app.samples.flatMap((s) => Object.keys(s.keywords))])].filter((k) => !k.startsWith("CYTOWB_")).sort((x, y) => (x === "Batch" ? -1 : y === "Batch" ? 1 : x.localeCompare(y)));
  const bMethods = ([["cycombine", "cyCombine(対照サンプル不要)", "cyCombine"], ["cytonorm_aggregate", "CytoNorm 2.0(対照サンプルなし)", "CytoNorm"], ["cytonorm", "CytoNorm(各バッチに同じ対照サンプル)", "CytoNorm"], ["gaussnorm", "gaussNorm(サンプルごとのずれ。バッチ不要)", "flowStats"]] as const)
    .filter(([, , pkg]) => !!caps?.r.packages[pkg] && (pkg !== "cyCombine" || !!caps?.r.packages["data.table"]));
  const bm = bMethods.some(([k]) => k === bmethod) ? bmethod : bMethods[0]?.[0] ?? "cytonorm";
  const COND = "Condition";
  const setKw = async (s: Sample, key: string, value: string) => {
    const v = value.trim();
    if ((s.keywords[key] ?? "") === v) return;
    try { onState(await post<AppState>(`/api/samples/${s.id}/keywords`, { key, value: v || null })); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const bIds = (w: "ref" | "target") => app.samples.filter((s) => brole[s.id] === w).map((s) => s.id);
  const bUsed = app.samples.filter((s) => brole[s.id] && (bm === "cytonorm" || brole[s.id] === "target"));
  const bBatches = [...new Set(bUsed.map((s) => (s.keywords[batchKey] ?? "").trim()))];
  const bConds = [...new Set(bUsed.map((s) => (s.keywords[COND] ?? "").trim()))];
  const useCond = bm === "cycombine" && keepCond && bConds.length > 1 && !bConds.includes("");
  // every batch holds one condition only: batch and condition cannot be told apart
  const nested = bConds.length > 1 && !bConds.includes("") && bBatches.every((b) => new Set(bUsed.filter((s) => (s.keywords[batchKey] ?? "").trim() === b).map((s) => s.keywords[COND])).size === 1);
  const gn = bm === "gaussnorm";
  const bName = bm === "cycombine" ? "cyCombine" : gn ? "gaussNorm" : "CytoNorm";
  // gaussNorm: populations (by name) that every chosen sample has
  const gnPops = gn && bUsed.length ? [...new Set(bUsed[0].gates.map((g) => g.name))].filter((n) => bUsed.every((s) => s.gates.some((g) => g.name === n))) : [];
  const gnPopUse = gnPops.includes(gnPop) ? gnPop : "";
  const bReady = bUsed.length > 0 && selected.length > 0 && (gn ? bUsed.length >= 2 : bBatches.length >= 2 && !bBatches.includes("") && (bm !== "cytonorm" || bIds("ref").length > 0));
  const cn = bm === "cytonorm" || bm === "cytonorm_aggregate";
  // CytoNorm::testCV alone: look at the clustering before correcting (nothing is added)
  const runCv = () => guard(pick("CytoNorm の testCV を実行しています…", "Running CytoNorm's testCV…"), async () => {
    const r = await post<{ version: string; method: string; test_cv: BatchEval["testCv"]; training_files: number }>("/api/derive/batch/cv", {
      method: bm, references: bm === "cytonorm" ? bIds("ref") : [], targets: bm === "cytonorm" ? [...bIds("ref"), ...bIds("target")] : bIds("target"), batch_key: batchKey, channels: selected,
      cofactor: Number(defCof) > 0 ? Number(defCof) : null, clusters: cnClus });
    setBEval({ method: `${r.method} ${r.version}`, samples: 0, evaluation: null, testCv: r.test_cv, files: r.training_files, nClus: cnClus, cvOnly: true });
  });
  const runBatch = () => guard(pick(`${bName} で補正しています…(数分かかることがあります)`, `Correcting with ${bName}… (this can take several minutes)`), async () => {
    const targets = bm === "cytonorm" ? [...bIds("ref"), ...bIds("target")] : bIds("target");
    const r = await post<AppState & { files: { path: string }[]; version: string; batches: string[]; method: string; covar?: string | null; covar_ignored_nodes?: number; nodes?: number; cofactors: Record<string, number>; failed?: Record<string, string>; population?: string | null; evaluation?: BatchEval["evaluation"]; test_cv?: BatchEval["testCv"]; training_files?: number; n_clus?: number }>("/api/derive/batch", {
      method: bm, references: bm === "cytonorm" ? bIds("ref") : [], targets, batch_key: batchKey, channels: selected, population: gn && gnPopUse ? gnPopUse : null, max_lms: gnLms,
      cofactor: Number(defCof) > 0 ? Number(defCof) : null, condition_key: useCond ? COND : null, norm_method: normMethod, clusters: cnClus });
    onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
    const cofs = [...new Set(Object.values(r.cofactors))];
    setBEval(r.evaluation || r.test_cv ? { method: `${r.method} ${r.version}`, samples: r.files.length, evaluation: r.evaluation ?? null, testCv: r.test_cv ?? null, files: r.training_files ?? 0, nClus: r.n_clus } : null);
    if (r.method === "gaussNorm") {
      const files = r.files as { path: string; source: string; low_confidence: string[] }[];
      const low = files.filter((f) => f.low_confidence.length).map((f) => `${app.samples.find((o) => o.id === f.source)?.name ?? f.source}(${f.low_confidence.join(", ")})`);
      const failed = Object.keys(r.failed ?? {});
      onNotice(pick(`gaussNorm(flowStats ${r.version}): ${r.files.length} サンプル${r.population ? `の集団「${r.population}」` : ""}を正規化し、グループ「Normalized」に追加しました(元のサンプルはそのまま)。cofactor ${cofs.length === 1 ? cofs[0] : "は項目ごと"}`
        + (failed.length ? `。正規化できなかったパラメータ(どのサンプルにも山が ${gnLms} つ見つからず、元の値のまま。山が 1 つのデータなら「山の数の上限」を 1 にします): ${failed.join(", ")}` : "")
        + (low.length ? `。山が欠けていたか外れていたサンプル(結果を目で確かめてください): ${low.slice(0, 6).join(" / ")}${low.length > 6 ? ` ほか ${low.length - 6} 件` : ""}` : "")
        + "。発現量(MFI)の比較には使えません",
        `gaussNorm (flowStats ${r.version}): normalised ${r.population ? `the population "${r.population}" of ` : ""}${r.files.length} samples and added them to the group "Normalized" (the original samples are unchanged). Cofactor ${cofs.length === 1 ? cofs[0] : "per parameter"}`
        + (failed.length ? `. Parameters that could not be normalised (${gnLms} peaks were not found in any sample, so the values are unchanged; for data with one peak, set "Maximum number of peaks" to 1): ${failed.join(", ")}` : "")
        + (low.length ? `. Samples where a peak was missing or off (check the result by eye): ${low.slice(0, 6).join(" / ")}${low.length > 6 ? ` and ${low.length - 6} more` : ""}` : "")
        + ". Not suitable for comparing expression levels (MFI)"));
      return;
    }
    onNotice(pick(`${r.method} ${r.version}: ${r.batches.length} バッチ、${r.files.length} サンプルを補正し、グループ「Normalized」に追加しました(元のサンプルはそのまま)。cofactor ${cofs.length === 1 ? cofs[0] : "は項目ごと"}`
      + (r.method === "cyCombine" ? `、条件 ${r.covar ? `「${r.covar}」を保つ設定${r.covar_ignored_nodes ? `(${r.nodes} 区画のうち ${r.covar_ignored_nodes} 区画では、バッチと重なるため条件を使えませんでした)` : ""}` : "の指定なし"}` : "")
      + "。多次元解析の手順 1 で、補正後のサンプルを選んでください",
      `${r.method} ${r.version}: corrected ${r.files.length} samples in ${r.batches.length} batches and added them to the group "Normalized" (the original samples are unchanged). Cofactor ${cofs.length === 1 ? cofs[0] : "per parameter"}`
      + (r.method === "cyCombine" ? `; condition: ${r.covar ? `"${r.covar}" kept${r.covar_ignored_nodes ? ` (in ${r.covar_ignored_nodes} of ${r.nodes} nodes the condition could not be used because it overlaps with the batch)` : ""}` : "none given"}` : "")
      + ". Choose the corrected samples in step 1 of the high-dimensional analysis"));
  });
  const hRows = sum ? (reorder ? sum.row_order : sum.rows.map((_, i) => i)) : [];
  const hCols = sum ? (reorder ? sum.col_order : sum.channels.map((_, i) => i)) : [];
  const zMax = Math.max(1e-9, ...(sum?.rows.flatMap((r) => r.z.map(Math.abs)) ?? []));
  const short = (c: string) => target.channels.find((o) => o.name === c)?.label || c.replace(/-A$/, "");
  const slow = (method === "tsne" || method === "optsne" || method === "phenograph" || method === "flowmeans") && target.n_events > 200_000;

  const samplePick = (
    <label className="check"><span>{lbl("サンプル")}</span>
      <select aria-label={lbl("解析するサンプル")} value={target.id} onChange={(e) => setSid(e.target.value)}>
        {app.samples.map((s) => <option key={s.id} value={s.id}>{s.name}({s.n_events.toLocaleString()})</option>)}
      </select>
    </label>
  );
  const chanPick = (
    <div className="adv-chans" role="group" aria-label={lbl("使うパラメータ")}>
      {markers.map((n) => (
        <label key={n} className="check"><input type="checkbox" checked={chans[n] ?? preset.has(n)} onChange={(e) => setChans((p) => ({ ...p, [n]: e.target.checked }))} /><span>{label(target, n)}</span></label>
      ))}
      {!markers.length && <span className="note">{lbl("蛍光のパラメータがありません。")}</span>}
    </div>
  );

  const cofTable = (
    <div className="adv-cof">
      {selected.map((c) => {
        const v = Number(cofText[c]); const odd = cof[c] && (v < COF_LOW || v > COF_HIGH);
        return (
          <label key={c} className={`check${!cof[c] ? (tab === "batch" ? "" : " missing") : odd ? " odd" : ""}`} title={cof[c] ? (cof[c].source === "flowVS" ? lbl("flowVS の推定値") : lbl("手入力")) : lbl("未設定")}>
            <span>{short(c)}</span>
            <input aria-label={pick(`${c} の cofactor`, `Cofactor of ${c}`)} className="num" value={cofText[c] ?? ""} placeholder={tab === "batch" ? lbl("推奨値") : lbl("未設定")}
              onChange={(e) => setCofText((p) => ({ ...p, [c]: e.target.value }))} onBlur={() => void saveCof(c)} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} />
            <span className="muted">{cof[c] ? (cof[c].source === "flowVS" ? lbl("推定") : lbl("手入力")) : ""}{odd ? " ⚠" : ""}</span>
          </label>
        );
      })}
    </div>
  );

  // names of the clusters of the chosen cluster parameter (kept with the sample; see derive.set_cluster_names)
  const cnames = clusterNames(target, cluster);
  const nameCluster = (id: number, name: string) => {
    json<AppState>(`/api/samples/${target.id}/cluster-names`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ cluster, names: { [id]: name } }) })
      .then((r) => { setError(null); onState(r); }).catch((e) => setError(e instanceof Error ? e.message : String(e)));
  };
  return (
    <div className="adv-page" role="dialog" aria-label={lbl("多次元解析")}>
      <div className="adv-page-in">
        <div className="adv-head">
          <button type="button" className="adv-back" disabled={!!busy} onClick={onClose} title={pick("解析の画面を閉じて、プロットとゲートの画面に戻ります。計算した結果はサンプルに残ります", "Closes the analysis screen and returns to the plots and gates. The computed results stay in the samples")}>{lbl("← ゲーティングに戻る")}</button>
          <strong>{solo ? lbl("クラスタの結果") : lbl("多次元解析")}</strong>
          <span className="muted">{solo ? lbl("ヒートマップ・分布(violin)・件数・地図、クラスタの比較") : lbl("次元圧縮・クラスタリング・クラスタの比較")}</span>
        </div>
        {solo ? (
          <div className="adv-tabs" role="tablist">
            <button type="button" role="tab" aria-selected={tab === "view"} className={tab === "view" ? "on" : ""} disabled={!!busy} onClick={() => setTab("view")}>{lbl("結果")}</button>
            <button type="button" role="tab" aria-selected={tab === "compare"} className={tab === "compare" ? "on" : ""} disabled={!!busy} onClick={() => setTab("compare")}>{lbl("クラスタの比較")}</button>
            <span className="adv-sep" />
            <button type="button" className="sub" disabled={!!busy} title={pick("複数サンプルをまとめる、項目の選別、スケーリング、計算までを順に進める画面を表示します", "Shows the steps: combining samples, choosing parameters, scaling and computing")} onClick={() => setSolo(false)}>{lbl("解析の手順を表示")}</button>
          </div>
        ) : (
        <div className="adv-tabs adv-flow" role="tablist">
          {STEPS.map((t, i) => (
            <button key={t} type="button" role="tab" aria-selected={tab === "guide" && step === i} className={tab === "guide" && step === i ? "on" : ""} disabled={!!busy} onClick={() => { setTab("guide"); setStep(i); }}>{lbl(t)}</button>
          ))}
          <button type="button" role="tab" aria-selected={tab === "view"} className={tab === "view" ? "on" : ""} disabled={!!busy} onClick={() => setTab("view")}>{lbl("7. 結果")}</button>
          <button type="button" role="tab" aria-selected={tab === "compare"} className={tab === "compare" ? "on" : ""} disabled={!!busy} onClick={() => setTab("compare")}>{lbl("8. 比較")}</button>
          <span className="adv-sep">{lbl("その他")}</span>
          {([["run", "表示の値で計算"], ["map", "マップを当てはめる"], ...(bMethods.length ? [["batch", "バッチ補正"] as const] : [])] as const).map(([k, t]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className={`sub${tab === k ? " on" : ""}`} disabled={!!busy} onClick={() => setTab(k)}>{lbl(t)}</button>
          ))}
        </div>
        )}
        <div className="unmix-body">
          {error && <div className="modal-error">{error}</div>}
          {busy && <Progress text={busy} />}

          {tab === "guide" && (
            <Guided app={app} sample={sample} target={target} setTarget={setSid} step={step} setStep={setStep} methods={methods}
              flowvs={!!caps?.r.packages.flowVS} flowsomR={!!caps?.r.packages.FlowSOM} flowmeansR={!!caps?.r.packages.flowMeans} spadeR={!!caps?.r.packages.spade} harmonyR={!!caps?.r.packages.harmony && !!caps?.r.packages["data.table"]} busy={!!busy} guard={guard} setBusy={setBusy} onState={onState} onNotice={onNotice}
              onDone={(r) => {
                setRev((v) => v + 1);
                if (r.x && r.y) { setMx(r.x); setMy(r.y); }
                if (r.cluster) { setCluster(r.cluster); setFocus(null); setTab("view"); } else if (r.x && r.y) onShow(target.id, r.x, r.y);
              }} />
          )}

          {tab === "map" && <MapApply app={app} busy={!!busy} guard={guard} onState={onState} onNotice={onNotice} onDone={() => setRev((v) => v + 1)} />}

          {tab === "run" && (
            <>
              <Help>{pick(<>
                結果は新しいパラメータとしてサンプルに加わり、軸に選んでゲートを描けます。入力は、補正後の値をいまの軸の変換(Biex など)に通したものです。
                元の FCS は書き換えず、パラメータを足した写し(Irisflow の derived フォルダ)に切り替えます。イベントが多いときは先に「連結」で間引いてください。
              </>, <>
                The results are added to the sample as new parameters, which can be chosen as axes and gated. The input is the compensated values passed through the current axis transforms (Biex etc.).
                The original FCS file is not modified; the sample switches to a copy with the added parameters (in the derived folder of Irisflow). With many events, downsample first with "Concatenate".
              </>)}</Help>
              <div className="unmix-row">
                {samplePick}
                <label className="check"><span>{lbl("方法")}</span>
                  <select aria-label={lbl("解析の方法")} value={method} onChange={(e) => setMethod(e.target.value as Method)}>
                    {offered.map((m) => <option key={m} value={m}>{lbl(METHOD[m])}</option>)}
                  </select>
                </label>
                {Object.keys(params).map((k) => (
                  <label key={k} className="check"><span>{lbl(PARAM[k] ?? k)}</span><input aria-label={lbl(PARAM[k] ?? k)} className="num" disabled={k === "n_clusters" && autoK && !!caps?.r.packages.FlowSOM} value={params[k]} onChange={(e) => setParams((p) => ({ ...p, [k]: e.target.value }))} /></label>
                ))}
                {method === "spade" && <span className="muted">{pick("SPADE(Qiu 2011): 密度の高い所を間引いてから約「クラスタ数」個に分け、全イベントを最も近いクラスタへ割り当てます(パッケージの既定は 200 個・10%)。クラスタをつなぐ木は「7. 結果」に出ます。乱数の種を固定しても、実行のたびに結果が少し変わります(パッケージの仕様)",
                  "SPADE (Qiu 2011): downsamples dense regions, splits the events into about \"Number of clusters\" clusters and assigns every event to the nearest cluster (package defaults: 200 clusters, 10%). The tree joining the clusters is shown in \"7. Results\". Results change slightly from run to run even with a fixed random seed (a property of the package)")}</span>}
                {method === "flowmeans" && <span className="muted">{pick("クラスタ数 0 = flowMeans が自動で決めます(Aghaeepour 2011。設定はパッケージの既定のまま)。イベントが多いと時間がかかります",
                  "Number of clusters 0 = chosen automatically by flowMeans (Aghaeepour 2011; package default settings). Slow with many events")}</span>}
                {method === "flowsom" && !!caps?.r.packages.FlowSOM && (
              <>
                <label className="check" title={pick("R の FlowSOM と同じ方法です。SOM の格子点を 2 から上限までの各クラスタ数でコンセンサスクラスタリングし、クラスタ内平方和の折れ線の曲がり角を選びます。少なめに出やすいので目安として使い、細かく見たいときは 20〜30 を手で指定して後でまとめてください",
                  "The same method as FlowSOM in R: the SOM nodes are consensus-clustered for each number of clusters from 2 to the maximum, and the elbow of the within-cluster sum of squares curve is chosen. It tends to give too few clusters, so use it as a guide; for a finer view, set 20–30 by hand and merge clusters later")}>
                  <input type="checkbox" checked={autoK} onChange={(e) => setAutoK(e.target.checked)} /><span>{lbl("クラスタ数を自動で決める(R)")}</span>
                </label>
                {autoK && <label className="check"><span>{lbl("上限")}</span><input aria-label={lbl("クラスタ数の上限")} className="num" value={maxK} onChange={(e) => setMaxK(e.target.value)} /></label>}
              </>
            )}
            <label className="check"><span>{lbl("乱数の種")}</span><input aria-label={lbl("乱数の種")} className="num" value={seed} onChange={(e) => setSeed(e.target.value)} /></label>
              </div>
              <div className="label">{lblf("使うパラメータ({0} / {1})", selected.length, markers.length)}</div>
              {chanPick}
              {R_PACKAGE[method] && <Help>{pick(`${method === "peacoqc" ? "PeacoQC(Emmaneel 2022)は補正・変換後の値で、" : "flowAI(Monaco 2016)は補正前の値で(流量・信号の安定性・測定範囲の 3 つを検査)、"}R の既定の設定のまま実行し、乱れた時間帯のイベントに印を付けます。元のイベントは消さず、0 / 1 のパラメータと「good」集団を追加します。取得順に並んだ元のサンプルに使ってください(連結ファイルには使えません)。`,
                `${method === "peacoqc" ? "PeacoQC (Emmaneel 2022) runs on the compensated, transformed values" : "flowAI (Monaco 2016) runs on the uncompensated values (it checks three things: flow rate, signal stability and dynamic range)"}, with the default settings of the R package, and flags the events of disturbed time intervals. No events are deleted; a 0 / 1 parameter and a "good" population are added. Use it on original samples in acquisition order (not on concatenated files).`)}</Help>}
              {caps && !caps.r.packages.PeacoQC && !caps.r.packages.flowAI && <div className="note">{pick("この環境には R の PeacoQC / flowAI が無いため、取得の品質チェックは表示していません(サーバ版の任意機能です。R が無くても他の機能はすべて動きます)。",
                "The acquisition quality checks are not shown because R's PeacoQC / flowAI are not installed here (an optional feature of the server version; everything else works without R).")}</div>}
              {slow && <div className="wiz-msg warn">{pick(`このサンプルは ${target.n_events.toLocaleString()} イベントあります。この方法は時間がかかるので、先に間引くことを勧めます。`, `This sample has ${target.n_events.toLocaleString()} events. This method is slow, so downsampling first is recommended.`)}</div>}
              <div className="unmix-row">
                <button type="button" className="plain" disabled={!!busy || !selected.length} onClick={() => void run()}>{lbl("計算して追加")}</button>
                {added.length > 0 && <span className="note">{pick("追加済みのパラメータ: ", "Parameters added: ")}{added.join(", ")}</span>}
              </div>
            </>
          )}

          {tab === "batch" && (
            <>
              <div className="note">{pick("測定日や実験ごとのずれ(バッチ効果)や、サンプルごとの蛍光のレベルのずれを、マーカーの値そのものについて補正します。補正後の値は新しいサンプルとしてグループ「Normalized」に加わり、元のサンプルは変わりません。補正後のサンプルは、ゲーティングにも多次元解析(手順 1 で選ぶ)にも使えます。",
                "Corrects shifts between acquisition days or experiments (batch effects), or shifts in fluorescence level between samples, on the marker values themselves. The corrected values are added as new samples to the group \"Normalized\"; the original samples are unchanged. The corrected samples can be used for gating and for the high-dimensional analysis (choose them in step 1).")}</div>
              <Help>{pick(<>
                cyCombine(Pedersen 2022): 対照サンプルが要りません。バッチごとに値をそろえてから SOM(8 × 8)で細胞を区画に分け、区画ごとに ComBat で補正します。条件(対照群・処置群など)を入力しておくと、条件による差を残すように補正します。
                CytoNorm(Van Gassen 2020): 各バッチで同じ対照サンプル(同じ検体を分けて凍結したものなど)を測っているときの方法です。対照サンプルでバッチごとのずれを学習し、ほかのサンプルに当てはめます。
                CytoNorm 2.0(Quintelier 2025)の対照サンプルなし: バッチごとに全サンプルを寄せ集めたものを対照の代わりにします。どのバッチにも同じような検体が入っている(条件が釣り合っている)ことが前提です。
                gaussNorm(Hahne 2010、flowStats): バッチも対照サンプルも要りません。パラメータごとに密度の山(最大 2 つ)を見つけ、どのサンプルでも同じ位置(全サンプルの中央値)に来るように値をずらします。サンプルごとに蛍光のレベルが少し違い、同じゲートを使い回したいときの方法です。蛍光の絶対値には意味がないという前提なので、発現量(MFI)を比べる解析には使えません。少数の集団は山にならないので対象外です。山が欠けたサンプルは誤りやすいので、結果を目で確かめてください。デブリやダブレットを除いた集団に対して行うのが原著の使い方です(下の「対象の集団」)。
                どの方法も設定はパッケージの既定のままです。変換は arcsinh(値 ÷ cofactor)で、補正のあと元の尺度に戻します。cofactor は、保存済みの値(flowVS の推定か手入力)がある項目はその値、無い項目は機種別の推奨値(スペクトル 6000、従来型 150、マス 5)です。
                注意: バッチと条件が重なっている(例: 対照群はすべて 1 日目、処置群はすべて 2 日目)と、バッチの差と条件の差を区別できず、本当の差まで消えることがあります。補正のあとは、既知の集団の位置や割合が保たれているかを確かめてください。UMAP が重なって見えることは、補正が正しいことの証明にはなりません。
              </>, <>
                cyCombine (Pedersen 2022): needs no reference samples. The values are first aligned per batch, the cells are split into nodes with a SOM (8 × 8), and each node is corrected with ComBat. If conditions (control group, treated group etc.) are entered, the correction keeps the differences between conditions.
                {" "}CytoNorm (Van Gassen 2020): for when the same reference sample (e.g. aliquots of one specimen frozen separately) was measured in every batch. The shifts of each batch are learned from the reference samples and applied to the other samples.
                {" "}CytoNorm 2.0 (Quintelier 2025) without reference samples: the pool of all samples of each batch takes the place of the reference. This assumes that every batch contains similar specimens (the conditions are balanced).
                {" "}gaussNorm (Hahne 2010, flowStats): needs neither batches nor reference samples. For each parameter it finds the density peaks (at most 2) and shifts the values so that the peaks are at the same position in every sample (the median over all samples). It is for when the fluorescence level differs a little between samples and the same gates are to be reused. It assumes that the absolute fluorescence values carry no meaning, so it cannot be used for analyses that compare expression levels (MFI). Small populations do not form peaks and are not aligned. Samples with a missing peak are easily misaligned, so check the results by eye. The original publication applies it to a population with debris and doublets removed ("Population" below).
                {" "}All methods use the package default settings. The transform is arcsinh(value ÷ cofactor), and the values are transformed back to the original scale after the correction. The cofactor is the saved value (flowVS estimate or entered by hand) where there is one, and otherwise the recommended value for the instrument type (spectral 6000, conventional 150, mass 5).
                {" "}Caution: when batch and condition coincide (e.g. all controls on day 1 and all treated samples on day 2), batch differences cannot be told apart from condition differences, and real differences can be removed as well. After the correction, check that the positions and proportions of known populations are preserved. Overlapping UMAPs do not prove that the correction is right.
              </>)}</Help>
              <div className="unmix-row">
                <label className="check"><span>{lbl("方法")}</span>
                  <select aria-label={lbl("バッチ補正の方法")} value={bm} onChange={(e) => setBmethod(e.target.value as typeof bmethod)}>
                    {bMethods.map(([k, t]) => <option key={k} value={k}>{lbl(t)}</option>)}
                  </select>
                </label>
                {!gn && <label className="check"><span>{lbl("バッチを表すキーワード")}</span>
                  <select aria-label={lbl("バッチのキーワード")} value={batchKey} onChange={(e) => setBatchKey(e.target.value)}>
                    {batchKeys.map((k) => <option key={k} value={k}>{k}</option>)}
                  </select>
                </label>}
                {gn && <label className="check" title={pick("選んだ全サンプルにある集団(同じ名前のゲート)から選べます。集団を選ぶと、その集団のイベントだけで山を探し、新しいサンプルにもその集団のイベントだけが入ります",
                  "Choose from the populations (gates of the same name) present in all chosen samples. With a population chosen, the peaks are searched for in its events only, and the new samples contain only the events of that population")}><span>{lbl("対象の集団")}</span>
                  <select aria-label={lbl("gaussNorm の対象の集団")} value={gnPopUse} onChange={(e) => setGnPop(e.target.value)}>
                    <option value="">{lbl("すべてのイベント")}</option>
                    {gnPops.map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </label>}
                {gn && <label className="check" title={pick("パッケージの max.lms です。2(既定): 陰性と陽性の 2 つの山を合わせます。どのサンプルにも山が 2 つ無いパラメータは正規化されず、元の値のまま残ります。1: いちばんはっきりした山 1 つだけを合わせます(値を一律にずらすだけ)。1 つの集団だけを書き出したデータなど、山が 1 つしかないときに使います。陰性と陽性が両方あるパラメータに 1 を使うと、サンプルによって違う山を合わせてしまうことがあります",
                  "The package's max.lms. 2 (default): aligns two peaks, negative and positive. Parameters without two peaks in any sample are not normalised and keep their original values. 1: aligns only the single most distinct peak (a uniform shift of the values). Use it when there is only one peak, e.g. data exported from a single population. With 1, on a parameter that has both negative and positive peaks, different peaks may be aligned in different samples")}><span>{lbl("山の数の上限")}</span>
                  <select aria-label={lbl("gaussNorm の山の数の上限")} value={gnLms} onChange={(e) => setGnLms(Number(e.target.value))}>
                    <option value={2}>{lbl("2(既定。陰性と陽性)")}</option><option value={1}>{lbl("1(山が 1 つのデータ)")}</option>
                  </select>
                </label>}
                {cn && <label className="check" title={pick("モデルを学習する FlowSOM のクラスタ(メタクラスタ)の数です。10 がパッケージの既定です。CytoNorm は、クラスタ分けがバッチの影響を受けないことを前提にしています。「クラスタ分けを確認」で CV が 1.5 や 2 を超えるクラスタがあるときに、数を減らすか「クラスタ分けなし」を選びます。「クラスタ分けなし」は全イベントをまとめて分位点で合わせる方法(QuantileNorm)で、細胞の種類ごとに違うずれは補正されません",
                  "The number of FlowSOM clusters (metaclusters) on which the model is trained. 10 is the package default. CytoNorm assumes that the clustering is not affected by batch. When \"Check the clustering\" shows clusters with a CV above 1.5 or 2, reduce the number or choose \"No clustering\". \"No clustering\" aligns the quantiles of all events together (QuantileNorm); shifts that differ between cell types are not corrected")}><span>{lbl("クラスタ数")}</span>
                  <select aria-label={lbl("CytoNorm のクラスタ数")} value={cnClus} onChange={(e) => setCnClus(Number(e.target.value))}>
                    <option value={10}>{lbl("10(既定)")}</option><option value={15}>15</option><option value={5}>5</option><option value={3}>3</option><option value={0}>{lbl("クラスタ分けなし")}</option>
                  </select>
                </label>}
                {bm === "cycombine" && (
                  <>
                    <label className="check" title={pick("条件(キーワード Condition)を ComBat の共変量に入れ、条件による差を残します。条件が 1 種類か、未入力のサンプルがあるときは使いません",
                      "Adds the condition (keyword Condition) to ComBat as a covariate, so that the differences between conditions are kept. Not used when there is only one condition or some samples have none")}><input type="checkbox" checked={keepCond} onChange={(e) => setKeepCond(e.target.checked)} /><span>{lbl("条件による差を残す")}</span></label>
                    <label className="check" title={pick("SOM の前にバッチごとに値をそろえる方法です。scale(z スコア)が既定で、rank(順位)はバッチ間の差が大きいときに勧められています",
                      "How the values are aligned per batch before the SOM. scale (z-score) is the default; rank is recommended when the differences between batches are large")}><span>{lbl("そろえ方")}</span>
                      <select aria-label={lbl("cyCombine の正規化")} value={normMethod} onChange={(e) => setNormMethod(e.target.value as "scale" | "rank")}>
                        <option value="scale">{lbl("scale(既定)")}</option><option value="rank">{lbl("rank(バッチ差が大きいとき)")}</option>
                      </select>
                    </label>
                  </>
                )}
              </div>
              <div className="unmix-row">
                <button type="button" onClick={() => setBrole(Object.fromEntries(app.samples.filter((s) => s.id === target.id || !target.groups.length || target.groups.some((g) => s.groups.includes(g))).map((s) => [s.id, "target"])))}>{lblf("グループ「{0}」を全部補正する", target.group)}</button>
                <button type="button" onClick={() => setBrole({})}>{lbl("全部外す")}</button>
                {!gn && <span className="note">{pick(`バッチ${bm === "cycombine" ? "と条件" : ""}の欄に直接入力できます(サンプルのキーワードとして保存され、あとの群間比較でも使います)。`,
                  `The batch${bm === "cycombine" ? " and condition" : ""} can be typed straight into the table (saved as keywords of the samples, and used later for comparing groups).`)}</span>}
              </div>
              <div className="table-wrap wiz-samples batch-samples">
                <table className="grid-table">
                  <thead><tr><th>{lbl("サンプル")}</th><th>{lbl("グループ")}</th>{!gn && <th>{lblf("バッチ({0})", batchKey)}</th>}{bm === "cycombine" && <th>{lblf("条件({0})", COND)}</th>}<th>{lbl("役割")}</th></tr></thead>
                  <tbody>
                    {app.samples.map((s) => (
                      <tr key={s.id} className={brole[s.id] ? "" : "muted-row"}>
                        <td>{s.name}</td><td>{s.group}</td>
                        {!gn && <td><input aria-label={pick(`${s.name} のバッチ`, `Batch of ${s.name}`)} defaultValue={s.keywords[batchKey] ?? ""} key={`${batchKey}:${s.keywords[batchKey] ?? ""}`} placeholder={lbl("未入力")} onBlur={(e) => void setKw(s, batchKey, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} /></td>}
                        {bm === "cycombine" && <td><input aria-label={pick(`${s.name} の条件`, `Condition of ${s.name}`)} defaultValue={s.keywords[COND] ?? ""} key={s.keywords[COND] ?? ""} placeholder={lbl("未入力")} onBlur={(e) => void setKw(s, COND, e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }} /></td>}
                        <td>
                          <select aria-label={pick(`${s.name} のバッチ補正での役割`, `Role of ${s.name} in the batch correction`)} value={bm !== "cytonorm" && brole[s.id] === "ref" ? "" : brole[s.id] ?? ""} onChange={(e) => setBrole((p) => ({ ...p, [s.id]: e.target.value as "ref" | "target" | "" }))}>
                            <option value="">{lbl("使わない")}</option>{bm === "cytonorm" && <option value="ref">{lbl("対照(学習に使う)")}</option>}<option value="target">{lbl("補正する")}</option>
                          </select>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              {!gn && bUsed.length > 0 && bBatches.includes("") && <div className="wiz-msg warn">{lbl("バッチが未入力のサンプルがあります。")}</div>}
              {gn && bUsed.length === 1 && <div className="wiz-msg warn">{pick("gaussNorm にはサンプルが 2 つ以上必要です。", "gaussNorm needs at least 2 samples.")}</div>}
              {gn && bUsed.length > 0 && <div className="wiz-msg warn">{pick("gaussNorm は蛍光の絶対値を揃えてしまうので、発現量(MFI)を群間で比べる解析には使えません。陽性率を同じゲートで出したいときに使います。",
                "gaussNorm aligns the absolute fluorescence values, so it cannot be used for comparing expression levels (MFI) between groups. Use it to obtain positive frequencies with the same gates.")}</div>}
              {!gn && bUsed.length > 0 && !bBatches.includes("") && bBatches.length < 2 && <div className="wiz-msg warn">{pick("選んだサンプルのバッチが 1 種類です。補正には 2 つ以上のバッチが必要です。", "The chosen samples are all in one batch. The correction needs at least 2 batches.")}</div>}
              {bm === "cycombine" && keepCond && bUsed.length > 0 && bConds.includes("") && <div className="wiz-msg warn">{pick("条件が未入力のサンプルがあるので、条件は使わずに補正します(条件による差も一緒に小さくなるおそれがあります)。",
                "Some samples have no condition, so the correction is done without conditions (the differences between conditions may be reduced as well).")}</div>}
              {bm === "cycombine" && useCond && nested && <div className="wiz-msg bad">{pick("どのバッチも 1 つの条件だけからできています。この配置では、バッチの差と条件の差を区別できません。",
                "Every batch contains only one condition. With this design, batch differences cannot be told apart from condition differences.")}</div>}
              {bm === "cytonorm_aggregate" && bUsed.length > 0 && <div className="wiz-msg warn">{pick("対照サンプルなしの CytoNorm は、どのバッチにも同じような検体が入っていることを前提にします。バッチによって条件が偏っていると、条件による差も消えます。",
                "CytoNorm without reference samples assumes that every batch contains similar specimens. If the conditions are unevenly spread over the batches, the differences between conditions are removed too.")}</div>}
              <div className="label">{lblf("補正するパラメータ({0} / {1})と cofactor", selected.length, markers.length)}</div>
              {chanPick}
              {cofTable}
              <div className="unmix-row">
                <label className="check" title={pick("保存済みの cofactor が無い項目に使う値です。空欄なら機種別の推奨値(スペクトル 6000、従来型 150、マス 5)",
                  "The value used for parameters without a saved cofactor. When empty, the recommended value for the instrument type (spectral 6000, conventional 150, mass 5)")}><span>{lbl("未設定の項目の cofactor")}</span><input aria-label={lbl("未設定の項目の cofactor")} className="num" value={defCof} placeholder={lbl("推奨値")} onChange={(e) => setDefCof(e.target.value)} /></label>
                {caps?.r.packages.flowVS && <button type="button" disabled={!!busy || !selected.length} onClick={() => void estimate()}>{lbl("flowVS で cofactor を推定")}</button>}
                {cn && <button type="button" title={pick("補正の前に、クラスタ分けがバッチの影響を受けていないかだけを調べます(CytoNorm の testCV)。サンプルは追加されません",
                  "Before correcting, only checks whether the clustering is affected by batch (CytoNorm's testCV). No samples are added")} disabled={!!busy || !bReady} onClick={() => void runCv()}>{lbl("クラスタ分けを確認(testCV)")}</button>}
                <button type="button" className="plain" disabled={!!busy || !bReady || (bm === "cycombine" && useCond && nested)} onClick={() => void runBatch()}>{lblf("{0} で補正({1} サンプル)", bName, bUsed.length)}</button>
              </div>
              {bEval && <BatchEvalBox e={bEval} />}
            </>
          )}

          {tab === "compare" && (
            <>
              <div className="unmix-row">{samplePick}</div>
              <Compare app={app} target={target} cluster={cluster} clusterable={clusterable} setCluster={setCluster} channels={selected} onKeyword={setKw} rev={rev} />
              <div className="label">{lblf("中央値の表に入れるパラメータ({0} / {1})", selected.length, markers.length)}</div>
              {chanPick}
            </>
          )}

          {tab === "view" && (
            <>
              <div className="unmix-row">
                {samplePick}
                <label className="check"><span>{lbl("クラスタ")}</span>
                  <select aria-label={lbl("クラスタのパラメータ")} value={cluster} onChange={(e) => { setCluster(e.target.value); setFocus(null); setPicked([]); }}>
                    {!clusterable.length && <option value="">{lbl("(まだありません)")}</option>}
                    {clusterable.map((n) => <option key={n} value={n}>{n}</option>)}
                  </select>
                </label>
                {viewRun && <span className="hint" title={pick("この結果は 1 つの集団で計算したものです。件数・割合・地図はその集団の中だけを示します", "This result was computed on one population. Counts, shares and maps show that population only")}>{pick(`集団: ${target.gates.find((g) => g.id === viewRun.gate_id)?.name ?? ""}`, `Population: ${target.gates.find((g) => g.id === viewRun.gate_id)?.name ?? ""}`)}</span>}
                <label className="check"><span>X</span><select aria-label={lbl("地図の X 軸")} value={mx} onChange={(e) => setMx(e.target.value)}>{axes.map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
                <label className="check"><span>Y</span><select aria-label={lbl("地図の Y 軸")} value={my} onChange={(e) => setMy(e.target.value)}>{axes.map((n) => <option key={n} value={n}>{n}</option>)}</select></label>
              </div>
              <div className="unmix-row">
                {mx && my && <button type="button" disabled={!!busy} onClick={() => onShow(target.id, mx, my)} title={pick("この画面を閉じ、ゲーティングの画面のプロットをこの 2 軸に切り替えます。地図の上にゲートを描けます", "Closes this screen and switches the plot of the gating screen to these two axes. Gates can be drawn on the map")}>{lblf("この地図をゲーティング画面で開く({0} × {1})", mx, my)}</button>}
                <button type="button" disabled={!!busy} onClick={() => void guard(pick("h5ad を書き出しています…", "Exporting h5ad…"), async () => { onNotice(await exportH5ad(target)); })}
                  title={pick("このサンプルを AnnData(.h5ad)で保存します。X = 変換後の値(手順 2 の表の変換と cofactor)、raw = 線形値、obs = クラスタ番号・元のサンプル名・ゲート・バッチと条件、obsm = UMAP / t-SNE。SCALA の書き出しと同じ並びなので、scanpy・cellxgene・SCALA・metis で読めます",
                    "Saves this sample as AnnData (.h5ad). X = transformed values (transforms and cofactors of the table in step 2), raw = linear values, obs = cluster numbers, source sample names, gates, batch and condition, obsm = UMAP / t-SNE. The layout is the same as SCALA's export, so it can be read by scanpy, cellxgene, SCALA and metis")}>{lbl("h5ad で保存")}</button>
              </div>
              {!cluster && <div className="note">{pick("クラスタ番号のパラメータがありません。「6. 計算」でクラスタリングを実行するか、まとめたサンプル(SampleID)を選んでください。",
                "There is no cluster parameter. Run a clustering in \"6. Compute\", or choose a merged sample (SampleID).")}</div>}
              {cluster && sum?.tree && (() => {
                  // SPADE's tree: clusters as circles (area = share of the events) joined along the minimum spanning tree,
                  // placed as igraph's Kamada-Kawai layout put them, coloured by the median of one parameter
                  const t = sum.tree, W = 760, H = 460, pad = 34;
                  const xs = t.xy.map((p) => p[0]), ys = t.xy.map((p) => p[1]);
                  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
                  const at = (c: number): [number, number] => { const p = t.xy[c - 1]; return [pad + ((p[0] - x0) / (x1 - x0 || 1)) * (W - 2 * pad), pad + ((p[1] - y0) / (y1 - y0 || 1)) * (H - 2 * pad)]; };
                  const byId = new Map(sum.rows.map((r) => [r.cluster, r]));
                  const j = sum.channels.indexOf(treeCh), top = Math.max(...sum.rows.map((r) => r.pct), 1e-9);
                  return (
                    <div className="spade-tree">
                      <div className="unmix-row">
                        <strong>{lbl("SPADE の木")}</strong>
                        <label className="check"><span>{lbl("色")}</span>
                          <select aria-label={lbl("木の色に使うパラメータ")} value={j >= 0 ? treeCh : ""} onChange={(e) => setTreeCh(e.target.value)}>
                            <option value="">{lbl("クラスタごとの色")}</option>
                            {sum.channels.map((c) => <option key={c} value={c}>{lblf("{0} の中央値", c)}</option>)}
                          </select>
                        </label>
                        {j >= 0 && <span className="note">{lbl("薄い = 低い、濃い = 高い(クラスタ間の最小〜最大)")}</span>}
                        <span className="note">{lbl("円の面積 = イベントの割合。クリックでそのクラスタを強調します")}</span>
                      </div>
                      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={lbl("SPADE の木")} style={{ width: "100%", maxWidth: W, aspectRatio: `${W} / ${H}` }}>
                        {t.edges.map(([a, b]) => { const [ax, ay] = at(a), [bx, by] = at(b); return <line key={`${a}-${b}`} x1={ax} y1={ay} x2={bx} y2={by} stroke="#8A9199" strokeWidth={1.2} />; })}
                        {t.xy.map((_, i) => {
                          const c = i + 1, r = byId.get(c), [cx, cy] = at(c);
                          if (!r) return <circle key={c} cx={cx} cy={cy} r={3} fill="#fff" stroke="#B0B6BD" />;
                          const rad = 4 + 16 * Math.sqrt(r.pct / top);
                          return (
                            <g key={c} className="spade-node" onClick={() => setFocus((f) => (f === c ? null : c))} style={{ cursor: "pointer" }} opacity={focus === null || focus === c ? 1 : 0.35}>
                              <title>{pick(`${c}: ${r.n.toLocaleString()} 件(${r.pct.toFixed(1)}%)${j >= 0 ? ` · ${treeCh} 中央値 ${fmt(r.median[j])}` : ""}`,
                                `${c}: ${r.n.toLocaleString()} events (${r.pct.toFixed(1)}%)${j >= 0 ? ` · ${treeCh} median ${fmt(r.median[j])}` : ""}`)}</title>
                              <circle cx={cx} cy={cy} r={rad} fill="#fff" />
                              <circle cx={cx} cy={cy} r={rad} fill={j >= 0 ? heat(r.scaled[j]) : color(c)} fillOpacity={j >= 0 ? 1 : 0.85} stroke={focus === c ? "#1F2328" : "#5B6470"} strokeWidth={focus === c ? 2.4 : 1} />
                              {j >= 0 && <circle cx={cx} cy={cy} r={rad} fill="none" stroke="#0072B2" strokeWidth={0.6} />}
                              {rad >= 9 && <text x={cx} y={cy} textAnchor="middle" dominantBaseline="central" fontSize={10} fill={j >= 0 && r.scaled[j] > 0.6 ? "#fff" : "#1F2328"} pointerEvents="none">{c}</text>}
                            </g>
                          );
                        })}
                      </svg>
                    </div>
                  );
                })()}
              {cluster && sum && (
                <div className="adv-view">
                  <div>
                    {mx && my && <ClusterMap sid={target.id} pop={popQ} x={mx} y={my} cluster={cluster} rev={rev} focus={focus} />}
                    <Help>{pick("行をクリックすると、そのクラスタだけ色を残します。", "Click a row to keep the colour of that cluster only.")}</Help>
                  </div>
                  <div className="table-wrap adv-heat">
                    <div className="unmix-row">
                      <label className="check"><span>{lbl("色")}</span>
                        <select aria-label={lbl("ヒートマップの色")} value={heatMode} onChange={(e) => setHeatMode(e.target.value as "z" | "minmax")}>
                          <option value="z">{lbl("z スコア(青 − 白 − 赤)")}</option><option value="minmax">{lbl("最小 〜 最大(青の濃淡)")}</option>
                        </select>
                      </label>
                      <label className="check" title={pick("z スコアの似たクラスタ同士・項目同士が隣り合うように並べ替えます(完全連結法の階層的クラスタリング)", "Reorders so that clusters and parameters with similar z-scores are next to each other (hierarchical clustering, complete linkage)")}><input type="checkbox" checked={reorder} onChange={(e) => setReorder(e.target.checked)} /><span>{lbl("似たもの同士で並べ替える")}</span></label>
                      {heatMode === "z" && <><span className="heat-ramp" aria-hidden="true" /><span className="note">{pick(`−${zMax.toFixed(1)} 〜 +${zMax.toFixed(1)}`, `−${zMax.toFixed(1)} to +${zMax.toFixed(1)}`)}</span></>}
                    </div>
                    <div className="unmix-row">
                      <button type="button" className="plain" disabled={!!busy || !picked.length} title={pick("チェックしたクラスタの細胞を 1 つの集団にします(複数なら、それらを合わせた集団)。集団はこのサンプルの木に加わり、ゲーティングの画面に戻ってその集団を開きます。ふつうの集団と同じように、プロット・ゲート・統計量・レイアウトで使えます", "Makes one population of the cells of the ticked clusters (several clusters: all of them together). The population is added to the tree of this sample, and the gating screen opens on it. It works like any other population in plots, gates, statistics and layouts")}
                        onClick={() => void guard(pick("集団を作っています…", "Making the population…"), async () => {
                          const r = await post<Sample & { gate_id: string }>(`/api/samples/${target.id}/cluster-gates`, { cluster, clusters: picked, parent_id: viewRun?.gate_id ?? null });
                          const g = r.gates.find((o) => o.id === r.gate_id);
                          onState({ ...app, samples: app.samples.map((o) => (o.id === r.id ? r : o)) });
                          onNotice(pick(`集団「${g?.name ?? ""}」を作り、プロットで開きました(${(g?.count ?? 0).toLocaleString()} 件)。ふつうの集団と同じようにゲートや統計量に使えます`, `Made the population "${g?.name ?? ""}" and opened it in the plot (${(g?.count ?? 0).toLocaleString()} events). It works like any other population for gates and statistics`));
                          setPicked([]);
                          onOpenPop(target.id, r.gate_id);
                        })}>{picked.length ? pick(`選んだ ${picked.length} クラスタを集団にして、プロットで開く`, `Make a population of ${picked.length} cluster${picked.length === 1 ? "" : "s"} and open it in the plot`) : pick("クラスタにチェックを付けると、集団にしてプロットで解析できます", "Tick clusters to make a population and analyse it in the plots")}</button>
                    </div>
                    <table className="grid-table">
                      <thead><tr><th>{cluster}</th><th>{lbl("件数")}</th><th>%</th>
                        {hCols.map((j) => { const c = sum.channels[j]; return <th key={c} className={c === vch ? "on" : ""}><button type="button" title={lbl("このパラメータの分布を下に表示")} onClick={() => setVch(c)}>{target.channels.find((o) => o.name === c)?.label || c.replace(/-A$/, "")}</button></th>; })}</tr></thead>
                      <tbody>
                        {hRows.map((i) => { const r = sum.rows[i]; return (
                          <tr key={r.cluster} className={focus === r.cluster ? "sel" : ""} onClick={() => setFocus((f) => (f === r.cluster ? null : r.cluster))}>
                            <td>{r.cluster >= 1 && <input type="checkbox" className="cluster-tick" aria-label={pick(`クラスタ ${r.cluster} を選ぶ`, `Choose cluster ${r.cluster}`)} checked={picked.includes(r.cluster)} onClick={(e) => e.stopPropagation()} onChange={(e) => { const on = e.target.checked; setPicked((o) => (on ? [...o.filter((c) => c !== r.cluster), r.cluster] : o.filter((c) => c !== r.cluster))); }} />}<span className="swatch" style={{ background: color(r.cluster) }} />{r.cluster}{r.cluster >= 1 && !sum.sources.length && <input key={`${cluster}|${r.cluster}|${cnames[r.cluster] ?? ""}`} className="cluster-name" aria-label={pick(`クラスタ ${r.cluster} の名前`, `Name of cluster ${r.cluster}`)} placeholder={lbl("名前")} defaultValue={cnames[r.cluster] ?? ""} maxLength={40}
                              title={pick("このクラスタの名前(例: CD8 T)。凡例、統計テーブル、このクラスタから作った集団の名前に出ます。空にすると番号に戻ります", "A name for this cluster (e.g. CD8 T). Shown in legends, in the statistics table and on the populations made from this cluster. Empty = back to the number")}
                              onClick={(e) => e.stopPropagation()} onKeyDown={(e) => { if (e.key === "Enter") e.currentTarget.blur(); }}
                              onBlur={(e) => { const v = e.target.value.trim(); if (v !== (cnames[r.cluster] ?? "")) nameCluster(r.cluster, v); }} />}{sum.sources.find((s) => s.id === r.cluster) ? `: ${sum.sources.find((s) => s.id === r.cluster)!.name}` : ""}</td>
                            <td className="num">{r.n.toLocaleString()}</td><td className="num">{r.pct.toFixed(1)}</td>
                            {hCols.map((j) => { const t = r.z[j] / zMax; return <td key={j} className="num" style={heatMode === "z" ? { background: heatZ(t), color: Math.abs(t) > 0.6 ? "#fff" : undefined } : { background: heat(r.scaled[j]) }} title={pick(`${sum.channels[j]} の中央値(z スコア ${r.z[j].toFixed(2)})`, `Median of ${sum.channels[j]} (z-score ${r.z[j].toFixed(2)})`)}>{fmt(r.median[j])}</td>; })}
                          </tr>
                        ); })}
                      </tbody>
                    </table>
                    <Help>{pick("数値は中央値(補正後の線形値)。色は、表示スケール(軸と同じ変換)での中央値をもとに付けます。「z スコア」は、項目ごとにクラスタ間の平均を 0、標準偏差を 1 にそろえた値で、平均より高いクラスタが赤、低いクラスタが青になります(SCALA の FlowSOM のヒートマップと同じ考え方。色の幅は 0 を中心に左右対称にしています)。「最小 〜 最大」は、項目ごとに最小から最大までを青の濃淡に割り当てます。並べ替えは、z スコアを完全連結法で階層的にクラスタリングした順です。",
                      "The numbers are medians (compensated linear values). The colours are based on the medians on the display scale (the same transform as the axes). \"z-score\" scales each parameter to mean 0 and standard deviation 1 across the clusters; clusters above the mean are red, those below are blue (the same idea as SCALA's FlowSOM heat map; the colour range is symmetric around 0). \"Minimum – maximum\" maps each parameter's range from minimum to maximum onto shades of blue. The reordering follows hierarchical clustering of the z-scores with complete linkage.")}</Help>
                  </div>
                </div>
              )}
              {mx && my && (
                <>
                  <div className="label">{lblf("項目ごとの地図({0} × {1}、各項目の強さで色分け)", mx, my)}</div>
                  <Help>{pick("Seurat の FeaturePlot にあたる図です。地図の各点を、その項目の値で塗ります(配色は上で選べます。既定は薄い灰色から青)。色は項目ごとに、表示スケール(軸と同じ変換)の 1 パーセンタイルから 99 パーセンタイルまでを割り当て、外側の値は端の色にします。点を描く順番は上で選べます(既定はランダム。重なった場所の色が、そこにいる細胞の割合を表します)。項目は下の「表に使うパラメータ」で選びます。点の上にカーソルを置くと、色の範囲(線形値)が出ます。",
                    "The equivalent of Seurat's FeaturePlot. Each point of the map is coloured by the value of the parameter (the colour scheme can be chosen above; the default is light grey to blue). For each parameter, the colours span the 1st to the 99th percentile on the display scale (the same transform as the axes); values outside get the end colours. The drawing order of the points can be chosen above (random by default: where points overlap, the colour reflects the proportions of the cells there). Choose the parameters under \"Parameters for the table\" below. Hover over a map to see its colour range (linear values).")}</Help>
                  <FeatureMaps sid={target.id} pop={popQ} x={mx} y={my} channels={selected} labelOf={(c) => label(target, c)} rev={rev} />
                </>
              )}
              {cluster && sum && selected.length > 0 && (
                <>
                  <div className="label">{lbl("クラスタ別・項目別の分布(重ねたバイオリン。行ごとに縦の範囲を合わせています)")}</div>
                  <Help>{pick("行が項目、列がクラスタです。バイオリンの幅は、そのクラスタの中での密度(最大を同じ幅にそろえています)で、白い線が中央値です。縦の範囲は行ごとに、各クラスタのひげ(箱から 1.5 × IQR 以内)の最小から最大までです。軸は表示スケールです。項目名をクリックすると、その項目の詳しい図(箱ひげつき)が下に出ます。並び順はヒートマップと同じです。",
                    "Rows are parameters, columns are clusters. The width of a violin is the density within that cluster (each scaled to the same maximum width); the white line is the median. The vertical range of each row runs from the lowest to the highest whisker end (within 1.5 × IQR of the box) of the clusters. The axis is the display scale. Click a parameter name to show a detailed plot of it (with box plots) below. The order is the same as in the heat map.")}</Help>
                  <StackedViolins sid={target.id} pop={popQ} cluster={cluster} channels={selected} order={reorder ? sum.row_order : null} chanOrder={reorder && sum.channels.join("|") === selected.join("|") ? sum.col_order : null} labelOf={short} rev={rev} onPick={setVch} />
                </>
              )}
              {cluster && dist && (
                <>
                  <div className="label">{pick(`${label(target, vch)} のクラスタ別分布(バイオリンと箱ひげ。軸は表示スケール、ひげは箱から 1.5 × IQR 以内の最も遠い値)`,
                    `Distribution of ${label(target, vch)} by cluster (violins and box plots; display scale; the whiskers reach the farthest value within 1.5 × IQR of the box)`)}</div>
                  <Violins d={dist} />
                </>
              )}
              {cluster && <><div className="label">{lbl("表に使うパラメータ")}</div>{chanPick}</>}
              {cluster === "SampleID" && sum && sum.sources.length >= 2 && caps?.r.packages.FNN && caps.r.packages.fancycut && (
                <div className="unmix-add">
                  <div className="label">{lbl("T-REX(2 条件の差が大きい領域、R)")}</div>
                  <Help>{pick(<>
                    上の X・Y(UMAP や t-SNE)の地図の上で、各細胞の近傍 60 個のうち条件 B の細胞が占める割合を求めます(Barone 2021。著者の関数をそのまま使います)。
                    両条件の細胞数をそろえる必要があるので、多い方を無作為に間引きます。結果はパラメータ TREX(0〜100)になり、95 以上・5 以下の領域をゲートできます。
                  </>, <>
                    On the X / Y map above (UMAP or t-SNE), computes for each cell the share of condition B cells among its 60 nearest neighbours (Barone 2021; the authors' function is used as is).
                    {" "}The two conditions must have equal numbers of cells, so the larger one is randomly downsampled. The result is the parameter TREX (0–100); regions of 95 and above or 5 and below can be gated.
                  </>)}</Help>
                  <div className="adv-cof">
                    {sum.sources.map((s) => (
                      <label key={s.id} className="check"><span>{s.id}: {s.name}</span>
                        <select aria-label={pick(`${s.name} の条件`, `Condition of ${s.name}`)} value={cond[s.id] ?? ""} onChange={(e) => setCond((p) => ({ ...p, [s.id]: e.target.value as "A" | "B" | "" }))}>
                          <option value="">{lbl("使わない")}</option><option value="A">{lbl("条件 A")}</option><option value="B">{lbl("条件 B")}</option>
                        </select>
                      </label>
                    ))}
                  </div>
                  <div className="unmix-row">
                    <button type="button" className="plain" disabled={!!busy || !Object.values(cond).includes("A") || !Object.values(cond).includes("B")} onClick={() => void runTrex()}>{lblf("T-REX を計算({0} × {1})", mx, my)}</button>
                  </div>
                </div>
              )}
              {cluster && caps?.r.packages.MEM && (
                <div className="unmix-add">
                  <div className="label">{lbl("MEM(Marker Enrichment Modeling、R)")}</div>
                  <Help>{pick(<>
                    各クラスタが「ほかの細胞に比べてどのマーカーで特徴づけられるか」を −10 〜 +10 の点数にします(Diggins 2017)。
                    入力は補正後の値を arcsinh(値 ÷ cofactor)で変換したもので、cofactor によって点数が変わります。
                    cofactor は flowVS(Azad 2016)でデータから推定でき、下の表で直せます。{COF_LOW} 未満や {COF_HIGH.toLocaleString()} 超の推定値は確かめてください(この境界は目安で、根拠のある値ではありません)。
                  </>, <>
                    Scores, from −10 to +10, which markers characterise each cluster compared with the other cells (Diggins 2017).
                    {" "}The input is the compensated values transformed with arcsinh(value ÷ cofactor), so the scores depend on the cofactor.
                    {" "}The cofactors can be estimated from the data with flowVS (Azad 2016) and edited in the table below. Check estimates below {COF_LOW} or above {COF_HIGH.toLocaleString()} (these limits are a rule of thumb, not values with a published basis).
                  </>)}</Help>
                  {cofTable}
                  <div className="unmix-row">
                    {caps.r.packages.flowVS && <button type="button" className="plain" disabled={!!busy || !selected.length} onClick={() => void estimate()}>{lbl("flowVS で cofactor を推定")}</button>}
                    <button type="button" className="plain" disabled={!!busy || !selected.length || selected.some((c) => !cof[c])} onClick={() => void runMem()}>{lbl("MEM を計算")}</button>
                    {selected.some((c) => !cof[c]) && <span className="note">{lbl("cofactor が未設定のパラメータがあります。")}</span>}
                  </div>
                  {memRes && memRes.cluster === cluster && (
                    <div className="table-wrap adv-heat">
                      <table className="grid-table">
                        <thead><tr><th>{cluster}</th>{memRes.channels.map((c) => <th key={c}>{short(c)}</th>)}<th>{lbl("MEM ラベル")}</th></tr></thead>
                        <tbody>
                          {memRes.clusters.map((k, i) => (
                            <tr key={k}>
                              <td><span className="swatch" style={{ background: color(k) }} />{k}</td>
                              {memRes.scores[i].map((v, j) => <td key={j} className="num" style={{ background: memColor(v) }}>{v > 0 ? "+" : ""}{v.toFixed(1)}</td>)}
                              <td className="mem-label">{memRes.channels.map((c, j) => ({ c, v: Math.round(memRes.scores[i][j]) })).filter((e) => e.v !== 0).sort((a, b) => b.v - a.v).map((e) => `${short(e.c)}${e.v > 0 ? "+" : ""}${e.v}`).join(" ")}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                      <div className="note">{pick(`MEM ${memRes.version}。橙 = そのクラスタで多い、青 = 少ない。使った cofactor: ${memRes.channels.map((c, j) => `${short(c)} ${Math.round(memRes.cofactors[j] * 10) / 10}`).join("、")}`,
                        `MEM ${memRes.version}. Orange = enriched in the cluster, blue = depleted. Cofactors used: ${memRes.channels.map((c, j) => `${short(c)} ${Math.round(memRes.cofactors[j] * 10) / 10}`).join(", ")}`)}</div>
                    </div>
                  )}
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </div>
  );
}
