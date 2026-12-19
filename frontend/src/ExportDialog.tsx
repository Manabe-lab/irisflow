import { useMemo, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import type { AppState, Sample } from "./types";
import { lbl, lblf, pick } from "./i18n";

/** FlowJo's "Export / Concatenate": write the same population of several samples to FCS or CSV files named from
 *  keywords, or merge them into new samples: all into one, every n samples, or the samples sharing a keyword value. */

const SAMPLE = "@sample", POP = "@pop";
const clean = (t: string) => t.replace(/[^\p{L}\p{N}+._ -]+/gu, "_").trim();

export function ExportDialog({ app, members, onState, onNotice, onClose }: {
  app: AppState; members: Sample[]; onState(s: AppState): void; onNotice(t: string): void; onClose(): void;
}) {
  const [picked, setPicked] = useState<Record<string, boolean>>(() => Object.fromEntries(members.map((s) => [s.id, true])));
  const chosen = members.filter((s) => picked[s.id]);
  const pops = chosen.length ? [...new Set(chosen[0].gates.map((g) => g.name))].filter((n) => chosen.every((s) => s.gates.some((g) => g.name === n))) : [];
  const [pop, setPop] = useState("");
  const usePop = pops.includes(pop) ? pop : "";
  const [what, setWhat] = useState<"fcs" | "csv" | "concat">("fcs");
  // the name of each file: a prefix, then the chosen parts joined by the separator
  const [prefix, setPrefix] = useState("");
  const [parts, setParts] = useState<string[]>([SAMPLE, POP]);
  const [sep, setSep] = useState("_");
  const [addPart, setAddPart] = useState("");
  const keys = useMemo(() => {
    const all = new Set<string>();
    for (const s of members) for (const k of Object.keys(s.keywords)) all.add(k);
    return [...all].sort();
  }, [members]);
  const varying = keys.filter((k) => new Set(members.map((s) => s.keywords[k] ?? "")).size > 1);
  const partLabel = (p: string) => (p === SAMPLE ? lbl("サンプル名") : p === POP ? lbl("集団名") : p);
  const nameOf = (s: Sample) => {
    const bits = parts.map((p) => (p === SAMPLE ? s.name.replace(/\.(fcs|csv)$/i, "") : p === POP ? usePop : s.keywords[p] ?? "")).filter(Boolean);
    return clean([prefix.trim(), ...bits].filter(Boolean).join(sep)) || "export";
  };
  // concatenation
  const [how, setHow] = useState<"all" | "n" | "key">("all");
  const [n, setN] = useState(2);
  const [key, setKey] = useState("");
  const useKey = varying.includes(key) ? key : varying[0] ?? "";
  const [maxN, setMaxN] = useState("");
  const [asParam, setAsParam] = useState<string[]>([]);
  const numeric = keys.filter((k) => chosen.length > 0 && chosen.every((s) => s.keywords[k] !== undefined && s.keywords[k].trim() !== "" && Number.isFinite(Number(s.keywords[k]))));
  const sets: { name: string; samples: Sample[] }[] = useMemo(() => {
    const base = clean([prefix.trim(), usePop].filter(Boolean).join(sep));
    const named = (tail: string) => clean([base, tail].filter(Boolean).join(sep)) || "concatenated";
    if (how === "n") {
      const out = [];
      for (let i = 0; i < chosen.length; i += Math.max(1, n)) out.push({ name: named(`concat${sep}${out.length + 1}`), samples: chosen.slice(i, i + Math.max(1, n)) });
      return out;
    }
    if (how === "key" && useKey) {
      const m = new Map<string, Sample[]>();
      for (const s of chosen) { const v = s.keywords[useKey] ?? ""; m.set(v, [...(m.get(v) ?? []), s]); }
      return [...m.entries()].map(([v, ss]) => ({ name: named(`${useKey}${sep}${v || "none"}`), samples: ss }));
    }
    return chosen.length ? [{ name: named("concatenated"), samples: chosen }] : [];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [how, n, useKey, picked, usePop, prefix, sep, members]);
  const [member, setMember] = useState(false);  // a 0 / 1 column for every population of the sample
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const gateOf = (s: Sample) => (usePop ? s.gates.find((g) => g.name === usePop)?.id ?? null : null);

  const run = async () => {
    setError(null);
    if (what !== "concat") {
      chosen.forEach((s, i) => window.setTimeout(() => {  // browsers drop downloads started at once
        const g = gateOf(s);
        const a = document.createElement("a");
        a.href = `/api/samples/${s.id}/export?format=${what}${g ? `&pop=${g}` : ""}&name=${encodeURIComponent(nameOf(s))}${member ? "&membership=true" : ""}`; a.download = ""; a.click();
      }, i * 400));
      onNotice(pick(`${chosen.length} 個のファイルを書き出します`, `Exporting ${chosen.length} files`));
      return;
    }
    setBusy(true);
    try {
      let last: AppState | null = null;
      for (const set of sets) {
        last = await json<AppState>("/api/derive/concatenate", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ items: set.samples.map((s) => ({ sample_id: s.id, gate_id: gateOf(s) })), name: set.name, max_per_sample: maxN.trim() ? Number(maxN) : null, seed: 0, keywords: asParam.filter((k) => numeric.includes(k)) }) });
      }
      if (last) onState({ samples: last.samples, transforms: last.transforms, synced: last.synced, groups: last.groups });
      onNotice(pick(`${sets.length} 個の連結サンプルを作りました(グループ「Concatenated」)。元のサンプルは変わりません`, `Created ${sets.length} concatenated samples (group "Concatenated"). The original samples are unchanged`));
      onClose();
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
    setBusy(false);
  };

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide export-dialog" role="dialog" aria-label={lbl("書き出しと連結")}>
        <div className="modal-head">{pick("書き出しと連結 (Export / Concatenate)", "Export / Concatenate")}</div>
        <div className="export-body">
          <div>
            <div className="label">{lbl("サンプル(表示中のグループ)")}
              <button type="button" className="plain" onClick={() => setPicked(Object.fromEntries(members.map((s) => [s.id, chosen.length !== members.length])))}>{chosen.length === members.length ? lbl("すべて外す") : lbl("すべて選ぶ")}</button>
            </div>
            <div className="wiz-samples">
              {members.map((s) => (
                <label key={s.id} className="check"><input type="checkbox" checked={!!picked[s.id]} onChange={(e) => setPicked({ ...picked, [s.id]: e.target.checked })} /><span>{s.name}</span></label>
              ))}
            </div>
          </div>
          <div className="export-opts">
            <label className="check"><span>{lbl("集団")}</span>
              <select aria-label={lbl("書き出す集団")} value={usePop} onChange={(e) => setPop(e.target.value)}>
                <option value="">{lbl("すべてのイベント")}</option>{pops.map((p) => <option key={p} value={p}>{p}</option>)}
              </select>
            </label>
            <div className="chips">
              <label className="check"><input type="radio" name="expwhat" checked={what === "fcs"} onChange={() => setWhat("fcs")} /><span>{lbl("FCS で書き出す")}</span></label>
              <label className="check"><input type="radio" name="expwhat" checked={what === "csv"} onChange={() => setWhat("csv")} /><span>{lbl("CSV で書き出す")}</span></label>
              <label className="check"><input type="radio" name="expwhat" checked={what === "concat"} onChange={() => setWhat("concat")} /><span>{lbl("連結する (Concatenate)")}</span></label>
            </div>
            <div className="label">{what === "concat" ? lbl("ファイル名の先頭") : pick("ファイル名(先頭の文字、続けて下の項目を区切り文字でつなぎます)", "File name (the prefix, then the items below joined by the separator)")}</div>
            <div className="chips">
              <input aria-label={lbl("ファイル名の先頭")} placeholder={lbl("先頭の文字(任意)")} value={prefix} onChange={(e) => setPrefix(e.target.value)} />
              <label className="check"><span>{lbl("区切り")}</span><input aria-label={lbl("区切り文字")} className="short" value={sep} onChange={(e) => setSep(e.target.value.slice(0, 3))} /></label>
            </div>
            {what !== "concat" && (
              <label className="check" title={pick("サンプルの集団ごとに 1 列を足します。その集団に入るイベントは 1、入らないイベントは 0 です。R や Python で集団を区別するのに使えます。列の名前は集団名で、同じ名前が 2 つあるときは親からの道筋になります。FCS では追加のパラメータになります", "Adds one column for every population of the sample: 1 for the events in the population, 0 for the others. Use it to tell the populations apart in R or Python. A column is named after its population, or by the path from the top when two populations share a name. In FCS files the columns become additional parameters")}>
                <input type="checkbox" checked={member} onChange={(e) => setMember(e.target.checked)} /><span>{lbl("各集団に入るかどうかの列(0 / 1)を足す")}</span></label>
            )}
            {what !== "concat" && <>
              <div className="chips">
                {parts.map((p, i) => (
                  <span key={`${p}${i}`} className="chip">{partLabel(p)}<button type="button" aria-label={pick(`${partLabel(p)} を名前から外す`, `Remove ${partLabel(p)} from the name`)} onClick={() => setParts(parts.filter((_, j) => j !== i))}>✕</button></span>
                ))}
                <select aria-label={lbl("名前に足す項目")} value={addPart} onChange={(e) => { if (e.target.value) setParts([...parts, e.target.value]); setAddPart(""); }}>
                  <option value="">{lbl("＋ 項目を足す…")}</option>
                  {[SAMPLE, POP, ...keys].filter((k) => !parts.includes(k)).map((k) => <option key={k} value={k}>{partLabel(k)}</option>)}
                </select>
              </div>
              <div className="muted export-preview" aria-label={lbl("ファイル名のプレビュー")}>{chosen.slice(0, 4).map((s) => `${nameOf(s)}.${what}`).join(" / ")}{chosen.length > 4 ? " / …" : ""}</div>
              {new Set(chosen.map(nameOf)).size < chosen.length && <div className="modal-error">{pick("同じ名前になるファイルがあります。サンプルごとに値が違う項目を足してください。", "Some files would get the same name. Add an item whose value differs between samples.")}</div>}
            </>}
            {what === "concat" && <>
              <div className="chips">
                <label className="check"><input type="radio" name="exphow" checked={how === "all"} onChange={() => setHow("all")} /><span>{lbl("全部を 1 つに")}</span></label>
                <label className="check"><input type="radio" name="exphow" checked={how === "n"} onChange={() => setHow("n")} /><span>{lbl("一覧の順に")}</span>
                  <input type="number" aria-label={lbl("まとめるサンプル数")} min={1} value={n} onChange={(e) => setN(Math.max(1, e.target.valueAsNumber || 1))} /><span>{lbl("サンプルごと")}</span></label>
                <label className="check"><input type="radio" name="exphow" checked={how === "key"} disabled={!varying.length} onChange={() => setHow("key")} /><span>{lbl("キーワードの値が同じものごと")}</span>
                  <select aria-label={lbl("連結を分けるキーワード")} value={useKey} disabled={!varying.length} onChange={(e) => setKey(e.target.value)}>{varying.map((k) => <option key={k} value={k}>{k}</option>)}</select></label>
              </div>
              <div className="chips">
                <label className="check" title={pick("各サンプルから無作為に、この数まで取り出します(空欄 = すべて)", "Takes up to this many events at random from each sample (empty = all)")}><span>{lbl("1 サンプルあたり最大")}</span><input aria-label={lbl("1 サンプルあたりの最大イベント数")} placeholder={lbl("すべて")} value={maxN} onChange={(e) => setMaxN(e.target.value.replace(/[^\d]/g, ""))} /><span>{lbl("イベント")}</span></label>
              </div>
              {numeric.length > 0 && (
                <div>
                  <div className="label">{pick("パラメータにするキーワード(数値のもの。SampleID は必ず入ります)", "Keywords to add as parameters (numeric ones; SampleID is always added)")}</div>
                  <div className="chips">
                    {numeric.map((k) => <label key={k} className="check"><input type="checkbox" checked={asParam.includes(k)} onChange={() => setAsParam(asParam.includes(k) ? asParam.filter((o) => o !== k) : [...asParam, k])} /><span>{k}</span></label>)}
                  </div>
                </div>
              )}
              <div className="muted export-preview" aria-label={lbl("連結のプレビュー")}>{sets.map((s) => pick(`${s.name}(${s.samples.length} サンプル)`, `${s.name} (${s.samples.length} samples)`)).join(" / ") || lbl("サンプルを選んでください")}</div>
              <Help>{pick(<>値は元のファイルのまま(補正前)で、補正行列を引き継ぎます。測定項目や補正行列が違うサンプルは連結できません。新しいサンプルは IrisFlow の derived フォルダに作られ、グループ「Concatenated」に入ります。連結すると「取り消す」の履歴は消えます。</>,
                <>The values are kept as in the original files (uncompensated) and the compensation matrix is carried over. Samples with different parameters or different compensation matrices cannot be concatenated. The new samples are created in the derived folder of IrisFlow and put in the group &quot;Concatenated&quot;. Concatenating clears the Undo history.</>)}</Help>
            </>}
            {error && <div className="modal-error">{error}</div>}
          </div>
        </div>
        <div className="modal-foot">
          <span className="note grow">{pick(`${app.samples.length} サンプル中 ${chosen.length} サンプルを選択`, `${chosen.length} of ${app.samples.length} samples selected`)}</span>
          <button type="button" onClick={onClose}>{lbl("閉じる")}</button>
          <button type="button" className="primary" disabled={busy || !chosen.length || (what === "concat" && !sets.length)} onClick={() => void run()}>{busy ? lbl("連結中…") : what === "concat" ? lblf("連結する({0} 個)", sets.length) : lblf("書き出す({0} 個)", chosen.length)}</button>
        </div>
      </div>
    </div>
  );
}
