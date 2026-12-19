import { MARK_PALETTES, paletteColor, readCustomPalette } from "./palettes";
import type { LayerLook, LayoutItem } from "./Layout";
import { lbl, pick } from "./i18n";

/** What the format window changes: the look of a plot as a layout item holds it. */
export type FormatItem = Pick<LayoutItem, "grid" | "marg" | "font" | "fcolor" | "yscale" | "offset" | "weight" | "fill" | "legend" | "dorder" | "look" | "order" | "layers" | "cdf">;
interface Props {
  it: FormatItem; hist: boolean;
  layers: { key: string; name: string; color: string; li: number | null }[];  // what the plot draws, front to back; li: index in it.layers (removable)
  set(patch: Partial<FormatItem>): void;
  onClose(): void;
}

/** The format window of a plot (FlowJo: Graph Definition): grid, axis text, the look of overlaid histograms, the
 *  legend. Used by the layout and by the stacked histograms of the gallery. */
export function PlotFormat({ it, hist, layers: ls, set, onClose }: Props) {
  const many = ls.length > 1;
  const setLook = (key: string, patch: LayerLook) => set({ look: { ...(it.look ?? {}), [key]: { ...(it.look?.[key] ?? {}), ...patch } } });
  const swap = (i: number, d: number) => { const keys = ls.map((l) => l.key); [keys[i], keys[i + d]] = [keys[i + d], keys[i]]; set({ order: keys }); };
  return (
          <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
            <div className="modal layout-props" role="dialog" aria-label={lbl("プロットの書式")}>
              <div className="modal-head">{pick("プロットの書式 (Graph Definition)", "Graph Definition")}</div>
              <div className="layout-props-body">
                <label className="check"><input type="checkbox" checked={!!it.grid} onChange={(e) => set({ grid: e.target.checked })} /><span>{lbl("格子を表示 (Show Grid)")}</span></label>
                {!hist && "marg" in it && <label className="check" title={pick("プロットの上に X 軸、右に Y 軸のパラメータのヒストグラムを添えます。プロットに出ている集団のイベントを、プロットと同じ軸で数えたものです。高さはそれぞれの最大に合わせます。重ね描きの層ごとには出ません", "Adds the histogram of the X parameter above the plot and that of the Y parameter at its right: the events of the population shown, counted on the same axes as the plot. Each is scaled to its own peak. Not drawn per layer of an overlay")}>
                  <input type="checkbox" checked={!!it.marg} onChange={(e) => set({ marg: e.target.checked })} /><span>{lbl("周辺のヒストグラムを添える")}</span></label>}
                <label className="check"><span>{lbl("軸の文字の大きさ")}</span><input type="number" aria-label={lbl("軸の文字の大きさ")} min={7} max={18} value={it.font ?? 11} onChange={(e) => { const n = e.target.valueAsNumber; if (n >= 7 && n <= 18) set({ font: n }); }} /></label>
                <label className="check"><span>{lbl("軸の文字の色")}</span><input type="color" aria-label={lbl("軸の文字の色")} value={it.fcolor ?? "#1F2328"} onChange={(e) => set({ fcolor: e.target.value })} /></label>
                {many && hist && !it.cdf && <>
                  <div className="label">{lbl("重ねたヒストグラム")}</div>
                  <label className="check"><span>{lbl("Y 軸")}</span>
                    <select aria-label={lbl("重ね描きの Y 軸")} value={it.yscale ?? "modal"} onChange={(e) => set({ yscale: e.target.value as "auto" | "modal" | "area" })}>
                      <option value="modal">{lbl("Modal(各サンプルのピークを同じ高さに)")}</option><option value="auto">{lbl("Auto(件数を共通の目盛りで)")}</option><option value="area">{lbl("Unit Area(面積を 1 に = 各サンプルの中での割合)")}</option>
                    </select>
                  </label>
                  <label className="check"><input type="checkbox" checked={(it.offset ?? 0) > 0} onChange={(e) => set({ offset: e.target.checked ? 60 : 0 })} /><span>{lbl("ずらして積む (Offset)")}</span>
                    {(it.offset ?? 0) > 0 && <input type="range" aria-label={lbl("ずらす量")} min={10} max={100} step={5} value={it.offset} onChange={(e) => set({ offset: e.target.valueAsNumber })} />}
                  </label>
                  <label className="check"><span>{lbl("線の太さ (Line Weight)")}</span>
                    <select aria-label={lbl("線の太さ")} value={String(it.weight ?? 1.75)} onChange={(e) => set({ weight: Number(e.target.value) })}>
                      <option value="1">{lbl("細い (Thin)")}</option><option value="1.75">{lbl("標準 (Normal)")}</option><option value="3">{lbl("太い (Heavy)")}</option>
                    </select>
                  </label>
                  <label className="check"><span>{lbl("塗り (Coloring)")}</span>
                    <select aria-label={lbl("塗り")} value={it.fill ? "tint" : "none"} onChange={(e) => set({ fill: e.target.value === "tint" })}>
                      <option value="none">{lbl("なし (None)")}</option><option value="tint">{lbl("薄く塗る (Tinted)")}</option>
                    </select>
                  </label>
                </>}
                {many && !hist && <label className="check" title={pick("重ねた点のうち、どれを手前に描くかです。\n階層順: 凡例で上にある集団ほど手前(子は親より手前)。\n同じ階層の間でランダム: 子は親より手前のまま、同じ深さの集団どうし(兄弟の集団、別のサンプル)の点をランダムな順に描きます。\n全体でランダム: すべての点をランダムな順に描きます。同じ細胞は子の色になりますが、別の細胞どうしはどちらが手前になるか決まっていないので、画素に入った細胞の割合に近い見え方になります。", "Which of the overlaid dots are drawn in front.\nBy level: the population higher in the legend is in front (a child in front of its parent).\nRandom within a level: a child stays in front of its parent; the dots of populations of the same depth (siblings, other samples) are drawn in random order.\nRandom over all: every dot in random order. One cell takes the colour of the child, but between different cells none is in front by rule, so what a pixel shows follows the share of the cells in it.")}>
                  <span>{lbl("点の描画順")}</span>
                  <select aria-label={lbl("点の描画順")} value={it.dorder ?? "depth"} onChange={(e) => set({ dorder: e.target.value as "depth" | "level" | "all" })}>
                    <option value="depth">{lbl("階層順(既定)")}</option><option value="level">{lbl("同じ階層の間でランダム")}</option><option value="all">{lbl("全体でランダム")}</option>
                  </select></label>}
                {many && <label className="check" title={pick("凡例をプロットの中ではなく右に出します。線や点に重なりません。保存する画像でも右に出るので、その分だけ横に長くなります。", "Puts the legend to the right of the plot instead of on it, so that it covers no line or dot. Saved images carry it at the right too and are that much wider.")}>
                  <input type="checkbox" checked={(it.legend ?? "side") === "side"} onChange={(e) => set({ legend: e.target.checked ? "side" : "in" })} /><span>{lbl("凡例をプロットの横に出す")}</span></label>}
                <div className="label">{pick("凡例 (Legend)", "Legend")}{many ? pick(" ― 上にあるものほど手前に描かれます", " ― entries higher in the list are drawn in front") : ""}</div>
                {many && (
                  <label className="check" title={pick("選んだパレットの色を、凡例の上から順に全部の層へ付けます。付けたあとも、色は 1 つずつ変えられます。「独自」は、プロットの「集団で色分け」で作ったパレットです", "Gives every layer a colour of the chosen palette, from the top of the legend down. Each colour can still be changed afterwards. \"My own\" is the palette made under \"Colour by population\" of a plot")}>
                    <span>{pick("色のパレット", "Colour palette")}</span>
                    <select aria-label={pick("色のパレット", "Colour palette")} value="" onChange={(e) => {
                      const key = e.target.value; if (!key) return;
                      const custom = readCustomPalette();
                      set({ look: { ...(it.look ?? {}), ...Object.fromEntries(ls.map((l, i) => [l.key, { ...(it.look?.[l.key] ?? {}), color: paletteColor(i, key, custom) }])) } });
                    }}>
                      <option value="">{pick("パレットから色を付ける…", "Apply a palette…")}</option>
                      {Object.entries(MARK_PALETTES).map(([k, v]) => <option key={k} value={k}>{v.name}</option>)}
                    </select>
                  </label>
                )}
                {many ? (
                  <table className="legend-edit">
                    <tbody>
                      {ls.map((l, i) => (
                        <tr key={l.key}>
                          <td>
                            <button type="button" aria-label={pick(`${l.name} を上へ`, `Move ${l.name} up`)} disabled={i === 0} onClick={() => swap(i, -1)}>▲</button>
                            <button type="button" aria-label={pick(`${l.name} を下へ`, `Move ${l.name} down`)} disabled={i === ls.length - 1} onClick={() => swap(i, 1)}>▼</button>
                          </td>
                          <td><input type="color" aria-label={pick(`${l.name} の色`, `Colour of ${l.name}`)} value={l.color} onChange={(e) => setLook(l.key, { color: e.target.value })} /></td>
                          {hist && <td>
                            <select aria-label={pick(`${l.name} の線種`, `Line style of ${l.name}`)} value={it.look?.[l.key]?.dash ?? ""} onChange={(e) => setLook(l.key, { dash: e.target.value as LayerLook["dash"] })}>
                              <option value="">{lbl("実線 (Solid)")}</option><option value="dashed">{lbl("破線 (Dashed)")}</option><option value="dotted">{lbl("点線 (Dotted)")}</option>
                            </select>
                          </td>}
                          <td className="lt-name">{l.name}</td>
                          <td>{l.li !== null && <button type="button" aria-label={pick(`${l.name} を外す`, `Remove ${l.name}`)} title={pick("この層をプロットから外します", "Removes this layer from the plot")} onClick={() => set({ layers: (it.layers ?? []).filter((_, k) => k !== l.li) })}>✕</button>}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                ) : <div className="muted">{pick("「サンプルと集団」から、ほかのサンプルや集団をこのプロットへドラッグすると重ね描きになります。「重ね描き」にチェックを入れると、グループの全サンプルを重ねます。", "Drag other samples or populations from \"Samples and populations\" onto this plot to overlay them. Tick \"Overlay\" to overlay all samples of the group.")}</div>}
              </div>
              <div className="modal-foot"><button type="button" className="primary" onClick={() => onClose()}>{lbl("閉じる")}</button></div>
            </div>
          </div>
  );
}
