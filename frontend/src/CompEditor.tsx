import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { Help } from "./Help";
import { api, json } from "./api";
import { colormap, paintGrid } from "./geometry";
import type { CompScope, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

const N = 150;

/** Small compensated plot of one detector pair, for checking the matrix (FlowJo: N x N view). */
function Mini({ sid, x, y, label, rev, onTarget }: { sid: string; x: string; y: string; label: string; rev: string; onTarget(display: number | null): void }) {
  const ref = useRef<HTMLCanvasElement>(null);
  const [drag, setDrag] = useState<{ from: number; to: number } | null>(null);
  const cmap = useSyncExternalStore(colormap.subscribe, colormap.get);
  const at = (e: React.PointerEvent) => { const r = e.currentTarget.getBoundingClientRect(); return Math.min(1, Math.max(0, 1 - (e.clientY - r.top) / r.height)); };
  useEffect(() => {
    let stale = false;
    api.grid(sid, x, y, null, N).then((grid) => {
      const ctx = ref.current?.getContext("2d");
      if (stale || !ctx) return;
      const img = ctx.createImageData(N, N);
      paintGrid(grid, N, img.data);
      ctx.putImageData(img, 0, 0);
    }).catch(() => undefined);
    return () => { stale = true; };
  }, [sid, x, y, rev, cmap]);
  return (
    <figure className="mini" title={pick("上下にドラッグ: 横軸の色素が明るい集団の中央を、離した高さへ動かします。ダブルクリック(単染色コントロール専用): 陰性と同じ高さに自動で揃えます",
      "Drag up or down: moves the centre of the population bright in the X-axis dye to the height where you release. Double-click (single-stain controls only): aligns it automatically to the height of the negatives")}>
      <div className="mini-plot"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); const v = at(e); setDrag({ from: v, to: v }); }}
        onPointerMove={(e) => { if (drag) setDrag({ from: drag.from, to: at(e) }); }}
        onPointerUp={(e) => { if (drag) { const to = at(e); if (Math.abs(to - drag.from) > 0.02) onTarget(to); setDrag(null); } }}
        onDoubleClick={() => onTarget(null)}>
        <canvas ref={ref} width={N} height={N} />
        {drag && <div className="mini-line" style={{ top: `${(1 - drag.to) * 100}%` }} />}
      </div>
      <figcaption>{label}</figcaption>
    </figure>
  );
}

