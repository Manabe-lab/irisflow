import { useEffect, useRef, useState } from "react";
import { Help } from "./Help";
import type { Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** "All-by-N" check of unmixing / compensation (as in BD FACSChorus' matrix preview): one parameter on the
 *  y axis against every other fluorescence parameter on the x axis, as small density plots on the axis
 *  scales of the main plot. A population that leans or bends shows where the matrix needs a look. */

const BINS = 64;

/** One small density plot of y against x (the `bare` one has no caption: the N × N grid names its rows and columns). */
export function Cell({ sid, x, y, pop, size, title, onPick, bare }: { sid: string; x: string; y: string; pop: string | null; size: number; title: string; onPick(): void; bare?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    let stale = false;
    setFailed(false);
    fetch(`/api/samples/${sid}/grid?x=${encodeURIComponent(x)}&y=${encodeURIComponent(y)}&bins=${BINS}${pop ? `&pop=${pop}` : ""}`)
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(r.statusText))))
      .then((buf) => {
        const ctx = ref.current?.getContext("2d");
        if (stale || !ctx) return;
        const g = new Uint32Array(buf);
        let max = 1;
        for (const v of g) if (v > max) max = v;
        const img = ctx.createImageData(BINS, BINS);
        const lmax = Math.log1p(max);
        for (let row = 0; row < BINS; row++) {
          for (let col = 0; col < BINS; col++) {
            const v = g[row * BINS + col], o = ((BINS - 1 - row) * BINS + col) * 4;  // row 0 = bottom of the plot
            if (!v) { img.data[o + 3] = 0; continue; }
            const t = Math.log1p(v) / lmax;  // density on a log scale: pale blue (few) to dark blue (many)
            img.data[o] = Math.round(190 - 175 * t); img.data[o + 1] = Math.round(215 - 150 * t); img.data[o + 2] = Math.round(240 - 100 * t); img.data[o + 3] = 255;
          }
        }
        const tmp = document.createElement("canvas");
        tmp.width = tmp.height = BINS;
        tmp.getContext("2d")!.putImageData(img, 0, 0);
        ctx.clearRect(0, 0, size, size);
        ctx.imageSmoothingEnabled = false;
        ctx.drawImage(tmp, 0, 0, size, size);
      }).catch(() => { if (!stale) setFailed(true); });
    return () => { stale = true; };
  }, [sid, x, y, pop, size]);
  return (
    <figure title={pick(`${title}(クリックすると、メインのプロットをこの 2 軸にします)`, `${title} (click to show these two axes in the main plot)`)} onClick={onPick}>
      {!bare && <figcaption>{title}</figcaption>}
      {failed ? <div className="allbyn-fail" style={{ width: size, height: size }}>{lbl("表示できません")}</div> : <canvas ref={ref} width={size} height={size} role="img" aria-label={pick(`${y} 対 ${x}`, `${y} vs ${x}`)} />}
    </figure>
  );
}

export function AllByN({ sample, popId, popName, onShow }: { sample: Sample; popId: string | null; popName: string; onShow(x: string, y: string): void }) {
  const sets: [string, string, string[]][] = ([
    ["fluoro", sample.spectral ? lbl("装置で unmix 済み") : lbl("蛍光(補正後)"), sample.channels.filter((c) => c.kind === "fluoro" && !/-[HW]$/.test(c.name)).map((c) => c.name)],
    ["fluoro_ols", lbl("計算し直した値 (OLS / WLS / Poisson / NNLS / AutoSpectral)"), sample.channels.filter((c) => c.kind === "fluoro_ols").map((c) => c.name)],
  ] as [string, string, string[]][]).filter(([, , names]) => names.length >= 2);
  const [kind, setKind] = useState(sets[0]?.[0] ?? "fluoro");
  const names = (sets.find(([k]) => k === kind) ?? sets[0])?.[2] ?? [];
  const [y, setY] = useState("");
  const [size, setSize] = useState(120);
  const yy = names.includes(y) ? y : names[0] ?? "";
  const label = (n: string) => { const c = sample.channels.find((o) => o.name === n); return c?.label ? `${c.label} ${n.replace(/-A$/, "")}` : n.replace(/-A$/, ""); };
  if (!sets.length) return <div className="note">{pick("蛍光のパラメータが 2 つ以上あるサンプルで使えます。", "Available for samples with two or more fluorescence parameters.")}</div>;
  return (
    <div className="unmix-add">
      <div className="label">{lbl("All-by-N プロット(unmixing・補正の確認)")}: {sample.name} › {popName}</div>
      <Help>{pick("縦軸を 1 つの色素に固定し、ほかのすべての色素を横軸にした密度プロットを並べます(BD FACSChorus の行列プレビューにある図と同じ考え方)。軸の尺度はメインのプロットと同じです。単染色コントロールでは、その色素を縦軸にすると、陽性集団が横に流れていないか(ほかの色素へのもれ込みが残っていないか)を一度に見られます。陽性集団が斜めに傾く・曲がる組み合わせは、スペクトルや補正を見直す候補です。図をクリックすると、メインのプロットがその 2 軸になります。",
        "Density plots with one dye fixed on the Y axis and each of the other dyes on the X axis (the same idea as the plots in the matrix preview of BD FACSChorus). The axis scales are those of the main plot. On a single-stain control, putting its dye on the Y axis shows at a glance whether the positive population runs sideways (whether spillover into other dyes remains). Combinations in which the positive population leans or bends are candidates for revisiting the spectra or the compensation. Click a plot to show its two axes in the main plot.")}</Help>
      <div className="unmix-row">
        {sets.length > 1 && (
          <label className="check"><span>{lbl("値")}</span>
            <select aria-label={lbl("All-by-N に使う値")} value={kind} onChange={(e) => setKind(e.target.value)}>{sets.map(([k, t]) => <option key={k} value={k}>{t}</option>)}</select>
          </label>
        )}
        <label className="check"><span>{lbl("縦軸")}</span>
          <select aria-label={lbl("All-by-N の縦軸")} value={yy} onChange={(e) => setY(e.target.value)}>{names.map((n) => <option key={n} value={n}>{label(n)}</option>)}</select>
        </label>
        <label className="check"><span>{lbl("大きさ")}</span>
          <select aria-label={lbl("All-by-N の図の大きさ")} value={size} onChange={(e) => setSize(Number(e.target.value))}><option value={96}>{lbl("小")}</option><option value={120}>{lbl("中")}</option><option value={180}>{lbl("大")}</option></select>
        </label>
        <span className="note">{lblf("{0} 枚", names.length - 1)}</span>
      </div>
      <div className="allbyn-grid">
        {names.filter((n) => n !== yy).map((n) => <Cell key={`${kind}:${n}`} sid={sample.id} x={n} y={yy} pop={popId} size={size} title={label(n)} onPick={() => onShow(n, yy)} />)}
      </div>
    </div>
  );
}
