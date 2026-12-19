import { useEffect, useId, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { lbl, pick } from "./i18n";

const MODES: [string, string, string][] = [
  ["pseudo", lbl("擬似カラー"), pick("イベントの密度を色で表します", "Shows the density of events in colour")],
  ["contour", lbl("等高線"), pick("密度の等高線。外側はドット", "Density contours; dots outside")],
  ["zebra", lbl("ゼブラ"), pick("等高線の間を交互に塗ります", "Fills alternate bands between the contours")],
  ["density", lbl("密度"), pick("密度を濃淡で表します", "Shows the density as light and dark shading")],
  ["dot", lbl("ドット"), pick("イベントを 1 つずつ点で描きます", "Draws each event as a dot")],
  ["feature", lbl("パラメータで色分け"), pick("各点を、別のパラメータの強さで塗ります(Seurat の FeaturePlot、FlowJo の Heatmap Statistic)", "Colours each dot by the intensity of another parameter (Seurat's FeaturePlot, FlowJo's Heatmap Statistic)")],
  ["pop", lbl("集団で色分け"), pick("イベントを灰色の点で描き、選んだ集団の細胞を集団ごとの色で重ねます。UMAP や t-SNE の地図で、ゲートで決めた集団がどこにあるかを見るのに使えます。選ぶと、集団の一覧とパレットが開きます。色が出るのは、この表示方法のプロットだけです", "Draws the events as grey dots and the cells of the chosen populations on top, one colour per population. On a UMAP or t-SNE map this shows where the gated populations lie. Choosing it opens the list of populations")],
];
// what the coloured dots of "colour by population" can be drawn on
const UNDER: [string, string][] = [["pop", pick("灰色の点", "Grey dots")], ...MODES.filter(([k]) => k !== "feature" && k !== "pop" && k !== "dot").map(([k, name]): [string, string] => [k, name])];  // plain dots would be the grey dots again
const DOTS = [[4, 13], [6, 9], [8, 12], [9, 7], [10, 10], [11, 14], [12, 8], [13, 11], [14, 5], [7, 5], [15, 13], [5, 16]];

/** A small picture of how a 2-D plot is drawn: the pseudo-colour one is in the colours of a density map. */
export function ModeIcon({ mode }: { mode: string }) {
  const id = useId();
  const rings = [7.5, 5.2, 3];
  return (
    <svg width="18" height="18" viewBox="0 0 20 20" aria-hidden="true">
      {mode === "pseudo" && (
        <>
          <defs><radialGradient id={id}><stop offset="0" stopColor="#D7191C" /><stop offset="0.3" stopColor="#FDAE31" /><stop offset="0.5" stopColor="#F7F438" /><stop offset="0.7" stopColor="#3FBF5F" /><stop offset="1" stopColor="#2B5BD7" /></radialGradient></defs>
          <ellipse cx="10" cy="10" rx="8.5" ry="6.5" transform="rotate(-30 10 10)" fill={`url(#${id})`} />
        </>
      )}
      {mode === "density" && (
        <>
          <defs><radialGradient id={id}><stop offset="0" stopColor="#1F2328" /><stop offset="1" stopColor="#D5D9DE" /></radialGradient></defs>
          <ellipse cx="10" cy="10" rx="8.5" ry="6.5" transform="rotate(-30 10 10)" fill={`url(#${id})`} />
        </>
      )}
      {mode === "contour" && rings.map((r) => <ellipse key={r} cx="10" cy="10" rx={r + 1} ry={r * 0.75} transform="rotate(-30 10 10)" fill="none" stroke="#1F2328" strokeWidth="1.1" />)}
      {mode === "zebra" && rings.map((r, i) => <ellipse key={r} cx="10" cy="10" rx={r + 1} ry={r * 0.75} transform="rotate(-30 10 10)" fill={i % 2 ? "#FFFFFF" : "#1F2328"} stroke="#1F2328" strokeWidth="0.8" />)}
      {mode === "dot" && DOTS.map(([x, y]) => <circle key={`${x},${y}`} cx={x} cy={y} r="1" fill="#1F2328" />)}
      {mode === "grey" && DOTS.map(([x, y]) => <circle key={`${x},${y}`} cx={x} cy={y} r="1.5" fill="#B9BEC5" />)}
      {mode === "pop" && DOTS.map(([x, y], i) => <circle key={`${x},${y}`} cx={x} cy={y} r="1.5" fill={i % 3 === 0 ? "#E6007E" : i % 3 === 1 ? "#00B3B8" : "#D6DADF"} />)}
      {mode === "feature" && DOTS.map(([x, y], i) => <circle key={`${x},${y}`} cx={x} cy={y} r="1.5" fill={["#D9DCE0", "#8FA3DD", "#1D3BC4"][i % 3]} />)}
    </svg>
  );
}

/** The clusters of the plot's population as toggles, and a button that makes a population of the chosen ones. */
function ClusterPick({ m }: { m: MarkSetup }) {
  const [rows, setRows] = useState<{ cluster: number; n: number }[] | null>(null);
  const [on, setOn] = useState<number[]>([]);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    let stale = false;
    fetch(`/api/samples/${m.clusterOf.sid}/clusters?cluster=${encodeURIComponent(m.cluster!)}${m.clusterOf.pop ? `&pop=${encodeURIComponent(m.clusterOf.pop)}` : ""}`)
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))
      .then((d: { rows: { cluster: number; n: number }[] }) => { if (!stale) setRows(d.rows.filter((r) => r.cluster >= 1).sort((a, b) => a.cluster - b.cluster)); })
      .catch(() => { if (!stale) setRows([]); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  if (!rows) return <div className="mode-note">{pick("クラスタを数えています…", "Counting the clusters…")}</div>;
  if (!rows.length) return null;
  return (
    <div className="mode-clusterpick">
      <div className="mode-clusterids" role="group" aria-label={pick("集団にするクラスタ", "Clusters to make a population of")}>
        {rows.map((r) => (
          <button key={r.cluster} type="button" aria-pressed={on.includes(r.cluster)} className={on.includes(r.cluster) ? "on" : ""} title={pick(`クラスタ ${r.cluster}: ${r.n.toLocaleString()} 件`, `Cluster ${r.cluster}: ${r.n.toLocaleString()} events`)}
            onClick={() => setOn((o) => (o.includes(r.cluster) ? o.filter((c) => c !== r.cluster) : [...o, r.cluster]))}>
            <span className="mode-chip" style={{ background: m.colorAt(r.cluster - 1), borderColor: m.colorAt(r.cluster - 1) }} />{r.cluster}
          </button>
        ))}
      </div>
      <button type="button" className="mode-make" disabled={busy || !on.length} title={pick("選んだクラスタの細胞を 1 つの集団にします(複数選ぶと、それらを合わせた集団)。集団は左の木に加わり、ふつうの集団と同じようにプロット・ゲート・統計量・レイアウトで使えます", "Makes one population of the cells of the chosen clusters (several clusters: all of them together). The population is added to the tree on the left and works like any other in plots, gates, statistics and layouts")}
        onClick={() => { setBusy(true); void m.onClusterPop(on).then(() => setOn([])).finally(() => setBusy(false)); }}>
        {on.length ? pick(`選んだ ${on.length} クラスタを集団にする`, `Make a population of ${on.length} cluster${on.length === 1 ? "" : "s"}`) : pick("クラスタを選ぶと集団にできます", "Choose clusters to make a population")}
      </button>
    </div>
  );
}

/** The display mode of a 2-D plot as one icon button with a menu, in place of a select. */
/** "Colour by population": the cells of the chosen populations are drawn in colour, one colour per population. In the
 *  display of that name the other events are grey dots; in every other display the colours lie on top of it.
 *  `pops`: the populations of the sample in tree order, `index` = position among the chosen ones (-1 = not chosen). */
export interface MarkPop { key: string; name: string; depth: number; index: number }
export interface MarkSetup {
  pops: MarkPop[]; onPop(key: string): void; onClear(): void;
  palettes: { key: string; name: string; colors: string[] }[]; palette: string; onPalette(key: string): void;
  custom: string[]; onCustom(colors: string[]): void;   // the user's own palette (key "custom")
  colorAt(index: number): string;
  clusters: string[]; cluster: string | null; onCluster(name: string | null): void;
  under: string; onUnder(mode: string): void;  // the display the coloured dots are drawn on ("pop" = grey dots)
  clusterOf: { sid: string; pop: string | null };  // the sample and population the plot shows: where the clusters are counted
  onClusterPop(ids: number[]): Promise<void>;  // make a population of these clusters  // cluster-number parameters of the sample; the one this plot is coloured by
}
export function ModeButton(p: { value: string; onChange(mode: string): void; label?: string; marks?: MarkSetup; map?: boolean }) {
  const [at, setAt] = useState<{ x: number; y: number } | null>(null);
  const [list, setList] = useState(false);  // the second page of the menu: the populations to colour and the palette
  const m = p.marks && p.marks.pops.length > 0 ? p.marks : null;
  const marked = m?.pops.filter((o) => o.index >= 0).length ?? 0;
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
  const now = MODES.find(([k]) => k === p.value) ?? MODES[0];
  const count = marked > 0 ? pick(`(${marked})`, ` (${marked})`) : "";
  return (
    <>
      <button ref={btn} type="button" className="mode-btn" aria-label={p.label ?? lbl("表示方法")} aria-haspopup="menu" aria-expanded={!!at} data-mode={now[0]}
        title={pick(`表示方法: ${now[1]}。クリックで変更`, `Display: ${now[1]}. Click to change`)} onPointerDown={(e) => e.stopPropagation()}
        onClick={() => { const r = btn.current!.getBoundingClientRect(); setList(false); setAt(at ? null : { x: Math.min(r.left, (btn.current!.ownerDocument.defaultView ?? window).innerWidth - 230), y: r.bottom + 4 }); }}>
        <ModeIcon mode={now[0]} /><span aria-hidden="true">▾</span>
      </button>
      {at && createPortal(
        <div ref={pop} className="mode-pop" role="menu" aria-label={lbl("表示方法")} style={{ left: at.x, top: at.y }}>
          {/* on a map (UMAP, t-SNE, ...) the two colourings come first; every density display stays available below them */}
          {!list && (p.map ? [...MODES.filter(([k]) => k === "feature" || k === "pop"), ...MODES.filter(([k]) => k !== "feature" && k !== "pop")] : MODES).filter(([k]) => k !== "pop" || m).map(([k, name, hint]) => (<span key={k} style={{ display: "contents" }}>
            {p.map && k === "feature" && <div className="mode-sep"><span>{pick("地図の色分け", "Colouring the map")}</span></div>}
            {p.map && k === "pseudo" && <div className="mode-sep"><span>{pick("細胞の密度", "Density of the cells")}</span></div>}
            <button type="button" role="menuitemradio" aria-checked={k === now[0]} className={k === now[0] ? "on" : ""} title={hint}
              onClick={() => { if (k !== p.value) p.onChange(k); if (k === "pop") setList(true); else setAt(null); }}>
              <ModeIcon mode={k} /><span>{name}{k === "pop" ? count : ""}</span>{k === "pop" && <span className="mode-more" aria-hidden="true">▸</span>}
            </button>
          </span>))}
          {list && m && (
            <>
              <button type="button" className="mode-back" onClick={() => setList(false)}>{pick("◂ 表示方法", "◂ Display")}</button>
              <div className="mode-sep"><span title={pick("色つきの点を、どの表示の上に重ねるかを選びます。既定は灰色の点です", "Choose the display the coloured dots are drawn on. Grey dots by default")}>{pick("重ねる下地", "Drawn on")}</span></div>
              <div className="mode-under" role="radiogroup" aria-label={pick("重ねる下地", "Drawn on")}>
                {UNDER.map(([k, name]) => { const on = (m.cluster ? "pop" : m.under) === k; return (
                  <button key={k} type="button" role="radio" aria-checked={on} className={on ? "on" : ""} disabled={!!m.cluster && k !== "pop"} title={name} aria-label={name} onClick={() => m.onUnder(k)}>
                    <ModeIcon mode={k === "pop" ? "grey" : k} />
                  </button>); })}
              </div>
              {m.cluster && <div className="mode-note">{pick("クラスタで色分けしているあいだは、灰色の点の上だけです", "While colouring by clusters, grey dots only")}</div>}
              <div className="mode-sep"><span>{pick("色のパレット", "Colour palette")}</span></div>
              <div className="mode-palettes" role="radiogroup" aria-label={pick("色のパレット", "Colour palette")}>
                {m.palettes.map((q) => {
                  const colors = q.key === "custom" ? m.custom : q.colors;
                  return (
                    <button key={q.key} type="button" role="radio" aria-checked={q.key === m.palette} className={q.key === m.palette ? "on" : ""}
                      title={pick(`${q.name}: ${colors.length} 色。それより多く選ぶと、足りない分の色は自動で作ります`, `${q.name}: ${colors.length} colours. When more populations are chosen, the remaining colours are generated`)} onClick={() => m.onPalette(q.key)}>
                      <span className="mode-pal-name">{q.name}</span>
                      <span className="mode-swatches" aria-hidden="true">{colors.slice(0, 10).map((c, i) => <i key={i} style={{ background: c }} />)}</span>
                    </button>
                  );
                })}
              </div>
              {m.palette === "custom" && (
                <div className="mode-custom" role="group" aria-label={pick("独自のパレットの色", "Colours of your own palette")}>
                  {m.custom.map((c, i) => (
                    <input key={i} type="color" value={c} aria-label={pick(`${i + 1} 番目の色`, `Colour ${i + 1}`)} title={pick(`${i + 1} 番目の色(クリックで変更)`, `Colour ${i + 1} (click to change)`)}
                      onChange={(e) => m.onCustom(m.custom.map((o, j) => (j === i ? e.target.value.toUpperCase() : o)))} />
                  ))}
                  <button type="button" title={pick("色を 1 つ足す", "Add a colour")} aria-label={pick("色を 1 つ足す", "Add a colour")} onClick={() => m.onCustom([...m.custom, m.colorAt(m.custom.length)])}>+</button>
                  <button type="button" title={pick("最後の色を消す", "Remove the last colour")} aria-label={pick("最後の色を消す", "Remove the last colour")} disabled={m.custom.length <= 1} onClick={() => m.onCustom(m.custom.slice(0, -1))}>−</button>
                </div>
              )}
              {m.clusters.length > 0 && (
                <>
                  <div className="mode-sep"><span title={pick("クラスタリング(FlowSOM、PhenoGraph など)の結果で、このプロットの点をクラスタごとの色にします。選んでいる間、このプロットでは下の集団の色は重ねません。クラスタの外の点(番号 0)は灰色です", "Colours the dots of this plot by the result of a clustering (FlowSOM, PhenoGraph, ...), one colour per cluster. While one is chosen, the populations below are not drawn on this plot. Dots outside the clustering (number 0) are grey")}>{pick("クラスタ(このプロット)", "Clusters (this plot)")}</span></div>
                  <div className="mode-clusters" role="radiogroup" aria-label={pick("クラスタ", "Clusters")}>
                    {[null, ...m.clusters].map((c) => (
                      <button key={c ?? ""} type="button" role="radio" aria-checked={c === m.cluster} className={c === m.cluster ? "on" : ""} onClick={() => m.onCluster(c)}>{c ?? pick("なし", "None")}</button>
                    ))}
                  </div>
                  {m.cluster && <ClusterPick key={`${m.clusterOf.sid}|${m.clusterOf.pop ?? ""}|${m.cluster}`} m={m} />}
                </>
              )}
              <div className="mode-sep">
                <span title={pick("色を付ける集団を選びます(いくつでも)。表示方法が「集団で色分け」のプロットで、灰色の点の上に色つきの点で重なります。ほかの表示方法(擬似カラーなど)のプロットには出ません。集団の右クリックの「集団で色分け」でも同じ設定を変えられます", "Choose the populations to colour (any number). On plots whose display is \"Colour by population\" they are drawn as coloured dots over the grey ones; plots with another display (pseudo-colour and so on) do not show them. \"Colour by population\" in a population's right-click menu changes the same setting")}>{pick("色を付ける集団", "Populations to colour")}</span>
                {marked > 0 && <button type="button" className="mode-clear" onClick={() => m.onClear()}>{pick("すべて外す", "Clear")}</button>}
              </div>
              <div className={`mode-pops${m.cluster ? " dim" : ""}`}>
                {m.pops.map((o) => { const c = o.index >= 0 ? m.colorAt(o.index) : null; return (
                  <button key={o.key} type="button" role="menuitemcheckbox" aria-checked={!!c} className={c ? "on" : ""} style={{ paddingLeft: 8 + 12 * o.depth }} title={o.name} onClick={() => m.onPop(o.key)}>
                    <span className="mode-chip" style={c ? { background: c, borderColor: c } : undefined} /><span className="mode-pop-name">{o.name}</span>
                  </button>
                ); })}
              </div>
            </>
          )}
        </div>, btn.current?.ownerDocument.body ?? document.body)}
    </>
  );
}
