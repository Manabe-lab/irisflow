import { useMemo, useState } from "react";
import { pick } from "./i18n";

export interface CountCheck { checked: number; equal: number; differ: { sample: string; gate: string; flowjo: number; here: number }[] }
interface Props { counts: CountCheck; source?: string; onClose(): void }
type Key = "sample" | "gate" | "flowjo" | "here" | "diff" | "rel";

/** Relative difference in percent of the count the other program stored; null when that count is 0. */
export const relDiff = (flowjo: number, here: number) => (flowjo > 0 ? (100 * (here - flowjo)) / flowjo : null);

// Every imported gate whose event count differs from the one the workspace file stored (FlowJo 11, FACSDiva)
export function CountDiffDialog({ counts, source, onClose }: Props) {
  const app = source === "diva" ? "FACSDiva" : "FlowJo";
  const [sort, setSort] = useState<{ key: Key; up: boolean }>({ key: "diff", up: false });
  const rows = useMemo(() => {
    const all = counts.differ.map((d, i) => ({ ...d, i, diff: d.here - d.flowjo, rel: relDiff(d.flowjo, d.here) }));
    const value = (r: (typeof all)[number]): string | number => sort.key === "diff" ? Math.abs(r.diff) : sort.key === "rel" ? (r.rel == null ? Infinity : Math.abs(r.rel)) : r[sort.key];
    return all.sort((a, b) => {
      const x = value(a), y = value(b);
      const c = typeof x === "string" ? x.localeCompare(String(y)) : x - (y as number);
      return (sort.up ? c : -c) || a.i - b.i;  // ties keep the order of the comparison (largest difference first: the gate the notice names)
    });
  }, [counts, sort]);
  const signed = (n: number) => (n > 0 ? "+" : n < 0 ? "−" : "") + Math.abs(n).toLocaleString();
  const pct = (r: number | null) => (r == null ? "—" : (r > 0 ? "+" : r < 0 ? "−" : "") + Math.abs(r).toFixed(Math.abs(r) < 0.001 ? 5 : Math.abs(r) < 0.1 ? 3 : 2) + "%");
  const cols: [Key, string, boolean][] = [["sample", pick("検体", "Sample"), false], ["gate", pick("ゲート", "Gate"), false], ["flowjo", app, true],
    ["here", "IrisFlow", true], ["diff", pick("件数差", "Difference"), true], ["rel", pick("相対差", "Relative"), true]];
  const csv = () => {
    const q = (s: string) => `"${s.replace(/"/g, '""')}"`;
    const text = [["sample", "gate", app, "IrisFlow", "difference", "relative_percent"].join(","),
      ...rows.map((r) => [q(r.sample), q(r.gate), r.flowjo, r.here, r.diff, r.rel == null ? "" : r.rel.toFixed(4)].join(","))].join("\n");
    const url = URL.createObjectURL(new Blob(["﻿" + text + "\n"], { type: "text/csv" }));
    const a = document.createElement("a"); a.href = url; a.download = "count_differences.csv"; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  };
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide count-diff" role="dialog" aria-label={pick("件数に差のあるゲート", "Gates whose counts differ")}>
        <div className="modal-head">{pick(`件数に差のあるゲート(${rows.length} 個)`, `Gates whose counts differ (${rows.length})`)}</div>
        <div className="modal-note">{pick(`${app} がファイルに保存していた件数と、取り込んだゲートの IrisFlow での件数を照合しました。${counts.checked} 個中 ${counts.equal} 個が一致、${rows.length} 個に差があります。件数差 = IrisFlow − ${app}、相対差 = 件数差 ÷ ${app} の件数。親のゲートに差があると、その下のゲートにも差が出ます。見出しを押すと並べ替えられます。`,
          `The counts ${app} stored in the file were compared with the counts of the imported gates in IrisFlow. ${counts.equal} of ${counts.checked} match and ${rows.length} differ. Difference = IrisFlow − ${app}; relative = difference ÷ the ${app} count. A difference in a parent gate carries over to the gates under it. Click a heading to sort.`)}</div>
        <div className="table-wrap">
          <table className="grid-table count-diff-table">
            <thead><tr>{cols.map(([k, label, num]) => (
              <th key={k} className={num ? "num" : ""} aria-sort={sort.key === k ? (sort.up ? "ascending" : "descending") : "none"}>
                <button type="button" className="th-sort" onClick={() => setSort((s) => ({ key: k, up: s.key === k ? !s.up : !num }))}>{label}{sort.key === k ? (sort.up ? " ▲" : " ▼") : ""}</button>
              </th>))}</tr></thead>
            <tbody>{rows.map((r, i) => (
              <tr key={i}><td>{r.sample}</td><td>{r.gate}</td><td className="num">{r.flowjo.toLocaleString()}</td><td className="num">{r.here.toLocaleString()}</td>
                <td className="num">{signed(r.diff)}</td><td className="num">{pct(r.rel)}</td></tr>))}</tbody>
          </table>
        </div>
        <div className="modal-foot">
          <button type="button" onClick={csv}>{pick("CSV で保存", "Save as CSV")}</button>
          <span className="grow" />
          <button type="button" className="primary" onClick={onClose}>{pick("閉じる", "Close")}</button>
        </div>
      </div>
    </div>
  );
}
