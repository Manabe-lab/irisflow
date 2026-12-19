import { useEffect, useMemo, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** Guided preparation of high-dimensional data, following SCALA's cytometry workflow:
 *  parameters and transform -> feature selection -> scaling -> PCA (optional) -> reduction / clustering. */

interface GRow {
  name: string; label: string; category: string; transform: "none" | "arcsinh" | "log"; cofactor: number; include: boolean; note?: string;
  suggestion?: string; skewness?: number | null; has_negative?: boolean | null; range?: [number, number] | null; dip?: number | null; dip_p?: number | null; flags?: string[];
}
interface PrepInfo { features: string[]; scale: string; clip: number; flat: string[]; blocks: Record<string, number> | null; pca: { n: number; stdev: number[] } | null; harmony: { by: string; batches: Record<string, number>; version: string } | null; n_events: number; n_columns: number }
// "スペクトル" here is the kind of instrument (Spectral), not the label "スペクトル" (Spectra) of i18n.en.ts
const INSTRUMENT: Record<string, string> = pick({ spectral: "スペクトル", conventional: "従来型のフローサイトメーター", mass: "マスサイトメーター" }, { spectral: "Spectral", conventional: "Conventional flow cytometer", mass: "Mass cytometer" });
type Methods = Record<string, { outputs: string[]; params: Record<string, number> }>;
type RunMethod = "umap" | "tsne" | "optsne" | "pacmap" | "flowsom" | "phenograph" | "leiden" | "flowmeans" | "spade";

/** A table of labels in the language of the screen. */
const tr = <K extends string,>(t: Record<K, string>) => Object.fromEntries(Object.entries(t).map(([k, v]) => [k, lbl(v as string)])) as Record<K, string>;
const post = <T,>(url: string, data: unknown) => json<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const CAT: Record<string, string> = tr({
  fluorescence: "蛍光", scatter: "散乱光", morphology_intensity: "形態(強度・大きさ)", morphology_bounded: "形態(比率)", morphology_moment: "形態(モーメント)",
  morphology_position: "形態(位置)", morphology_delta: "形態(重心の差)", morphology_diffusivity: "形態(拡散)", autofluorescence: "自家蛍光", raw_spectrum: "生の検出器",
  other: "その他", exclude: "使わない項目",
});
const FLAG: Record<string, string> = tr({ saturated: "上限に集中", edge_spike: "最大値に集中", zero_spike: "0 に集中", low_dynamic_range: "幅が狭い" });
const BLOCK: Record<string, string> = tr({ marker: "蛍光", scatter: "散乱光", morphology: "形態", other: "その他" });
const METHOD: Record<RunMethod, string> = tr({ umap: "UMAP(次元圧縮)", tsne: "t-SNE(次元圧縮)", optsne: "opt-SNE(次元圧縮)", pacmap: "PaCMAP(次元圧縮)", flowsom: "FlowSOM(クラスタリング)", flowmeans: "flowMeans(クラスタリング、R)", spade: "SPADE(クラスタリング、R)", phenograph: "PhenoGraph(クラスタリング)", leiden: "Leiden(クラスタリング)" });
const PARAM: Record<string, string> = tr({ n_neighbors: "近傍の数", min_dist: "最小距離", perplexity: "perplexity", n_iter: "反復回数", n_clusters: "クラスタ数", downsample_pct: "間引いて残す割合(%)", xdim: "SOM の幅", ydim: "SOM の高さ", k: "近傍の数 k", resolution: "resolution" });
const PRESETS: [string, string, string[] | null][] = [
  ["蛍光のみ", "蛍光マーカーだけ", ["fluorescence"]],
  ["形態", "イメージングの形態指標(位置を除く)", ["morphology_bounded", "morphology_moment", "morphology_intensity", "morphology_diffusivity"]],
  ["形態 + 散乱光", "形態指標と FSC / SSC / LightLoss", ["morphology_bounded", "morphology_moment", "morphology_intensity", "morphology_diffusivity", "scatter"]],
  ["採用した全部", "手順 2 で採用にした項目すべて", null],
].map(([t, tip, cats]) => [lbl(t as string), lbl(tip as string), cats] as [string, string, string[] | null]);
export const STEPS = ["1. サンプル", "2. 項目と変換", "3. 特徴の選択", "4. スケーリング", "5. PCA・統合(任意)", "6. 計算"].map(lbl);
const num = (v: number | null | undefined, d = 2) => (v == null ? "" : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(d));
interface DistRes { features: { name: string; transform: string; lo: number; hi: number; counts: number[]; clipped: number }[]; scale: string; clip: number; n_events: number }

/** Histograms of the chosen items after transform and scaling: what the reduction and the clustering will see. */
function Dists({ sid, prep, labelOf }: { sid: string; prep: { rows: GRow[]; scale: string; clip: number }; labelOf(name: string): string }) {
  const [res, setRes] = useState<DistRes | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [wait, setWait] = useState(false);
  const key = JSON.stringify([sid, prep.scale, prep.clip, prep.rows.map((r) => [r.name, r.transform, r.cofactor])]);
  useEffect(() => {
    if (!prep.rows.length) { setRes(null); setErr(null); return; }
    let stale = false;
    setWait(true);
    const id = window.setTimeout(() => {
      post<DistRes>("/api/guided/distributions", { sample_id: sid, prep: { ...prep, block: false, pca: 0 } })
        .then((r) => { if (!stale) { setRes(r); setErr(null); setWait(false); } })
        .catch((e) => { if (!stale) { setRes(null); setErr(e instanceof Error ? e.message : String(e)); setWait(false); } });
    }, 500);
    return () => { stale = true; window.clearTimeout(id); };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  if (!prep.rows.length) return null;
  const W = 190, H = 70;
  return (
    <div className="guide-dists">
      <div className="label">{pick(<>選んだ {prep.rows.length} 項目の分布(変換とスケーリングのあと){wait ? " · 更新中…" : ""}</>, <>Distributions of the {prep.rows.length} selected parameters (after transform and scaling){wait ? " · updating…" : ""}</>)}</div>
      {err && <div className="wiz-msg bad">{err}</div>}
      {res && (
        <div className="guide-dist-grid">
          {res.features.map((f) => {
            const max = Math.max(1, ...f.counts), bw = W / f.counts.length;
            const zero = f.lo < 0 && f.hi > 0 ? (-f.lo / (f.hi - f.lo)) * W : null;
            return (
              <figure key={f.name} title={pick(`${f.name}: 変換 ${f.transform === "none" ? "なし" : f.transform}、範囲 ${f.lo.toFixed(2)} 〜 ${f.hi.toFixed(2)}${f.clipped > 0 ? `、クリップされたイベント ${(100 * f.clipped).toFixed(1)}%` : ""}`, `${f.name}: transform ${f.transform === "none" ? "none" : f.transform}, range ${f.lo.toFixed(2)} to ${f.hi.toFixed(2)}${f.clipped > 0 ? `, clipped events ${(100 * f.clipped).toFixed(1)}%` : ""}`)}>
                <figcaption>{labelOf(f.name)} <span className="muted">{f.transform === "none" ? lbl("変換なし") : f.transform}</span>{f.clipped > 0.01 && <span className="guide-diff">{pick(" クリップ ", " clipped ")}{(100 * f.clipped).toFixed(0)}%</span>}</figcaption>
                <svg viewBox={`0 0 ${W} ${H + 12}`} role="img" aria-label={pick(`${f.name} の分布`, `Distribution of ${f.name}`)}>
                  {f.counts.map((c, i) => <rect key={i} x={i * bw} width={Math.max(bw - 0.4, 0.6)} y={H - (H * c) / max} height={(H * c) / max} />)}
                  {zero !== null && <line x1={zero} x2={zero} y1={0} y2={H} />}
                  <text x={0} y={H + 10}>{f.lo.toFixed(1)}</text><text x={W} y={H + 10} textAnchor="end">{f.hi.toFixed(1)}</text>
                </svg>
              </figure>
            );
          })}
        </div>
      )}
      <Help>{pick(<>横軸はスケーリング後の値(0 = その項目の中央値、縦線が 0)、縦軸はイベント数です。山が 2 つ以上に分かれている項目は、細胞を分ける手がかりになります。端に高い棒が立っている項目は、クリップの上限・下限に値が集まっています(割合が大きいときは、変換や cofactor、クリップの値を見直してください)。1 本の棒に集中している項目は、ほとんど情報を持ちません。</>,
        <>The horizontal axis is the value after scaling (0 = the median of the parameter; the vertical line marks 0), the vertical axis the number of events. A parameter whose distribution splits into two or more peaks is a clue for separating cells. A tall bar at an edge means values have collected at the upper or lower clip limit (when the fraction is large, reconsider the transform, the cofactor or the clip value). A parameter concentrated in a single bar carries almost no information.</>)}</Help>
    </div>
  );
}

const KEY = (s: Sample) => `cytowb.guided2.${s.name}`; // 2: the cofactor default follows the kind of instrument

export function Guided({ app, sample, target, setTarget, step, setStep, methods, flowvs, flowsomR, flowmeansR, spadeR, harmonyR, busy, guard, setBusy, onState, onNotice, onDone }: {
  app: AppState; sample: Sample; target: Sample; setTarget(id: string): void; step: number; setStep(n: number): void;
  methods: Methods | null; flowvs: boolean; flowsomR: boolean; flowmeansR: boolean; spadeR: boolean; harmonyR: boolean; busy: boolean;
  guard(what: string, fn: () => Promise<void>): Promise<void>; setBusy(t: string | null): void; onState(s: AppState): void; onNotice(t: string): void;
  onDone(r: { cluster: string | null; x: string | null; y: string | null }): void;
}) {
  // step 1: which samples. One sample as it is, or several (or one population, or a subsample) merged into a new sample
  const groups = app.groups.slice(1).map((g) => g.name);  // without "All Samples"
  const [pickedS, setPickedS] = useState<Record<string, boolean>>(() => Object.fromEntries(app.samples.filter((s) => s.id === sample.id || !sample.groups.length || sample.groups.some((g) => s.groups.includes(g))).map((s) => [s.id, true])));
  const [pop, setPop] = useState("");
  const [maxN, setMaxN] = useState("20000");
  const [merged, setMerged] = useState<{ key: string; id: string } | null>(null);
  const chosen = app.samples.filter((s) => pickedS[s.id]);
  const pops = chosen.length ? [...new Set(chosen[0].gates.map((g) => g.name))].filter((n) => chosen.every((s) => s.gates.some((g) => g.name === n))) : [];
  const usePop = pops.includes(pop) ? pop : "";
  const cap = maxN.trim() ? Number(maxN) : null;
  const countOf = (s: Sample) => (usePop ? s.gates.find((g) => g.name === usePop)?.count ?? 0 : s.n_events);
  const total = chosen.reduce((a, s) => a + (cap ? Math.min(cap, countOf(s)) : countOf(s)), 0);
  const direct = chosen.length === 1 && !usePop && (!cap || chosen[0].n_events <= cap);
  const mergeKey = `${chosen.map((s) => s.id).join(",")}|${usePop}|${cap}`;
  const fromSamples = () => guard(direct ? pick("サンプルを準備しています…", "Preparing the sample…") : pick(`${chosen.length} サンプルをまとめています…`, `Merging ${chosen.length} samples…`), async () => {
    if (direct) setTarget(chosen[0].id);
    else if (merged && merged.key === mergeKey && app.samples.some((s) => s.id === merged.id)) setTarget(merged.id);
    else {
      const items = chosen.map((s) => ({ sample_id: s.id, gate_id: usePop ? s.gates.find((g) => g.name === usePop)?.id ?? null : null }));
      const name = `${(chosen[0].group || "merged").replace(/[^\w.-]+/g, "_")}_${usePop ? usePop.replace(/[^\w.-]+/g, "_") + "_" : ""}merged`;
      const c = await post<AppState & { sample_id: string }>("/api/derive/concatenate", { items, name, max_per_sample: cap, seed: 0, keywords: [] });
      onState({ samples: c.samples, transforms: c.transforms, synced: c.synced, groups: c.groups });
      setMerged({ key: mergeKey, id: c.sample_id }); setTarget(c.sample_id);
      onNotice(pick(`${chosen.length} サンプルを 1 つにまとめました(${c.samples.find((o) => o.id === c.sample_id)?.name}、グループ「Concatenated」)。元のサンプルは変わりません`,
        `Merged ${chosen.length} samples into one (${c.samples.find((o) => o.id === c.sample_id)?.name}, group "Concatenated"). The original samples are unchanged`));
    }
    setStep(1);
  });
  const [rows, setRows] = useState<GRow[]>([]);
  const [scaleType, setScaleType] = useState("channel");
  const [cofactor, setCofactor] = useState("");  // "" = the recommended value for the kind of instrument
  const [inst, setInst] = useState("");
  const [harmonyOn, setHarmonyOn] = useState(false);
  const [harmonyBy, setHarmonyBy] = useState("sample");
  const [showAll, setShowAll] = useState(false);
  const [sel, setSel] = useState<Record<string, boolean>>({});
  const [scores, setScores] = useState<Record<string, number>>({});
  const [metric, setMetric] = useState("dip");
  const [topN, setTopN] = useState("20");
  const [balance, setBalance] = useState(true);
  const [skip, setSkip] = useState(true);
  const [scale, setScale] = useState("robust_mad");
  const [clip, setClip] = useState("5");
  const [block, setBlock] = useState(false);
  const [pcaOn, setPcaOn] = useState(false);
  const [nPcs, setNPcs] = useState("20");
  const [info, setInfo] = useState<PrepInfo | null>(null);
  const [reduce, setReduce] = useState<"umap" | "tsne" | "optsne" | "pacmap" | "">("umap");
  const [clus, setClus] = useState<"flowsom" | "leiden" | "phenograph" | "flowmeans" | "spade" | "">("flowsom");
  const [params, setParams] = useState<Record<string, Record<string, string>>>({});
  const [seed, setSeed] = useState("0");
  const [autoK, setAutoK] = useState(true);  // FlowSOM: the number of clusters is chosen automatically by default, where R can do it
  const [maxK, setMaxK] = useState("30");
  // cofactors estimated by flowVS (or typed in) for MEM / CytoNorm: shared by the whole workspace
  const [cof, setCof] = useState<Record<string, { value: number; source: string }>>({});
  useEffect(() => { json<{ cofactors: typeof cof }>("/api/derive/cofactors").then((r) => setCof(r.cofactors)).catch(() => undefined); }, [target.id]);

  // classification -> distribution analysis -> suggested transforms applied: the starting point of every sample
  const fresh = async (id: string, cf: string) => {
    const c = await post<{ rows: GRow[]; scale_type: string; instrument: string; cofactor: number }>("/api/guided/classify", { sample_id: id, cofactor: Number(cf) || null });
    setInst(c.instrument); setCofactor(String(c.cofactor));
    const a = await post<{ rows: GRow[] }>("/api/guided/analyze", { sample_id: id, rows: c.rows, seed: 0 });
    return { scale_type: c.scale_type, rows: a.rows.map((r) => (r.include && r.suggestion && c.scale_type !== "scale" ? { ...r, transform: r.suggestion as GRow["transform"] } : r)) };
  };
  const take = (r: { rows: GRow[]; scale_type: string }) => {
    setRows(r.rows); setScaleType(r.scale_type); setInfo(null); setScores({});
    setSel(Object.fromEntries(r.rows.filter((o) => o.include && o.category === "fluorescence").map((o) => [o.name, true])));
  };
  // the table of this sample: restored from the browser, or classified afresh
  useEffect(() => {
    let stale = false;
    setInfo(null); setScores({});
    let saved: { rows: GRow[]; sel: Record<string, boolean>; scaleType: string; cofactor?: string; inst?: string } | null = null;
    try { saved = JSON.parse(localStorage.getItem(KEY(target)) ?? "null"); } catch { /* storage unavailable */ }
    const names = new Set([...target.channels.map((c) => c.name)]);
    if (saved && saved.rows?.length && saved.rows.every((r) => names.has(r.name) || / \((OLS|WLS|AutoSpectral|Poisson|NNLS)\)$/.test(r.name)) && saved.rows.length >= names.size) {
      setRows(saved.rows); setSel(saved.sel ?? {}); setScaleType(saved.scaleType ?? "channel"); setCofactor(saved.cofactor ?? ""); setInst(saved.inst ?? "");
      return;
    }
    fresh(target.id, "").then((r) => { if (!stale) take(r); }).catch(() => undefined);
    return () => { stale = true; };
  }, [target.id, target.channels.length]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (rows.length) try { localStorage.setItem(KEY(target), JSON.stringify({ rows, sel, scaleType, cofactor, inst })); } catch { /* ignore */ } }, [rows, sel, scaleType, cofactor, inst]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (methods) setParams(Object.fromEntries(Object.entries(methods).map(([m, d]) => [m, Object.fromEntries(Object.entries(d.params).map(([k, v]) => [k, String(v)]))]))); }, [methods]);

  const used = useMemo(() => rows.filter((r) => r.include), [rows]);
  const picked = useMemo(() => used.filter((r) => sel[r.name]), [used, sel]);
  const analyzed = used.some((r) => r.suggestion !== undefined);
  const differs = used.filter((r) => r.suggestion && r.suggestion !== r.transform).length;
  const upd = (name: string, patch: Partial<GRow>) => { setRows((p) => p.map((r) => (r.name === name ? { ...r, ...patch } : r))); setInfo(null); };
  const shown = showAll ? rows : rows.filter((r) => r.include || !["exclude", "raw_spectrum"].includes(r.category));
  // Harmony: only for a merged sample (it has SampleID) with PCA on. The batch is the source sample or one of its keywords
  const isMerged = target.channels.some((c) => c.name === "SampleID");
  const batchKeys = useMemo(() => {
    const keys = [...new Set(app.samples.flatMap((s) => Object.keys(s.keywords)))].filter((k) => !k.startsWith("CYTOWB_") && (!k.startsWith("$") || k === "$DATE") && k !== "CSV");
    return keys.filter((k) => new Set(app.samples.map((s) => s.keywords[k]).filter(Boolean)).size >= 2).sort((a, b) => (a === "Batch" ? -1 : b === "Batch" ? 1 : a.localeCompare(b)));
  }, [app.samples]);
  const useHarmony = harmonyOn && harmonyR && pcaOn && isMerged;
  const prep = () => ({ rows: picked, scale, clip: Number(clip) || 5, block, pca: pcaOn ? Math.max(2, Number(nPcs) || 0) : 0, harmony: useHarmony ? harmonyBy : null, seed: Number(seed) || 0 });
  const counts = (list: GRow[]) => { const m: Record<string, number> = {}; list.forEach((r) => { m[CAT[r.category] ?? r.category] = (m[CAT[r.category] ?? r.category] ?? 0) + 1; }); return Object.entries(m).map(([k, v]) => `${k} ${v}`).join(pick("、", ", ")); };

  const reclassify = (cf: string) => guard(pick("項目を分類し、分布を調べています…", "Classifying parameters and examining distributions…"), async () => { take(await fresh(target.id, cf)); });
  const analyze = () => guard(pick("分布を調べています…", "Examining distributions…"), async () => {
    const r = await post<{ rows: GRow[] }>("/api/guided/analyze", { sample_id: target.id, rows, seed: Number(seed) || 0 });
    setRows(r.rows);
  });
  const arcs = used.filter((r) => r.transform === "arcsinh");
  const cofDiff = arcs.filter((r) => cof[r.name] && cof[r.name].value !== r.cofactor);
  const takeCof = (c: typeof cof, only?: string[]) => {
    setRows((p) => p.map((r) => (r.include && r.transform === "arcsinh" && c[r.name] && (!only || only.includes(r.name)) ? { ...r, cofactor: Math.round(c[r.name].value * 10) / 10 } : r)));
    setInfo(null); setScores({});
  };
  const estimate = () => guard(pick(`flowVS で ${arcs.length} 項目の cofactor を推定しています…(1 項目あたり 1 分ほどかかります)`, `Estimating the cofactors of ${arcs.length} parameters with flowVS… (about 1 minute per parameter)`), async () => {
    const names = arcs.map((r) => r.name);
    const r = await post<{ estimated: Record<string, number | null>; cofactors: typeof cof }>("/api/derive/cofactors/estimate", { sample_id: target.id, channels: names });
    setCof(r.cofactors);
    const ok = names.filter((n) => r.estimated[n] != null), failed = names.filter((n) => r.estimated[n] == null);
    takeCof(r.cofactors, ok);
    onNotice(pick(`flowVS: ${ok.length} 項目の cofactor を推定して表に入れました${failed.length ? `。推定できなかった項目は元の値のままです: ${failed.join(", ")}` : ""}`,
      `flowVS: estimated the cofactors of ${ok.length} parameters and entered them in the table${failed.length ? `. Parameters that could not be estimated keep their previous values: ${failed.join(", ")}` : ""}`));
  });
  const applySuggestions = () => { setRows((p) => p.map((r) => (r.include && r.suggestion ? { ...r, transform: r.suggestion as GRow["transform"] } : r))); setInfo(null); };
  const selectTop = () => guard(pick("特徴を選んでいます…", "Selecting features…"), async () => {
    const r = await post<{ selected: string[]; scores: Record<string, number>; flagged: string[] }>("/api/guided/select", {
      sample_id: target.id, rows, metric, n: Number(topN) || 20, balance, skip_flagged: skip, seed: Number(seed) || 0 });
    setSel(Object.fromEntries(r.selected.map((n) => [n, true]))); setScores(r.scores); setInfo(null);
  });
  const preset = (cats: string[] | null) => { setSel(Object.fromEntries(used.filter((r) => !cats || cats.includes(r.category)).map((r) => [r.name, true]))); setInfo(null); };
  const check = () => guard(pick("変換・スケーリング" + (pcaOn ? "・PCA" : "") + (useHarmony ? "・Harmony" : "") + "を確かめています…", "Checking transform, scaling" + (pcaOn ? ", PCA" : "") + (useHarmony ? ", Harmony" : "") + "…"), async () => {
    setInfo(await post<PrepInfo>("/api/guided/prepare", { sample_id: target.id, prep: prep() }));
  });
  const run = async () => {
    const todo = [reduce, clus].filter(Boolean) as RunMethod[];
    let cluster: string | null = null, x: string | null = null, y: string | null = null, n = 0;
    const notes: string[] = [];
    await guard(pick("計算しています…", "Computing…"), async () => {
      for (const m of todo) {
        n += 1;  // outside pick(): both texts are evaluated
        setBusy(pick(`${n} / ${todo.length}  ${METHOD[m]} を計算しています…(${picked.length} 項目、${target.n_events.toLocaleString()} イベント)`,
          `${n} / ${todo.length}  Computing ${METHOD[m]}… (${picked.length} parameters, ${target.n_events.toLocaleString()} events)`));
        const auto = m === "flowsom" && autoK && flowsomR;
        const r = await post<AppState & { parameters: string[]; n_clusters: number | null; auto_k: { k: number; version: string } | null }>("/api/derive/run", {
          sample_id: target.id, method: m, params: Object.fromEntries(Object.entries(params[m] ?? {}).map(([k, v]) => [k, Number(v)])), seed: Number(seed) || 0, prep: prep(),
          auto_k: auto ? Number(maxK) || 30 : 0 });
        onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
        if (r.n_clusters) { cluster = r.parameters[0]; notes.push(pick(`${METHOD[m].split("(")[0]} ${r.n_clusters} クラスタ${r.auto_k ? "(自動で決めた数。目安です)" : ""}`, `${METHOD[m].split("(")[0].trim()} ${r.n_clusters} clusters${r.auto_k ? " (number chosen automatically; a guide value)" : ""}`)); }
        else { [x, y] = r.parameters; notes.push(METHOD[m].split("(")[0].trim()); }
      }
      onNotice(pick(`${picked.length} 項目${pcaOn ? (useHarmony ? "(PCA + Harmony)" : "(PCA あり)") : ""}で ${notes.join("、")} を計算しました。新しい項目(${[x, y, cluster].filter(Boolean).join("、")})は軸の選択肢の「その他」にあります`,
        `Computed ${notes.join(", ")} on ${picked.length} parameters${pcaOn ? (useHarmony ? " (PCA + Harmony)" : " (with PCA)") : ""}. The new parameters (${[x, y, cluster].filter(Boolean).join(", ")}) are under "Other" in the axis choices`));
      onDone({ cluster, x, y });
    });
  };

  const nav = (
    <div className="unmix-row guide-nav">
      <button type="button" disabled={step === 0} onClick={() => setStep(step - 1)}>{lbl("← 戻る")}</button>
      {step === 0 && <button type="button" className="guide-next" disabled={busy || !chosen.length || !total} onClick={() => void fromSamples()}>{lblf("次へ: {0} →", STEPS[1])}</button>}
      {step > 0 && step < STEPS.length - 1 && <button type="button" className="guide-next" disabled={busy || (step >= 2 && !picked.length)} onClick={() => setStep(step + 1)}>{lblf("次へ: {0} →", STEPS[step + 1])}</button>}
    </div>
  );
  const maxScore = Math.max(1e-12, ...used.map((r) => scores[r.name] ?? 0));
  const flatWarn = info?.flat.length ? <div className="wiz-msg warn">{pick("ばらつきが 0 の項目があります(そのまま使われますが情報を持ちません): ", "Some parameters have zero variance (they are used as they are but carry no information): ")}{info.flat.join(", ")}</div> : null;

  return (
    <>
      {step === 0 && (
        <>
          <div className="note">{pick(<>解析するサンプルを選びます。複数のサンプルは 1 つにまとめてから計算します。どの手順も既定値が入っているので、変えるところがなければ「次へ」で進んでください。</>,
            <>Choose the samples to analyse. Several samples are merged into one before the computation. Every step has default values, so if there is nothing to change, go on with Next.</>)}</div>
          <Help>{pick(<>まとめたサンプルは新しいサンプルとして一覧(グループ「Concatenated」)に加わり、元のサンプルは変わりません。どのサンプル由来かは SampleID という項目で分かり、あとで分け直せます。イベントが多いほど時間がかかるので、多いサンプルは無作為に間引きます(空欄にすると全部使います)。先にゲートで生細胞などを選んでおくと、その集団だけを解析できます。前に計算した結果(UMAP など)を持つサンプルを選んだ場合、その結果はまとめたサンプルには引き継ぎません。</>,
            <>The merged sample is added to the list as a new sample (group &quot;Concatenated&quot;); the original samples are unchanged. The SampleID parameter tells which sample each event came from, so the events can be split again later. More events take longer, so samples with many events are randomly downsampled (leave the field empty to use all events). If you first select, for example, live cells with a gate, only that population is analysed. If you choose samples that have earlier results (UMAP etc.), those results are not carried over to the merged sample.</>)}</Help>
          <div className="unmix-row">
            {groups.map((g) => <button key={g} type="button" onClick={() => setPickedS(Object.fromEntries(app.samples.filter((s) => s.groups.includes(g)).map((s) => [s.id, true])))}>{lblf("グループ「{0}」を選ぶ", g)}</button>)}
            <button type="button" onClick={() => setPickedS(Object.fromEntries(app.samples.map((s) => [s.id, true])))}>{lbl("全部")}</button>
            <button type="button" onClick={() => setPickedS({})}>{lbl("全部外す")}</button>
          </div>
          <div className="adv-chans" role="group" aria-label={lbl("解析するサンプル")}>
            {app.samples.map((s) => (
              <label key={s.id} className="check"><input type="checkbox" checked={!!pickedS[s.id]} onChange={(e) => setPickedS((p) => ({ ...p, [s.id]: e.target.checked }))} /><span>{s.name}<span className="muted num">({s.n_events.toLocaleString()})</span></span></label>
            ))}
          </div>
          <div className="unmix-row">
            <label className="check"><span>{lbl("集団")}</span>
              <select aria-label={lbl("解析する集団")} value={usePop} onChange={(e) => setPop(e.target.value)}>
                <option value="">{lbl("すべてのイベント")}</option>{pops.map((n) => <option key={n} value={n}>{n}</option>)}
              </select>
            </label>
            <label className="check"><span>{lbl("1 サンプルあたり最大")}</span><input aria-label={lbl("1 サンプルあたりの最大イベント数")} className="num" value={maxN} onChange={(e) => setMaxN(e.target.value)} placeholder={lbl("すべて")} /><span>{lbl("イベント")}</span></label>
            <span className="note">{pick(<>{chosen.length} サンプル、合計 {total.toLocaleString()} イベント{direct ? "(このサンプルをそのまま使います)" : chosen.length ? "(1 つにまとめた新しいサンプルを作ります)" : ""}</>,
              <>{chosen.length} samples, {total.toLocaleString()} events in total{direct ? " (this sample is used as it is)" : chosen.length ? " (a new merged sample will be made)" : ""}</>)}</span>
          </div>
        </>
      )}
      {step > 0 && <div className="unmix-row"><span className="note">{lbl("対象:")} <strong>{target.name}</strong>{pick(<>({target.n_events.toLocaleString()} イベント) · 採用 {used.length} 項目({counts(used)}) · 解析に使う {picked.length} 項目</>,
        <> ({target.n_events.toLocaleString()} events) · {used.length} parameters in use ({counts(used)}) · {picked.length} parameters for the analysis</>)}</span></div>}

      {step === 1 && (
        <>
          <div className="note">{pick(<>解析に使う項目を決め、項目ごとの変換を決めます。名前から自動で分類してあります。パルス形状(-H / -W / -T)、生の検出器、装置の管理項目は使いません。</>,
            <>Decide which parameters to use and the transform of each. They have been classified automatically from their names. Pulse shape (-H / -W / -T), raw detectors and the instrument&apos;s housekeeping parameters are not used.</>)}</div>
          <Help>{pick(<>
            SCALA の CYTOMETRY と同じ規則です。蛍光は arcsinh(値 ÷ cofactor)で、cofactor の既定は機種の種類で決めます: スペクトル 6000、従来型のフローサイトメーター 150、マスサイトメーター 5(cyCombine の推奨値、Pedersen 2022)。機種の種類はファイルの機種名と項目名から判定しているので、違うときは選び直してください。「flowVS で cofactor を推定」(R がある環境のみ)か「保存済みの cofactor を使う」で、項目ごとにデータから推定した値に替えられます(MEM・CytoNorm と共通の値。緑の枠が推定値や保存済みの値と同じもの)。5 未満や 5,000 超の推定値は確かめてください。散乱光と大きさ・強度・モーメントの形態指標は log(1 + 値)、0〜1 の比率は変換なし。自家蛍光と、チップ上の位置を表す Center of Mass は既定で外します。
            「分布を調べる」は、歪度(|値| が 0.5 を超えると偏りあり)、負の値の有無、変換後の多峰性(Hartigan の dip 検定、5,000 イベントを無作為に抜き出し)、品質の印を出し、変換を提案します。
            品質の印: 上限に集中 = 値の幅の上位 1% に 5% 超のイベント、最大値に集中 = 最大値に 1% 超、0 に集中 = 0 に 5% 超(画像の切り出し失敗や陰性細胞)、幅が狭い = (最大 − 最小) ÷ 中央値が 0.1 未満。
          </>, <>
            The same rules as CYTOMETRY in SCALA. Fluorescence uses arcsinh(value ÷ cofactor); the default cofactor is set by the kind of instrument: spectral 6000, conventional flow cytometer 150, mass cytometer 5 (the values recommended by cyCombine, Pedersen 2022). The kind of instrument is judged from the instrument name in the file and the parameter names, so choose it again if it is wrong. With &quot;Estimate cofactors with flowVS&quot; (only where R is available) or &quot;Use saved cofactors&quot;, the value of each parameter can be replaced by one estimated from the data (values shared with MEM and CytoNorm; a green frame marks a value equal to the estimated or saved one). Check estimates below 5 or above 5,000. Scatter and the size, intensity and moment morphology features use log(1 + value); ratios between 0 and 1 are not transformed. Autofluorescence and Center of Mass, which gives the position on the chip, are left out by default.
            &quot;Examine distributions&quot; reports the skewness (|value| above 0.5 means skewed), whether there are negative values, multimodality after the transform (Hartigan&apos;s dip test on 5,000 randomly sampled events) and quality flags, and suggests a transform.
            Quality flags: Crowded near the top = more than 5% of events in the top 1% of the value range; Crowded at the maximum = more than 1% at the maximum value; Crowded at 0 = more than 5% at 0 (failed image segmentation or negative cells); Narrow range = (maximum − minimum) ÷ median below 0.1.
          </>)}</Help>
          {scaleType === "scale" && <div className="wiz-msg warn">{pick(<>この CSV は FlowJo の scale values(表示用に変換済みの値)と判定しました。二重に変換しないよう、変換はすべて「なし」にしてあります。</>,
            <>This CSV was judged to contain FlowJo scale values (values already transformed for display). To avoid transforming twice, all transforms are set to None.</>)}</div>}
          <div className="unmix-row">
            <label className="check" title={inst ? pick(`このサンプルは「${INSTRUMENT[inst] ?? inst}」と判定しました`, `This sample was judged to be "${INSTRUMENT[inst] ?? inst}"`) : undefined}><span>{lbl("機種の種類(arcsinh の cofactor)")}</span>
              <select aria-label={lbl("cofactor の既定")} value={cofactor} onChange={(e) => { setCofactor(e.target.value); void reclassify(e.target.value); }}>
                {!["6000", "150", "5"].includes(cofactor) && <option value={cofactor}>{cofactor || lbl("判定中…")}</option>}
                <option value="6000">{lbl("スペクトル(6000)")}{inst === "spectral" ? pick(" — 判定", " — detected") : ""}</option><option value="150">{lbl("従来型のフローサイトメーター(150)")}{inst === "conventional" ? pick(" — 判定", " — detected") : ""}</option><option value="5">{lbl("マスサイトメーター(5)")}{inst === "mass" ? pick(" — 判定", " — detected") : ""}</option>
              </select>
            </label>
            <button type="button" className="plain" disabled={busy || !used.length} onClick={() => void analyze()}>{lbl("分布を調べる")}</button>
            <button type="button" disabled={busy || !differs} onClick={applySuggestions} title={pick("提案された変換を、採用している全項目に適用します", "Applies the suggested transforms to all parameters in use")}>{differs ? lblf("提案を適用({0})", differs) : lbl("提案を適用")}</button>
            {flowvs && <button type="button" disabled={busy || !arcs.length} onClick={() => void estimate()} title={pick("arcsinh にしている採用項目の cofactor を、flowVS(Azad 2016)でこのサンプルから推定します。推定値は MEM・CytoNorm と共通で保存されます", "Estimates, from this sample, the cofactors of the parameters in use that are on arcsinh, with flowVS (Azad 2016). The estimates are saved and shared with MEM and CytoNorm")}>{lblf("flowVS で cofactor を推定({0})", arcs.length)}</button>}
            {cofDiff.length > 0 && <button type="button" disabled={busy} onClick={() => takeCof(cof)} title={pick("MEM・CytoNorm 用に保存してある cofactor(flowVS の推定値か手入力)を、この表に入れます", "Enters the cofactors saved for MEM and CytoNorm (flowVS estimates or typed in) in this table")}>{lblf("保存済みの cofactor を使う({0})", cofDiff.length)}</button>}
            <button type="button" disabled={busy} onClick={() => void reclassify("")} title={pick("分類・変換・採否・cofactor を最初の状態に戻します", "Resets the classification, transforms, use and cofactors to the initial state")}>{lbl("最初の分類に戻す")}</button>
            <label className="check"><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} /><span>{lblf("使わない項目も表示({0})", rows.length - shown.length + (showAll ? rows.filter((r) => !r.include && ["exclude", "raw_spectrum"].includes(r.category)).length : 0))}</span></label>
          </div>
          <div className="table-wrap guide-table">
            <table className="grid-table">
              <thead><tr><th>{lbl("採用")}</th><th>{lbl("項目")}</th><th>{lbl("種類")}</th><th>{lbl("変換")}</th><th>cofactor</th><th>{lbl("提案")}</th><th>{lbl("歪度")}</th><th>{lbl("範囲")}</th><th>{lbl("多峰性(dip の p)")}</th><th>{lbl("品質")}</th></tr></thead>
              <tbody>
                {shown.map((r) => (
                  <tr key={r.name} className={r.include ? "" : "muted-row"}>
                    <td><input type="checkbox" aria-label={pick(`${r.name} を採用`, `Use ${r.name}`)} checked={r.include} onChange={(e) => upd(r.name, { include: e.target.checked })} /></td>
                    <td title={r.note}>{r.label ? `${r.label} : ${r.name}` : r.name}{r.note ? " *" : ""}</td>
                    <td><select aria-label={pick(`${r.name} の種類`, `Kind of ${r.name}`)} value={r.category} onChange={(e) => upd(r.name, { category: e.target.value })}>{Object.entries(CAT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></td>
                    <td><select aria-label={pick(`${r.name} の変換`, `Transform of ${r.name}`)} value={r.transform} onChange={(e) => upd(r.name, { transform: e.target.value as GRow["transform"] })}><option value="arcsinh">arcsinh</option><option value="log">{lbl("log(1 + 値)")}</option><option value="none">{lbl("なし")}</option></select></td>
                    <td title={cof[r.name] ? pick(`保存済み: ${Math.round(cof[r.name].value * 10) / 10}(${cof[r.name].source === "flowVS" ? "flowVS の推定" : "手入力"})`, `Saved: ${Math.round(cof[r.name].value * 10) / 10} (${cof[r.name].source === "flowVS" ? "flowVS estimate" : "typed in"})`) : undefined}>{r.transform === "arcsinh" && <input aria-label={pick(`${r.name} の cofactor`, `Cofactor of ${r.name}`)} className={`num${cof[r.name] && Math.abs(cof[r.name].value - r.cofactor) < 0.06 ? " guide-est" : ""}`} defaultValue={r.cofactor} key={r.cofactor} onBlur={(e) => { const v = Number(e.target.value); if (v > 0 && v !== r.cofactor) upd(r.name, { cofactor: v }); else e.target.value = String(r.cofactor); }} />}{r.transform === "arcsinh" && (r.cofactor < 5 || r.cofactor > 5000) && <span className="guide-diff" title={pick("5 未満または 5,000 超です。分布を見て確かめてください(この境界は目安です)", "Below 5 or above 5,000. Check it against the distribution (this boundary is only a guide)")}> ⚠</span>}</td>
                    <td className={r.suggestion && r.suggestion !== r.transform ? "guide-diff" : "muted"}>{r.suggestion === "none" ? lbl("なし") : r.suggestion ?? ""}</td>
                    <td className="num">{num(r.skewness)}</td>
                    <td className="num">{r.range ? `${num(r.range[0], 1)}${pick(" 〜 ", " to ")}${num(r.range[1], 1)}` : ""}</td>
                    <td className="num">{r.dip_p == null ? "" : r.dip_p < 0.05 ? pick(`あり(${r.dip_p < 0.001 ? "<0.001" : r.dip_p.toFixed(3)})`, `yes (${r.dip_p < 0.001 ? "<0.001" : r.dip_p.toFixed(3)})`) : pick(`なし(${r.dip_p.toFixed(2)})`, `no (${r.dip_p.toFixed(2)})`)}</td>
                    <td className={r.flags?.length ? "guide-flag" : ""}>{(r.flags ?? []).map((f) => FLAG[f] ?? f).join(pick("、", ", "))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {!analyzed && <div className="note">{pick(<>「分布を調べる」を押すと、提案・歪度・範囲・多峰性・品質の列が埋まります(任意ですが、次の「特徴の選択」で品質の印を使います)。</>,
            <>&quot;Examine distributions&quot; fills the columns Suggestion, Skewness, Range, Multimodality and Quality (optional, but the next step, Feature selection, uses the quality flags).</>)}</div>}
        </>
      )}

      {step === 2 && (
        <>
          <div className="note">{pick(<>手順 2 で採用にした {used.length} 項目から、次元圧縮とクラスタリングに使う特徴を選びます。</>, <>From the {used.length} parameters marked Use in step 2, choose the features for dimensionality reduction and clustering.</>)}</div>
          <Help>{pick(<>
            「上位 N を選ぶ」は、変換後の値で各項目に点数を付けて上から選びます。点数は dip 統計量(多峰性。集団が分かれる項目ほど高い)、CV、MAD、分散から選べます。
            「種類の釣り合いをとる」が入っていると、蛍光マーカーは順位にかかわらず全部選び、散乱光は上位 3 つまで、残りを形態指標から点数順に選びます(外すと全項目を点数だけで並べ、数の多い形態指標に偏りやすくなります)。
            「品質の印がある項目を除く」は、手順 2 の「分布を調べる」で印が付いた項目を候補から外します(画像の切り出し失敗などによる見かけの二峰性が上位を占めるのを防ぎます)。
          </>, <>
            &quot;Select the top N&quot; scores each parameter on its transformed values and selects from the top. The score can be the dip statistic (multimodality; higher for parameters that separate populations), the CV, the MAD or the variance.
            With &quot;Balance the kinds&quot; on, all fluorescence markers are selected regardless of rank, scatter up to the top 3, and the rest from the morphology features in order of score (when it is off, all parameters are ranked by score alone, which tends to favour the more numerous morphology features).
            &quot;Leave out flagged parameters&quot; removes the parameters flagged by &quot;Examine distributions&quot; in step 2 from the candidates (this stops apparent bimodality caused by, for example, failed image segmentation from taking the top places).
          </>)}</Help>
          <div className="unmix-row">
            <span className="label">{lbl("種類で選ぶ")}</span>
            {PRESETS.map(([t, tip, cats]) => <button key={t} type="button" title={tip} onClick={() => preset(cats)}>{t}</button>)}
            <button type="button" onClick={() => { setSel({}); setInfo(null); }}>{lbl("全部外す")}</button>
          </div>
          <div className="unmix-row">
            <span className="label">{lbl("ばらつきで選ぶ")}</span>
            <label className="check"><span>{lbl("上位")}</span><input aria-label={lbl("選ぶ特徴の数")} className="num" value={topN} onChange={(e) => setTopN(e.target.value)} /></label>
            <label className="check"><span>{lbl("点数")}</span>
              <select aria-label={lbl("点数の付け方")} value={metric} onChange={(e) => setMetric(e.target.value)}>
                <option value="dip">{lbl("dip 統計量(多峰性)")}</option><option value="cv">{lbl("CV(変動係数)")}</option><option value="mad">MAD</option><option value="var">{lbl("分散")}</option>
              </select>
            </label>
            <label className="check"><input type="checkbox" checked={balance} onChange={(e) => setBalance(e.target.checked)} /><span>{lbl("種類の釣り合いをとる")}</span></label>
            <label className="check"><input type="checkbox" checked={skip} onChange={(e) => setSkip(e.target.checked)} /><span>{lbl("品質の印がある項目を除く")}</span></label>
            <button type="button" className="plain" disabled={busy || !used.length} onClick={() => void selectTop()}>{lbl("上位 N を選ぶ")}</button>
          </div>
          {skip && !analyzed && <div className="wiz-msg warn">{pick(<>まだ分布を調べていないので、品質の印は付いていません。手順 2 の「分布を調べる」を先に実行してください。</>, <>Distributions have not been examined yet, so there are no quality flags. Run &quot;Examine distributions&quot; in step 2 first.</>)}</div>}
          <div className="table-wrap guide-table">
            <table className="grid-table">
              <thead><tr><th>{lbl("使う")}</th><th>{lbl("項目")}</th><th>{lbl("種類")}</th><th>{lbl("変換")}</th><th>{lbl("点数")}</th><th>{lbl("品質")}</th></tr></thead>
              <tbody>
                {[...used].sort((a, b) => (scores[b.name] ?? -1) - (scores[a.name] ?? -1)).map((r) => (
                  <tr key={r.name} className={sel[r.name] ? "" : "muted-row"}>
                    <td><input type="checkbox" aria-label={pick(`${r.name} を使う`, `Use ${r.name}`)} checked={!!sel[r.name]} onChange={(e) => { setSel((p) => ({ ...p, [r.name]: e.target.checked })); setInfo(null); }} /></td>
                    <td>{r.label ? `${r.label} : ${r.name}` : r.name}</td><td>{CAT[r.category] ?? r.category}</td><td>{r.transform === "none" ? lbl("なし") : r.transform}</td>
                    <td className="guide-score">{scores[r.name] != null && <><span className="bar" style={{ width: `${(100 * scores[r.name]) / maxScore}%` }} /><span className="num">{scores[r.name].toPrecision(3)}</span></>}</td>
                    <td className={r.flags?.length ? "guide-flag" : ""}>{(r.flags ?? []).map((f) => FLAG[f] ?? f).join(pick("、", ", "))}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Dists sid={target.id} prep={{ rows: picked, scale, clip: Number(clip) || 5 }} labelOf={(n) => { const r = rows.find((o) => o.name === n); return r?.label || n.replace(/-A$/, ""); }} />
        </>
      )}

      {step === 3 && (
        <>
          <div className="note">{pick(<>選んだ {picked.length} 項目({counts(picked)})の大きさをそろえます。既定は中央値と MAD によるロバスト z スコアで、|z| が 5 を超える値は 5 に丸めます。</>,
            <>Brings the {picked.length} selected parameters ({counts(picked)}) to a common scale. The default is a robust z-score with the median and MAD; values with |z| above 5 are clipped to 5.</>)}</div>
          <Help>{pick(<>
            ロバスト z スコア =(値 − 中央値)÷ MAD(正規分布で標準偏差に一致する係数つき)。外れ値や裾の長いマーカーに引きずられにくい方法です。IQR は(値 − 中央値)÷ 四分位範囲。標準の z スコアは平均と標準偏差を使い、Seurat の ScaleData と同じく上側だけを丸めます。
            ブロック重み付けは、蛍光・散乱光・形態の 3 群それぞれを √(その群の項目数)で割り、群の合計の重みをそろえます。形態指標が蛍光マーカーよりずっと多いとき(例: 51 対 8)に入れてください。
            目安: 蛍光のみ / 蛍光 + 散乱光 = MAD・重み付けなし・クリップ 5〜6。全部入り(形態を統合)= MAD・重み付けあり・クリップ 5〜6。形態のみ = MAD か標準・クリップ 5〜10。
          </>, <>
            Robust z-score = (value − median) ÷ MAD (with the factor that makes it equal to the standard deviation for a normal distribution). It is less influenced by outliers and long-tailed markers. IQR is (value − median) ÷ interquartile range. The standard z-score uses the mean and standard deviation and, like Seurat&apos;s ScaleData, clips only the upper side.
            Block weighting divides each of the three groups — fluorescence, scatter and morphology — by √(number of parameters in the group), so that the groups get the same total weight. Turn it on when there are many more morphology features than fluorescence markers (e.g. 51 to 8).
            Guide: fluorescence only / fluorescence + scatter = MAD, no weighting, clip 5–6. Everything (morphology integrated) = MAD, with weighting, clip 5–6. Morphology only = MAD or standard, clip 5–10.
          </>)}</Help>
          <div className="unmix-row">
            <label className="check"><span>{lbl("方法")}</span>
              <select aria-label={lbl("スケーリングの方法")} value={scale} onChange={(e) => { setScale(e.target.value); setInfo(null); }}>
                <option value="robust_mad">{lbl("ロバスト z スコア(中央値 / MAD)— 推奨")}</option><option value="robust_iqr">{lbl("ロバスト z スコア(中央値 / IQR)")}</option><option value="standard">{lbl("標準の z スコア(平均 / 標準偏差)")}</option>
              </select>
            </label>
            <label className="check"><span>{lbl("|z| のクリップ")}</span><input aria-label={lbl("クリップ")} className="num" value={clip} onChange={(e) => { setClip(e.target.value); setInfo(null); }} /></label>
            <label className="check"><input type="checkbox" checked={block} onChange={(e) => { setBlock(e.target.checked); setInfo(null); }} /><span>{lbl("ブロック重み付け(群ごとに ÷ √項目数)")}</span></label>
          </div>
          <Dists sid={target.id} prep={{ rows: picked, scale, clip: Number(clip) || 5 }} labelOf={(n) => { const r = rows.find((o) => o.name === n); return r?.label || n.replace(/-A$/, ""); }} />
          {!block && picked.filter((r) => r.category.startsWith("morphology")).length > 2 * Math.max(1, picked.filter((r) => r.category === "fluorescence").length) && picked.some((r) => r.category === "fluorescence") &&
            <div className="wiz-msg warn">{pick(<>形態指標が蛍光マーカーの 2 倍より多く選ばれています。ブロック重み付けを入れないと、形態が結果を左右しやすくなります。</>, <>More than twice as many morphology features as fluorescence markers are selected. Without block weighting, morphology tends to dominate the result.</>)}</div>}
        </>
      )}

      {step === 4 && (
        <>
          <div className="note">{pick(<>項目が少ないとき(30 以下が目安)は PCA を使わず、スケーリングした値をそのまま次へ渡せます。多いときは PCA で主成分にまとめます。</>,
            <>With few parameters (30 or fewer as a guide), the scaled values can be passed on as they are, without PCA. With many, PCA condenses them into principal components.</>)}</div>
          <Help>{pick(<>
            PCA は、スケーリングした値を項目ごとに平均 0 に中心化してから計算します(ロバスト z スコアは中央値が 0 でも平均は 0 にならないため)。成分の数は(選んだ項目数 − 1)が上限です。「確かめる」で各成分の標準偏差が出るので、落ち方がなだらかになる手前までを目安にしてください。
            Harmony(Korsunsky 2019)は、PCA の座標をバッチ間でそろえる方法です。座標だけを動かし、マーカーの値は変えません。そのため UMAP とクラスタリングはそろいますが、蛍光強度(MFI)の比較には効きません。値そのものを補正したいときは、先に「バッチ補正」のタブで補正済みのサンプルを作り、手順 1 でそれを選んでください。バッチと条件が重なっている(例: 対照群はすべて 1 日目、処置群はすべて 2 日目)と、条件による本当の差まで消えることがあります。UMAP が重なって見えることは、補正が正しいことの証明にはなりません。
          </>, <>
            PCA is computed after centring each scaled parameter to mean 0 (a robust z-score has median 0 but its mean is not 0). The number of components is at most (number of selected parameters − 1). &quot;Check&quot; shows the standard deviation of each component; as a guide, keep the components up to where the decline levels off.
            Harmony (Korsunsky 2019) aligns the PCA coordinates between batches. It moves only the coordinates and does not change the marker values. UMAP and clustering are therefore aligned, but it does nothing for comparisons of fluorescence intensity (MFI). To correct the values themselves, first make corrected samples in the &quot;Batch correction&quot; tab and choose them in step 1. When batch and condition overlap (e.g. all controls on day 1 and all treated samples on day 2), real differences due to the condition can be removed as well. UMAPs that look overlapped do not prove that the correction is right.
          </>)}</Help>
          <div className="unmix-row">
            <label className="check"><input type="checkbox" checked={pcaOn} onChange={(e) => { setPcaOn(e.target.checked); setInfo(null); }} /><span>{lbl("PCA を使う")}</span></label>
            {pcaOn && <label className="check"><span>{lbl("成分の数")}</span><input aria-label={lbl("主成分の数")} className="num" value={nPcs} onChange={(e) => { setNPcs(e.target.value); setInfo(null); }} /></label>}
            <button type="button" className="plain" disabled={busy || !picked.length} onClick={() => void check()}>{lbl("確かめる")}</button>
          </div>
          {harmonyR && (
            <div className="unmix-row">
              <label className="check" title={!isMerged ? pick("複数のサンプルをまとめたサンプルで使えます(手順 1 で 2 つ以上を選ぶ)", "Available for a sample merged from several samples (choose two or more in step 1)") : !pcaOn ? pick("PCA を使う設定にすると選べます", "Available when Use PCA is on") : undefined}>
                <input type="checkbox" disabled={!isMerged || !pcaOn} checked={useHarmony} onChange={(e) => { setHarmonyOn(e.target.checked); setInfo(null); }} /><span>{lbl("Harmony でバッチをそろえる(PCA の座標のみ)")}</span>
              </label>
              {useHarmony && (
                <label className="check"><span>{lbl("バッチ")}</span>
                  <select aria-label={lbl("Harmony のバッチ")} value={harmonyBy} onChange={(e) => { setHarmonyBy(e.target.value); setInfo(null); }}>
                    <option value="sample">{lbl("サンプルごと")}</option>
                    {batchKeys.map((k) => <option key={k} value={k}>{lblf("キーワード {0}", k)}</option>)}
                  </select>
                </label>
              )}
              {!isMerged && <span className="note">{pick("Harmony は、複数のサンプルをまとめたときに使えます。", "Harmony can be used when several samples have been merged.")}</span>}
              {isMerged && !pcaOn && <span className="note">{pick("Harmony を使うには PCA を入れてください。", "To use Harmony, turn on PCA.")}</span>}
            </div>
          )}
          {info && (
            <>
              <div className="note">{pick(<>入力: {info.n_events.toLocaleString()} イベント × {info.n_columns} 列({info.pca ? `PCA ${info.pca.n} 成分` : `${info.features.length} 項目をそのまま`}){info.blocks ? `。ブロック: ${Object.entries(info.blocks).map(([k, v]) => `${BLOCK[k] ?? k} ${v}`).join("、")}` : ""}</>,
                <>Input: {info.n_events.toLocaleString()} events × {info.n_columns} columns ({info.pca ? `PCA, ${info.pca.n} components` : `${info.features.length} parameters as they are`}){info.blocks ? `. Blocks: ${Object.entries(info.blocks).map(([k, v]) => `${BLOCK[k] ?? k} ${v}`).join(", ")}` : ""}</>)}</div>
              {flatWarn}
              {info.harmony && <div className="note">{pick(<>Harmony {info.harmony.version}: {Object.entries(info.harmony.batches).map(([k, v]) => `${k} ${v.toLocaleString()}`).join("、")} イベント({Object.keys(info.harmony.batches).length} バッチ)をそろえました。下の標準偏差は Harmony の前の PCA のものです。</>,
                <>Harmony {info.harmony.version}: aligned {Object.entries(info.harmony.batches).map(([k, v]) => `${k} ${v.toLocaleString()}`).join(", ")} events ({Object.keys(info.harmony.batches).length} batches). The standard deviations below are those of the PCA before Harmony.</>)}</div>}
              {info.pca && (
                <div className="guide-elbow" role="img" aria-label={lbl("主成分ごとの標準偏差")}>
                  {info.pca.stdev.map((v, i) => <div key={i} title={`PC${i + 1}: ${v.toFixed(3)}`}><span style={{ height: `${(100 * v) / info.pca!.stdev[0]}%` }} /><em>{i + 1}</em></div>)}
                </div>
              )}
            </>
          )}
        </>
      )}

      {step === 5 && (
        <>
          <div className="note">
            {pick(<>入力: {picked.length} 項目({counts(picked)})→ {scale === "robust_mad" ? "中央値 / MAD" : scale === "robust_iqr" ? "中央値 / IQR" : "平均 / 標準偏差"}、クリップ {clip}{block ? "、ブロック重み付け" : ""}{pcaOn ? ` → PCA ${Math.min(Number(nPcs) || 0, Math.max(picked.length - 1, 0))} 成分` : "(PCA なし)"}{useHarmony ? ` → Harmony(バッチ: ${harmonyBy === "sample" ? "サンプルごと" : harmonyBy})` : ""}</>,
              <>Input: {picked.length} parameters ({counts(picked)}) → {scale === "robust_mad" ? "median / MAD" : scale === "robust_iqr" ? "median / IQR" : "mean / standard deviation"}, clip {clip}{block ? ", block weighting" : ""}{pcaOn ? ` → PCA, ${Math.min(Number(nPcs) || 0, Math.max(picked.length - 1, 0))} components` : " (no PCA)"}{useHarmony ? ` → Harmony (batch: ${harmonyBy === "sample" ? "by sample" : harmonyBy})` : ""}</>)}
          </div>
          <Help>{pick(<>結果は新しいパラメータ(UMAP_1 / UMAP_2、クラスタ番号など)としてサンプルに加わり、軸に選んでゲートを描けます。元のファイルは書き換えず、パラメータを足した写し(Irisflow の derived フォルダ)に切り替えます。イベントが多いときは先に「連結」で間引いてください。</>,
            <>The results are added to the sample as new parameters (UMAP_1 / UMAP_2, cluster numbers etc.), which can be chosen as axes and gated. The original file is not rewritten; the sample switches to a copy with the added parameters (in the derived folder of Irisflow). When there are many events, downsample first with &quot;Concatenate&quot;.</>)}</Help>
          <div className="unmix-row">
            <label className="check"><span>{lbl("次元圧縮")}</span>
              <select aria-label={lbl("次元圧縮の方法")} value={reduce} onChange={(e) => setReduce(e.target.value as typeof reduce)}>
                <option value="umap">UMAP</option><option value="tsne">t-SNE</option><option value="optsne">opt-SNE</option><option value="pacmap">PaCMAP</option><option value="">{lbl("しない")}</option>
              </select>
            </label>
            {reduce && Object.keys(params[reduce] ?? {}).map((k) => (
              <label key={k} className="check"><span>{PARAM[k] ?? k}</span><input aria-label={PARAM[k] ?? k} className="num" value={params[reduce][k]} onChange={(e) => setParams((p) => ({ ...p, [reduce]: { ...p[reduce], [k]: e.target.value } }))} /></label>
            ))}
          </div>
          <div className="unmix-row">
            <label className="check"><span>{lbl("クラスタリング")}</span>
              <select aria-label={lbl("クラスタリングの方法")} value={clus} onChange={(e) => setClus(e.target.value as typeof clus)}>
                <option value="flowsom">FlowSOM</option><option value="leiden">Leiden</option><option value="phenograph">PhenoGraph</option>{flowmeansR && <option value="flowmeans">flowMeans(R)</option>}{spadeR && <option value="spade">SPADE(R)</option>}<option value="">{lbl("しない")}</option>
              </select>
            </label>
            {clus && Object.keys(params[clus] ?? {}).map((k) => (
              <label key={k} className="check"><span>{PARAM[k] ?? k}</span><input aria-label={PARAM[k] ?? k} className="num" disabled={k === "n_clusters" && autoK && flowsomR} value={params[clus][k]} onChange={(e) => setParams((p) => ({ ...p, [clus]: { ...p[clus], [k]: e.target.value } }))} /></label>
            ))}
            {clus === "flowsom" && flowsomR && (
              <>
                <label className="check" title={pick("R の FlowSOM と同じ方法です。SOM の格子点を 2 から上限までの各クラスタ数でコンセンサスクラスタリングし、クラスタ内平方和の折れ線の曲がり角を選びます。少なめに出やすく、条件で変わるので目安として使い、細かく見たいときは 20〜30 を手で指定して後でまとめてください",
                  "The same method as R's FlowSOM: the SOM nodes are consensus-clustered for each number of clusters from 2 up to the maximum, and the elbow of the within-cluster sum of squares curve is chosen. It tends to give too few clusters and changes with the conditions, so use it as a guide; for a finer view, set 20–30 by hand and merge clusters afterwards")}>
                  <input type="checkbox" checked={autoK} onChange={(e) => setAutoK(e.target.checked)} /><span>{lbl("クラスタ数を自動で決める(R、目安)")}</span>
                </label>
                {autoK && <label className="check"><span>{lbl("上限")}</span><input aria-label={lbl("クラスタ数の上限")} className="num" value={maxK} onChange={(e) => setMaxK(e.target.value)} /></label>}
              </>
            )}
          </div>
          <div className="unmix-row">
            <label className="check"><span>{lbl("乱数の種")}</span><input aria-label={lbl("乱数の種")} className="num" value={seed} onChange={(e) => setSeed(e.target.value)} /></label>
          </div>
          {(reduce === "tsne" || reduce === "optsne" || clus === "phenograph" || clus === "flowmeans") && target.n_events > 200_000 && <div className="wiz-msg warn">{pick(<>このサンプルは {target.n_events.toLocaleString()} イベントあります。t-SNE と PhenoGraph は時間がかかるので、手順 1 で間引くことを勧めます。</>, <>This sample has {target.n_events.toLocaleString()} events. t-SNE and PhenoGraph take a long time, so downsampling in step 1 is recommended.</>)}</div>}
          <div className="unmix-row">
            <button type="button" className="guide-next" disabled={busy || !picked.length || (!reduce && !clus)} onClick={() => void run()}>{lbl("計算する")}</button>
            <span className="note">{pick(<>目安: 2 万イベントで 30 秒ほど、10 万イベントで 2 分ほど。終わると「7. 結果」に移ります。</>, <>Guide: about 30 seconds for 20,000 events, about 2 minutes for 100,000 events. When it finishes, the view moves to &quot;7. Results&quot;.</>)}</span>
          </div>
        </>
      )}
      {nav}
    </>
  );
}
