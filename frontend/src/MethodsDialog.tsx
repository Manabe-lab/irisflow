import { useEffect, useState } from "react";
import { json } from "./api";
import type { Sample } from "./types";
import { lbl, pick } from "./i18n";

interface Methods { sections: { title: string; text: string }[]; text: string }

/** A draft of the Methods paragraph, written from what the workspace records (versions, compensation, axis
 *  transforms, the gating tree, statistic definitions, the conditions of dimension reductions and clusterings). */
export function MethodsDialog({ sample, groupName, onNotice, onClose }: { sample: Sample | null; groupName: string; onNotice(t: string): void; onClose(): void }) {
  const [lang, setLang] = useState<"en" | "ja">("en");  // a paper is usually written in English
  const [scope, setScope] = useState<"group" | "all">("group");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let on = true;
    const q = new URLSearchParams({ lang });
    if (scope === "group" && groupName) q.set("group", groupName);
    if (sample) q.set("sample", sample.id);
    json<Methods>(`/api/methods?${q.toString()}`).then((r) => { if (on) { setText(r.text); setError(null); } }).catch((e) => { if (on) setError(e instanceof Error ? e.message : String(e)); });
    return () => { on = false; };
  }, [lang, scope, groupName, sample]);
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); onNotice(pick("方法の文をコピーしました", "Copied the Methods text")); }
    catch { setError(pick("コピーできませんでした。文を選んでコピーしてください", "Could not copy. Select the text and copy it")); }
  };
  const save = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" })); a.download = "methods.txt"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide methods-dialog" role="dialog" aria-label={lbl("方法の文")}>
        <div className="modal-head">{pick("方法の文の下書き (Methods)", "Draft of the Methods text")}</div>
        <div className="chips">
          <label className="check"><input type="radio" name="methlang" checked={lang === "en"} onChange={() => setLang("en")} /><span>English</span></label>
          <label className="check"><input type="radio" name="methlang" checked={lang === "ja"} onChange={() => setLang("ja")} /><span>日本語</span></label>
          <span className="label">{lbl("対象")}</span>
          <label className="check"><input type="radio" name="methscope" checked={scope === "group"} onChange={() => setScope("group")} /><span>{pick(`表示中のグループ(${groupName})`, `The group shown (${groupName})`)}</span></label>
          <label className="check"><input type="radio" name="methscope" checked={scope === "all"} onChange={() => setScope("all")} /><span>{lbl("すべてのサンプル")}</span></label>
        </div>
        <textarea className="methods-text" aria-label={lbl("方法の文")} value={text} onChange={(e) => setText(e.target.value)} spellCheck={false} />
        {error && <div className="modal-error">{error}</div>}
        <div className="modal-note">{pick(<>ワークスペースに記録されている内容だけを文にしています: アプリとライブラリの版、蛍光補正、ゲートに使った軸の変換、ゲーティングの木({sample ? sample.name : "最初のサンプル"})、使っている統計量の定義、次元圧縮・クラスタリングの条件。引用文献、抗体、染色や取得の条件は入りません。下書きなので、論文に合わせて書き直してください。ここで直した文は保存されません。</>,
          <>Only what the workspace records is written: the versions of the app and the libraries, the compensation, the axis transforms the gates use, the gating tree ({sample ? sample.name : "the first sample"}), the definitions of the statistics in use, and the conditions of dimension reductions and clusterings. References, antibodies, staining and acquisition conditions are not included. This is a draft: rewrite it for your paper. Edits made here are not saved.</>)}</div>
        <div className="modal-foot">
          <span className="grow" />
          <button type="button" className="btn" disabled={!text} onClick={() => void copy()}>{lbl("コピー")}</button>
          <button type="button" className="btn" disabled={!text} onClick={save}>{lbl("テキストを保存")}</button>
          <button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button>
        </div>
      </div>
    </div>
  );
}
