import { useRef, useState } from "react";
import { json } from "./api";
import { lbl, pick } from "./i18n";
import type { AppState, Sample } from "./types";

/** Derived parameters (FlowJo: Derive Parameters): a new parameter computed from others, e.g. a ratio. The
 *  expression names parameters as [name]; the server evaluates it on the linear (compensated) values and adds the
 *  result to the sample as a parameter of its own (derive.derived_parameter). */
export function DerivedDialog(p: { sample: Sample; group: Sample[]; groupName: string; onState(s: AppState): void; onNotice(t: string): void; onClose(): void }) {
  const [name, setName] = useState("");
  const [expr, setExpr] = useState("");
  const [all, setAll] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const box = useRef<HTMLInputElement>(null);
  let have: Record<string, string> = {};
  try { have = JSON.parse(p.sample.keywords.CYTOWB_FORMULAS ?? "{}") as Record<string, string>; } catch { /* not a list */ }
  const insert = (t: string) => {
    const e = box.current, at = e?.selectionStart ?? expr.length, to = e?.selectionEnd ?? expr.length;
    const next = expr.slice(0, at) + t + expr.slice(to);
    setExpr(next);
    window.setTimeout(() => { e?.focus(); e?.setSelectionRange(at + t.length, at + t.length); }, 0);
  };
  const post = async (path: string, body: object) => json<AppState & { done?: string[]; skipped?: { sample: string; reason: string }[]; nonfinite?: number }>(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const run = async (n: string, x: string) => {
    setBusy(true); setError("");
    try {
      const r = await post("/api/derived-parameter", { sample_ids: all ? p.group.map((s) => s.id) : [p.sample.id], name: n, expr: x });
      p.onState(r);
      const skipped = r.skipped ?? [];
      if (!r.done?.length) { setError(skipped.map((s) => `${s.sample}: ${s.reason}`).join("\n")); return; }
      p.onNotice(pick(`派生パラメータ「${n}」を ${r.done.length} サンプルに追加しました(軸の選択肢の「その他」にあります)${r.nonfinite ? `。計算できないイベント ${r.nonfinite.toLocaleString()} 個は 0 にしました` : ""}${skipped.length ? `。${skipped.length} サンプルは対象外: ${skipped[0].reason}` : ""}`,
        `Added the derived parameter "${n}" to ${r.done.length} samples (under "Other" in the axis choices)${r.nonfinite ? `. ${r.nonfinite.toLocaleString()} events that could not be computed were set to 0` : ""}${skipped.length ? `. ${skipped.length} samples left out: ${skipped[0].reason}` : ""}`));
      setName(""); setExpr("");
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const drop = async (n: string) => {
    setBusy(true); setError("");
    try { p.onState(await post("/api/derived-parameter/drop", { sample_ids: [p.sample.id], name: n })); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  const params = p.sample.channels.filter((c) => !(c.name in have));
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) p.onClose(); }}>
      <div className="modal derived-dialog" role="dialog" aria-label={lbl("派生パラメータ")}>
        <div className="modal-head">{lbl("派生パラメータ")} · {p.sample.name}</div>
        <div className="modal-note">{pick("ほかのパラメータから計算した値を、新しいパラメータとして追加します(比、差など)。パラメータは [名前] の形で書きます。下の一覧を押すと入ります。使えるのは数字、+ − * / **、括弧、log10 / log / sqrt / abs / exp です。計算には補正後の線形の値を使います。",
          "Adds a value computed from other parameters as a new parameter (a ratio, a difference, ...). Write parameters as [name]; click one in the list below to insert it. Allowed: numbers, + − * / **, parentheses, log10 / log / sqrt / abs / exp. The linear, compensated values are used.")}</div>
        {error && <div className="modal-error" style={{ whiteSpace: "pre-wrap" }}>{error}</div>}
        <form className="derived-form" onSubmit={(e) => { e.preventDefault(); if (name.trim() && expr.trim()) void run(name.trim(), expr.trim()); }}>
          <label><span>{lbl("名前")}</span><input aria-label={lbl("派生パラメータの名前")} value={name} maxLength={40} placeholder="Ratio" onChange={(e) => setName(e.target.value)} /></label>
          <label className="grow"><span>{lbl("数式")}</span><input ref={box} aria-label={lbl("派生パラメータの数式")} value={expr} placeholder="[FITC-A] / [PE-A]" onChange={(e) => setExpr(e.target.value)} /></label>
          <button type="submit" className="primary" disabled={busy || !name.trim() || !expr.trim()}>{busy ? lbl("計算中…") : lbl("追加")}</button>
        </form>
        <div className="derived-params">
          {params.map((c) => <button key={c.name} type="button" className="chip-btn" title={c.name} onClick={() => insert(`[${c.name}]`)}>{c.label ? `${c.label} : ${c.name}` : c.name}</button>)}
        </div>
        {p.group.length > 1 && <label className="check"><input type="checkbox" checked={all} onChange={(e) => setAll(e.target.checked)} /><span>{pick(`グループ「${p.groupName}」の全サンプル(${p.group.length})に追加する`, `Add to every sample of group "${p.groupName}" (${p.group.length})`)}</span></label>}
        <div className="modal-note">{pick("値は計算した時点のものです。あとで蛍光補正を変えても自動では変わりません。その場合は下の「計算し直す」を押してください。0 での割り算など、計算できないイベントは 0 になります。",
          "The values are those of the moment they are computed: they do not follow a later change of the compensation. Press \"Compute again\" below in that case. Events that cannot be computed (division by 0, ...) get 0.")}</div>
        {Object.keys(have).length > 0 && (
          <table className="derived-list">
            <tbody>
              {Object.entries(have).map(([n, x]) => (
                <tr key={n}>
                  <td className="strong">{n}</td><td><code>{x}</code></td>
                  <td><button type="button" className="plain" disabled={busy} onClick={() => void run(n, x)}>{lbl("計算し直す")}</button></td>
                  <td><button type="button" className="plain" disabled={busy} title={pick("このサンプルから、このパラメータを取り除きます", "Removes this parameter from this sample")} onClick={() => void drop(n)}>{lbl("削除")}</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <div className="modal-foot"><span className="grow" /><button type="button" className="btn" onClick={p.onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
