import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { Listing } from "./types";
import { lbl, lblf, pick } from "./i18n";

interface Props {
  mode: "open" | "save";
  onCancel(): void;
  onPick(path: string, kind: "fcs" | "folder" | "csvfolder" | "cwb" | "cwt" | "wsp" | "wspt" | "bundle" | "save"): void;
}

const LAST_DIR = "cytowb.lastDir";
// what "save" can write; the extension decides the format on the way out
export const FORMATS: [string, string, string][] = [
  [".cwb", lbl("Irisflow ワークスペース (.cwb)"), pick("開いているサンプル、ゲート、軸の変換、補正、レイアウトなど、作業の状態をすべて保存します。",
    "Saves the whole state of the work: the open samples, gates, axis transforms, compensation, layouts and so on.")],
  [".cwt", lbl("Irisflow テンプレート (.cwt)"), pick("表示中のサンプルのゲートと軸の変換だけを保存します。ほかのサンプルやデータに取り込んで使えます。",
    "Saves only the gates and axis transforms of the sample on display. They can be applied to other samples and data.")],
  [".wsp", lbl("FlowJo ワークスペース (.wsp)"), pick("FlowJo で開けるワークスペースとして書き出します。FCS ファイルは含みません。",
    "Exports a workspace that FlowJo can open. The FCS files are not included.")],
  [".wspt", lbl("FlowJo テンプレート (.wspt)"), pick("FlowJo のテンプレートとして書き出します。", "Exports a FlowJo template.")],
  [".acs", "FlowJo ACS (.acs)", pick("FlowJo のワークスペースと FCS ファイルを、データごと 1 つのファイルにまとめて書き出します。",
    "Exports the FlowJo workspace together with the FCS files, data included, as one file.")],
  [".xml", "Gating-ML 2.0 (.xml)", pick("表示中のサンプルのゲートを、ゲートの記述の標準形式 Gating-ML 2.0 で書き出します。FlowKit や R(flowCore 系)などで読めます。データは含みません。",
    "Exports the gates of the sample on display in Gating-ML 2.0, the standard format for describing gates. FlowKit, R (the flowCore family) and others read it. No data are included.")],
];

// what a Gating-ML export did to fit the format, as sentences for the notice (empty for the other formats)
export function gatingmlRemarks(info: { approximated?: number; renamed?: number }): string {
  const out: string[] = [];
  if (info.approximated) out.push(pick(`Biex の軸の上の ${info.approximated} 個は、Gating-ML に Biex が無いので、辺を細かく分けた多角形として生の値で書きました。`,
    `${info.approximated} gates on Biex axes were written as polygons with finely divided edges in raw values, as Gating-ML has no Biex.`));
  if (info.renamed) out.push(pick(`${info.renamed} 個は、ID に使えない文字(空白、+ など)を _ に置き換えました(元の名前は custom_info に入っています)。`,
    `In ${info.renamed} ids, characters an id cannot hold (spaces, + and so on) were replaced by _ (the names themselves are in custom_info).`));
  return out.join("");
}

