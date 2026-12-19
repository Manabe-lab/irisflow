import { useEffect, useMemo, useRef, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import { CHANNEL_STATS, FREE_STATS, isFreeStat } from "./StatDialog";
import type { AppState, Sample } from "./types";
import { lbl, pick } from "./i18n";

/** Plate view of the samples (FlowJo's Plate Editor): each sample sits in the well its well keyword names. Wells are
 *  selected and given keyword values (also a dilution series), and a statistic can be shown as a heat map of the plate. */

const rowName = (r: number) => String.fromCharCode(65 + r);
const COLORS = ["#0072B2", "#D55E00", "#009E73", "#CC79A7", "#E69F00", "#56B4E9", "#5B4B8A", "#8A9199", "#F0E442", "#1F2328"];
/** "A1", "A01", "a 1", "H12" -> [row, column] (0-based); null when the text is not a well. */
export const parseWell = (t: string | undefined): [number, number] | null => {
  const m = /^\s*([A-Pa-p])\s*0*(\d{1,2})\s*$/.exec(t ?? "");
  if (!m) return null;
  const c = Number(m[2]);
  return c >= 1 && c <= 24 ? [m[1].toUpperCase().charCodeAt(0) - 65, c - 1] : null;
};
const fmt = (v: number) => (Number.isInteger(v) ? v.toLocaleString("en-US") : Math.abs(v) >= 1000 ? Math.round(v).toLocaleString("en-US") : Math.abs(v) >= 10 ? v.toFixed(1) : v.toPrecision(3));
const post = <T,>(url: string, data: unknown) => json<T>(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(data) });

