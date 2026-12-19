import { useEffect, useState } from "react";
import { AllByN } from "./AllByN";
import { Help } from "./Help";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

interface Quality { n_pos: number; n_neg: number; peak: string; separation: number | null; saturated: number; similarity: number | null; warnings: string[] }
interface Fluor { name: string; spectrum: number[]; source: string; quality?: Quality }
interface Residuals { detectors: string[]; n: number; total: number; median_norm: number; median: number[]; percent: number[]; bins: number[][]; bin_norm: number[]; median_relative: number }
interface Spread { names: string[]; rows: { name: string; values: (number | null)[] | null; reason: string | null; delta?: number; n_pos?: number; n_neg?: number }[] }
interface Extra { method: "wls" | "percell" | "poisson" | "nnls"; af?: number[][]; af_source?: string; af_events?: number; af_population?: number; version?: string }
interface UnmixState {
  unmixing: { detectors: string[]; fluors: Fluor[]; enabled: boolean; extra?: Extra } | null;
  similarity: number[][]; condition: number | null; applies_to: string[];
}
type Reply = UnmixState & Partial<AppState> & { applied?: string[]; taken?: string[]; sets?: CatalogSet[] };
/** A saved set of reference spectra (the catalogue: per user, outside the workspace). */
interface CatalogSet { id: string; name: string; saved: string; cyt: string; source: string; detectors: number; fluors: { name: string; source: string }[]; can_load: boolean; can_add: boolean }

const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#8A9199", "#B22222", "#2E8B57", "#8B6914", "#4169E1"];
const SOURCE: Record<string, string> = Object.fromEntries(Object.entries({ file: "ファイル内", control: "単染色", autofluorescence: "自家蛍光" }).map(([k, v]) => [k, lbl(v)]));
const getSets = () => json<{ sets: CatalogSet[] }>("/api/unmix/catalog");
const send = (url: string, method: string, data?: unknown) =>
  json<Reply>(url, { method, headers: { "Content-Type": "application/json" }, body: data === undefined ? undefined : JSON.stringify(data) });

/** Spectral unmixing: reference spectra (from the file or from controls), their similarity, and the switch
 *  that adds the recomputed (OLS) channels next to the instrument's own unmixed parameters. */
