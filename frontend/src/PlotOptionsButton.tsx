import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { DOT_SIZES, PLOT_RES, onContourStep, plotLook, setPlotLook } from "./geometry";
import { lbl, lblf, pick } from "./i18n";

/** The gear next to the display type of a 2-D plot (FlowJo's pseudo-colour options). Smoothing belongs to the plot;
 *  the outliers, the resolution and the size of the dots are one setting for every plot, kept in the browser
 *  (geometry.plotLook). */
export function PlotOptionsButton(p: { mode: string; smooth: boolean; onSmooth(v: boolean): void }) {
  const canSmooth = p.mode === "pseudo" || p.mode === "density";
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);
  const [look, setLook] = useState(plotLook);
  useEffect(() => onContourStep(() => setLook(plotLook())), []);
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
  const changed = look.dot !== 1 || look.res !== 256 || (canSmooth && p.smooth);
  return (
    <>
      <button ref={btn} type="button" className={`mfi-btn plot-opt-btn${changed ? " on" : ""}`} aria-label={lbl("プロットの表示オプション")} aria-expanded={!!at}
        title={pick("プロットの表示オプション: 平滑化、外れ値、解像度、点の大きさ", "Plot display options: smoothing, outliers, resolution, dot size")}
        onPointerDown={(e) => e.stopPropagation()}
        onClick={() => { const r = btn.current!.getBoundingClientRect(); setAt(at ? null : { x: Math.min(r.left, (btn.current!.ownerDocument.defaultView ?? window).innerWidth - 270), y: r.bottom + 4 }); }}>
        <svg viewBox="0 0 20 20" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinejoin="round" aria-hidden="true">
          <path d="M8.51 4.39L8.80 2.09L11.20 2.09L11.49 4.39L12.91 4.98L14.75 3.56L16.44 5.25L15.02 7.09L15.61 8.51L17.91 8.80L17.91 11.20L15.61 11.49L15.02 12.91L16.44 14.75L14.75 16.44L12.91 15.02L11.49 15.61L11.20 17.91L8.80 17.91L8.51 15.61L7.09 15.02L5.25 16.44L3.56 14.75L4.98 12.91L4.39 11.49L2.09 11.20L2.09 8.80L4.39 8.51L4.98 7.09L3.56 5.25L5.25 3.56L7.09 4.98Z" />
          <circle cx="10" cy="10" r="2.4" />
        </svg>
      </button>
      {at && createPortal(
        <div ref={pop} className="mfi-pop" role="dialog" aria-label={lbl("プロットの表示オプション")} style={{ left: at.x, top: at.y }}>
          <div className="label">{lbl("このプロット")}</div>
          <label className="check" title={canSmooth ? undefined : lbl("疑似カラーと密度のプロットで使えます")}>
            <input type="checkbox" checked={canSmooth && p.smooth} disabled={!canSmooth} onChange={(e) => p.onSmooth(e.target.checked)} />
            <span>{lbl("平滑化")}</span>
          </label>
          <div className="label">{lbl("すべてのプロットに共通")}</div>
          <label className="check" title={pick("平滑化した疑似カラーと密度のプロットで白く残る、いちばんまばらな約 2% のイベントを黒い点で描きます(FlowJo の Show Outliers)。", "Draws the sparsest 2% or so of the events, which a smoothed pseudo-colour or density plot leaves white, as black dots (FlowJo's Show Outliers).")}>
            <input type="checkbox" checked={look.outliers} onChange={(e) => setPlotLook({ outliers: e.target.checked })} />
            <span>{lbl("平滑化した図に外れ値を表示")}</span>
          </label>
          <label className="check"><span>{lbl("解像度")}</span>
            <select aria-label={lbl("プロットの解像度")} value={look.res} onChange={(e) => setPlotLook({ res: Number(e.target.value) })}>
              {PLOT_RES.map((n) => <option key={n} value={n}>{n === 256 ? lblf("{0}(標準)", n) : n}</option>)}
            </select>
          </label>
          <label className="check"><span>{lbl("点の大きさ")}</span>
            <select aria-label={lbl("点の大きさ")} value={look.dot} onChange={(e) => setPlotLook({ dot: Number(e.target.value) })}>
              {DOT_SIZES.map((n) => <option key={n} value={n}>{n === 1 ? lbl("標準") : `${n}x`}</option>)}
            </select>
          </label>
          <div className="note">{pick("平滑化は疑似カラーと密度のプロットで使えます。解像度は 2 軸のプロットの縦横のピクセル数です(FlowJo の Resolution)。点の大きさはドット、パラメータで色分け、平滑化なしの疑似カラーに効きます(FlowJo の Draw Large Dots)。共通の設定はこのブラウザに保存されます。どれも統計値やゲートには影響しません。",
            "Smoothing is for pseudo-colour and density plots. Resolution is the number of pixels along each axis of a 2-D plot (FlowJo's Resolution). The dot size applies to dot plots, plots coloured by a parameter and pseudo-colour plots without smoothing (FlowJo's Draw Large Dots). The settings for every plot are kept in this browser. None of them changes statistics or gates.")}</div>
        </div>,
        btn.current?.ownerDocument.body ?? document.body)}
    </>
  );
}
