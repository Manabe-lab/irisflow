import { useState } from "react";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, pick } from "./i18n";

const post = (url: string, data: unknown) =>
  json<AppState & { made?: Record<string, number> }>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

/** Values of a keyword series for `n` samples (FlowJo: Create Keyword Value Series). `list`: values separated by
 *  commas, used in turn; without a list, numbers from `start` in steps of `step`. Each value is used `repeat` times;
 *  `restart` > 0 starts over every that many samples. */
export function seriesValues(n: number, o: { list: string; start: number; step: number; repeat: number; restart: number }): string[] {
  const items = o.list.split(",").map((t) => t.trim()).filter(Boolean);
  const rep = Math.max(1, Math.floor(o.repeat) || 1), every = Math.max(0, Math.floor(o.restart) || 0);
  return Array.from({ length: n }, (_, i) => {
    const j = Math.floor((every ? i % every : i) / rep);
    if (items.length) return items[j % items.length];
    const v = o.start + o.step * j;
    return String(Number.isInteger(v) ? v : Number(v.toPrecision(10)));
  });
}

/** Keywords of one sample: view, edit, add, show as a column of the sample list, copy to the group, fill a series,
 *  and split all samples into groups by a keyword's value. */
export function KeywordEditor({ sample, members, columns, onColumns, onState, onNotice, onClose }: {
  sample: Sample; members: Sample[]; columns: string[]; onColumns(c: string[]): void; onState(s: AppState): void; onNotice(t: string): void; onClose(): void;
}) {
  const [ser, setSer] = useState({ key: "", list: "", start: 1, step: 1, repeat: 1, restart: 0 });
  const serVals = seriesValues(members.length, ser);
  const bulk = (k: string, values: Record<string, string | null>, text: string) => run(post("/api/keywords/bulk", { key: k, values }), () => onNotice(text));
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);
  const run = async (p: Promise<AppState & { made?: Record<string, number> }>, done?: (r: AppState & { made?: Record<string, number> }) => void) => {
    try { const r = await p; onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups }); setError(null); done?.(r); } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const set = (k: string, v: string | null) => run(post(`/api/samples/${sample.id}/keywords`, { key: k, value: v }));
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal" role="dialog" aria-label={lbl("キーワード")}>
        <div className="modal-head">{lbl("キーワード")} · {sample.name}</div>
        <div className="modal-note">{pick("値を書き換えるとワークスペースに記録されます(FCS ファイルは変更しません)。「グループ分け」は、全サンプルをそのキーワードの値ごとのグループに分けます。", "Edited values are recorded in the workspace (the FCS files are not changed). \"Grouping\" splits all samples into groups by the value of that keyword.")}</div>
        {error && <div className="modal-error">{error}</div>}
        <div className="table-wrap">
          <table className="grid-table kw">
            <tbody>
              {Object.entries(sample.keywords).map(([k, v]) => {
                const mine = sample.user_keywords.includes(k);
                return (
                  <tr key={k}>
                    <td>{k}</td>
                    <td>
                      <input aria-label={pick(`${k} の値`, `Value of ${k}`)} key={`${k}=${v}`} defaultValue={v} className={mine ? "edited" : ""}
                        onKeyDown={(e) => { if (e.key === "Enter") (e.target as HTMLInputElement).blur(); }}
                        onBlur={(e) => { if (e.target.value !== v) void set(k, e.target.value); }} />
                    </td>
                    <td>
                      <label className="check" title={pick("サンプル一覧の列に、このキーワードの値を表示します", "Shows the value of this keyword as a column of the sample list")}><input type="checkbox" aria-label={pick(`${k} を列に表示`, `Show ${k} as a column`)} checked={columns.includes(k)} onChange={() => onColumns(columns.includes(k) ? columns.filter((o) => o !== k) : [...columns, k])} /><span>{lbl("列")}</span></label>
                      <button type="button" className="mini-btn" aria-label={pick(`${k} の値をグループへコピー`, `Copy the value of ${k} to the group`)} title={pick(`この値を、表示中のグループの ${members.length} サンプルすべてに書き込みます`, `Writes this value to all ${members.length} samples of the group on display`)} disabled={members.length < 2}
                        onClick={() => { if (window.confirm(pick(`「${k}」の値「${v}」を、表示中のグループの ${members.length} サンプルすべてに書き込みます。よろしいですか?(「取り消す」で戻せます)`, `Write the value "${v}" of "${k}" to all ${members.length} samples of the group on display? (Undo reverts it)`))) void bulk(k, Object.fromEntries(members.map((m) => [m.id, v])), pick(`${k} = ${v} を ${members.length} サンプルに書き込みました`, `Wrote ${k} = ${v} to ${members.length} samples`)); }}>{lbl("グループへ")}</button>
                      {mine && <button type="button" className="mini-btn" title={pick("ワークスペースでの書き換えを取り消す", "Discard the edit made in the workspace")} onClick={() => void set(k, null)}>{lbl("元に戻す")}</button>}
                      <button type="button" className="mini-btn" aria-label={pick(`${k} でグループ分け`, `Group by ${k}`)}
                        onClick={() => void run(post("/api/groups/by-keyword", { key: k }), (r) =>
                          onNotice(pick(`${k} の値で ${Object.keys(r.made ?? {}).length} 個のグループを作り、値が同じサンプルを入れました(ほかのグループはそのまま)`, `Made ${Object.keys(r.made ?? {}).length} groups by the value of ${k} and put the samples with the same value in each (other groups are unchanged)`)))}>{lbl("グループ分け")}</button>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <form className="kw-series" aria-label={lbl("キーワードの連続入力")} onSubmit={(e) => {
          e.preventDefault();
          const k = ser.key.trim();
          if (k && members.length) void bulk(k, Object.fromEntries(members.map((m, i) => [m.id, serVals[i]])), pick(`${k} を ${members.length} サンプルに入力しました`, `Entered ${k} in ${members.length} samples`));
        }}>
          <div className="label">{pick(<>連続した値を入力 (Create Keyword Value Series) ― 表示中のグループの {members.length} サンプルに、一覧の順で入ります</>, <>Create Keyword Value Series ― filled into the {members.length} samples of the group on display, in list order</>)}</div>
          <div className="kw-series-row">
            <input aria-label={lbl("連続入力するキーワード名")} placeholder={pick("キーワード名(例: TimePoint)", "Keyword name (e.g. TimePoint)")} value={ser.key} onChange={(e) => setSer({ ...ser, key: e.target.value })} />
            <input aria-label={lbl("値の一覧")} placeholder={pick("値をカンマ区切りで(例: WT, KO)。空欄なら数値", "Values separated by commas (e.g. WT, KO). Empty = numbers")} value={ser.list} onChange={(e) => setSer({ ...ser, list: e.target.value })} />
            {!ser.list.trim() && <>
              <label className="check"><span>{lbl("開始")}</span><input type="number" aria-label={lbl("開始値")} value={ser.start} onChange={(e) => setSer({ ...ser, start: e.target.valueAsNumber || 0 })} /></label>
              <label className="check"><span>{lbl("刻み")}</span><input type="number" aria-label={lbl("刻み")} value={ser.step} onChange={(e) => setSer({ ...ser, step: e.target.valueAsNumber || 0 })} /></label>
            </>}
            <label className="check" title={pick("同じ値を何サンプル続けて使うか", "How many consecutive samples get the same value")}><span>{lbl("同じ値を")}</span><input type="number" aria-label={lbl("同じ値を使う回数")} min={1} value={ser.repeat} onChange={(e) => setSer({ ...ser, repeat: e.target.valueAsNumber || 1 })} /><span>{lbl("回")}</span></label>
            <label className="check" title={pick("何サンプルごとに最初の値へ戻るか(0 = 戻らない)", "Every how many samples to start over from the first value (0 = never)")}><span>{lbl("最初に戻る")}</span><input type="number" aria-label={lbl("最初に戻る間隔")} min={0} value={ser.restart} onChange={(e) => setSer({ ...ser, restart: e.target.valueAsNumber || 0 })} /><span>{lbl("サンプルごと")}</span></label>
            <button type="submit" disabled={!ser.key.trim() || !members.length}>{lbl("入力")}</button>
          </div>
          <div className="muted kw-preview" aria-label={lbl("連続入力のプレビュー")}>{members.slice(0, 8).map((m, i) => `${m.name} → ${serVals[i]}`).join(" / ")}{members.length > 8 ? " / …" : ""}</div>
        </form>
        <form className="modal-foot" onSubmit={(e) => { e.preventDefault(); if (key.trim()) { void set(key.trim(), value); setKey(""); setValue(""); } }}>
          <input aria-label={lbl("追加するキーワード名")} placeholder={pick("キーワード名(例: Genotype)", "Keyword name (e.g. Genotype)")} value={key} onChange={(e) => setKey(e.target.value)} />
          <input aria-label={lbl("追加するキーワードの値")} placeholder={lbl("値")} value={value} onChange={(e) => setValue(e.target.value)} />
          <button type="submit" disabled={!key.trim()}>{lbl("追加")}</button>
          <button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button>
        </form>
      </div>
    </div>
  );
}
