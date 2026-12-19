import { useEffect, useMemo, useRef, useState } from "react";
import { Help } from "./Help";
import { api, json } from "./api";
import type { AppState, Axis, CompScope } from "./types";
import { lbl, pick } from "./i18n";

type Role = "none" | "single" | "unstained";
interface Suggest { samples: { sample_id: string; role: Role; detector: string | null; by: string | null }[]; saved: Saved | null }
interface Saved { controls: { sample_id: string; detector: string; threshold: number; upper?: number | null; auto?: boolean }[]; unstained_id: string | null; parent: string | null; negative: "unstained" | "internal"; positive?: "above" | "band" }
interface Spread { names: string[]; rows: { name: string; sample_id: string; values: (number | null)[] | null; total?: (number | null)[]; reason: string | null; delta?: number; n_pos?: number; n_neg?: number }[] }
interface Control {
  sample_id: string; detector: string; threshold: number; threshold_display: number; upper: number | null; upper_display: number | null; method: "manual" | "unstained99" | "otsu" | "band";
  hist: number[]; unstained_hist: number[] | null; n_parent: number; n_positive: number; pct_positive: number; ok: boolean; error: string | null; unstained_brighter?: boolean; unstained_shift?: number | null;
}
interface Auto { detectors: string[]; matrix: number[][]; version: string; gates: { sample: string; events: number; gated: number }[]; iterations: number; error_last: number; warnings: string[] }
interface Result { detectors: string[]; matrix: number[][]; controls: Control[]; missing: string[]; complete: boolean; singular: boolean }
/** a line: null = proposed by the app, {raw} = stored value, {display} = dragged on screen */
type Line = null | { raw: number } | { display: number };

const post = <T,>(url: string, data: unknown) => json<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });
const METHOD: Record<Control["method"], string> = { manual: "手動で動かした位置", unstained99: "未染色の 99 パーセンタイル", otsu: "大津の二値化", band: "陽性の中央値 − 2 rSD" };
const W = 360, H = 96, PADB = 16;
const fmt = (v: number) => (Math.abs(v) >= 1000 ? Math.round(v).toLocaleString() : v.toFixed(1));
const tickText = (v: number) => (v === 0 ? "0" : `${v < 0 ? "-" : ""}10${["⁰", "¹", "²", "³", "⁴", "⁵", "⁶", "⁷"][Math.round(Math.log10(Math.abs(v)))] ?? ""}`);

function area(hist: number[], top: number): string {
  const n = hist.length, h = H - PADB;
  let d = `M0,${h}`;
  hist.forEach((c, i) => { const y = h - Math.min(1, c / top) * (h - 4); d += `L${((i / n) * W).toFixed(1)},${y.toFixed(1)}L${(((i + 1) / n) * W).toFixed(1)},${y.toFixed(1)}`; });
  return d + `L${W},${h}Z`;
}
/** drop tick labels that would overlap the previous one (the linear part of a biexponential axis is crowded) */
function spaced<T extends { pos: number }>(ticks: T[]): T[] {
  const out: T[] = [];
  for (const t of ticks) if (!out.length || (t.pos - out[out.length - 1].pos) * W >= 26) out.push(t);
  return out;
}
/** tallest bin, leaving out the two edge bins where off-scale events pile up */
const peak = (h: number[]) => Math.max(1, ...h.slice(1, -1));

/** Histogram of the primary detector (uncompensated) with the positive / negative line; drag to move it. */
function Histo({ c, axis, name, onMove }: { c: Control; axis: Axis | undefined; name: string; onMove(display: number, upper: boolean): void }) {
  const ref = useRef<SVGSVGElement>(null);
  const [drag, setDrag] = useState<{ at: number; upper: boolean } | null>(null);
  const at = (e: React.PointerEvent) => { const r = ref.current!.getBoundingClientRect(); return Math.min(0.999, Math.max(0.001, (e.clientX - r.left) / r.width)); };
  const lo = drag && !drag.upper ? drag.at : c.threshold_display;
  const hi = c.upper_display === null ? null : drag?.upper ? drag.at : c.upper_display;
  const x = lo * W, x2 = hi === null ? W : hi * W;
  // with a band, the pointer takes the nearer of the two lines
  const nearUpper = (v: number) => c.upper_display !== null && Math.abs(v - c.upper_display) < Math.abs(v - c.threshold_display);
  return (
    <svg ref={ref} className="wiz-hist" viewBox={`0 0 ${W} ${H}`} role="img" aria-label={pick(`${name} のヒストグラム`, `Histogram of ${name}`)}
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); const v = at(e); setDrag({ at: v, upper: nearUpper(v) }); }}
      onPointerMove={(e) => { if (drag !== null) setDrag({ ...drag, at: at(e) }); }}
      onPointerUp={(e) => { if (drag !== null) { onMove(at(e), drag.upper); setDrag(null); } }}>
      <rect x={x} y={0} width={Math.max(0, x2 - x)} height={H - PADB} fill="#0072B2" opacity={0.08} />
      {c.unstained_hist && <path d={area(c.unstained_hist, peak(c.unstained_hist))} fill="#8A9199" opacity={0.45} />}
      <path d={area(c.hist, peak(c.hist))} fill="#0072B2" opacity={0.55} />
      <line x1={0} y1={H - PADB} x2={W} y2={H - PADB} stroke="#8A9199" strokeWidth={1} />
      {spaced(axis?.ticks.filter((t) => t.major && t.pos > 0.02 && t.pos < 0.98) ?? []).map((t) => (
        <g key={t.value}><line x1={t.pos * W} y1={H - PADB} x2={t.pos * W} y2={H - PADB + 3} stroke="#8A9199" />
          <text x={t.pos * W} y={H - 3} fontSize={9} textAnchor="middle" fill="#5B6570">{tickText(t.value)}</text></g>
      ))}
      <line className="wiz-line" x1={x} y1={0} x2={x} y2={H - PADB} stroke="#D55E00" strokeWidth={2} />
      <rect className="wiz-grip" x={x - 6} y={0} width={12} height={H - PADB} fill="transparent" />
      {hi !== null && <line className="wiz-line" x1={x2} y1={0} x2={x2} y2={H - PADB} stroke="#D55E00" strokeWidth={2} strokeDasharray="4 3" />}
      {hi !== null && <rect className="wiz-grip" x={x2 - 6} y={0} width={12} height={H - PADB} fill="transparent" />}
    </svg>
  );
}

