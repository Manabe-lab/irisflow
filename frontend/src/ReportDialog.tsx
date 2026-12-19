import { useState } from "react";
import { Help } from "./Help";
import type { Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

export type ImageFormat = "png" | "jpeg" | "pdf" | "pptx";
const FORMATS: [ImageFormat, string][] = [["pdf", "PDF"], ["pptx", "PowerPoint (.pptx)"], ["png", "PNG"], ["jpeg", "JPEG"]];

/** Save what is on the screen, or a report of the workspace, as a picture or a document. */
export function ReportDialog({ sample, groupName, groupSamples, panels, onScreen, onNotice, onClose }: {
  sample: Sample; groupName: string; groupSamples: Sample[]; panels: number;
  onScreen(fmt: ImageFormat): Promise<void>; onNotice(t: string): void; onClose(): void;
}) {
  const [screenFmt, setScreenFmt] = useState<ImageFormat>("png");
  const [fmt, setFmt] = useState<ImageFormat>("pdf");
  const [scope, setScope] = useState<"sample" | "group">("sample");
  const [tree, setTree] = useState(true);
  const [plots, setPlots] = useState(true);
  const [stats, setStats] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const targets = scope === "sample" ? [sample] : groupSamples;
  const gates = targets.reduce((a, s) => a + s.gates.length, 0);

  const run = async (what: () => Promise<void>) => {
    setBusy(true); setError(null);
    try { await what(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };
  const report = async () => {
    const r = await fetch("/api/report", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ sample_ids: targets.map((s) => s.id), format: fmt, tree, plots, stats }),
    });
    if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail ?? r.statusText);
    const ext = r.headers.get("X-Extension") ?? fmt;
    const stem = (scope === "sample" ? sample.name.replace(/\.[^.]+$/, "") : groupName).replace(/[^\p{L}\p{N}+._ -]+/gu, "_") || "report";
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await r.blob()); a.download = `${stem}_report.${ext}`; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
    onNotice(pick(`レポートを書き出しました(${targets.length} サンプル${ext === "zip" ? "。ページごとの画像を ZIP にまとめています" : ""})`, `Exported the report (${targets.length} samples${ext === "zip" ? "; the page images are packed in a ZIP" : ""})`));
  };

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal" role="dialog" aria-label={lbl("画像とレポートの保存")}>
        <div className="modal-head">{lbl("画像 / レポートで保存")}</div>
        <div className="unmix-body">
          {error && <div className="modal-error">{error}</div>}
          <div className="label">{lblf("画面のプロット({0} 枚)", panels)}</div>
          <Help>{pick(<>グラフの画面に今並んでいるプロットを、並んでいるとおりに 1 枚にまとめます。プロットの上には、サンプル名・集団・件数が入ります。PDF と PowerPoint には、その 1 枚が画像として入ります。</>,
            <>Puts the plots now shown on the graph screen into one picture, arranged as they are. Each plot is headed by the sample name, population and count. In PDF and PowerPoint, that one picture is included as an image.</>)}</Help>
          <div className="unmix-row">
            <label className="check"><span>{lbl("形式")}</span>
              <select aria-label={lbl("画面のプロットの形式")} value={screenFmt} onChange={(e) => setScreenFmt(e.target.value as ImageFormat)}>
                {FORMATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <button type="button" className="primary" disabled={busy || !panels} onClick={() => void run(() => onScreen(screenFmt))}>{lbl("画面のプロットを保存")}</button>
          </div>

          <div className="label">{lbl("ワークスペースのレポート")}</div>
          <Help>{pick(<>
            サンプルごとに、ゲーティングツリー(件数、親に対する割合、全体に対する割合)と、すべてのゲートのプロット(親の集団の上にゲートの形を重ねたもの。1 ページに 8 枚)をまとめます。
            集団に付けた統計量は、ツリーの右に表で入ります。プロットを開いていないゲートも入ります。値はすべて、画面に出ているものと同じ計算です。
            PDF は文字・軸・ゲートの線がベクターのままです。PNG と JPEG は、2 ページ以上になるとページごとの画像を ZIP にまとめます。見出しは英語です。
          </>, <>
            For each sample: the gating tree (counts, percentage of parent, percentage of total) and plots of all gates (the gate shape drawn over its parent population; 8 per page).
            Statistics added to populations are included as a table to the right of the tree. Gates without an open plot are included too. All values are computed the same way as on screen.
            In PDF, text, axes and gate lines stay vector. PNG and JPEG reports with 2 or more pages are packed as one image per page in a ZIP. Headings are in English.
          </>)}</Help>
          <div className="unmix-row">
            <label className="check"><span>{lbl("対象")}</span>
              <select aria-label={lbl("レポートの対象")} value={scope} onChange={(e) => setScope(e.target.value as "sample" | "group")}>
                <option value="sample">{lblf("表示中のサンプル({0})", sample.name)}</option>
                <option value="group">{lblf("グループ「{0}」の全サンプル({1})", groupName, groupSamples.length)}</option>
              </select>
            </label>
            <label className="check"><span>{lbl("形式")}</span>
              <select aria-label={lbl("レポートの形式")} value={fmt} onChange={(e) => setFmt(e.target.value as ImageFormat)}>
                {FORMATS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
          </div>
          <div className="unmix-row">
            <label className="check"><input type="checkbox" checked={tree} onChange={(e) => setTree(e.target.checked)} /><span>{lbl("ゲーティングツリーの表")}</span></label>
            <label className="check"><input type="checkbox" checked={stats} disabled={!tree} onChange={(e) => setStats(e.target.checked)} /><span>{lbl("統計量")}</span></label>
            <label className="check"><input type="checkbox" checked={plots} onChange={(e) => setPlots(e.target.checked)} /><span>{lbl("ゲートのプロット")}</span></label>
            <span className="note">{lblf("{0} サンプル・{1} 集団", targets.length, gates)}</span>
          </div>
        </div>
        <div className="modal-foot">
          {busy && <span className="note grow">{lbl("作成中…")}</span>}
          <button type="button" onClick={onClose}>{lbl("閉じる")}</button>
          <button type="button" className="primary" disabled={busy || (!tree && !plots)} onClick={() => void run(report)}>{lbl("レポートを保存")}</button>
        </div>
      </div>
    </div>
  );
}