/** Spillover matrix editor: rows = fluorochrome (primary detector), columns = detector receiving the spill. Values in %. */
export function CompEditor({ sample, onApply, onImport, onApplied, onClose }: {
  sample: Sample; onApply(matrix: number[][], scope: CompScope): Promise<number>; onImport(text: string, scope: CompScope): Promise<number>;
  /** a preset was applied on the server: reload the state; resolves to the number of samples */
  onApplied(): Promise<number>; onClose(): void }) {
  const comp = sample.compensation!;
  const [m, setM] = useState<number[][]>(comp.matrix.map((r) => [...r]));
  const [scope, setScope] = useState<CompScope>("all");
  const [done, setDone] = useState<string | null>(null);
  // the matrix can be replaced from outside (file import, undo): show the stored one again
  const stored = JSON.stringify(comp.matrix);
  useEffect(() => { setM(comp.matrix.map((r) => [...r])); }, [stored]); // eslint-disable-line react-hooks/exhaustive-deps
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [row, setRow] = useState(0);
  const labels = comp.detectors.map((d) => {
    const c = sample.channels.find((o) => o.name === d);
    return c?.label ? `${c.label} : ${d}` : d;
  });
  const changed = (i: number, j: number) => Math.abs(m[i][j] - comp.acquisition[i][j]) > 1e-12;
  const set = (i: number, j: number, pct: number) => {
    if (!Number.isFinite(pct)) return;
    setM((prev) => prev.map((r, a) => r.map((v, b) => (a === i && b === j ? pct / 100 : v))));
  };
  const apply = async () => {
    setBusy(true);
    try { const n = await onApply(m, scope); setError(null); setDone(pick(`${n} サンプルに適用しました`, `Applied to ${n} samples`)); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  // dragging a check plot (NeoFlow style): solve the coefficient that puts the bright population there, then apply
  const solve = async (j: number, target: number | null) => {
    setBusy(true);
    try {
      const r = await json<{ coefficient: number }>(`/api/samples/${sample.id}/compensation/solve`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ matrix: m, row, col: j, target_display: target }) });
      const next = m.map((rw, a) => rw.map((v, b) => (a === row && b === j ? r.coefficient : v)));
      setM(next);
      const n = await onApply(next, scope);
      setError(null); setDone(pick(`${comp.detectors[row]} → ${comp.detectors[j]} を ${(r.coefficient * 100).toFixed(2)}% にして ${n} サンプルに適用しました(取り消しは Ctrl+Z)`,
        `Set ${comp.detectors[row]} → ${comp.detectors[j]} to ${(r.coefficient * 100).toFixed(2)}% and applied to ${n} samples (Ctrl+Z to undo)`));
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  // presets of this instrument (model + serial number + detectors), kept per user outside the workspace
  interface Preset { id: string; name: string; auto: boolean; saved: string; from: string }
  const [presets, setPresets] = useState<Preset[]>([]);
  const [instrument, setInstrument] = useState("");
  const [pname, setPname] = useState("");
  const [pauto, setPauto] = useState(false);
  const takePresets = (r: { fingerprint: { cyt: string; serial: string } | null; presets: Preset[] }) => {
    setPresets(r.presets); setInstrument(r.fingerprint ? [r.fingerprint.cyt, r.fingerprint.serial].filter(Boolean).join(" / ") || lbl("(機種名なし)") : "");
  };
  useEffect(() => { json<Parameters<typeof takePresets>[0]>(`/api/samples/${sample.id}/comp-presets`).then(takePresets).catch(() => undefined); }, [sample.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const jsend = <T,>(url: string, method: string, data?: unknown) => json<T>(url, { method, headers: { "Content-Type": "application/json" }, body: data === undefined ? undefined : JSON.stringify(data) });
  const preset = async (what: () => Promise<void>) => { setBusy(true); try { await what(); setError(null); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } setBusy(false); };
  const savePreset = () => preset(async () => { takePresets(await jsend(`/api/samples/${sample.id}/comp-presets`, "POST", { name: pname, auto: pauto })); setDone(pick(`プリセット「${pname}」を保存しました(適用済みの行列)`, `Saved the preset "${pname}" (the applied matrix)`)); setPname(""); });
  const usePreset = (p: Preset) => preset(async () => { const r = await jsend<{ changed: string[] }>(`/api/comp-presets/${p.id}/apply`, "POST", { sample_id: sample.id, scope }); await onApplied(); const n = r.changed.length; setDone(pick(`プリセット「${p.name}」を ${n} サンプルに適用しました`, `Applied the preset "${p.name}" to ${n} samples`)); });
  const dropPreset = (p: Preset) => preset(async () => { await jsend(`/api/comp-presets/${p.id}`, "DELETE"); takePresets(await json(`/api/samples/${sample.id}/comp-presets`)); });
  const load = async (file: File | undefined) => {
    if (!file) return;
    setBusy(true);
    try { const n = await onImport(await file.text(), scope); setError(null); setDone(pick(`${file.name} を読み込み、${n} サンプルに適用しました`, `Loaded ${file.name} and applied it to ${n} samples`)); }
    catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label={lbl("補正行列")}>
        <div className="modal-head">{lbl("補正行列")} · {sample.name}</div>
        <div className="table-opts">
          <Help>{pick("行の蛍光色素が、列の検出器へ漏れ込む割合(%)です。対角は 100 で固定。取得時の値から変えたセルは色が付きます。適用先は下で選びます(同じ検出器の組を持つサンプルだけが対象)。",
            "The fraction (%) of the row's fluorochrome that spills into the column's detector. The diagonal is fixed at 100. Cells changed from the acquisition values are coloured. Choose where to apply it below (only samples with the same set of detectors are affected).")}</Help>
        </div>
        {error && <div className="modal-error">{error}</div>}
        <div className="table-wrap">
          <table className="grid-table comp">
            <thead><tr><th />{labels.map((l) => <th key={l}>{l}</th>)}</tr></thead>
            <tbody>
              {m.map((row, i) => (
                <tr key={i}>
                  <th>{labels[i]}</th>
                  {row.map((v, j) => (
                    <td key={j} className={i === j ? "diag" : changed(i, j) ? "changed" : ""}>
                      {i === j ? "100" : (
                        <input type="number" step={0.1} aria-label={`${comp.detectors[i]} → ${comp.detectors[j]}`}
                          key={`${i}-${j}-${v}`} defaultValue={+(v * 100).toFixed(4)}
                          onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
                          onBlur={(e) => set(i, j, e.target.valueAsNumber)} />
                      )}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="table-opts">
          <label className="check"><span>{lbl("確認用プロット: 横軸の色素")}</span>
            <select aria-label={lbl("確認する色素")} value={row} onChange={(e) => setRow(Number(e.target.value))}>
              {labels.map((l, i) => <option key={l} value={i}>{l}</option>)}
            </select>
            <Help>{pick(<>適用済みの行列での表示です。補正が合っていれば、横軸の色素が明るい細胞でも縦軸の中央が陰性と同じ高さに揃います。
              プロットを上下にドラッグすると、明るい集団(横軸の上位 10%)の中央が離した高さになる係数を求めて適用します。ダブルクリックで陰性(下位 50%)と同じ高さに揃えます。</>,
              <>Shown with the applied matrix. When the compensation is right, the centre on the Y axis of cells bright in the X-axis dye is at the same height as the negatives.
              Dragging a plot up or down finds the coefficient that puts the centre of the bright population (top 10% on the X axis) at the height where you release, and applies it. Double-click to align it with the negatives (bottom 50%).</>)}</Help>
            <span className="note">{pick(<><strong>ダブルクリックの自動揃えは単染色コントロール専用です。</strong>複数の色で染めたサンプルでは、明るい細胞が本当に他の色も持っているため、補正しすぎになります。</>,
              <><strong>Automatic alignment by double-click is for single-stain controls only.</strong> In samples stained with several colours, bright cells really do carry other colours as well, so it overcompensates.</>)}</span>
          </label>
          <div className="minis">
            {comp.detectors.map((d, j) => j !== row && (
              <Mini key={d} sid={sample.id} x={comp.detectors[row]} y={d} label={pick(`縦: ${labels[j]}`, `Y: ${labels[j]}`)} rev={JSON.stringify(comp.matrix) + comp.enabled} onTarget={(t) => void solve(j, t)} />
            ))}
          </div>
        </div>
        <div className="table-opts">
          <div className="label">{lblf("この装置のプリセット({0})", instrument)}</div>
          <div className="unmix-row">
            {presets.map((p) => (
              <span key={p.id} className="preset" title={pick(`${p.saved} に ${p.from} から保存`, `Saved on ${p.saved} from ${p.from}`)}>
                <button type="button" className="plain" disabled={busy} onClick={() => void usePreset(p)}>{pick(<>{p.name}{p.auto ? "(自動)" : ""} を適用</>, <>Apply {p.name}{p.auto ? " (automatic)" : ""}</>)}</button>
                <button type="button" className="x" aria-label={pick(`プリセット ${p.name} を削除`, `Delete preset ${p.name}`)} disabled={busy} onClick={() => void dropPreset(p)}>✕</button>
              </span>
            ))}
            {!presets.length && <span className="note">{lbl("まだありません。")}</span>}
            <input aria-label={lbl("プリセットの名前")} placeholder={lbl("プリセットの名前(例: 8 色パネル 2026-11)")} value={pname} onChange={(e) => setPname(e.target.value)} />
            <label className="check" title={pick("同じ装置・同じ検出器のファイルを開いたとき、ファイル内の行列の代わりにこの行列を自動で使います。電圧を変えた日のデータには合わないので注意してください",
              "When a file from the same instrument with the same detectors is opened, this matrix is used automatically instead of the matrix in the file. Note that it does not fit data from a day when the voltages were changed")}>
              <input type="checkbox" checked={pauto} onChange={(e) => setPauto(e.target.checked)} /><span>{lbl("同じ装置のファイルを開いたら自動で適用")}</span></label>
            <button type="button" className="plain" disabled={busy || !pname.trim()} onClick={() => void savePreset()}>{lbl("適用済みの行列を保存")}</button>
          </div>
        </div>
        <div className="modal-foot">
          <button type="button" onClick={() => setM(comp.acquisition.map((r) => [...r]))}>{lbl("取得時の値に戻す")}</button>
          <a className="plain-link" href={`/api/samples/${sample.id}/compensation.csv`} download title={pick("適用済みの行列を CSV で保存します", "Saves the applied matrix as CSV")}>{lbl("CSV に保存")}</a>
          <label className="plain-link" title={pick("CSV の行列を読み込んで適用します(検出器の名前で対応づけ。値は割合でも % でも可)", "Loads a matrix from CSV and applies it (matched by detector name; values may be fractions or %)")}>{lbl("CSV を読込")}
            <input type="file" accept=".csv,text/csv" aria-label={lbl("行列の CSV を読込")} hidden onChange={(e) => { void load(e.target.files?.[0]); e.target.value = ""; }} />
          </label>
          <span className="grow" />
          {done && <span className="note">{done}</span>}
          <label className="check"><span>{lbl("適用先")}</span>
            <select aria-label={lbl("行列の適用先")} value={scope} onChange={(e) => setScope(e.target.value as CompScope)}>
              <option value="all">{lbl("全サンプル(FlowJo と同じ)")}</option><option value="group">{lbl("同じグループ")}</option><option value="sample">{lbl("このサンプルだけ")}</option>
            </select>
          </label>
          <button type="button" onClick={onClose}>{lbl("閉じる")}</button>
          <button type="button" className="primary" disabled={busy} onClick={() => void apply()}>{lbl("適用")}</button>
        </div>
      </div>
    </div>
  );
}