/** Compensation matrix from single-stain controls: pick the controls, check each positive line, apply. */
export function CompWizard({ app, popName, onState, onNotice, onClose }: {
  app: AppState; popName: string | null; onState(s: AppState): void; onNotice(t: string): void; onClose(): void;
}) {
  const [roles, setRoles] = useState<Record<string, Role>>({});
  const [det, setDet] = useState<Record<string, string>>({});
  const [by, setBy] = useState<Record<string, string | null>>({});
  const [lines, setLines] = useState<Record<string, Line>>({});
  const [parent, setParent] = useState<string>("");
  const [negative, setNegative] = useState<"unstained" | "internal">("unstained");
  const [positive, setPositive] = useState<"above" | "band">("above");
  const [uppers, setUppers] = useState<Record<string, Line>>({});
  const [spread, setSpread] = useState<Spread | null>(null);
  // AutoSpill's matrix, shown next to the one from the medians before either is used
  const [auto, setAuto] = useState<Auto | null>(null);
  const [view, setView] = useState<"median" | "auto" | "diff">("median");
  // AutoSpill's scatter gate: the settings that can be changed (empty = the package default) and the scale it is found on
  const [gateDefs, setGateDefs] = useState<Record<string, { default: number; min: number; max: number; whole: boolean }>>({});
  const [gateSet, setGateSet] = useState<Record<string, string>>({});
  const [gateScale, setGateScale] = useState<"linear" | "log">("linear");
  useEffect(() => { json<typeof gateDefs>("/api/compwizard/autogate/settings").then(setGateDefs).catch(() => undefined); }, []);
  const [scope, setScope] = useState<CompScope>("all");
  const [ready, setReady] = useState(false);
  const [res, setRes] = useState<Result | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [axes, setAxes] = useState<Record<string, Axis>>({});
  const [hasAutospill, setHasAutospill] = useState(false); // R back end, server installs only
  useEffect(() => { json<{ r: { packages: Record<string, string | null> } }>("/api/capabilities").then((c) => setHasAutospill(!!c.r.packages.autospill)).catch(() => undefined); }, []);
  const [first, setFirst] = useState<string[]>([]); // controls found when the dialog opened: listed first

  const byId = useMemo(() => Object.fromEntries(app.samples.map((s) => [s.id, s])), [app.samples]);
  const order = [...app.samples.filter((s) => first.includes(s.id)), ...app.samples.filter((s) => !first.includes(s.id))];
  const singles = app.samples.filter((s) => roles[s.id] === "single");
  const unstained = app.samples.find((s) => roles[s.id] === "unstained") ?? null;
  const chosen = [...singles, ...(unstained ? [unstained] : [])];
  const parents = chosen.length ? [...new Set(chosen[0].gates.map((g) => g.name))].filter((n) => chosen.every((s) => s.gates.some((g) => g.name === n))) : [];
  const detectors = (sid: string) => {
    const s = byId[sid];
    if (!s) return [];
    if (s.compensation) return s.compensation.detectors;
    const raw = s.channels.filter((c) => c.kind === "detector" && !c.name.startsWith("Img")).map((c) => c.name);
    return raw.length ? raw : s.channels.filter((c) => c.kind === "fluoro" && c.name.endsWith("-A")).map((c) => c.name);
  };

  useEffect(() => {
    json<Suggest>("/api/compwizard").then((r) => {
      const d: Record<string, string> = {}, b: Record<string, string | null> = {}, ro: Record<string, Role> = {}, li: Record<string, Line> = {}, up: Record<string, Line> = {};
      for (const e of r.samples) { ro[e.sample_id] = e.role; if (e.detector) { d[e.sample_id] = e.detector; b[e.sample_id] = e.by; } }
      if (r.saved) { // the controls and lines used last time
        for (const k of Object.keys(ro)) ro[k] = "none";
        for (const c of r.saved.controls) { ro[c.sample_id] = "single"; d[c.sample_id] = c.detector; b[c.sample_id] = "saved"; li[c.sample_id] = c.auto ? null : { raw: c.threshold }; up[c.sample_id] = c.auto || c.upper == null ? null : { raw: c.upper }; }
        if (r.saved.unstained_id) ro[r.saved.unstained_id] = "unstained";
        setParent(r.saved.parent ?? ""); setNegative(r.saved.negative); setPositive(r.saved.positive ?? "above");
      } else {
        if (!r.samples.some((e) => e.role === "unstained")) setNegative("internal");
        const picked = app.samples.filter((s) => ro[s.id] !== "none");
        if (popName && picked.length && picked.every((s) => s.gates.some((g) => g.name === popName))) setParent(popName);
      }
      setFirst(Object.keys(ro).filter((k) => ro[k] !== "none"));
      setRoles(ro); setDet(d); setBy(b); setLines(li); setUppers(up); setReady(true);
    }).catch((e) => setError(String(e)));
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const request = () => ({
    controls: singles.map((s) => {
      const l = lines[s.id] ?? null, u = positive === "band" ? uppers[s.id] ?? null : null;
      return { sample_id: s.id, detector: det[s.id] ?? detectors(s.id)[0], threshold: l && "raw" in l ? l.raw : null, threshold_display: l && "display" in l ? l.display : null,
        upper: u && "raw" in u ? u.raw : null, upper_display: u && "display" in u ? u.display : null };
    }),
    unstained_id: unstained?.id ?? null, parent: parent || null, negative, positive, scope,
  });
  const key = ready ? JSON.stringify(request()) : "";
  // AutoSpill takes the controls and their detectors only: its matrix stays while lines and populations are changed
  const ctlKey = JSON.stringify([singles.map((s) => [s.id, det[s.id]])]);
  useEffect(() => { setAuto(null); setView("median"); }, [ctlKey]);
  const useAuto = !!auto && view !== "median";
  useEffect(() => {
    if (!ready) return;
    setSpread(null);
    if (!singles.length) { setRes(null); setError(null); return; }
    let stale = false;
    post<Result>("/api/compwizard/preview", request()).then((r) => { if (!stale) { setRes(r); setError(null); } })
      .catch((e) => { if (!stale) { setRes(null); setError(e instanceof Error ? e.message : String(e)); } });
    return () => { stale = true; };
  }, [key]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    for (const c of res?.controls ?? []) if (!axes[c.detector]) api.axis(c.detector).then((a) => setAxes((p) => ({ ...p, [c.detector]: a }))).catch(() => undefined);
  }, [res]); // eslint-disable-line react-hooks/exhaustive-deps

  const setRole = (sid: string, role: Role) => {
    setRoles((p) => {
      const next = { ...p, [sid]: role };
      if (role === "unstained") for (const k of Object.keys(next)) if (k !== sid && next[k] === "unstained") next[k] = "none";
      return next;
    });
    if (role === "single" && !det[sid]) { // ask for a detector for a control added by hand
      const used = new Set(singles.map((s) => det[s.id]));
      setDet((p) => ({ ...p, [sid]: detectors(sid).find((d) => !used.has(d)) ?? detectors(sid)[0] }));
      setBy((p) => ({ ...p, [sid]: "manual" }));
    }
  };
  const apply = async () => {
    setBusy(true);
    try {
      const r = await post<AppState & { applied: string[] }>(useAuto ? "/api/compwizard/use" : "/api/compwizard/apply", useAuto ? { ...request(), detectors: auto!.detectors, matrix: auto!.matrix } : request());
      onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
      onNotice(useAuto
        ? pick(`AutoSpill ${auto!.version} で計算した補正行列を、${r.applied.length} サンプルに適用しました`, `Applied the compensation matrix computed with AutoSpill ${auto!.version} to ${r.applied.length} samples`)
        : pick(`単染色コントロールから補正行列を計算し、${r.applied.length} サンプルに適用しました`, `Computed the compensation matrix from the single-stain controls and applied it to ${r.applied.length} samples`));
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  /** a scatter gate for every control, found by AutoSpill's own gating, then used as the parent */
  const autogate = async () => {
    setBusy(true); setError(null);
    try {
      const gate_settings = Object.fromEntries(Object.entries(gateSet).filter(([, v]) => v.trim() !== "" && Number.isFinite(Number(v))).map(([k, v]) => [k, Number(v)]));
      const r = await post<AppState & { parent: string; gates: { sample: string; events: number; gated: number; count: number }[]; version: string }>("/api/compwizard/autogate", { ...request(), gate_settings, gate_scale: gateScale });
      onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
      setParent(r.parent);
      const pct = r.gates.map((g) => (100 * g.count) / Math.max(g.events, 1));
      onNotice(pick(`AutoSpill ${r.version} の方法で散乱光のゲート「${r.parent}」を ${r.gates.length} サンプルに作り、親の集団にしました(各サンプルの ${Math.round(Math.min(...pct))}〜${Math.round(Math.max(...pct))} %)。形はプロットで確かめ、必要なら動かしてください`,
        `Made the scatter gate "${r.parent}" on ${r.gates.length} samples with the method of AutoSpill ${r.version} and set it as the parent population (${Math.round(Math.min(...pct))}–${Math.round(Math.max(...pct))} % of each sample). Check its shape on a plot and move it if needed`));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const loadSpread = async () => {
    setBusy(true); setError(null);
    try { setSpread(await post<Spread>("/api/compwizard/spread", useAuto ? { ...request(), detectors: auto!.detectors, matrix: auto!.matrix } : request())); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const sMax = spread ? Math.max(1e-9, ...spread.rows.flatMap((r) => (r.values ?? []).map((v) => v ?? 0))) : 1;
  const autospill = async () => {
    setBusy(true); setError(null);
    try {
      const r = await post<Auto>("/api/compwizard/autospill/preview", request());
      setAuto(r); setView("auto"); setSpread(null);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const BY: Record<string, string> = { name: "名前から", brightness: "明るさから推定", saved: "前回の設定", manual: "手動" };
  const warn = res?.controls.filter((c) => !c.ok && !c.error).length ?? 0;

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label={lbl("補正ウィザード")}>
        <div className="modal-head">{lbl("単染色コントロールから補正行列を計算")}</div>
        <div className="unmix-body">
          <Help>{pick(<>
            コントロールごとに、主検出器(補正前の値)のヒストグラムへ陽性と陰性を分ける線を自動で引きます。線はドラッグで動かせます。
            漏れ込みは各検出器の「陽性の中央値 − 陰性の中央値」を主検出器の値で割って求めます。
            線の初期位置は、未染色コントロールがあればその 99 パーセンタイル、無ければ大津の二値化です(FlowJo は決め方を公開していないため、このアプリの選択です)。
          </>, <>
            For each control, a line separating positive from negative events is drawn automatically on the histogram of the primary detector (uncompensated values). The line can be dragged.
            Spillover into each detector is computed as its "median of the positives − median of the negatives" divided by the value for the primary detector.
            The initial position of the line is the 99th percentile of the unstained control when there is one, otherwise Otsu's threshold (FlowJo does not publish how it places the line, so this is this app's choice).
          </>)}</Help>
          {error && <div className="modal-error">{error}</div>}

          <div className="label">{pick(<>1. コントロールを選ぶ(名前に comp / single / unstained を含むものと、検出器の色素名だけの名前(APC.fcs など)を自動で選んでいます)</>,
            <>1. Choose the controls (samples whose names contain comp / single / unstained, and samples named only after the dye of a detector (APC.fcs etc.), are selected automatically)</>)}</div>
          <div className="table-wrap wiz-samples">
            <table className="grid-table">
              <thead><tr><th>{lbl("サンプル")}</th><th>{lbl("グループ")}</th><th>{lbl("役割")}</th><th>{lbl("主検出器")}</th><th /></tr></thead>
              <tbody>
                {order.map((s) => (
                  <tr key={s.id} className={roles[s.id] && roles[s.id] !== "none" ? "" : "muted-row"}>
                    <td>{s.name}</td><td>{s.group}</td>
                    <td>
                      <select aria-label={pick(`${s.name} の役割`, `Role of ${s.name}`)} value={roles[s.id] ?? "none"} onChange={(e) => setRole(s.id, e.target.value as Role)}>
                        <option value="none">{lbl("使わない")}</option><option value="single">{lbl("単染色")}</option><option value="unstained">{lbl("未染色")}</option>
                      </select>
                    </td>
                    <td>
                      {roles[s.id] === "single" && (
                        <select aria-label={pick(`${s.name} の主検出器`, `Primary detector of ${s.name}`)} value={det[s.id] ?? ""}
                          onChange={(e) => { setDet((p) => ({ ...p, [s.id]: e.target.value })); setBy((p) => ({ ...p, [s.id]: "manual" })); setLines((p) => ({ ...p, [s.id]: null })); }}>
                          {detectors(s.id).map((d) => { const l = s.channels.find((c) => c.name === d)?.label; return <option key={d} value={d}>{l ? `${l} : ${d}` : d}</option>; })}
                        </select>
                      )}
                    </td>
                    <td className="muted">{roles[s.id] === "single" ? lbl(BY[by[s.id] ?? "manual"]) : ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="unmix-row">
            <label className="check"><span>{lbl("親の集団")}</span>
              <select aria-label={lbl("親の集団")} value={parent} onChange={(e) => setParent(e.target.value)}>
                <option value="">{lbl("すべてのイベント")}</option>
                {parents.map((n) => <option key={n} value={n}>{n}</option>)}
                {parent && !parents.includes(parent) && <option value={parent}>{parent}{pick("(一部のコントロールに無い)", " (missing in some controls)")}</option>}
              </select>
            </label>
            <label className="check"><span>{lbl("陰性")}</span>
              <select aria-label={lbl("陰性の取り方")} value={negative} onChange={(e) => setNegative(e.target.value as "unstained" | "internal")}>
                <option value="unstained" disabled={!unstained}>{lbl("未染色コントロール")}</option>
                <option value="internal">{lbl("各コントロールの線より下")}</option>
              </select>
            </label>
            <label className="check"><span>{lbl("陽性")}</span>
              <select aria-label={lbl("陽性の取り方")} value={positive} onChange={(e) => setPositive(e.target.value as "above" | "band")}
                title={pick("帯: 下の線と上の線(破線)の間を陽性にします。FlowJo 11 のウィザードと同じ形です。線を動かしていないコントロールでは、線より上のイベントの中央値 ± 2 rSD(軸の目盛り上)を初期位置にします(FlowJo は決め方を公開していないため、このアプリの選択です)",
                  "Band: events between the lower line and the upper (dashed) line are positive. This is the same form as in the FlowJo 11 wizard. For controls whose lines have not been moved, the initial positions are the median ± 2 rSD (on the axis scale) of the events above the line (FlowJo does not publish how it places them, so this is this app's choice)")}>
                <option value="above">{lbl("線より右すべて")}</option><option value="band">{lbl("帯(下の線と上の線の間)")}</option>
              </select>
            </label>
            {hasAutospill && <button type="button" className="plain" disabled={busy || !singles.length}
              title={pick("R の AutoSpill が補正の前に掛ける散乱光のゲート(散乱光の上下 1 % を除き、いちばん密な集団を凸包で囲む。設定は原著のまま)を各コントロールと未染色コントロールで求め、普通の多角形ゲートとして追加して親の集団にします。細胞のコントロールでは、狭い集団だけを囲むことがあります",
                "Finds, on each control and on the unstained control, the scatter gate that R's AutoSpill applies before compensation (the top and bottom 1 % of scatter are left out and the densest population is enclosed in a convex hull; settings as published), adds it as an ordinary polygon gate and makes it the parent population. On cell controls it may enclose only a narrow population")}
              onClick={() => void autogate()}>{lbl("散乱光のゲートを自動で作る")}</button>}
            <label className="check"><span>{lbl("適用先")}</span>
              <select aria-label={lbl("行列の適用先")} value={scope} onChange={(e) => setScope(e.target.value as CompScope)}>
                <option value="all">{lbl("すべてのサンプル")}</option><option value="group">{lbl("コントロールと同じグループ")}</option>
              </select>
            </label>
          </div>
          {hasAutospill && (
            <details className="wiz-gate-settings">
              <summary>{lbl("散乱光の自動ゲートの設定(AutoSpill。空欄 = 原著の値)")}</summary>
              <Help>{pick(<>
                AutoSpill は、散乱光 2 軸の密度(2 次元カーネル密度推定)からいちばん密な集団を選び、その集団のイベントのうち密度が「最小 + 閾値 ×(最大 − 最小)」より高いものの凸包をゲートにします。
                <strong>{lbl("密度の閾値")}</strong>を下げるとゲートが広がり、上げると狭まります。手元の評価(FACSVerse の細胞、LSR II のビーズ)では、0.05〜0.33 の範囲で補正行列はほとんど変わらず、0.5 以上ではイベントが減って不安定になりました。
                <strong>{lbl("何番目の極大")}</strong>は、密度の山を高い順に数えた番号です(1 = いちばん高い山)。目的の集団が 2 番目に密な山のときに変えます。
                <strong>{lbl("スケール")}</strong>の対数は、散乱光を log10 にしてから同じ手順を行います(パッケージには無い使い方です)。
                作ったゲートは普通の多角形ゲートなので、プロットで動かせます。FlowJo の Size ゲートと同じ集団になるとは限りません(FlowJo は決め方を公開していません)。
              </>, <>
                AutoSpill picks the densest population from the density of the two scatter axes (2-D kernel density estimate) and makes the gate the convex hull of those events of that population whose density is higher than "minimum + threshold × (maximum − minimum)".
                Lowering the <strong>{lbl("密度の閾値")}</strong> widens the gate; raising it narrows it. In our own tests (cells on a FACSVerse, beads on an LSR II), the compensation matrix hardly changed between 0.05 and 0.33, and from 0.5 upwards events were lost and it became unstable.
                <strong>{lbl("何番目の極大")}</strong> is the rank of the density peak, counted from the highest (1 = the highest peak). Change it when the population you want is the second-densest peak.
                The log option of <strong>{lbl("スケール")}</strong> takes log10 of the scatter values and then runs the same procedure (a use the package does not offer).
                The gate made is an ordinary polygon gate, so it can be moved on the plot. It does not necessarily give the same population as FlowJo's Size gate (FlowJo does not publish how that gate is made).
              </>)}</Help>
              <div className="unmix-row">
                {([["density.threshold", "密度の閾値"], ["gate.bound.density.max.target", "何番目の極大"], ["gate.bound.density.max.mad.factor", "領域の幅(MAD の倍数)"],
                  ["gate.bound.density.bw.factor", "帯域幅の倍率 1(集団を探す)"], ["gate.region.density.bw.factor", "帯域幅の倍率 2(領域内)"], ["gate.region.max.density.bw.factor", "帯域幅の倍率 3(閾値を掛ける密度)"],
                  ["gate.bound.density.max.exclusion.corner", "左下の除外(範囲の割合)"], ["gate.data.trim.factor.x.min", "下端の切り落とし(X)"], ["gate.data.trim.factor.y.min", "下端の切り落とし(Y)"],
                  ["gate.data.trim.factor.x.max", "上端の切り落とし(X)"], ["gate.data.trim.factor.y.max", "上端の切り落とし(Y)"]] as const).filter(([k]) => gateDefs[k]).map(([k, label]) => (
                  <label key={k} className="check" title={pick(`${k}(${gateDefs[k].min}〜${gateDefs[k].max})`, `${k} (${gateDefs[k].min}–${gateDefs[k].max})`)}><span>{lbl(label)}</span>
                    <input type="number" aria-label={lbl(label)} style={{ width: 70 }} value={gateSet[k] ?? ""} placeholder={String(gateDefs[k].default)}
                      min={gateDefs[k].min} max={gateDefs[k].max} step={gateDefs[k].whole ? 1 : 0.01} onChange={(e) => setGateSet((p) => ({ ...p, [k]: e.target.value }))} />
                  </label>
                ))}
                <label className="check"><span>{lbl("スケール")}</span>
                  <select aria-label={lbl("ゲートを求めるスケール")} value={gateScale} onChange={(e) => setGateScale(e.target.value as "linear" | "log")}>
                    <option value="linear">{lbl("線形(原著)")}</option><option value="log">{lbl("対数")}</option>
                  </select>
                </label>
                <button type="button" className="plain" onClick={() => { setGateSet({}); setGateScale("linear"); }}>{lbl("原著の値に戻す")}</button>
              </div>
            </details>
          )}
          {res && negative === "unstained" && res.controls.some((c) => c.unstained_brighter) && (
            <div className="wiz-note" role="note">{pick(<>
              注意: 未染色コントロールが、{res.controls.filter((c) => c.unstained_brighter).map((c) => c.detector.replace(/-A$/, "")).join("、")} のコントロールの陰性より明るく出ています。
              未染色と単染色で細胞の種類や状態が違う(自家蛍光の強い細胞が多い、など)と起こります。このまま陰性に使うと、陽性の線が高くなりすぎて陽性が減り、漏れ込みが小さめ(負)に出ることがあります。
              「陰性」を「各コントロールの線より下」に変えるか、AutoSpill(未染色を使いません)と比べてください。
            </>, <>
              Note: the unstained control is brighter than the negatives of the {res.controls.filter((c) => c.unstained_brighter).map((c) => c.detector.replace(/-A$/, "")).join(", ")} control(s).
              This happens when the unstained and single-stain controls differ in cell type or state (for example, more cells with strong autofluorescence). Used as the negative as it is, it can put the positive line too high, so that fewer events are positive and spillover comes out low (negative).
              Change "Negative" to "Below the line of each control", or compare with AutoSpill (which does not use the unstained control).
            </>)}</div>
          )}
          {!parent && chosen.length > 0 && (
            <div className="wiz-note" role="note">{pick(<>
              注意: 親の集団が「すべてのイベント」です。破片や凝集が混ざると、漏れ込みの値が高めに出ることがあります(公開のビーズのデータで、最大 0.018 高く出ました)。
              各コントロールで、散乱光(FSC / SSC)でビーズや細胞を囲んだゲートを同じ名前で作り、ここで親に選んでください。「グループへ適用」で全コントロールに同じゲートを付けられます。AutoSpill は散乱光のゲートを自分で掛けるので、この設定は使いません。
            </>, <>
              Note: the parent population is "All events". When debris or aggregates are mixed in, spillover values can come out high (on a public bead data set they were up to 0.018 higher).
              On each control, make a scatter (FSC / SSC) gate around the beads or cells with the same name, and choose it as the parent here. "Apply to group" puts the same gate on all controls. AutoSpill applies its own scatter gate, so it does not use this setting.
            </>)}</div>
          )}

          {res && (
            <>
              <div className="label">{pick(<>2. 陽性の線を確かめる(青 = コントロール、灰 = 未染色、{positive === "band" ? "橙の線と破線の間が陽性" : "橙の線より右が陽性"})</>,
                <>2. Check the positive lines (blue = control, grey = unstained; {positive === "band" ? "events between the orange line and the dashed line are positive" : "events right of the orange line are positive"})</>)}</div>
              <div className="wiz-grid">
                {res.controls.map((c) => {
                  const s = byId[c.sample_id];
                  return (
                    <div key={c.sample_id} className={`wiz-card${c.error ? " bad" : c.ok ? "" : " warn"}`}>
                      <div className="wiz-title"><strong>{c.detector}</strong><span className="muted">{s?.name}</span></div>
                      <Histo c={c} axis={axes[c.detector]} name={s?.name ?? ""} onMove={(display, upper) => (upper ? setUppers : setLines)((p) => ({ ...p, [c.sample_id]: { display } }))} />
                      <div className="wiz-info">
                        <span>{pick(<>陽性 {c.n_positive.toLocaleString()} / {c.n_parent.toLocaleString()}({c.pct_positive.toFixed(1)}%)</>,
                          <>Positive {c.n_positive.toLocaleString()} / {c.n_parent.toLocaleString()} ({c.pct_positive.toFixed(1)}%)</>)}</span>
                        <span className="muted">{pick(<>線 {fmt(c.threshold)}{c.upper !== null ? ` 〜 ${fmt(c.upper)}` : ""}・{METHOD[c.method]}</>,
                          <>Line {fmt(c.threshold)}{c.upper !== null ? ` – ${fmt(c.upper)}` : ""} · {lbl(METHOD[c.method])}</>)}</span>
                        {(c.method === "manual" || uppers[c.sample_id]) && <button type="button" className="plain"
                          onClick={() => { setLines((p) => ({ ...p, [c.sample_id]: null })); setUppers((p) => ({ ...p, [c.sample_id]: null })); }}>{lbl("自動の位置に戻す")}</button>}
                      </div>
                      {c.error && <div className="wiz-msg bad">{c.error}</div>}
                      {!c.error && !c.ok && <div className="wiz-msg warn">{pick("陽性が少なすぎます(100 イベント超かつ親の 2% 以上が目安)", "Too few positives (as a guide: more than 100 events and at least 2% of the parent)")}</div>}
                      {c.unstained_brighter && <div className="wiz-msg warn" title={pick("未染色コントロールの中央値が、このコントロール自身の陰性(このコントロールだけで大津の二値化をしたときの下側)の中央値より、その陰性のばらつき(rSD)の 1 倍を超えて高いときに出します(軸の目盛り上で比較。基準はこのアプリの選択です)",
                        "Shown when the median of the unstained control is higher than the median of this control's own negatives (the lower part when Otsu's threshold is applied to this control alone) by more than 1 × the spread (rSD) of those negatives (compared on the axis scale; the criterion is this app's choice)")}>{pick(
                        <>未染色コントロールのほうが、このコントロールの陰性より明るいです(陰性のばらつきの {c.unstained_shift?.toFixed(1)} 倍)</>,
                        <>The unstained control is brighter than the negatives of this control ({c.unstained_shift?.toFixed(1)} × the spread of the negatives)</>)}</div>}
                    </div>
                  );
                })}
              </div>

              <div className="label">{lbl("3. 行列(%。行 = 色素の主検出器、列 = 漏れ込む先)")}</div>
              {auto && (
                <div className="unmix-row">
                  <label className="check"><span>{lbl("表示する行列")}</span>
                    <select aria-label={lbl("表示する行列")} value={view} onChange={(e) => { setView(e.target.value as typeof view); setSpread(null); }}>
                      <option value="median">{lbl("中央値の方式(上の線から)")}</option><option value="auto">AutoSpill</option><option value="diff">{lbl("差(AutoSpill − 中央値の方式)")}</option>
                    </select>
                  </label>
                  <span className="note">{pick(<>
                    AutoSpill {auto.version}: {auto.iterations} 回で収束、残った補正誤差 {auto.error_last.toExponential(1)}
                    {auto.gates.length ? `、散乱光の自動ゲートは各コントロールの ${Math.round(Math.min(...auto.gates.map((g) => (100 * g.gated) / Math.max(g.events, 1))))}〜${Math.round(Math.max(...auto.gates.map((g) => (100 * g.gated) / Math.max(g.events, 1))))} %` : ""}。
                    上の陽性の線・親の集団・未染色コントロールは使っていません。{view === "diff" ? "差の表は見るだけで、適用されるのは AutoSpill の行列です。" : ""}
                  </>, <>
                    AutoSpill {auto.version}: converged in {auto.iterations} iterations, remaining compensation error {auto.error_last.toExponential(1)}
                    {auto.gates.length ? `; the automatic scatter gate holds ${Math.round(Math.min(...auto.gates.map((g) => (100 * g.gated) / Math.max(g.events, 1))))}–${Math.round(Math.max(...auto.gates.map((g) => (100 * g.gated) / Math.max(g.events, 1))))} % of each control` : ""}.
                    The positive lines, parent population and unstained control above are not used.{view === "diff" ? " The difference table is for viewing only; the matrix that is applied is AutoSpill's." : ""}
                  </>)}</span>
                </div>
              )}
              {auto && view !== "median" && auto.warnings.length > 0 && <div className="wiz-note" role="note">{pick("注意: ", "Note: ")}{auto.warnings.join(" / ")}</div>}
              {res.missing.length > 0 && <div className="note">{pick("コントロールが無い検出器は補正しません: ", "Detectors without a control are not compensated: ")}{res.missing.join(", ")}</div>}
              <div className="table-wrap">
                <table className="grid-table comp">
                  <thead><tr><th />{res.detectors.map((d) => <th key={d}>{d.replace(/-A$/, "")}</th>)}</tr></thead>
                  <tbody>
                    {(useAuto ? auto!.matrix : res.matrix).map((row, i) => (
                      <tr key={i} className={res.missing.includes(res.detectors[i]) ? "muted-row" : ""}>
                        <th>{res.detectors[i]}</th>
                        {row.map((v, j) => {
                          const shown = view === "diff" && auto ? (v - res.matrix[i][j]) * 100 : v * 100;
                          return <td key={j} className={i === j ? "diag" : ""}>{view === "diff" && auto && i !== j && shown > 0 ? "+" : ""}{shown.toFixed(2)}</td>;
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="label">{lbl("4. 広がりの行列(SSM)")}</div>
              <Help>{pick(<>
                補正しても残る「広がり」の大きさです(Nguyen ら 2013、Cytometry A)。行の色素が明るいとき、列の検出器で陰性集団がどれだけ広がるかを示し、値が大きい組み合わせほど、その検出器で暗い陽性が見分けにくくなります。
                上の陽性・陰性の集団を、表示中の行列(中央値の方式、または AutoSpill)で補正した値で計算します。式は SS = √(σ陽性² − σ陰性²) ÷ √(陽性と陰性の中央値の差)、σ = 84 パーセンタイル − 中央値 で、FlowJo の SSM と同じ定義です(FlowJo 11 が保存していた値と一致することを確認)。
                陽性が陰性より広くない組み合わせは 0 になります。セルにカーソルを置くと、割る前の値(FlowJo の Total Spreading Matrix)が出ます。
              </>, <>
                The size of the spreading that remains after compensation (Nguyen et al. 2013, Cytometry A). It shows how much the negative population spreads in the column's detector when the row's dye is bright; the larger the value for a combination, the harder it is to tell dim positives apart in that detector.
                It is computed from the positive and negative populations above, compensated with the matrix shown (median method, or AutoSpill). The formula is SS = √(σpos² − σneg²) ÷ √(difference between the positive and negative medians), with σ = 84th percentile − median; this is the same definition as FlowJo's SSM (checked to match the values saved by FlowJo 11).
                Combinations in which the positives are not wider than the negatives are 0. Hover over a cell to see the value before the division (FlowJo's Total Spreading Matrix).
              </>)}</Help>
              <div className="unmix-row">
                <button type="button" className="plain" disabled={busy || !res.complete || (!useAuto && res.singular)} onClick={() => void loadSpread()}>{pick(
                  <>広がりの行列を計算({useAuto ? "AutoSpill の行列" : "中央値の方式の行列"})</>,
                  <>Compute the spillover spreading matrix ({useAuto ? "AutoSpill's matrix" : "matrix from the median method"})</>)}</button>
              </div>
              {spread && (
                <div className="table-wrap">
                  <table className="grid-table comp">
                    <thead><tr><th>{lbl("明るい色素 ＼ 広がる先")}</th>{spread.names.map((d) => <th key={d}>{d.replace(/-A$/, "")}</th>)}</tr></thead>
                    <tbody>
                      {spread.rows.map((r) => (
                        <tr key={r.name}>
                          <th title={r.values ? pick(`陽性 ${r.n_pos?.toLocaleString()}・陰性 ${r.n_neg?.toLocaleString()} イベント、中央値の差 ${r.delta?.toFixed(0)}`,
                            `${r.n_pos?.toLocaleString()} positive · ${r.n_neg?.toLocaleString()} negative events, difference of the medians ${r.delta?.toFixed(0)}`) : undefined}>{r.name}</th>
                          {r.values ? r.values.map((v, j) => (
                            <td key={j} className={v === null ? "diag" : ""} style={v === null ? undefined : { background: `rgba(213, 94, 0, ${(0.55 * v / sMax).toFixed(3)})` }}
                              title={v === null ? undefined : pick(`${r.name} → ${spread.names[j]}: SSM ${v.toFixed(3)}、割る前の値(TSM)${r.total?.[j]?.toFixed(1) ?? "–"}`,
                                `${r.name} → ${spread.names[j]}: SSM ${v.toFixed(3)}, value before the division (TSM) ${r.total?.[j]?.toFixed(1) ?? "–"}`)}>{v === null ? "–" : v.toFixed(2)}</td>
                          )) : <td colSpan={spread.names.length} className="muted">{r.reason}</td>}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
        <div className="modal-foot">
          <span className="note grow">{warn > 0 ? pick(`${warn} 件のコントロールで陽性が少なすぎます。線の位置を確かめてください。`, `${warn} control(s) have too few positives. Check the position of the lines.`) : ""}</span>
          {busy && <span className="note">{lbl("計算中…")}</span>}
          <button type="button" onClick={onClose}>{lbl("閉じる")}</button>
          {hasAutospill && <button type="button" disabled={busy || singles.length < 2}
            title={pick("R の AutoSpill(Roca ら 2021、Nat Commun)。各コントロールで、主検出器とほかの検出器の値の関係を頑健な線形回帰で求め、補正後の傾きが 0 になるまで行列を繰り返し調整します。手順と数値の設定は原著のままです。上の陽性の線、親の集団、未染色コントロールは使いません。細胞やビーズは、AutoSpill が散乱光で自動で囲みます。結果は「3. 行列」に表示され、適用するまでサンプルは変わりません。1 分ほどかかります",
              "R's AutoSpill (Roca et al. 2021, Nat Commun). On each control, it finds the relation between the values of the primary detector and of each other detector by robust linear regression, and adjusts the matrix iteratively until the slopes after compensation are 0. The procedure and numerical settings are as published. The positive lines, parent population and unstained control above are not used. AutoSpill encloses the cells or beads on scatter by itself. The result is shown under \"3. Matrix\", and the samples do not change until it is applied. Takes about a minute")}
            onClick={() => void autospill()}>{lbl("AutoSpill で計算")}</button>}
          <button type="button" className="primary" disabled={busy || !res || (useAuto ? false : !res.complete || res.singular)} onClick={() => void apply()}>{useAuto ? lbl("AutoSpill の行列を適用") : lbl("計算した行列を適用")}</button>
        </div>
      </div>
    </div>
  );
}
