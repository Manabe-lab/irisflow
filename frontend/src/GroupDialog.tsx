import { useMemo, useState } from "react";
import { api } from "./api";
import { ALL_SAMPLES } from "./types";
import type { AppState, Criterion } from "./types";
import { lbl, lblf, pick as tr } from "./i18n";  // `pick` is taken below by the sample selection

type SampleT = AppState["samples"][number];
const NAME = "name";  // the field of a condition on the sample name; any other field is a keyword

const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#B22222", "#2E8B57", "#8A9199"];

/** FlowJo's "Create Group" / "Modify Group": name, colour, synchronised, and the samples in the group.
 * A sample can be in several groups; "All Samples" always holds every sample and only its synchronisation can change. */
export function GroupDialog({ app, old, onState, onClose }: { app: AppState; old: string | null; onState(next: AppState, name: string | null): void; onClose(): void }) {
  const existing = app.groups.find((g) => g.name === old) ?? null;
  const fixed = old === ALL_SAMPLES;
  const [name, setName] = useState(old ?? "");
  const [color, setColor] = useState(existing?.color ?? COLORS[app.groups.length % COLORS.length]);
  const [synced, setSynced] = useState(old ? app.synced.includes(old) : false);
  const [picked, setPicked] = useState<Record<string, boolean>>(() => Object.fromEntries(app.samples.map((s) => [s.id, old ? s.groups.includes(old) : false])));
  const [error, setError] = useState<string | null>(null);
  const fail = (e: unknown) => setError(e instanceof Error ? e.message : String(e));
  const n = app.samples.filter((s) => picked[s.id]).length;
  // FlowJo's "Sample Inclusion Criteria": find the samples by name or by keywords (all conditions must hold), then tick
  // them. "Live": the conditions are kept with the group, and samples added later join it when they meet them.
  const [rows, setRows] = useState<Criterion[]>(() => (existing?.criteria?.length ? existing.criteria.map((c) => ({ ...c })) : [{ field: NAME, op: "has", value: "" }]));
  const [live, setLive] = useState(!!existing?.criteria?.length);
  const setRow = (i: number, c: Partial<Criterion>) => setRows((r) => r.map((o, k) => (k === i ? { ...o, ...c } : o)));
  const keys = useMemo(() => {
    const all = [...new Set(app.samples.flatMap((s) => Object.keys(s.keywords)))].sort((a, b) => a.localeCompare(b));
    const varies = (k: string) => new Set(app.samples.map((s) => s.keywords[k] ?? "")).size > 1;
    return { varying: all.filter(varies), same: all.filter((k) => !varies(k)) };
  }, [app.samples]);
  const valueOf = (s: SampleT, field: string) => (field === NAME ? s.name : s.keywords[field] ?? "");
  const used = rows.filter((c) => c.value.trim());
  const want = used.length > 0;
  const hit = (s: SampleT) => used.every((c) => {
    const v = valueOf(s, c.field).trim().toLowerCase(), w = c.value.trim().toLowerCase();
    return c.op === "has" ? v.includes(w) : c.op === "hasnt" ? !v.includes(w) : c.op === "eq" ? v === w : v !== w;
  });
  const matched = want ? app.samples.filter(hit) : [];
  const pick = (how: "set" | "add" | "keep" | "drop") => {
    if (!want) return;
    const m = new Set(matched.map((s) => s.id));
    setPicked((p) => Object.fromEntries(app.samples.map((s) => [s.id,
      how === "set" ? m.has(s.id) : how === "add" ? !!p[s.id] || m.has(s.id) : how === "keep" ? !!p[s.id] && m.has(s.id) : !!p[s.id] && !m.has(s.id)])));
  };
  const save = async () => {
    try {
      const next = await api.saveGroup(fixed ? { name: ALL_SAMPLES, old: ALL_SAMPLES, synced }
        : { name: name.trim(), old, color, synced, criteria: live ? used.map((c) => ({ ...c, value: c.value.trim() })) : [],
          // a live group also takes the samples that meet the conditions now, as it will for samples added later
          members: app.samples.filter((s) => picked[s.id] || (live && want && hit(s))).map((s) => s.id) });
      onState(next, fixed ? ALL_SAMPLES : name.trim());
      onClose();
    } catch (e) { fail(e); }
  };
  const remove = async () => {
    if (!old) return;
    try { onState(await api.deleteGroup(old), null); onClose(); } catch (e) { fail(e); }
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <form className="modal group-dialog" role="dialog" aria-label={old ? lbl("グループを変更") : lbl("グループ作成")} onSubmit={(e) => { e.preventDefault(); void save(); }}>
        <div className="modal-head">{old ? `${lbl("グループを変更")} · ${old}` : lbl("グループ作成")}</div>
        <div className="modal-note">{fixed
          ? tr("All Samples には全サンプルが常に入っています。変えられるのは同期だけです。", "All Samples always holds every sample. Only synchronisation can be changed.")
          : tr("1 つのサンプルを複数のグループに入れられます(FlowJo と同じ)。グループを削除しても、サンプルとゲートはワークスペースに残ります。",
            "A sample can be in several groups (as in FlowJo). Deleting a group keeps its samples and gates in the workspace.")}</div>
        {error && <div className="modal-error">{error}</div>}
        <div className="group-form">
          {!fixed && (
            <label className="field"><span>{lbl("名前")}</span>
              <input aria-label={lbl("グループ名")} autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder={tr("例: HFD、Stained、Day 7", "e.g. HFD, Stained, Day 7")} />
            </label>
          )}
          {!fixed && (
            <div className="field"><span>{lbl("色")}</span>
              <div className="swatches">
                {COLORS.map((c) => <button key={c} type="button" aria-label={`${lbl("色")} ${c}`} className={`swatch${c === color ? " on" : ""}`} style={{ background: c }} onClick={() => setColor(c)} />)}
              </div>
            </div>
          )}
          <label className="check" title={tr("入れると、グループのゲートを 1 サンプルで動かしたとき、このグループの全サンプルが同じに動きます。切(既定、FlowJo と同じ)では、動かしたサンプルだけが変わります", "When on, moving a group gate in one sample moves it the same way in every sample of this group. When off (default, as in FlowJo), only the sample you moved it in changes")}>
            <input type="checkbox" checked={synced} onChange={(e) => setSynced(e.target.checked)} /><span>{tr("同期(ゲートを描く・動かす・消すと、グループの全サンプルで同じになる。サンプルごとの違いは持てません)", "Synchronised (drawing, moving or deleting a gate applies to every sample of the group; gates cannot differ between samples)")}</span>
          </label>
          {!fixed && (
            <div className="field"><span>{lblf("入れるサンプル({0} / {1})", n, app.samples.length)}</span>
              <div className="chips">
                <button type="button" onClick={() => setPicked(Object.fromEntries(app.samples.map((s) => [s.id, true])))}>{lbl("すべて")}</button>
                <button type="button" onClick={() => setPicked({})}>{lbl("なし")}</button>
              </div>
              <div className="criteria-rows" role="group" aria-label={lbl("条件でサンプルを選ぶ")}>
                {rows.map((c, i) => (
                  <div className="criteria" key={i}>
                    <select aria-label={tr(`条件 ${i + 1} の項目`, `Field of condition ${i + 1}`)} value={c.field} onChange={(e) => setRow(i, { field: e.target.value })}>
                      <option value={NAME}>{lbl("サンプル名")}</option>
                      {keys.varying.length > 0 && <optgroup label={lbl("キーワード(サンプル間で値が違うもの)")}>{keys.varying.map((k) => <option key={k} value={k}>{k}</option>)}</optgroup>}
                      {keys.same.length > 0 && <optgroup label={lbl("キーワード(全サンプルで同じ値)")}>{keys.same.map((k) => <option key={k} value={k}>{k}</option>)}</optgroup>}
                      {c.field !== NAME && !keys.varying.includes(c.field) && !keys.same.includes(c.field) && <option value={c.field}>{c.field}</option>}
                    </select>
                    <select aria-label={tr(`条件 ${i + 1} の比べ方`, `Comparison of condition ${i + 1}`)} value={c.op} onChange={(e) => setRow(i, { op: e.target.value as Criterion["op"] })}>
                      <option value="has">{lbl("を含む")}</option>
                      <option value="hasnt">{lbl("を含まない")}</option>
                      <option value="eq">{lbl("と等しい")}</option>
                      <option value="ne">{lbl("と等しくない")}</option>
                    </select>
                    <input aria-label={tr(`条件 ${i + 1} の値`, `Value of condition ${i + 1}`)} list={`group-criteria-values-${i}`} value={c.value} placeholder={lbl("値(大文字と小文字は区別しません)")} onChange={(e) => setRow(i, { value: e.target.value })}
                      onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); pick("set"); } }} />
                    <datalist id={`group-criteria-values-${i}`}>
                      {[...new Set(app.samples.map((o) => valueOf(o, c.field)).filter(Boolean))].sort((a, b) => a.localeCompare(b, undefined, { numeric: true })).slice(0, 200).map((v) => <option key={v} value={v} />)}
                    </datalist>
                    {rows.length > 1 && <button type="button" className="mini" aria-label={tr(`条件 ${i + 1} を消す`, `Remove condition ${i + 1}`)} title={lbl("この条件を消す")} onClick={() => setRows((r) => r.filter((_, k) => k !== i))}>×</button>}
                  </div>
                ))}
                <div className="criteria">
                  <button type="button" className="mini" title={tr("条件を増やします。すべての条件に合うサンプルが一致します(かつ)", "Adds a condition. A sample matches when it meets all conditions (AND)")} onClick={() => setRows((r) => [...r, { field: NAME, op: "has", value: "" }])}>{lbl("＋ 条件を増やす")}</button>
                  <span className="muted num grow" aria-live="polite">{want ? tr(`一致 ${matched.length} / ${app.samples.length}`, `Matching ${matched.length} / ${app.samples.length}`) : ""}</span>
                </div>
              </div>
              <div className="chips">
                <button type="button" disabled={!want} title={tr("条件に合うサンプルだけにチェックを付け、ほかは外します", "Ticks only the matching samples and unticks the others")} onClick={() => pick("set")}>{lbl("一致を選ぶ")}</button>
                <button type="button" disabled={!want} title={tr("今のチェックに、条件に合うサンプルを加えます(または)", "Adds the matching samples to the current ticks (OR)")} onClick={() => pick("add")}>{lbl("追加")}</button>
                <button type="button" disabled={!want} title={tr("今チェックのあるサンプルのうち、条件に合うものだけを残します(かつ)", "Of the ticked samples, keeps only the matching ones (AND)")} onClick={() => pick("keep")}>{lbl("絞り込む")}</button>
                <button type="button" disabled={!want} title={tr("条件に合うサンプルのチェックを外します", "Unticks the matching samples")} onClick={() => pick("drop")}>{lbl("外す")}</button>
              </div>
              <label className="check" title={tr("FlowJo の Live group。条件はグループに保存されます。条件に合わなくなったサンプルが自動で外れることはありません", "FlowJo's Live group. The conditions are saved with the group. Samples that no longer meet them are not removed automatically")}>
                <input type="checkbox" aria-label={lbl("ライブグループ")} checked={live} onChange={(e) => setLive(e.target.checked)} />
                <span>{tr("ライブ(あとからワークスペースに追加したサンプルも、上の条件すべてに合えば自動でこのグループに入れる)", "Live (samples added to the workspace later also join this group automatically when they meet all the conditions above)")}</span>
              </label>
              {live && !want && <div className="modal-error">{tr("ライブにするには、条件の値を 1 つ以上入力してください。", "To make the group live, enter a value in at least one condition.")}</div>}
              <div className="member-list">
                {app.samples.map((s) => (
                  <label key={s.id} className={`check${want && matched.includes(s) ? " hit" : ""}`}>
                    <input type="checkbox" checked={!!picked[s.id]} onChange={(e) => setPicked((p) => ({ ...p, [s.id]: e.target.checked }))} />
                    <span>{s.name}</span>{s.groups.length > 0 && <span className="muted">{s.groups.join(", ")}</span>}
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>
        <div className="modal-foot">
          {old && !fixed && <button type="button" className="danger" onClick={() => void remove()}>{lbl("グループを削除")}</button>}
          <button type="button" onClick={onClose}>{lbl("キャンセル")}</button>
          <button type="submit" className="primary" disabled={!fixed && (!name.trim() || (live && !want))}>{old ? lbl("保存") : lbl("作成")}</button>
        </div>
      </form>
    </div>
  );
}
