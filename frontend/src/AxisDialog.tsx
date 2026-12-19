import { useEffect, useMemo, useRef, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import { histPeak } from "./geometry";
import type { AppState, Sample, Tick, TransformSpec } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** FlowJo's "Customize Axis": the scale of one parameter is edited against a live histogram of the population
 *  in view; nothing changes until "適用". The setting can be given to several parameters at once. */

interface Preview { counts: number[]; ticks: Tick[]; shown: [number, number]; below: number; above: number; n: number }
type Kind = TransformSpec["kind"];
const KINDS: [Kind, string][] = [["linear", "線形 (Linear)"], ["log", "対数 (Log)"], ["biex", "Biex"], ["logicle", "logicle"], ["asinh", "arcsinh"]];
const CH_KIND: Record<string, string> = { scatter: "散乱光", fluoro: "蛍光", fluoro_ols: "蛍光 (計算し直した値)", detector: "生の検出器", image: "イメージング", pulse: "パルス形状", time: "時間", other: "その他" };
const W = 560, H = 250, L = 8, R = 8, T = 8, B = 30;
const fmt = (v: number) => (Number.isFinite(v) ? v.toLocaleString("en-US", { maximumFractionDigits: 3 }) : "–");
const tickText = (t: Tick, linear: boolean) => {
  if (t.value === 0) return "0";
  if (linear) return Math.abs(t.value) >= 1000 ? `${Math.round(t.value / 1000)}K` : String(t.value);
  return `${t.value < 0 ? "−" : ""}10^${Math.round(Math.log10(Math.abs(t.value)))}`;
};

function Num({ label, value, step, onChange, title, disabled }: { label: string; value: number; step: number; onChange(v: number): void; title?: string; disabled?: boolean }) {
  return (
    <label className="param" title={title}>
      <span>{lbl(label)}</span>
      <input type="number" step={step} value={Number.isFinite(value) ? value : ""} disabled={disabled}
        onChange={(e) => { if (Number.isFinite(e.target.valueAsNumber)) onChange(e.target.valueAsNumber); }} />
    </label>
  );
}

export function AxisDialog({ app, sample, popId, popName, channel, onApply, onClose }: {
  app: AppState; sample: Sample; popId: string | null; popName: string; channel: string;
  onApply(spec: TransformSpec, channels: string[]): Promise<void>; onClose(): void;
}) {
  const [draft, setDraft] = useState<TransformSpec>(() => ({ ...app.transforms[channel] }));
  const [picked, setPicked] = useState<string[]>([channel]);
  const [pv, setPv] = useState<Preview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const seq = useRef(0);
  const set = (patch: Partial<TransformSpec>) => setDraft((d) => ({ ...d, ...patch }));
  const valid = draft.kind !== "linear" || draft.t > draft.lo;

  // the histogram follows the draft (a short pause while a slider is moving)
  useEffect(() => {
    if (!valid) { setError(pick("最大は最小より大きくしてください", "Make the maximum larger than the minimum")); return; }
    const mine = ++seq.current;
    const timer = window.setTimeout(() => {
      json<Preview>(`/api/samples/${sample.id}/axis-preview`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ x: channel, pop: popId, spec: draft }) })
        .then((r) => { if (mine === seq.current) { setPv(r); setError(null); } })
        .catch((e) => { if (mine === seq.current) setError(e instanceof Error ? e.message : String(e)); });
    }, 120);
    return () => window.clearTimeout(timer);
  }, [draft, sample.id, popId, channel, valid]);

  const params = useMemo(() => sample.channels.filter((c) => app.transforms[c.name]), [sample, app]);
  const kindOf = (name: string) => sample.channels.find((c) => c.name === name)?.kind ?? "other";
  const sameKind = params.filter((c) => c.kind === kindOf(channel)).map((c) => c.name);
  const toggle = (name: string) => setPicked((p) => (p.includes(name) ? p.filter((n) => n !== name) : [...p, name]));
  const apply = async (close: boolean) => {
    if (!picked.length || !valid) return;
    setBusy(true);
    try { await onApply(draft, picked); if (close) onClose(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };

  const linear = draft.kind === "linear";
  const peak = pv ? histPeak(pv.counts) : 1;
  const n = pv?.counts.length ?? 1, bw = (W - L - R) / n;
  const bars = pv ? pv.counts.map((c, i) => { const h = Math.min(1, c / peak) * (H - T - B); return `M${(L + i * bw).toFixed(2)},${H - B}v${(-h).toFixed(2)}h${bw.toFixed(2)}v${h.toFixed(2)}z`; }).join("") : "";
  const labels: Tick[] = [];
  for (const t of pv?.ticks ?? []) {
    if (!t.major || (!linear && t.value !== 0 && Math.abs(t.value) < 100)) continue;
    if (labels.length && t.pos - labels[labels.length - 1].pos < 0.08) { if (t.value === 0) labels[labels.length - 1] = t; continue; }
    labels.push(t);
  }
  const widthSlider = Math.log10(Math.max(1, -draft.width));  // FlowJo's slider: 0-3 for a width basis of -1 to -1000

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide axis-dialog" role="dialog" aria-label={lbl("軸をカスタマイズ")}>
        <div className="modal-head">{lbl("軸をカスタマイズ (Customize Axis)")}: {channel}</div>
        <div className="axis-dialog-body">
          <div className="axis-dialog-main">
            <div className="note">{sample.name} › {popName}{pv ? pick(`・${pv.n.toLocaleString()} イベント`, ` · ${pv.n.toLocaleString()} events`) : ""}
              {pv && pv.n > 0 && (pv.below + pv.above) / pv.n > 0.08 && <strong className="warn">{pick(<>・軸の外に {(((pv.below + pv.above) / pv.n) * 100).toFixed(1)} %(左 {pv.below.toLocaleString()}、右 {pv.above.toLocaleString()})</>,
                <> · {(((pv.below + pv.above) / pv.n) * 100).toFixed(1)} % off the axis ({pv.below.toLocaleString()} left, {pv.above.toLocaleString()} right)</>)}</strong>}
            </div>
            <svg className="spectra" viewBox={`0 0 ${W} ${H}`} style={{ aspectRatio: `${W} / ${H}` }} role="img" aria-label={lbl("この軸でのヒストグラム")}>
              <path d={bars} fill="#9DB4E8" stroke="#2B4CBF" strokeWidth={0.4} />
              <line x1={L} y1={H - B} x2={W - R} y2={H - B} stroke="#3B4250" strokeWidth={1} />
              {(pv?.ticks ?? []).filter((t) => linear || t.value === 0 || Math.abs(t.value) >= 100).map((t) => (
                <line key={t.value} x1={L + t.pos * (W - L - R)} x2={L + t.pos * (W - L - R)} y1={H - B} y2={H - B + (t.major ? 6 : 3)} stroke="#3B4250" strokeWidth={1} />
              ))}
              {labels.map((t) => <text key={t.value} x={L + t.pos * (W - L - R)} y={H - B + 18} fontSize={10} textAnchor="middle" fill="#5B6570">{tickText(t, linear)}</text>)}
            </svg>
            {error && <div className="modal-error">{error}</div>}

            <div className="axis-dialog-group">
              <div className="label">{lbl("スケール (Scale)")}</div>
              <div className="axis-dialog-row">
                <label className="param"><span>{lbl("種類")}</span>
                  <select aria-label={lbl("スケールの種類")} value={draft.kind} onChange={(e) => set({ kind: e.target.value as Kind })}>
                    {KINDS.map(([k, label]) => <option key={k} value={k}>{lbl(label)}</option>)}
                  </select>
                </label>
                {linear
                  ? <Num label="最小 (Min)" value={draft.lo} step={1000} onChange={(v) => set({ lo: v })} />
                  : <label className="param" title={pick("この種類の軸では、最小は直接は指定できません(FlowJo と同じ)。下の設定から決まります", "On this kind of axis the minimum cannot be set directly (as in FlowJo); it follows from the settings below")}><span>{lbl("最小 (Min・自動)")}</span><input type="text" readOnly disabled value={pv ? fmt(pv.shown[0]) : "–"} /></label>}
                <Num label="最大 (Max)" value={draft.t} step={1000} onChange={(v) => { if (v > 0 || linear) set({ t: v }); }} />
              </div>
            </div>

            {!linear && (
              <div className="axis-dialog-group">
                <div className="label">{lbl("変換 (Transforms)")}</div>
                {draft.kind === "biex" && (
                  <>
                    <div className="axis-dialog-row">
                      <label className="slider"><span>{lbl("負側の桁数 (Extra Neg. Decades)")}</span>
                        <input type="range" min={0} max={1} step={0.05} value={Math.min(1, Math.max(0, draft.neg))} onChange={(e) => set({ neg: e.target.valueAsNumber })} /></label>
                      <Num label="" value={draft.neg} step={0.05} onChange={(v) => set({ neg: v })} />
                    </div>
                    <div className="axis-dialog-row">
                      <label className="slider"><span>{lbl("幅の基準 (Width Basis)。0 付近の圧縮の強さ")}</span>
                        <input type="range" min={0} max={3} step={0.05} value={Math.min(3, Math.max(0, widthSlider))} onChange={(e) => set({ width: -Math.round(10 ** e.target.valueAsNumber * 10) / 10 })} /></label>
                      <Num label="" value={draft.width} step={10} onChange={(v) => { if (v < 0) set({ width: v }); }} title={pick("負の値(FlowJo の既定は −10)", "A negative value (FlowJo's default is −10)")} />
                    </div>
                    <div className="axis-dialog-row"><Num label="正側の桁数" value={draft.pos} step={0.25} onChange={(v) => { if (v > 0) set({ pos: v }); }} /></div>
                  </>
                )}
                {draft.kind === "logicle" && (
                  <div className="axis-dialog-row">
                    <Num label="W(線形部分の幅)" value={draft.w} step={0.1} onChange={(v) => set({ w: v })} />
                    <Num label="M(桁数)" value={draft.m} step={0.25} onChange={(v) => { if (v > 0) set({ m: v }); }} />
                    <Num label="A(負側の追加桁数)" value={draft.a} step={0.25} onChange={(v) => set({ a: v })} />
                  </div>
                )}
                {draft.kind === "asinh" && (
                  <div className="axis-dialog-row">
                    <Num label="M(桁数)" value={draft.m} step={0.25} onChange={(v) => { if (v > 0) set({ m: v }); }} />
                    <Num label="A(負側の追加桁数)" value={draft.a} step={0.25} onChange={(v) => set({ a: v })} />
                  </div>
                )}
                {draft.kind === "log" && <div className="axis-dialog-row"><Num label="M(桁数)" value={draft.m} step={0.25} onChange={(v) => { if (v > 0) set({ m: v }); }} /></div>}
              </div>
            )}
            <Help>{pick(<>
              ヒストグラムは、いま開いている集団を、編集中の設定で描いたものです。「適用」を押すまで、プロットとゲートは変わりません。
              Biex では、負側の桁数を増やすと 0 より左が広がり、幅の基準の絶対値を大きくすると 0 付近が強く圧縮されます。
              軸の変換を変えると、ポリゴン・楕円・スパイダー・カーリー四分割の境界は表示上の形を保つので、入るイベントが変わることがあります(矩形・範囲・四分割は変わりません)。
            </>, <>
              The histogram shows the population now open, drawn with the settings being edited. Plots and gates do not change until you press "Apply".
              In Biex, more extra negative decades widen the part left of 0, and a larger absolute width basis compresses the region around 0 more strongly.
              When the axis transform is changed, the borders of polygon, ellipse, spider and curly quad gates keep their shape on screen, so the events inside them can change (rectangle, range and quad gates do not change).
            </>)}</Help>
          </div>

          <div className="axis-dialog-side">
            <div className="label">{lbl("適用するパラメータ (Apply to Parameters)")}</div>
            <div className="axis-dialog-row">
              <button type="button" className="plain" onClick={() => setPicked(Array.from(new Set([channel, ...sameKind])))}>{lblf("同じ種類をすべて({0})", sameKind.length)}</button>
              <button type="button" className="plain" onClick={() => setPicked([channel])}>{lbl("この軸だけ")}</button>
            </div>
            <div className="axis-dialog-list" role="listbox" aria-label={lbl("適用するパラメータ")} aria-multiselectable="true">
              {params.map((c) => (
                <label key={c.name} className={`check${picked.includes(c.name) ? " on" : ""}`}>
                  <input type="checkbox" checked={picked.includes(c.name)} onChange={() => toggle(c.name)} />
                  <span>{c.name}{c.label ? ` :: ${c.label}` : ""}</span>
                  <span className="muted">{lbl(CH_KIND[c.kind] ?? c.kind)}</span>
                </label>
              ))}
            </div>
          </div>
        </div>
        <div className="modal-foot">
          <span className="grow muted">{lblf("{0} 個のパラメータに適用します", picked.length)}</span>
          <button type="button" onClick={onClose}>{lbl("キャンセル")}</button>
          <button type="button" disabled={busy || !picked.length || !valid} onClick={() => void apply(false)}>{lbl("適用")}</button>
          <button type="button" className="primary" disabled={busy || !picked.length || !valid} onClick={() => void apply(true)}>{lbl("適用して閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
