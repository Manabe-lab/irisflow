import { useState } from "react";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** A keyword written straight from the sample list (right click on a sample, or double click on a keyword cell):
 *  free name and free value, for one sample or for the selected ones. The value is kept in the workspace; the FCS
 *  file is not changed (as the keyword editor does). */
export function KeywordQuick({ targets, all, initialKey, columns, onColumns, onState, onClose }: {
  targets: Sample[]; all: Sample[]; initialKey?: string; columns: string[]; onColumns(c: string[]): void; onState(s: AppState): void; onClose(): void;
}) {
  const current = (k: string) => { const v = new Set(targets.map((s) => s.keywords[k] ?? "")); return v.size === 1 ? [...v][0] : ""; };
  const [key, setKey] = useState(initialKey ?? "");
  const [value, setValue] = useState(initialKey ? current(initialKey) : "");
  const [asColumn, setAsColumn] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // names offered while typing: keywords written in this workspace first, then the columns of the list
  const names = [...new Set([...all.flatMap((s) => s.user_keywords), ...columns])].sort();
  const save = async () => {
    const k = key.trim();
    if (!k) return;
    try {
      const r = await json<AppState>("/api/keywords/bulk", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key: k, values: Object.fromEntries(targets.map((s) => [s.id, value])) }) });
      onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups });
      if (asColumn && !columns.includes(k)) onColumns([...columns, k]);
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <form className="modal kw-quick" role="dialog" aria-label={lbl("キーワードを追加・変更")} onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="modal-head">{lbl("キーワードを追加・変更")} · {targets.length === 1 ? targets[0].name : lblf("{0} サンプル", targets.length)}</div>
        <div className="modal-note">{pick("名前と値は自由に書けます(例: Genotype = WT)。ワークスペースに記録し、FCS ファイルは変更しません。既にあるキーワードの名前を書くと、その値を書き換えます。", "Name and value are free text (e.g. Genotype = WT). They are kept in the workspace; the FCS file is not changed. Writing the name of an existing keyword replaces its value.")}</div>
        <div className="kw-quick-body">
          <label><span>{lbl("キーワード名")}</span>
            <input autoFocus={!initialKey} list="kw-quick-names" aria-label={lbl("キーワード名")} placeholder={pick("例: Genotype", "e.g. Genotype")} value={key}
              onChange={(e) => { const k = e.target.value; setKey(k); if (names.includes(k.trim()) || targets.some((s) => k.trim() in s.keywords)) setValue(current(k.trim())); }} />
            <datalist id="kw-quick-names">{names.map((n) => <option key={n} value={n} />)}</datalist>
          </label>
          <label><span>{lbl("値")}</span>
            <input autoFocus={!!initialKey} aria-label={lbl("キーワードの値")} placeholder={pick("例: WT", "e.g. WT")} value={value} onChange={(e) => setValue(e.target.value)} />
          </label>
          <label className="check"><input type="checkbox" checked={asColumn} onChange={(e) => setAsColumn(e.target.checked)} /><span>{lbl("サンプル一覧の列に表示する")}</span></label>
          {error && <div className="error" role="alert">{error}</div>}
        </div>
        <div className="modal-foot">
          <button type="button" onClick={onClose}>{lbl("キャンセル")}</button>
          <button type="submit" className="primary" disabled={!key.trim()}>{lbl("保存")}</button>
        </div>
      </form>
    </div>
  );
}