export function Unmix({ app, sample, popId, onState, onNotice, onClose, onShow }: {
  app: AppState; sample: Sample; popId: string | null; onState(s: AppState): void; onNotice(t: string): void; onClose(): void;
  onShow(x: string, y: string): void;  // close and show these two parameters in the main plot
}) {
  const [st, setSt] = useState<UnmixState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [negSample, setNegSample] = useState("");
  const [negGate, setNegGate] = useState("");
  const [hover, setHover] = useState<string | null>(null);
  const [resid, setResid] = useState<Residuals | null>(null);
  const [spread, setSpread] = useState<Spread | null>(null);
  const [busy, setBusy] = useState(false);
  const [sets, setSets] = useState<CatalogSet[]>([]);  // the catalogue of saved spectra
  const [catName, setCatName] = useState("");
  const [pkg, setPkg] = useState<{ wls: boolean; percell: boolean } | null>(null);
  useEffect(() => {
    json<{ r: { packages: Record<string, string | null> } }>("/api/capabilities")
      .then((c) => setPkg({ wls: !!c.r.packages.AutoSpectral, percell: !!c.r.packages.AutoSpectral && !!c.r.packages.AutoSpectralRcpp && !!c.r.packages.FlowSOM }))
      .catch(() => setPkg({ wls: false, percell: false }));
  }, []);
  const load = async <T,>(url: string, set: (v: T) => void) => {
    try { set(await json<T>(url)); setError(null); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };

  useEffect(() => { json<UnmixState>("/api/unmix").then(setSt).catch((e) => setError(String(e))); }, []);
  useEffect(() => { getSets().then((r) => setSets(r.sets)).catch(() => undefined); }, [st, app.samples.length]);
  const catalog = async (p: Promise<{ sets: CatalogSet[] }>, done?: () => void) => {
    try { setSets((await p).sets); setError(null); done?.(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const run = async (p: Promise<Reply>, done?: (r: Reply) => void, own = false) => {
    try {
      const r = await p;
      const dropped = !own && st?.unmixing?.extra?.method === "percell" && !!r.unmixing && !r.unmixing.extra;
      setSt({ unmixing: r.unmixing, similarity: r.similarity, condition: r.condition, applies_to: r.applies_to });
      setResid(null); setSpread(null);  // computed from the old definition
      if (r.samples && r.transforms) onState({ samples: r.samples, transforms: r.transforms, synced: r.synced ?? app.synced, groups: r.groups ?? app.groups });
      setError(null);
      done?.(r);
      if (dropped) onNotice(pick("色素のスペクトルが変わったため、細胞ごとの自家蛍光を外しました。未染色サンプルから取り直してください", "The dye spectra changed, so the per-cell autofluorescence was removed. Extract it again from the unstained sample"));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };

  const u = st?.unmixing ?? null;
  const extra = u?.extra ?? null;
  const setExtra = async (body: Record<string, unknown>, text: (r: Reply) => string) => {
    setBusy(true);
    await run(send("/api/unmix/extra", "POST", body), (r) => onNotice(text(r)), true);
    setBusy(false);
  };
  const pop = sample.gates.find((g) => g.id === popId) ?? null;
  const popName = pop ? pop.name : lbl("すべてのイベント");
  const neg = app.samples.find((s) => s.id === negSample) ?? null;
  const k = u?.fluors.length ?? 0, d = u?.detectors.length ?? 0;
  const W = 900, H = 240, L = 34, B = 46;
  const px = (i: number) => L + (d > 1 ? (i / (d - 1)) * (W - L - 8) : 0);
  const py = (v: number) => 8 + (1 - Math.max(Math.min(v, 1.05), -0.05) / 1.05) * (H - B - 8);
  const every = d > 40 ? 3 : d > 20 ? 2 : 1;
  const warned = u?.fluors.filter((f) => f.quality?.warnings.length) ?? [];
  const controls = u?.fluors.filter((f) => f.source === "control" && f.quality).length ?? 0;
  const rd = resid?.detectors.length ?? 0;
  // the bars (whole population) and the strip (per brightness bin) each use their own scale: a residual that
  // only bright events show would otherwise flatten the bars
  const rMax = resid ? Math.max(0.5, ...resid.percent.map(Math.abs)) : 1;
  const hMax = resid ? Math.max(0.5, ...resid.bins.flat().map(Math.abs)) : 1;
  const RH = 150, RB = 46, cell = 11;
  const rx = (i: number) => L + (i + 0.5) * ((W - L - 8) / Math.max(rd, 1));
  const rw = (W - L - 8) / Math.max(rd, 1);
  const ry = (v: number) => 8 + (1 - (v / rMax + 1) / 2) * (RH - 16);
  const diverging = (v: number) => `rgba(${v >= 0 ? "213, 94, 0" : "0, 114, 178"}, ${Math.min(1, Math.abs(v) / hMax) * 0.9})`;
  const sMax = spread ? Math.max(1e-9, ...spread.rows.flatMap((r) => (r.values ?? []).map((v) => v ?? 0))) : 1;
  const simColor = (v: number) => `rgba(214, 39, 40, ${Math.max(0, Math.min(1, (v - 0.3) / 0.7)) * 0.75})`;

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label={lbl("スペクトル")}>
        <div className="modal-head">{lbl("スペクトルと unmixing")}</div>
        <div className="unmix-body">
          <Help>{pick(<>
            既定では装置が unmix した値(「蛍光(装置で unmix 済み)」)をそのまま使います。ここで参照スペクトルを定義すると、
            生の検出器の値から最小二乗法(OLS)で計算し直した値が「名前 (OLS)」として軸に加わります。装置の方式は OLS ではないため、両者は一致しません。
            補正や unmixing の結果に誤りが無いかは、ツール › 補正の確認 (CompensAID) で調べられます。
          </>, <>
            By default the values unmixed by the instrument (&quot;Fluorescence (unmixed by the instrument)&quot;) are used as they are. When reference spectra are defined here,
            values recomputed from the raw detector values by ordinary least squares (OLS) are added to the axes as &quot;name (OLS)&quot;. The instrument&apos;s method is not OLS, so the two do not agree.
            Whether the compensation or unmixing results contain errors can be checked with Tools › Compensation check (CompensAID).
          </>)}</Help>
          {error && <div className="modal-error">{error}</div>}

          <div className="unmix-actions">
            {sample.spectral && (
              <button type="button" className="plain" onClick={() => void run(send("/api/unmix/from-file", "POST", { path: sample.id }),
                (r) => onNotice(pick(`ファイル内の参照スペクトル ${r.unmixing?.fluors.length ?? 0} 本を読み込みました`, `Loaded ${r.unmixing?.fluors.length ?? 0} reference spectra from the file`)))}>
                {lblf("ファイル内の参照スペクトルを使う({0} 本)", sample.spectral.probes.length)}
              </button>
            )}
            {u && (
              <>
                <label className="check">
                  <input type="checkbox" checked={u.enabled} onChange={(e) => void run(send("/api/unmix", "PATCH", { enabled: e.target.checked }))} />
                  <span>{lbl("計算し直した値 (OLS) を軸に加える")}</span>
                </label>
                <button type="button" className="plain" disabled={k !== d}
                  title={k === d ? pick("色素と検出器が 1 対 1 のとき、このスペクトルを補正行列として全サンプルに適用します", "When dyes and detectors are one to one, applies these spectra to all samples as the compensation matrix") : pick("色素の数と検出器の数が同じときだけ使えます(従来型の機種向け)", "Only when the number of dyes equals the number of detectors (for conventional instruments)")}
                  onClick={() => void run(send("/api/unmix/to-compensation", "POST"), (r) => onNotice(pick(`${r.applied?.length ?? 0} サンプルの補正行列に適用しました`, `Applied to the compensation matrix of ${r.applied?.length ?? 0} samples`)))}>
                  {lbl("補正行列として適用")}
                </button>
                <button type="button" className="plain danger-text" onClick={() => void run(send("/api/unmix", "DELETE"))}>{lbl("定義を消す")}</button>
              </>
            )}
          </div>

          <div className="unmix-add">
            <div className="label">{lbl("コントロールからスペクトルを追加")}</div>
            <div className="note">{lbl("陽性集団:")} <strong>{sample.name} › {popName}</strong></div>
            <Help>{pick(<>
              陽性集団は、いま表示中のサンプルと集団です。閉じて別の集団を開けば変えられます。
              各検出器で「陽性の中央値 − 陰性の中央値」を取り、最大の検出器が 1 になるよう揃えます。
              自家蛍光は何本でも加えられます: 未染色サンプルで集団(例: リンパ球、単球、顆粒球)をゲートし、集団ごとに名前を変えて「自家蛍光として追加」を押してください(BD FACSChorus で未染色チューブの集団ごとに自家蛍光を加えるのと同じ使い方です)。同じ名前で追加すると、その 1 本を置き換えます。
            </>, <>
              The positive population is the sample and population shown now. Close this and open another population to change it.
              For each detector, &quot;median of the positives − median of the negatives&quot; is taken and scaled so that the largest detector is 1.
              Any number of autofluorescence spectra can be added: gate populations in the unstained sample (e.g. lymphocytes, monocytes, granulocytes), give each population a different name and press &quot;Add as autofluorescence&quot; (the same use as adding autofluorescence per population of the unstained tube in BD FACSChorus). Adding with the same name replaces that spectrum.
            </>)}</Help>
            <div className="unmix-row">
              <input aria-label={lbl("色素の名前")} placeholder={lbl("色素の名前(例: CD4 BV421)")} value={name} onChange={(e) => setName(e.target.value)} />
              <label className="check"><span>{lbl("陰性")}</span>
                <select aria-label={lbl("陰性のサンプル")} value={negSample} onChange={(e) => { setNegSample(e.target.value); setNegGate(""); }}>
                  <option value="">{lbl("(選ぶ)")}</option>
                  {app.samples.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
                </select>
                <select aria-label={lbl("陰性の集団")} value={negGate} onChange={(e) => setNegGate(e.target.value)} disabled={!neg}>
                  <option value="">{lbl("すべてのイベント")}</option>
                  {neg?.gates.map((g) => <option key={g.id} value={g.id}>{g.name}</option>)}
                </select>
              </label>
              <button type="button" className="plain" disabled={!name.trim() || !negSample}
                onClick={() => void run(send("/api/unmix/spectrum", "POST", { name: name.trim(), sample_id: sample.id, pos_gate: popId, neg_sample_id: negSample, neg_gate: negGate || null }),
                  () => { onNotice(pick(`${name.trim()} のスペクトルを追加しました`, `Added the spectrum of ${name.trim()}`)); setName(""); })}>{lbl("色素として追加")}</button>
              <button type="button" className="plain" title={pick("表示中の集団(未染色コントロール)の中央値を、そのまま自家蛍光のスペクトルとして加えます", "Adds the median of the population shown (unstained control) as it is as an autofluorescence spectrum")}
                onClick={() => void run(send("/api/unmix/spectrum", "POST", { name: name.trim() || "Autofluorescence", sample_id: sample.id, pos_gate: popId, source: "autofluorescence" }),
                  () => { onNotice(pick("自家蛍光のスペクトルを追加しました", "Added an autofluorescence spectrum")); setName(""); })}>{lbl("自家蛍光として追加")}</button>
            </div>
          </div>

          <div className="unmix-add" role="group" aria-label={lbl("スペクトルのカタログ")}>
            <div className="label">{lbl("スペクトルのカタログ")}{pick(`(保存した一式: ${sets.length})`, ` (saved sets: ${sets.length})`)}</div>
            <Help>{pick(<>
              いまの参照スペクトルの一式(色素と自家蛍光)に名前を付けて保存し、別の実験で使えます(BD FACSChorus の Matrix Catalog と、過去の実験のコントロールの再利用に当たります)。
              保存先はワークスペースの外(この PC の設定、サーバー版ではアカウントごと)です。「この一式を使う」は定義を置き換え、「今の定義に追加」は選んだスペクトルを足します(同じ名前は置き換え)。
              使えるのは検出器が同じデータだけです: 追加は、検出器の並びが今の定義と同じときに限ります(別の光学構成のスペクトルは使えません)。
              注意: 同じ機種でも、検出器の電圧(ゲイン)やレーザーの設定が違う日のスペクトルは合いません。同じ設定で取ったデータに使ってください。カタログから入れたスペクトルには元のコントロールが無いので、広がりの行列の行は出ません。
            </>, <>
              Saves the current set of reference spectra (dyes and autofluorescence) under a name, for use in another experiment (this corresponds to the Matrix Catalog of BD FACSChorus and to reusing the controls of a past experiment).
              It is stored outside the workspace (in this computer&apos;s settings; per account on the server version). &quot;Use this set&quot; replaces the definition; &quot;Add to the current definition&quot; adds the chosen spectra (one with the same name is replaced).
              Only data with the same detectors can use it: adding is possible only when the detector order is the same as in the current definition (spectra from a different optical configuration cannot be used).
              Note: even on the same instrument, spectra from a day with different detector voltages (gains) or laser settings do not match. Use them for data acquired with the same settings. Spectra taken from the catalogue have no original controls, so they get no row in the spreading matrix.
            </>)}</Help>
            <div className="unmix-row">
              <input aria-label={lbl("カタログに保存する名前")} placeholder={lbl("一式の名前(例: 2026-11 T 細胞パネル)")} value={catName} onChange={(e) => setCatName(e.target.value)} />
              <button type="button" className="plain" disabled={!u || !k || !catName.trim()} title={sets.some((s) => s.name === catName.trim()) ? pick("同じ名前の一式を置き換えます", "Replaces the set with the same name") : undefined}
                onClick={() => void catalog(json("/api/unmix/catalog", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: catName.trim(), sample_id: sample.id }) }),
                  () => { onNotice(pick(`参照スペクトル ${k} 本をカタログに「${catName.trim()}」として保存しました`, `Saved ${k} reference spectra to the catalogue as "${catName.trim()}"`)); setCatName(""); })}>
                {sets.some((s) => s.name === catName.trim()) ? lbl("いまの一式で置き換える") : lbl("いまの一式を保存")}
              </button>
            </div>
            {sets.map((s) => (
              <div key={s.id} className="catalog-set">
                <div className="unmix-row">
                  <strong>{s.name}</strong>
                  <span className="muted">{pick(<>{s.saved}・{s.fluors.length} 本 × {s.detectors} 検出器{s.cyt ? `・${s.cyt}` : ""}{s.source ? `・${s.source}` : ""}</>, <>{s.saved} · {s.fluors.length} spectra × {s.detectors} detectors{s.cyt ? ` · ${s.cyt}` : ""}{s.source ? ` · ${s.source}` : ""}</>)}</span>
                  <button type="button" className="plain" disabled={!s.can_load} title={s.can_load ? pick("定義をこの一式で置き換えます(取り消せます)", "Replaces the definition with this set (can be undone)") : pick("開いているサンプルに、この一式の検出器がそろっているものがありません", "None of the open samples has all the detectors of this set")}
                    onClick={() => void run(send(`/api/unmix/catalog/${s.id}/apply`, "POST", { mode: "replace" }), (r) => onNotice(pick(`カタログ「${s.name}」の参照スペクトル ${r.taken?.length ?? 0} 本を読み込みました`, `Loaded ${r.taken?.length ?? 0} reference spectra from the catalogue set "${s.name}"`)))}>{lbl("この一式を使う")}</button>
                  <button type="button" className="plain" disabled={!s.can_add} title={s.can_add ? pick("全部のスペクトルを今の定義に足します。1 本だけ足すには、下の名前を押します", "Adds all the spectra to the current definition. To add only one, press its name below") : pick("検出器の並びが今の定義と同じときだけ追加できます", "Can be added only when the detector order is the same as in the current definition")}
                    onClick={() => void run(send(`/api/unmix/catalog/${s.id}/apply`, "POST", { mode: "add" }), (r) => onNotice(pick(`カタログ「${s.name}」から ${r.taken?.length ?? 0} 本を追加しました`, `Added ${r.taken?.length ?? 0} spectra from the catalogue set "${s.name}"`)))}>{lbl("今の定義に追加")}</button>
                  <button type="button" className="plain danger-text" onClick={() => { if (window.confirm(pick(`カタログの「${s.name}」を消しますか?(取り消せません)`, `Delete "${s.name}" from the catalogue? (This cannot be undone)`))) void catalog(json(`/api/unmix/catalog/${s.id}`, { method: "DELETE" })); }}>{lbl("消す")}</button>
                </div>
                <div className="unmix-list">
                  {s.fluors.map((f) => (
                    <button type="button" key={f.name} className="fluor" disabled={!s.can_add} title={s.can_add ? pick(`${f.name} だけを今の定義に追加`, `Add only ${f.name} to the current definition`) : undefined}
                      onClick={() => void run(send(`/api/unmix/catalog/${s.id}/apply`, "POST", { mode: "add", names: [f.name] }), () => onNotice(pick(`カタログ「${s.name}」から ${f.name} を追加しました`, `Added ${f.name} from the catalogue set "${s.name}"`)))}>
                      {f.name}<span className="muted">({SOURCE[f.source] ?? f.source})</span>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>

          {u && k > 0 && (
            <>
              <div className="label">{pick(<>参照スペクトル({k} 本 × {d} 検出器、{st?.applies_to.length ?? 0} サンプルに適用可)</>, <>Reference spectra ({k} spectra × {d} detectors, applicable to {st?.applies_to.length ?? 0} samples)</>)}</div>
              <svg className="spectra" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={lbl("参照スペクトル")}>
                <line x1={L} y1={py(0)} x2={W - 8} y2={py(0)} stroke="#8A9199" strokeWidth={1} />
                <line x1={L} y1={py(1)} x2={W - 8} y2={py(1)} stroke="#D0D4D9" strokeWidth={1} strokeDasharray="3 3" />
                <text x={L - 6} y={py(1) + 4} textAnchor="end" fontSize={10} fill="#5B6570">1</text>
                <text x={L - 6} y={py(0) + 4} textAnchor="end" fontSize={10} fill="#5B6570">0</text>
                {u.detectors.map((det, i) => i % every === 0 && (
                  <text key={det} x={px(i)} y={H - B + 10} fontSize={9} fill="#5B6570" textAnchor="end" transform={`rotate(-55 ${px(i)} ${H - B + 10})`}>{det.replace(/-A$/, "")}</text>
                ))}
                {u.fluors.map((f, j) => (
                  <polyline key={f.name} points={f.spectrum.map((v, i) => `${px(i).toFixed(1)},${py(v).toFixed(1)}`).join(" ")} fill="none"
                    stroke={COLORS[j % COLORS.length]} strokeWidth={hover === f.name ? 3 : 1.4} opacity={hover && hover !== f.name ? 0.15 : 1} strokeLinejoin="round" />
                ))}
              </svg>
              <div className="unmix-list">
                {u.fluors.map((f, j) => (
                  <span key={f.name} className="fluor" onMouseEnter={() => setHover(f.name)} onMouseLeave={() => setHover(null)}>
                    <span className="swatch" style={{ background: COLORS[j % COLORS.length] }} />{f.name}
                    {!!f.quality?.warnings.length && <span className="warn-mark" title={f.quality.warnings.join("\n")}>⚠</span>}
                    <span className="muted">({SOURCE[f.source] ?? f.source}{pick("・最大 ", " · peak ")}{u.detectors[f.spectrum.indexOf(Math.max(...f.spectrum))]?.replace(/-A$/, "")})</span>
                    <button type="button" className="x" aria-label={pick(`${f.name} を外す`, `Remove ${f.name}`)} onClick={() => void run(send(`/api/unmix/spectrum?name=${encodeURIComponent(f.name)}`, "DELETE"))}>✕</button>
                  </span>
                ))}
              </div>
              {warned.length > 0 && (
                <div className="unmix-warn" role="note" aria-label={lbl("コントロールの確認")}>
                  <div className="label">{pick("コントロールの確認(スペクトルの値は変えていません。目安として見てください)", "Check of the controls (the spectrum values have not been changed; treat this as a guide)")}</div>
                  {warned.map((f) => f.quality!.warnings.map((w, i) => <div key={f.name + i}>⚠ <strong>{f.name}</strong>: {w}</div>))}
                </div>
              )}
              <div className="label">{pick("スペクトルの類似度(コサイン類似度。1 に近い組は分離しにくい)・条件数 ", "Similarity of the spectra (cosine similarity; pairs close to 1 are hard to separate) · condition number ")}{st?.condition?.toFixed(1) ?? "–"}</div>
              <div className="table-wrap sim">
                <table className="grid-table">
                  <thead><tr><th />{u.fluors.map((f, j) => <th key={f.name} title={f.name}>{j + 1}</th>)}</tr></thead>
                  <tbody>
                    {st?.similarity.map((row, i) => (
                      <tr key={i}>
                        <td>{i + 1}. {u.fluors[i]?.name}</td>
                        {row.map((v, j) => <td key={j} className="num" style={i === j ? { color: "#B0B6BD" } : { background: simColor(v) }} title={`${u.fluors[i]?.name} / ${u.fluors[j]?.name}`}>{v.toFixed(2)}</td>)}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
          {u && k > 0 && (
            <div className="unmix-add">
              <div className="label">{lbl("別の計算方法(R パッケージ AutoSpectral、NNLS は SciPy)")}</div>
              <Help>{pick(<>
                OLS の値はそのままに、もう 1 組の値を軸に加えます。どれか 1 つを選べます。
                <strong>{lbl("WLS(重み付き最小二乗法)")}</strong>: 検出器ごとに 1 ÷ max(|平均|, 125) の重みを付けます(平均はサンプルの先頭 10 万イベント)。「名前 (WLS)」が加わります。
                <strong>Poisson</strong>: 検出器の値のばらつきが明るさに比例する(光子の数え上げ)とみなし、イベントごとに重みを付け直しながら解きます(WLS の解から始める反復計算。AutoSpectral の FastPoisson)。「名前 (Poisson)」が加わります。
                <strong>{lbl("NNLS(非負最小二乗法)")}</strong>: 色素の量が 0 未満にならない条件を付けて解きます(SciPy、R は不要)。負の値が出ない代わりに、陰性集団が 0 に張り付き、分布の形は変わります。「名前 (NNLS)」が加わります。イベントごとに解くので、100 万イベントで 1 分ほどかかります。
                <strong>{lbl("細胞ごとの自家蛍光")}</strong>: 未染色サンプルから自家蛍光のスペクトルを何本も取り出し、イベントごとに最も合う 1 本を選んで色素と一緒に unmix します。
                「名前 (AutoSpectral)」のほか、自家蛍光の量「AF (AutoSpectral)」と、選ばれたスペクトルの番号「AF Index (AutoSpectral)」が加わります。
                未染色サンプルは、染色したサンプルと同じ種類の細胞を同じ手順で処理したものを使ってください。定義の中の自家蛍光のスペクトルは、この方法では使いません。
                初めて表示するサンプルでは、計算のあいだ少し待ちます。
                AutoSpectral は査読前のプレプリント(Burton ら 2025、bioRxiv)の手法です。色素のスペクトルを細胞ごとに調整する部分は入れていません。
              </>, <>
                Keeps the OLS values and adds one more set of values to the axes. One of the following can be chosen.
                <strong>{lbl("WLS(重み付き最小二乗法)")}</strong>: each detector is weighted by 1 ÷ max(|mean|, 125) (the mean over the first 100,000 events of the sample). Adds &quot;name (WLS)&quot;.
                <strong>Poisson</strong>: treats the spread of the detector values as proportional to brightness (photon counting) and solves while re-weighting each event (an iterative calculation that starts from the WLS solution; FastPoisson of AutoSpectral). Adds &quot;name (Poisson)&quot;.
                <strong>{lbl("NNLS(非負最小二乗法)")}</strong>: solves with the constraint that dye amounts cannot be below 0 (SciPy; R is not needed). No negative values appear, but negative populations pile up at 0 and the shape of the distributions changes. Adds &quot;name (NNLS)&quot;. Each event is solved separately, so 1 million events take about 1 minute.
                <strong>{lbl("細胞ごとの自家蛍光")}</strong>: extracts several autofluorescence spectra from the unstained sample, picks for each event the one that fits best and unmixes it together with the dyes.
                Besides &quot;name (AutoSpectral)&quot;, the amount of autofluorescence &quot;AF (AutoSpectral)&quot; and the number of the chosen spectrum &quot;AF Index (AutoSpectral)&quot; are added.
                Use an unstained sample of the same kind of cells, processed in the same way as the stained samples. The autofluorescence spectra in the definition are not used by this method.
                The first time a sample is shown, there is a short wait while it is computed.
                AutoSpectral is the method of a preprint that has not been peer reviewed (Burton et al. 2025, bioRxiv). The part that adjusts the dye spectra per cell is not included.
              </>)}</Help>
              {pkg && !pkg.wls && <div className="note">{pick("この環境には R の AutoSpectral が入っていません(サーバー版の機能です)。", "R's AutoSpectral is not installed in this environment (it is a feature of the server version).")}</div>}
              <div className="unmix-row">
                <span className="note">{lbl("現在:")} <strong>{extra ? (extra.method === "percell" ? pick(`細胞ごとの自家蛍光(スペクトル ${extra.af?.length ?? 0} 本)`, `Per-cell autofluorescence (${extra.af?.length ?? 0} spectra)`) : { wls: "WLS", poisson: "Poisson", nnls: "NNLS" }[extra.method]) : lbl("なし")}</strong></span>
                <button type="button" className="plain" disabled={busy || !pkg?.wls || extra?.method === "wls"}
                  onClick={() => void setExtra({ method: "wls" }, () => pick("WLS の値を軸に加えました", "Added the WLS values to the axes"))}>{lbl("WLS を加える")}</button>
                <button type="button" className="plain" disabled={busy || !pkg?.wls || extra?.method === "poisson"}
                  onClick={() => void setExtra({ method: "poisson" }, () => pick("Poisson の値を軸に加えました", "Added the Poisson values to the axes"))}>{lbl("Poisson を加える")}</button>
                <button type="button" className="plain" disabled={busy || extra?.method === "nnls"}
                  onClick={() => void setExtra({ method: "nnls" }, () => pick("NNLS の値を軸に加えました", "Added the NNLS values to the axes"))}>{lbl("NNLS を加える")}</button>
                <button type="button" className="plain" disabled={busy || !pkg?.percell}
                  title={pkg && !pkg.percell ? pick("R の AutoSpectral と AutoSpectralRcpp が必要です", "Requires R's AutoSpectral and AutoSpectralRcpp") : pick("表示中のサンプルと集団を未染色コントロールとして、自家蛍光のスペクトルを取り出します", "Extracts autofluorescence spectra, using the sample and population shown as the unstained control")}
                  onClick={() => void setExtra({ method: "percell", sample_id: sample.id, gate_id: popId },
                    (r) => pick(`自家蛍光のスペクトル ${r.unmixing?.extra?.af?.length ?? 0} 本を取り出し、細胞ごとの自家蛍光の値を軸に加えました`, `Extracted ${r.unmixing?.extra?.af?.length ?? 0} autofluorescence spectra and added the per-cell autofluorescence values to the axes`))}>
                  {busy ? lbl("計算中…") : pick(`未染色として使い、細胞ごとの自家蛍光を加える(${sample.name} › ${popName})`, `Use as unstained and add per-cell autofluorescence (${sample.name} › ${popName})`)}
                </button>
                {extra && <button type="button" className="plain danger-text" disabled={busy} onClick={() => void setExtra({ method: "none" }, () => pick("別の計算方法の値を外しました", "Removed the values of the other method"))}>{lbl("外す")}</button>}
              </div>
              {extra?.method === "percell" && extra.af && (
                <>
                  <div className="note">{pick(<>自家蛍光のスペクトル {extra.af.length} 本(1 本目は平均)・取り出し元: {extra.af_source}・
                    {extra.af_events?.toLocaleString()} イベント{extra.af_population && extra.af_events && extra.af_population > extra.af_events ? `(${extra.af_population.toLocaleString()} から無作為に抽出)` : ""}・AutoSpectral {extra.version}</>,
                    <>{extra.af.length} autofluorescence spectra (the first is the mean) · extracted from: {extra.af_source} ·{" "}
                    {extra.af_events?.toLocaleString()} events{extra.af_population && extra.af_events && extra.af_population > extra.af_events ? ` (randomly sampled from ${extra.af_population.toLocaleString()})` : ""} · AutoSpectral {extra.version}</>)}</div>
                  <svg className="spectra" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={lbl("自家蛍光のスペクトル")}>
                    <line x1={L} y1={py(0)} x2={W - 8} y2={py(0)} stroke="#8A9199" strokeWidth={1} />
                    <line x1={L} y1={py(1)} x2={W - 8} y2={py(1)} stroke="#D0D4D9" strokeWidth={1} strokeDasharray="3 3" />
                    <text x={L - 6} y={py(1) + 4} textAnchor="end" fontSize={10} fill="#5B6570">1</text>
                    <text x={L - 6} y={py(0) + 4} textAnchor="end" fontSize={10} fill="#5B6570">0</text>
                    {u.detectors.map((det, i) => i % every === 0 && (
                      <text key={det} x={px(i)} y={H - B + 10} fontSize={9} fill="#5B6570" textAnchor="end" transform={`rotate(-55 ${px(i)} ${H - B + 10})`}>{det.replace(/-A$/, "")}</text>
                    ))}
                    {extra.af.map((row, j) => (
                      <polyline key={j} points={row.map((v, i) => `${px(i).toFixed(1)},${py(v).toFixed(1)}`).join(" ")} fill="none"
                        stroke={j === 0 ? "#1F2933" : "#D55E00"} strokeWidth={j === 0 ? 1.8 : 0.8} opacity={j === 0 ? 1 : 0.45} strokeLinejoin="round" />
                    ))}
                  </svg>
                </>
              )}
            </div>
          )}
          {u && k > 0 && (
            <div className="unmix-add">
              <div className="label">{lbl("残差(参照スペクトルで説明できずに残った光)")}</div>
              <Help>{pick(<>
                各イベントで「生の検出器の値 −(色素の量 × スペクトルの合計)」を計算し、集団の中央値を検出器ごとに示します。
                スペクトルがそろっていて正しければ、どの検出器でも 0 の近くに散らばります。特定の検出器にまとまって残るときは、
                参照のない色素、合っていない参照スペクトル、モデルに入っていない自家蛍光が疑われます。
                下の帯は、イベントを信号の強さで並べて等分し(上が暗い側、下が明るい側)、同じ値を区間ごとに示したものです。
                単位は、信号の強さ(検出器の値の 2 乗和の平方根)の中央値に対する % です。
                イベントごとの残差の割合は「Unmixing residual (OLS)」(0〜1)として軸とゲートに使えます。
              </>, <>
                For each event, &quot;raw detector values − (dye amounts × spectra, summed)&quot; is computed, and the median over the population is shown per detector.
                If the spectra are complete and correct, the values scatter near 0 on every detector. When residuals collect on particular detectors,
                suspect a dye without a reference, a reference spectrum that does not match, or autofluorescence that is not in the model.
                The strip below sorts the events by signal strength, divides them into equal parts (dim at the top, bright at the bottom) and shows the same values for each segment.
                The unit is % of the median signal strength (square root of the sum of squares of the detector values).
                The residual fraction of each event can be used on axes and in gates as &quot;Unmixing residual (OLS)&quot; (0–1).
              </>)}</Help>
              <div className="unmix-row">
                <button type="button" className="plain" onClick={() => void load<Residuals>(`/api/unmix/residuals?sample_id=${sample.id}${popId ? `&gate_id=${popId}` : ""}`, setResid)}>
                  {pick(<>残差を計算({sample.name} › {popName})</>, <>Compute residuals ({sample.name} › {popName})</>)}
                </button>
                {resid && <span className="note">{pick(<>{resid.n.toLocaleString()} イベント{resid.n < resid.total ? `(${resid.total.toLocaleString()} から等間隔に間引き)` : ""}・
                  イベントごとの残差の割合の中央値 {(resid.median_relative * 100).toFixed(1)} %</>,
                  <>{resid.n.toLocaleString()} events{resid.n < resid.total ? ` (evenly downsampled from ${resid.total.toLocaleString()})` : ""} ·
                  median residual fraction per event {(resid.median_relative * 100).toFixed(1)} %</>)}</span>}
              </div>
              {resid && (
                <svg className="spectra" viewBox={`0 0 ${W} ${RH + resid.bins.length * cell + RB + 6}`} style={{ aspectRatio: `${W} / ${RH + resid.bins.length * cell + RB + 6}` }} role="img" aria-label={lbl("検出器ごとの残差")}>
                  <line x1={L} y1={ry(0)} x2={W - 8} y2={ry(0)} stroke="#8A9199" strokeWidth={1} />
                  <text x={L - 6} y={ry(rMax) + 8} textAnchor="end" fontSize={10} fill="#5B6570">+{rMax.toFixed(rMax < 10 ? 1 : 0)}%</text>
                  <text x={L - 6} y={ry(0) + 4} textAnchor="end" fontSize={10} fill="#5B6570">0</text>
                  <text x={L - 6} y={ry(-rMax)} textAnchor="end" fontSize={10} fill="#5B6570">−{rMax.toFixed(rMax < 10 ? 1 : 0)}%</text>
                  {resid.percent.map((v, i) => (
                    <rect key={i} x={rx(i) - rw * 0.35} width={rw * 0.7} y={Math.min(ry(v), ry(0))} height={Math.max(Math.abs(ry(v) - ry(0)), 0.5)} fill={v >= 0 ? "#D55E00" : "#0072B2"}>
                      <title>{pick(`${resid.detectors[i]}: ${v.toFixed(2)} %(中央値 ${resid.median[i].toFixed(1)})`, `${resid.detectors[i]}: ${v.toFixed(2)} % (median ${resid.median[i].toFixed(1)})`)}</title>
                    </rect>
                  ))}
                  {resid.bins.map((row, b) => row.map((v, i) => (
                    <rect key={`${b}-${i}`} x={rx(i) - rw / 2} width={rw} y={RH + b * cell} height={cell} fill={diverging(v)} stroke="#EEF0F2" strokeWidth={0.5}>
                      <title>{pick(`${resid.detectors[i]}・区間 ${b + 1}/${resid.bins.length}(信号の強さ ${resid.bin_norm[b].toFixed(0)}): ${v.toFixed(2)} %`, `${resid.detectors[i]} · segment ${b + 1}/${resid.bins.length} (signal strength ${resid.bin_norm[b].toFixed(0)}): ${v.toFixed(2)} %`)}</title>
                    </rect>
                  )))}
                  <text x={W - 8} y={RH - 3} textAnchor="end" fontSize={9} fill="#5B6570">{pick("帯の色: 橙 = 残る(+)、青 = 引きすぎ(−)、最も濃い色 = ±", "Strip colours: orange = left over (+), blue = over-subtracted (−), darkest = ±")}{hMax.toFixed(hMax < 10 ? 1 : 0)} %</text>
                  <text x={L - 6} y={RH + 9} textAnchor="end" fontSize={9} fill="#5B6570">{lbl("暗")}</text>
                  <text x={L - 6} y={RH + resid.bins.length * cell - 2} textAnchor="end" fontSize={9} fill="#5B6570">{lbl("明")}</text>
                  {resid.detectors.map((det, i) => i % (rd > 40 ? 3 : rd > 20 ? 2 : 1) === 0 && (
                    <text key={det} x={rx(i)} y={RH + resid.bins.length * cell + 10} fontSize={9} fill="#5B6570" textAnchor="end"
                      transform={`rotate(-55 ${rx(i)} ${RH + resid.bins.length * cell + 10})`}>{det.replace(/-A$/, "")}</text>
                  ))}
                </svg>
              )}
            </div>
          )}
          {u && controls > 0 && (
            <div className="unmix-add">
              <div className="label">{lbl("広がりの行列(Spillover Spreading Matrix)")}</div>
              <Help>{pick(<>
                単染色コントロールを unmix した値から、行の色素が明るいときに列の色素の陰性集団がどれだけ広がるかを示します
                (Nguyen ら 2013、Cytometry A 83:306 の式)。広がり = √(陽性の σ² − 陰性の σ²) ÷ √(陽性と陰性の中央値の差)、
                σ は 84 パーセンタイル − 中央値です。値が大きい組では、列の色素の暗い集団が見分けにくくなります。
                スペクトルを追加したときの陽性集団と陰性集団をそのまま使います。ファイル内のスペクトルや自家蛍光には行がありません。
              </>, <>
                From the unmixed values of the single-stain controls, shows how much the negative population of the column dye spreads when the row dye is bright
                (the formula of Nguyen et al. 2013, Cytometry A 83:306). Spread = √(σ² of the positives − σ² of the negatives) ÷ √(difference between the positive and negative medians),
                where σ is the 84th percentile − the median. For pairs with large values, dim populations of the column dye are hard to distinguish.
                The positive and negative populations chosen when the spectrum was added are used as they are. Spectra from the file and autofluorescence have no row.
              </>)}</Help>
              <div className="unmix-row">
                <button type="button" className="plain" onClick={() => void load<Spread>("/api/unmix/spread", setSpread)}>{lblf("広がりの行列を計算({0} 色素)", controls)}</button>
              </div>
              {spread && (
                <div className="table-wrap sim">
                  <table className="grid-table">
                    <thead><tr><th>{lbl("明るい色素 ＼ 広がる先")}</th>{spread.names.map((n, j) => <th key={n} title={n}>{j + 1}</th>)}</tr></thead>
                    <tbody>
                      {spread.rows.map((r) => (
                        <tr key={r.name}>
                          <td title={r.values ? pick(`陽性 ${r.n_pos?.toLocaleString()}・陰性 ${r.n_neg?.toLocaleString()} イベント、中央値の差 ${r.delta?.toFixed(0)}`, `${r.n_pos?.toLocaleString()} positive · ${r.n_neg?.toLocaleString()} negative events, difference of the medians ${r.delta?.toFixed(0)}`) : undefined}>{spread.names.indexOf(r.name) + 1}. {r.name}</td>
                          {r.values
                            ? r.values.map((v, j) => <td key={j} className="num" style={v === null ? { color: "#B0B6BD" } : { background: `rgba(214, 39, 40, ${(v / sMax) * 0.75})` }}
                                title={`${r.name} → ${spread.names[j]}`}>{v === null ? "–" : v.toFixed(2)}</td>)
                            : <td colSpan={spread.names.length} className="muted">{lbl("計算できません:")} {r.reason}</td>}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          )}
          <AllByN sample={sample} popId={popId} popName={popName} onShow={onShow} />
        </div>
        <div className="modal-foot"><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
