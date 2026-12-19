import { useState } from "react";
import { FORMATS, gatingmlRemarks } from "./FilePicker";
import { lbl, pick } from "./i18n";

interface Info { samples?: number; gates?: number; skipped?: string[]; axes?: string[]; approximated?: number; differing?: string[]; renamed?: number }
interface Props {
  sampleId: string | null;   // the sample on display: what a template is made from
  sampleName: string | null;
  onDone(notice: string, notes: string[]): void;
  onClose(): void;
}

// File > Download workspace: the same formats as the save window, sent to this computer instead of a folder of the server
export function DownloadDialog({ sampleId, sampleName, onDone, onClose }: Props) {
  const [ext, setExt] = useState(".cwb");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const template = ext === ".cwt" || ext === ".wspt" || ext === ".xml";
  const run = async () => {
    setBusy(true); setError(null);
    try {
      const q = new URLSearchParams({ format: ext.slice(1) });
      if (template && sampleId) q.set("sample_id", sampleId);
      const r = await fetch(`/api/workspace/download?${q}`);
      if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail);
      const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? `irisflow${ext}`);
      let info: Info = {};
      try { info = JSON.parse(decodeURIComponent(r.headers.get("X-Irisflow-Info") ?? "%7B%7D")); } catch { /* no details */ }
      const blob = await r.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a"); a.href = url; a.download = name; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      const size = blob.size >= 1e6 ? `${(blob.size / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(blob.size / 1e3))} kB`;
      const notice = ext === ".cwb"
        ? pick(`${name}(${size})をダウンロードしました。ゲートや統計量などの解析だけが入っていて、データのファイルは入っていません。「開く / 追加」で選ぶと再開できます(データが見つからないときは「見つからないデータを探す」で場所を指定します)`,
          `Downloaded ${name} (${size}). It holds the analysis only (gates, statistics and so on), not the data files. Choose it with Open / Add to continue (if the data are not found, point to them with "Search for missing data")`)
        : pick(`${name}(${size})をダウンロードしました${info.gates != null ? `(${info.samples ? `${info.samples} サンプル・` : ""}${info.gates} 個のゲート)` : ""}`,
          `Downloaded ${name} (${size})${info.gates != null ? ` (${info.samples ? `${info.samples} samples, ` : ""}${info.gates} gates)` : ""}`);
      const notes = [...(info.skipped ?? []), ...(info.differing ?? []), ...(info.axes?.length ? [pick(`軸の変換を書けなかったパラメータ(arcsinh): ${info.axes.join(", ")}`, `Parameters whose axis transform could not be written (arcsinh): ${info.axes.join(", ")}`)] : [])];
      const remarks = ext === ".xml" ? gatingmlRemarks(info) : "";
      onDone(notice + (remarks ? pick("。", ". ") + remarks : ""), notes);
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); setBusy(false); }
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <form className="modal ws-download" role="dialog" aria-label={lbl("ワークスペースをダウンロード")} onSubmit={(e) => { e.preventDefault(); void run(); }}>
        <div className="modal-head">{lbl("ワークスペースをダウンロード")}</div>
        <div className="modal-note">{pick("この PC にダウンロードします。形式は「保存…」と同じものから選べます。サーバー側に保存してあるワークスペースは変わりません。", "Downloads to this computer. The formats are the same as in Save…. The workspace saved on the server is not changed.")}</div>
        <div className="ws-download-body">
          {FORMATS.map(([e, label, note]) => (
            <label key={e} className={e === ext ? "on" : ""}>
              <input type="radio" name="ws-download-format" checked={e === ext} onChange={() => setExt(e)} />
              <span><strong>{label}</strong><small>{note}{e === ".wsp" ? pick(" データの場所は、このサーバー上のパスで記録されます。", " The data files are recorded by their paths on this server.") : ""}</small></span>
            </label>
          ))}
          {template && <div className="ws-download-sample">{sampleName
            ? (ext === ".xml" ? pick(`ゲートを書き出すサンプル: ${sampleName}`, `Sample whose gates are exported: ${sampleName}`) : pick(`テンプレートにするサンプル: ${sampleName}`, `Sample the template is made from: ${sampleName}`))
            : (ext === ".xml" ? pick("ゲートを書き出すサンプルを先に表示してください", "Display the sample whose gates are to be exported first") : pick("テンプレートにするサンプルを先に表示してください", "Display the sample to make the template from first"))}</div>}
          {error && <div className="error" role="alert">{error}</div>}
        </div>
        <div className="modal-foot">
          <button type="button" onClick={onClose} disabled={busy}>{lbl("キャンセル")}</button>
          <button type="submit" className="primary" disabled={busy || (template && !sampleId)}>{busy ? lbl("作成中…") : lbl("ダウンロード")}</button>
        </div>
      </form>
    </div>
  );
}
