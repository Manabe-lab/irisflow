import { useState } from "react";
import { Cell } from "./AllByN";
import type { Sample } from "./types";
import { lbl, pick } from "./i18n";

/** N × N plots (FlowJo's "N by N"): every pair of the chosen parameters for one population, as small density plots
 *  on the axis scales of the main plot. The lower triangle only: row = Y, column = X. A click opens the pair in the
 *  main plot. */
export function NByN({ sample, popId, onShow, onClose }: { sample: Sample; popId: string | null; onShow(x: string, y: string): void; onClose(): void }) {
  const all = sample.channels.filter((c) => ["fluoro", "fluoro_ols", "scatter"].includes(c.kind));
  const [picked, setPicked] = useState<string[]>(() => sample.channels.filter((c) => c.kind === "fluoro" && !/-[HW]$/.test(c.name)).slice(0, 8).map((c) => c.name));
  const [size, setSize] = useState(96);
  const names = all.map((c) => c.name).filter((n) => picked.includes(n));
  const label = (n: string) => { const c = sample.channels.find((o) => o.name === n); return c?.label ? `${c.label}` : n.replace(/-A$/, ""); };
  const pop = sample.gates.find((g) => g.id === popId);
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide nbyn" role="dialog" aria-label={lbl("N × N のプロット")}>
        <div className="modal-head">{lbl("N × N のプロット")} · {sample.name} › {pop ? pop.name : lbl("すべてのイベント")}</div>
        <div className="nbyn-opts">
          <div className="chips">
            <span className="label">{lbl("パラメータ")}</span>
            <button type="button" className="plain" onClick={() => setPicked(picked.length ? [] : all.filter((c) => c.kind !== "scatter").map((c) => c.name))}>{picked.length ? lbl("すべて外す") : lbl("蛍光をすべて選ぶ")}</button>
            <label className="check"><span>{lbl("大きさ")}</span>
              <select aria-label={lbl("プロットの大きさ")} value={size} onChange={(e) => setSize(Number(e.target.value))}>{[64, 96, 128, 160].map((v) => <option key={v} value={v}>{v}</option>)}</select>
            </label>
            <span className="muted">{pick(`${names.length} 個 = ${names.length * (names.length - 1) / 2} 組`, `${names.length} parameters = ${names.length * (names.length - 1) / 2} pairs`)}</span>
          </div>
          <div className="chips">
            {all.map((c) => (
              <label key={c.name} className="check"><input type="checkbox" checked={picked.includes(c.name)} onChange={() => setPicked(picked.includes(c.name) ? picked.filter((o) => o !== c.name) : [...picked, c.name])} /><span>{c.label ? `${c.label} : ${c.name}` : c.name}</span></label>
            ))}
          </div>
        </div>
        <div className="nbyn-wrap">
          {names.length < 2 ? <div className="muted">{lbl("パラメータを 2 つ以上選んでください")}</div> : (
            <table className="nbyn-grid"><tbody>
              {names.map((y, i) => (
                <tr key={y}>
                  {names.slice(0, i).map((x) => (
                    <td key={x} className="allbyn-grid"><Cell bare sid={sample.id} x={x} y={y} pop={popId} size={size} title={pick(`縦 ${label(y)} × 横 ${label(x)}`, `Y ${label(y)} × X ${label(x)}`)} onPick={() => onShow(x, y)} /></td>
                  ))}
                  <th style={{ minWidth: size, height: i === 0 ? undefined : size }} title={y}>{label(y)}</th>
                </tr>
              ))}
            </tbody></table>
          )}
        </div>
        <div className="modal-foot">
          <span className="note" style={{ flex: 1 }}>{pick("各行の名前が縦軸、その下の列の名前が横軸です。軸の尺度はメインのプロットと同じで、濃いほどイベントが多いことを示します(色は対数)。升目をクリックすると、その 2 軸をメインのプロットで開きます。", "The name in a row is its Y axis; the name at the top of a column is its X axis. The axis scales are those of the main plot; darker means more events (logarithmic colour). Click a cell to open its two axes in the main plot.")}</span>
          <button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
