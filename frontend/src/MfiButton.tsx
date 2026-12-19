import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { MFI_LABELS, mfiLabel, onContourStep, setMfiLabel } from "./geometry";
import { lbl, pick } from "./i18n";

/** A plot's `mfi` setting on a histogram: the x parameter. On a 2-D plot the setting is the name of a parameter. */
export const MFI_X = "__x__";
/** The parameter whose MFI a plot's gate labels show, or null. */
export const mfiChannelOf = (hist: boolean, x: string, value: string | null | undefined): string | null =>
  (hist ? (value ? x : null) : value && value !== MFI_X ? value : null);

type Groups = [string, { value: string; label: string }[]][];

/** The "MFI" button of a plot: one small menu for what the gate labels show (per plot) and how it is calculated (every plot). */
export function MfiButton(p: { hist: boolean; value: string | null | undefined; groups: Groups; onChange(v: string | null): void; label?: string }) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);
  const [kind, setKind] = useState(mfiLabel);
  useEffect(() => onContourStep(() => setKind(mfiLabel())), []);
  const pop = useRef<HTMLDivElement>(null), btn = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!at) return;
    const away = (e: PointerEvent) => { if (!pop.current?.contains(e.target as Node) && !btn.current?.contains(e.target as Node)) setAt(null); };
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") setAt(null); };
    const doc = btn.current?.ownerDocument ?? document; // the button may live in a detached window
    doc.addEventListener("pointerdown", away, true);
    doc.addEventListener("keydown", key);
    return () => { doc.removeEventListener("pointerdown", away, true); doc.removeEventListener("keydown", key); };
  }, [at]);
  const chosen = p.hist ? (p.value ? MFI_X : "") : p.value && p.value !== MFI_X ? p.value : "";
  const name = p.hist ? lbl("横軸のパラメータ") : p.groups.flatMap(([, o]) => o).find((o) => o.value === chosen)?.label ?? chosen;
  const kindName = MFI_LABELS.find(([k]) => k === kind)?.[1] ?? "";
  return (
    <>
      <button ref={btn} type="button" className={`mfi-btn${chosen ? " on" : ""}`} aria-label={p.label ?? lbl("ゲート名に出す MFI")} aria-expanded={!!at} aria-pressed={!!chosen}
        title={chosen ? pick(`ゲート名に MFI を表示中: ${name} の${kindName}。クリックで変更`, `Gate names show the MFI: ${kindName} of ${name}. Click to change`) : pick("ゲート名の横に、割合と並べて MFI(蛍光強度)を出します。プロットの右上には、表示している集団全体の MFI が出ます。クリックして選ぶ", "Shows the MFI (fluorescence intensity) next to the gate name, beside the percentage, and that of the whole population shown in the top right corner of the plot. Click to choose")}
        onPointerDown={(e) => e.stopPropagation()}
        onClick={() => { const r = btn.current!.getBoundingClientRect(); setAt(at ? null : { x: Math.min(r.left, (btn.current!.ownerDocument.defaultView ?? window).innerWidth - 270), y: r.bottom + 4 }); }}>MFI</button>
      {at && createPortal(
        <div ref={pop} className="mfi-pop" role="dialog" aria-label={lbl("ゲート名に出す MFI")} style={{ left: at.x, top: at.y }}>
          <div className="label">{lbl("ゲート名に出す MFI(このプロット)")}</div>
          {p.hist ? (
            <label className="check"><input type="checkbox" checked={!!chosen} onChange={(e) => p.onChange(e.target.checked ? MFI_X : null)} /><span>{lbl("横軸のパラメータの MFI を出す")}</span></label>
          ) : (
            <select aria-label={lbl("MFI を出すパラメータ")} value={chosen} onChange={(e) => p.onChange(e.target.value || null)}>
              <option value="">{lbl("出さない")}</option>
              {p.groups.map(([title, opts]) => {
                const items = opts.map((o) => <option key={o.value} value={o.value}>{o.label}</option>);
                return title ? <optgroup key={title} label={title}>{items}</optgroup> : items;
              })}
            </select>
          )}
          <div className="label">{lbl("計算法(すべてのプロットに共通)")}</div>
          {MFI_LABELS.map(([k, label]) => (
            <label key={k} className="check"><input type="radio" name="mfi-kind" checked={kind === k} onChange={() => setMfiLabel(k)} /><span>{label}</span></label>
          ))}
          <div className="muted">{lbl("値は、下の「統計量」の表と同じです。")}</div>
        </div>, btn.current?.ownerDocument.body ?? document.body)}
    </>
  );
}