export function PlateDialog({ app, members, onState, onNotice, onClose }: {
  app: AppState; members: Sample[]; onState(s: AppState): void; onNotice(t: string): void; onClose(): void;
}) {
  // the keyword that holds the well: the one that names a well for the most samples
  const wellKeys = useMemo(() => {
    const n = new Map<string, number>();
    for (const s of members) for (const [k, v] of Object.entries(s.keywords)) if (parseWell(v)) n.set(k, (n.get(k) ?? 0) + 1);
    return [...n.entries()].sort((a, b) => b[1] - a[1]).map(([k]) => k);
  }, [members]);
  const [wellKey, setWellKey] = useState("");
  const wk = wellKeys.includes(wellKey) ? wellKey : wellKeys[0] ?? "";
  const placed = useMemo(() => {
    const m = new Map<string, Sample[]>();
    for (const s of members) { const w = parseWell(s.keywords[wk]); if (w) m.set(`${w[0]}:${w[1]}`, [...(m.get(`${w[0]}:${w[1]}`) ?? []), s]); }
    return m;
  }, [members, wk]);
  const big = [...placed.keys()].some((k) => { const [r, c] = k.split(":").map(Number); return r > 7 || c > 11; });
  const R = big ? 16 : 8, C = big ? 24 : 12;
  const [sel, setSel] = useState<string[]>([]);
  const [tab, setTab] = useState<"keyword" | "stat">("keyword");
  const [error, setError] = useState<string | null>(null);
  const drag = useRef<{ r: number; c: number; base: string[] } | null>(null);
  const cells = (r0: number, c0: number, r1: number, c1: number) => {
    const out = [];
    for (let r = Math.min(r0, r1); r <= Math.max(r0, r1); r++) for (let c = Math.min(c0, c1); c <= Math.max(c0, c1); c++) out.push(`${r}:${c}`);
    return out;
  };
  useEffect(() => { const up = () => { drag.current = null; }; window.addEventListener("pointerup", up); return () => window.removeEventListener("pointerup", up); }, []);
  // samples of the selected wells, row by row
  const chosen = [...sel].sort((a, b) => { const [ar, ac] = a.split(":").map(Number), [br, bc] = b.split(":").map(Number); return ar - br || ac - bc; }).flatMap((k) => placed.get(k) ?? []);

  // ---- keywords ----
  const keys = useMemo(() => { const all = new Set<string>(); for (const s of members) for (const k of Object.keys(s.keywords)) all.add(k); return [...all].sort(); }, [members]);
  const [key, setKey] = useState("");
  const [value, setValue] = useState("");
  const [dil, setDil] = useState({ start: 100, factor: 2 });
  const shownKey = key.trim();
  const valueColor = useMemo(() => {
    const vals = [...new Set(members.map((s) => s.keywords[shownKey]).filter((v): v is string => !!v))].sort();
    return new Map(vals.map((v, i) => [v, COLORS[i % COLORS.length]]));
  }, [members, shownKey]);
  const bulk = async (values: Record<string, string>, text: string) => {
    try {
      const r = await post<AppState>("/api/keywords/bulk", { key: shownKey, values });
      onState({ samples: r.samples, transforms: r.transforms, synced: r.synced, groups: r.groups }); onNotice(text); setError(null);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };
  const dilution = () => Object.fromEntries(chosen.map((s, i) => { const v = dil.start / dil.factor ** i; return [s.id, String(Number(v.toPrecision(6)))]; }));
  const saveCsv = () => {
    const ks = keys.filter((k) => members.some((s) => s.user_keywords.includes(k)));
    const esc = (t: string) => (/[",\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t);
    const lines = [["Well", ...ks].map(esc).join(","), ...members.filter((s) => parseWell(s.keywords[wk])).map((s) => [s.keywords[wk], ...ks.map((k) => s.keywords[k] ?? "")].map(esc).join(","))];
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob(["﻿" + lines.join("\n") + "\n"], { type: "text/csv" })); a.download = "plate_keywords.csv"; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  };
  const loadCsv = async (file: File) => {
    const rows = (await file.text()).replace(/^﻿/, "").split(/\r?\n/).filter((l) => l.trim()).map((l) => l.match(/("([^"]|"")*"|[^,]*)(,|$)/g)?.map((c) => c.replace(/,$/, "").replace(/^"|"$/g, "").replace(/""/g, '"')) ?? []);
    const head = rows[0] ?? [];
    if (head.length < 2 || !/^well$/i.test(head[0].trim())) { setError(pick("1 列目が Well、2 列目以降がキーワードの CSV を選んでください", "Choose a CSV whose first column is Well and whose further columns are keywords")); return; }
    try {
      let last: AppState | null = null, n = 0;
      for (let j = 1; j < head.length; j++) {
        const values: Record<string, string> = {};
        for (const r of rows.slice(1)) { const w = parseWell(r[0]); for (const s of w ? placed.get(`${w[0]}:${w[1]}`) ?? [] : []) values[s.id] = r[j] ?? ""; }
        if (head[j].trim() && Object.keys(values).length) { last = await post<AppState>("/api/keywords/bulk", { key: head[j].trim(), values }); n++; }
      }
      if (last) onState({ samples: last.samples, transforms: last.transforms, synced: last.synced, groups: last.groups });
      onNotice(pick(`CSV から ${n} 個のキーワードを取り込みました`, `Imported ${n} keyword(s) from the CSV`)); setError(null);
    } catch (e) { setError(e instanceof Error ? e.message : String(e)); }
  };

  // ---- statistic heat map ----
  const pops = useMemo(() => {
    const seen = new Map<string, string>();
    for (const s of members) for (const g of s.gates) if (!seen.has(g.lineage_id)) seen.set(g.lineage_id, g.name);
    return [...seen.entries()];
  }, [members]);
  const chans = useMemo(() => {
    const seen = new Map<string, string>();
    for (const s of members) for (const c of s.channels) if ((c.kind === "fluoro" || c.kind === "fluoro_ols") && !seen.has(c.name)) seen.set(c.name, c.label);
    return [...seen.entries()];
  }, [members]);
  const [lin, setLin] = useState("");
  const [stat, setStat] = useState("freq_parent");
  const [chan, setChan] = useState("");
  const [vals, setVals] = useState<Record<string, number | null>>({});
  const useLin = pops.some(([l]) => l === lin) ? lin : "";
  const useStat = !useLin && stat.startsWith("freq_") ? "count" : stat;
  const useChan = chans.some(([c]) => c === chan) ? chan : chans[0]?.[0] ?? "";
  useEffect(() => {
    if (tab !== "stat" || useStat === "freq_of") return;
    let stale = false;
    post<{ values: Record<string, number | null> }>("/api/plate/values", { lineage: useLin || null, stat: useStat, channel: isFreeStat(useStat) ? "" : useChan, samples: members.map((s) => s.id) })
      .then((r) => { if (!stale) { setVals(r.values); setError(null); } }).catch((e) => { if (!stale) setError(e instanceof Error ? e.message : String(e)); });
    return () => { stale = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tab, useLin, useStat, useChan, app]);
  const nums = Object.values(vals).filter((v): v is number => typeof v === "number");
  const lo = Math.min(...nums), hi = Math.max(...nums);
  const heat = (v: number) => `rgba(15, 118, 110, ${(0.1 + 0.8 * (hi > lo ? (v - lo) / (hi - lo) : 0.5)).toFixed(3)})`;

  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide plate-dialog" role="dialog" aria-label={lbl("プレート")}>
        <div className="modal-head">{pick("プレート (Plate Editor)", "Plate Editor")}</div>
        <div className="plate-body">
          <div className="chips">
            <label className="check"><span>{lbl("ウェルを表すキーワード")}</span>
              <select aria-label={lbl("ウェルを表すキーワード")} value={wk} onChange={(e) => { setWellKey(e.target.value); setSel([]); }}>
                {!wellKeys.length && <option value="">{lbl("(ありません)")}</option>}
                {wellKeys.map((k) => <option key={k} value={k}>{k}</option>)}
              </select>
            </label>
            <span className="muted">{pick(`${placed.size} ウェルに ${[...placed.values()].reduce((a, v) => a + v.length, 0)} サンプル(表示中のグループ ${members.length} サンプル中)`, `${[...placed.values()].reduce((a, v) => a + v.length, 0)} samples in ${placed.size} wells (of ${members.length} samples in the group shown)`)}</span>
            <span className="grow" />
            <label className="check"><input type="radio" name="platetab" checked={tab === "keyword"} onChange={() => setTab("keyword")} /><span>{lbl("キーワードを付ける")}</span></label>
            <label className="check"><input type="radio" name="platetab" checked={tab === "stat"} onChange={() => setTab("stat")} /><span>{lbl("統計量のヒートマップ")}</span></label>
          </div>
          {!wellKeys.length && <div className="modal-error">{pick("A1 や H12 のようなウェルを値に持つキーワードがありません。プレートリーダーで取ったデータ(WELL ID など)が対象です。キーワードの連続入力でウェルを入れることもできます。", "No keyword has a well such as A1 or H12 as its value. This is for data acquired with a plate reader (WELL ID and the like). Wells can also be entered with the keyword series.")}</div>}
          <div className={`plate-grid${big ? " big" : ""}`} style={{ gridTemplateColumns: `22px repeat(${C}, minmax(0, 1fr))` }} role="grid" aria-label={lbl("プレート")}>
            <span />
            {Array.from({ length: C }, (_, c) => <button key={c} type="button" className="plate-head" aria-label={pick(`列 ${c + 1} を選ぶ`, `Select column ${c + 1}`)} onClick={() => setSel(cells(0, c, R - 1, c))}>{c + 1}</button>)}
            {Array.from({ length: R }, (_, r) => [
              <button key={`h${r}`} type="button" className="plate-head" aria-label={pick(`行 ${rowName(r)} を選ぶ`, `Select row ${rowName(r)}`)} onClick={() => setSel(cells(r, 0, r, C - 1))}>{rowName(r)}</button>,
              ...Array.from({ length: C }, (_, c) => {
                const k = `${r}:${c}`, ss = placed.get(k) ?? [], s = ss[0];
                const kv = s && shownKey ? s.keywords[shownKey] : undefined;
                const sv = s ? vals[s.id] : undefined;
                const bg = !s ? undefined : tab === "stat" ? (typeof sv === "number" ? heat(sv) : undefined) : kv ? valueColor.get(kv) : undefined;
                return (
                  <div key={k} role="gridcell" aria-label={pick(`ウェル ${rowName(r)}${c + 1}`, `Well ${rowName(r)}${c + 1}`)} aria-selected={sel.includes(k)}
                    className={`well${s ? " has" : ""}${sel.includes(k) ? " sel" : ""}`} style={bg ? { background: bg, color: tab === "keyword" ? "#fff" : undefined } : undefined}
                    title={s ? `${rowName(r)}${c + 1}: ${ss.map((o) => o.name).join(", ")}${tab === "stat" ? (typeof sv === "number" ? `\n${fmt(sv)}` : "") : kv ? `\n${shownKey}: ${kv}` : ""}` : pick(`${rowName(r)}${c + 1}(サンプルなし)`, `${rowName(r)}${c + 1} (no sample)`)}
                    onPointerDown={(e) => { e.preventDefault(); const base = e.ctrlKey || e.metaKey || e.shiftKey ? sel : []; drag.current = { r, c, base }; setSel([...new Set([...base, k])]); }}
                    onPointerEnter={() => { const d = drag.current; if (d) setSel([...new Set([...d.base, ...cells(d.r, d.c, r, c)])]); }}>
                    {s && (tab === "stat" ? (typeof sv === "number" ? fmt(sv) : "–") : kv ?? "")}
                  </div>
                );
              }),
            ])}
          </div>
          {tab === "keyword" ? (
            <div className="plate-tools">
              <div className="chips">
                <input aria-label={lbl("プレートのキーワード名")} list="plate-keys" placeholder={lbl("キーワード名(例: Dose)")} value={key} onChange={(e) => setKey(e.target.value)} />
                <datalist id="plate-keys">{keys.map((k) => <option key={k} value={k} />)}</datalist>
                <input aria-label={lbl("プレートのキーワードの値")} placeholder={lbl("値")} value={value} onChange={(e) => setValue(e.target.value)} />
                <button type="button" disabled={!shownKey || !chosen.length} onClick={() => void bulk(Object.fromEntries(chosen.map((s) => [s.id, value])), pick(`${shownKey} = ${value} を ${chosen.length} サンプルに入力しました`, `Set ${shownKey} = ${value} for ${chosen.length} samples`))}>{pick(`選んだウェルに入力(${chosen.length} サンプル)`, `Enter in the selected wells (${chosen.length} samples)`)}</button>
              </div>
              <div className="chips">
                <span className="label">{lbl("希釈系列")}</span>
                <label className="check"><span>{lbl("最初の値")}</span><input type="number" aria-label={lbl("希釈系列の最初の値")} value={dil.start} onChange={(e) => setDil({ ...dil, start: e.target.valueAsNumber || 0 })} /></label>
                <label className="check"><span>{lbl("1 ウェルごとに 1 /")}</span><input type="number" aria-label={lbl("希釈倍率")} min={1} step="any" value={dil.factor} onChange={(e) => setDil({ ...dil, factor: e.target.valueAsNumber || 1 })} /></label>
                <button type="button" disabled={!shownKey || chosen.length < 2 || dil.factor <= 0} title={pick("選んだウェルに、行の順(左から右、上から下)で入れます", "Fills the selected wells in row order (left to right, top to bottom)")}
                  onClick={() => void bulk(dilution(), pick(`${shownKey} に希釈系列を ${chosen.length} サンプル分入力しました`, `Entered a dilution series in ${shownKey} for ${chosen.length} samples`))}>{lbl("選んだウェルに系列を入力")}</button>
                {shownKey && chosen.length >= 2 && <span className="muted">{Object.values(dilution()).slice(0, 6).join(" → ")}{chosen.length > 6 ? " → …" : ""}</span>}
              </div>
              <div className="chips">
                <button type="button" disabled={!placed.size} title={pick("ウェルと、ワークスペースで入力したキーワードの表を CSV で保存します", "Saves a table of the wells and the keywords entered in the workspace as CSV")} onClick={saveCsv}>{lbl("CSV に保存")}</button>
                <label className="btn-file"><input type="file" accept=".csv,text/csv" aria-label={lbl("プレートの CSV を読み込む")} onChange={(e) => { const f = e.target.files?.[0]; if (f) void loadCsv(f); e.target.value = ""; }} /><span>{lbl("CSV から読み込む")}</span></label>
              </div>
              <Help>{pick("ウェルをクリックまたはドラッグで選びます(Ctrl / Shift で追加、行や列の見出しで 1 行・1 列)。キーワード名を入れると、その値でウェルが色分けされます。入力はワークスペースに記録され、FCS は書き換えません。「取り消す」で戻せます。", "Select wells by clicking or dragging (Ctrl / Shift adds to the selection; a row or column heading selects that whole row or column). Enter a keyword name to colour the wells by its values. What you enter is recorded in the workspace; the FCS files are not rewritten. \"Undo\" reverts it.")}</Help>
            </div>
          ) : (
            <div className="plate-tools">
              <div className="chips">
                <label className="check"><span>{lbl("集団")}</span>
                  <select aria-label={lbl("プレートの集団")} value={useLin} onChange={(e) => setLin(e.target.value)}>
                    <option value="">{lbl("すべてのイベント")}</option>{pops.map(([l, n]) => <option key={l} value={l}>{n}</option>)}
                  </select>
                </label>
                <label className="check"><span>{lbl("統計量")}</span>
                  <select aria-label={lbl("プレートの統計量")} value={useStat} onChange={(e) => setStat(e.target.value)}>
                    {(useLin ? FREE_STATS.filter(([k]) => k !== "freq_of") : [FREE_STATS[0]]).concat(CHANNEL_STATS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
                  </select>
                </label>
                {!isFreeStat(useStat) && (
                  <select aria-label={lbl("プレートのパラメータ")} value={useChan} onChange={(e) => setChan(e.target.value)}>
                    {chans.map(([n, label]) => <option key={n} value={n}>{label ? `${label} : ${n}` : n}</option>)}
                  </select>
                )}
                {nums.length > 0 && <span className="muted">{pick(`最小 ${fmt(lo)} 〜 最大 ${fmt(hi)}(色は最小から最大へ濃くなります)`, `Min ${fmt(lo)} – max ${fmt(hi)} (the colour darkens from minimum to maximum)`)}</span>}
              </div>
            </div>
          )}
          {error && <div className="modal-error">{error}</div>}
        </div>
        <div className="modal-foot"><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