export function FilePicker({ mode, onCancel, onPick }: Props) {
  const [listing, setListing] = useState<Listing | null>(null);
  const [typed, setTyped] = useState("");
  const [name, setName] = useState("workspace");  // without the extension
  const [ext, setExt] = useState(".cwb");
  // a typed extension that names a format picks that format
  const typeName = (v: string) => {
    const hit = FORMATS.find(([e]) => v.toLowerCase().endsWith(e));
    if (hit) { setExt(hit[0]); setName(v.slice(0, -hit[0].length)); } else setName(v);
  };
  const [error, setError] = useState<string | null>(null);
  const [sending, setSending] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const seq = useRef(0); // only the latest request may update the listing (a slow first load must not undo a navigation)
  const go = (dir: string) => {
    const mine = ++seq.current;
    api.listDir(dir)
      .then((l) => {
        if (mine !== seq.current) return;
        setListing(l); setTyped(l.dir); setError(null);
        try { localStorage.setItem(LAST_DIR, l.dir); } catch { /* storage unavailable */ }
      })
      .catch((e) => { if (mine === seq.current) setError(e instanceof Error ? e.message : String(e)); });
  };

  useEffect(() => {
    let start = "~";
    try { start = localStorage.getItem(LAST_DIR) ?? "~"; } catch { /* storage unavailable */ }
    const mine = ++seq.current;
    api.listDir(start).then((l) => { if (mine === seq.current) { setListing(l); setTyped(l.dir); } }).catch(() => { if (mine === seq.current) go("~"); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // multi-user server mode: files come from the user's own computer into the session's uploads folder
  const upload = async (files: FileList | null) => {
    if (!files?.length || !listing?.roots) return;
    const own = listing.roots.find((r) => r.writable);
    setError(null);
    try {
      let n = 0;
      for (const f of Array.from(files)) {
        n += 1;
        setSending(pick(`アップロード中 ${n} / ${files.length}: ${f.name}(${(f.size / 1e6).toFixed(1)} MB)`, `Uploading ${n} / ${files.length}: ${f.name} (${(f.size / 1e6).toFixed(1)} MB)`));
        const r = await fetch(`/api/upload?name=${encodeURIComponent(f.name)}`, { method: "PUT", body: f });
        if (!r.ok) throw new Error(`${f.name}: ${(await r.json().catch(() => ({ detail: r.statusText }))).detail}`);
      }
      if (own) go(`${own.path}/uploads`);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setSending(null);
    if (fileInput.current) fileInput.current.value = "";
  };
  const multi = !!listing?.roots;
  const join = (file: string) => `${listing!.dir.replace(/\/$/, "")}/${file}`;
  const csvCount = listing?.files.filter((f) => f.toLowerCase().endsWith(".csv")).length ?? 0;
  const fcsCount = listing?.files.filter((f) => f.toLowerCase().endsWith(".fcs")).length ?? 0;

  return (
    <div className="modal-back" onClick={onCancel}>
      <div className="modal" role="dialog" aria-label={mode === "open" ? lbl("ファイルを開く") : lbl("ワークスペースを保存")} onClick={(e) => e.stopPropagation()}>
        <div className="modal-head">{mode === "open" ? lbl("FCS・CSV・フォルダ・ワークスペース・テンプレートを開く") : lbl("ワークスペースを保存")}</div>
        <div className="modal-note">
          {mode === "open"
            ? pick("CSV は 1 行目が列名、以降が 1 行 = 1 イベントの数値の表(FlowJo の書き出しなど)を、線形値のサンプルとして読みます。テンプレート(.cwt)を選ぶと、表示中のサンプルにゲートと軸の変換を取り込みます。FlowJo のワークスペース(FlowJo 10 の .wsp、FlowJo 11 の .flowjo)を選ぶと、開いているサンプルにファイル名で対応づけて、ゲート・軸の変換・補正行列を取り込みます。「まとめて保存」で作った ZIP(.irisflow.zip)を選ぶと、中のデータを展開して続きから再開します。",
              "A CSV file (first row = column names, then one row per event with numbers, such as a FlowJo export) is read as a sample of linear values. Choosing a template (.cwt) applies its gates and axis transforms to the sample on display. Choosing a FlowJo workspace (.wsp from FlowJo 10, .flowjo from FlowJo 11) matches it to the open samples by file name and imports the gates, axis transforms and compensation matrices. Choosing a ZIP made with \"Save everything\" (.irisflow.zip) unpacks the data in it and resumes where the work was left.")
            : pick(`保存する形式を下で選びます。${FORMATS.find((f) => f[0] === ext)?.[2] ?? ""}`, `Choose the format below. ${FORMATS.find((f) => f[0] === ext)?.[2] ?? ""}`)}
        </div>
        <form className="path-row" onSubmit={(e) => { e.preventDefault(); go(typed); }}>
          <button type="button" onClick={() => listing && go(listing.parent)} aria-label={lbl("上のフォルダへ")}>↑</button>
          <input value={typed} onChange={(e) => setTyped(e.target.value)} aria-label={lbl("フォルダのパス")} />
          <button type="submit">{lbl("移動")}</button>
        </form>
        {multi && (
          <div className="path-row roots">
            {listing!.roots!.map((r) => <button type="button" key={r.path} className={listing!.dir === r.path || listing!.dir.startsWith(r.path + "/") ? "on" : ""} onClick={() => go(r.path)} title={r.writable ? pick("あなた専用のフォルダです。アップロードしたファイル(uploads)と、解析で作られたファイル(derived)が入ります。ほかの利用者からは見えません", "Your own folder. It holds the files you uploaded (uploads) and the files made by analyses (derived). Other users cannot see it") : pick("全員が読める共有フォルダです(書き込みはしません)", "A shared folder that everyone can read (nothing is written to it)")}>{r.writable ? lbl(r.name) : r.name.replace(/^共有: /, pick("共有: ", "Shared: "))}</button>)}
            {mode === "open" && (
              <>
                <input ref={fileInput} type="file" multiple accept=".fcs,.csv,.cwb,.cwt,.wsp,.wspt,.flowjo,.acs,.zip,.xml" style={{ display: "none" }} onChange={(e) => void upload(e.target.files)} />
                <button type="button" className="primary" disabled={!!sending} onClick={() => fileInput.current?.click()}>{lbl("この PC からアップロード…")}</button>
              </>
            )}
          </div>
        )}
        {sending && <div className="modal-note">{sending}</div>}
        {error && <div className="modal-error">{error}</div>}
        <div className="listing">
          {listing?.folders.map((f) => (
            <button type="button" key={`d-${f}`} className="entry folder" onClick={() => go(join(f))}>📁 {f}</button>
          ))}
          {listing?.files.map((f) => (
            <button type="button" key={`f-${f}`} className="entry" disabled={mode === "save"}
              onClick={() => onPick(join(f), f.toLowerCase().endsWith(".cwb") ? "cwb" : f.toLowerCase().endsWith(".cwt") ? "cwt" : /\.(wsp|flowjo|xml)$/i.test(f) ? "wsp" : f.toLowerCase().endsWith(".wspt") ? "wspt" : /\.(zip|acs)$/i.test(f) ? "bundle" : "fcs")}>{f}</button>
          ))}
          {listing && !listing.folders.length && !listing.files.length && <div className="empty">{lbl("FCS もワークスペースもありません")}</div>}
        </div>
        <div className="modal-foot">
          {mode === "open" ? (<>
            <button type="button" disabled={!fcsCount && !listing?.folders.length} onClick={() => listing && onPick(listing.dir, "folder")}>
              {lbl("このフォルダ内の FCS をすべて追加")}
            </button>
            {csvCount > 0 && (
              <button type="button" title={pick("このフォルダ直下の CSV を追加します。イベントの表でない CSV(統計表など)は読み飛ばします。", "Adds the CSV files directly in this folder. CSV files that are not tables of events (statistics tables and so on) are skipped.")}
                onClick={() => listing && onPick(listing.dir, "csvfolder")}>
                {lblf("このフォルダ内の CSV をすべて追加({0})", csvCount)}
              </button>
            )}
          </>) : (
            <>
              <input value={name} onChange={(e) => typeName(e.target.value)} aria-label={lbl("ファイル名")} />
              <select value={ext} onChange={(e) => setExt(e.target.value)} aria-label={lbl("保存する形式")} title={FORMATS.find((f) => f[0] === ext)?.[2]}>
                {FORMATS.map(([e, label]) => <option key={e} value={e}>{label}</option>)}
              </select>
              <button type="button" className="primary" disabled={!name.trim() || !listing || listing.writable === false} title={listing?.writable === false ? pick("共有フォルダには保存できません。「自分のフォルダ」を選んでください", "Cannot save in a shared folder. Choose \"My folder\"") : undefined} onClick={() => onPick(join(name.trim() + ext), "save")}>{lbl("保存")}</button>
            </>
          )}
          <button type="button" onClick={onCancel}>{lbl("キャンセル")}</button>
        </div>
      </div>
    </div>
  );
}
