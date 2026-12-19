import { useEffect, useState } from "react";
import { json } from "./api";
import { pick } from "./i18n";

interface DFile { name: string; size: number; sha256: string; platform: "windows" | "macos" | "other"; kind: "installer" | "portable" | "app" }

// File > Download the standalone version: the installers a server offers (CYTOWB_DOWNLOADS)
export function StandaloneDialog({ version, onClose }: { version?: string; onClose(): void }) {
  const [files, setFiles] = useState<DFile[] | null>(null);
  useEffect(() => { json<{ files: DFile[] }>("/api/downloads").then((r) => setFiles(r.files)).catch(() => setFiles([])); }, []);
  const label = { installer: pick("インストーラ(おすすめ)", "Installer (recommended)"), portable: pick("ポータブル版(インストール不要)", "Portable (no installation)"), app: pick("アプリ", "App") };
  const section = (platform: DFile["platform"], title: string, help: string[]) => {
    const list = (files ?? []).filter((f) => f.platform === platform);
    if (!list.length) return null;
    return (
      <section className="standalone-sec">
        <h4>{title}</h4>
        {list.map((f) => (
          <div key={f.name} className="standalone-row">
            <a href={`/api/downloads/${encodeURIComponent(f.name)}`} download={f.name}>{f.name}</a>
            <span className="muted"> {label[f.kind]} — {(f.size / 1048576).toFixed(0)} MB</span>
            <div className="standalone-sha">SHA-256: {f.sha256}</div>
          </div>))}
        {help.length > 0 && <ul>{help.map((t) => <li key={t}>{t}</li>)}</ul>}
      </section>);
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal standalone" role="dialog" aria-label={pick("スタンドアローン版のダウンロード", "Download the standalone version")}>
        <div className="modal-head">{pick("スタンドアローン版のダウンロード", "Download the standalone version")}</div>
        <div className="standalone-body">
          {files === null ? <p>{pick("読み込んでいます…", "Loading…")}</p> : !files.length ? <p>{pick("ダウンロードできるファイルがありません。", "There are no files to download.")}</p> : <>
            <p className="muted">{pick(`自分の PC に入れて、サーバーなしで使える版です${version ? `(このサーバーは ${version})` : ""}。Python は同梱しているので、ほかに何も入れずに動き、インターネット接続も要りません。データは PC の外に出ません。`,
              `Versions to put on your own computer and use without a server${version ? ` (this server is ${version})` : ""}. Python is included, so nothing else needs to be installed and no internet connection is needed. The data stay on the computer.`)}</p>
            {section("windows", "Windows(64 bit)", [
              pick("インストーラは管理者権限なしで入ります。署名していないため、初回は SmartScreen の警告が出ます(「詳細情報」→「実行」)。", "The installer needs no administrator rights. It is not signed, so SmartScreen warns the first time (More info → Run anyway)."),
              pick("ポータブル版は zip を展開して IrisFlow.bat を実行します(展開前に zip のプロパティで「許可する」にチェック)。", "Portable: unzip and run IrisFlow.bat (tick Unblock in the zip's Properties first)."),
              pick("黒いウィンドウが開き、少ししてブラウザに IrisFlow が出ます。黒いウィンドウを閉じると終了します(先に保存してください)。", "A console window opens and, after a moment, IrisFlow appears in the browser. Closing the console window quits (save first).")])}
            {section("macos", pick("macOS(Apple シリコン、macOS 13 以降)", "macOS (Apple silicon, macOS 13 or later)"), [
              pick("zip を展開して IrisFlow.app を「アプリケーション」へ移します。", "Unzip and move IrisFlow.app to Applications."),
              pick("署名していないため、初回だけターミナルで xattr -dr com.apple.quarantine /Applications/IrisFlow.app を実行してください。", "It is not signed: once, run xattr -dr com.apple.quarantine /Applications/IrisFlow.app in Terminal."),
              pick("ブラウザの IrisFlow のタブを閉じて 10 分たつと自動で終了します(先に保存してください)。", "It stops by itself 10 minutes after the IrisFlow tab is closed (save first).")])}
            {section("other", pick("そのほか", "Other"), [])}
            <p className="muted">{pick("R を使う機能(cyCombine / CytoNorm などのバッチ補正、PeacoQC、flowAI、AutoSpill など)は、スタンドアローン版には入っていません。それらはこのサーバー版で使えます。行き来には「まとめて保存(ZIP)」を使います。",
              "The features that use R (batch corrections such as cyCombine / CytoNorm, PeacoQC, flowAI, AutoSpill and others) are not part of the standalone version; they are available on this server. Use \"Save everything (ZIP)\" to move work between the two.")}</p>
            <p className="muted">{pick("Windows / macOS の実機では、まだ動作を確認できていません。うまく動かないときは知らせてください。", "These builds have not yet been checked on real Windows / macOS computers. Please report anything that does not work.")}</p>
          </>}
        </div>
        <div className="modal-foot"><button type="button" className="primary" onClick={onClose}>{pick("閉じる", "Close")}</button></div>
      </div>
    </div>
  );
}
