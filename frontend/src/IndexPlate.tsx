import { useEffect, useState } from "react";
import { Help } from "./Help";
import { json } from "./api";
import type { Sample } from "./types";
import { lbl, pick } from "./i18n";

/** Plate view of an index sort (BD FACSDiva): one square per well, coloured by a parameter. */

interface Well { row: number; column: number; n: number; n_in: number; value: number | null; display: number | null }
interface Plate { rows: number; columns: number; wells: Well[]; channel: string | null; n_events: number }
const fmt = (v: number) => (Math.abs(v) >= 100 ? Math.round(v).toLocaleString() : v.toFixed(1));
const rowName = (r: number) => (r <= 26 ? String.fromCharCode(64 + r) : `A${String.fromCharCode(64 + r - 26)}`);

export function IndexPlate({ sample, popId, onClose }: { sample: Sample; popId: string | null; onClose(): void }) {
  const params = sample.channels.filter((c) => !["pulse", "time"].includes(c.kind) && !c.name.startsWith("Index ")).map((c) => c);
  const [channel, setChannel] = useState(params.find((c) => c.kind === "fluoro")?.name ?? params[0]?.name ?? "");
  const [plate, setPlate] = useState<Plate | null>(null);
  const [error, setError] = useState<string | null>(null);
  const pop = sample.gates.find((g) => g.id === popId) ?? null;
  useEffect(() => {
    let stale = false;
    json<Plate>(`/api/samples/${sample.id}/index-plate?channel=${encodeURIComponent(channel)}${popId ? `&pop=${popId}` : ""}`)
      .then((p) => { if (!stale) { setPlate(p); setError(null); } }).catch((e) => { if (!stale) { setPlate(null); setError(e instanceof Error ? e.message : String(e)); } });
    return () => { stale = true; };
  }, [sample.id, channel, popId]);
  const cell = plate ? Math.max(14, Math.min(44, Math.floor(980 / (plate.columns + 1)))) : 30;
  const at = new Map((plate?.wells ?? []).map((w) => [`${w.row},${w.column}`, w]));
  const lo = Math.min(...(plate?.wells ?? []).map((w) => w.display ?? 0)), hi = Math.max(...(plate?.wells ?? []).map((w) => w.display ?? 1));
  const shade = (w: Well) => { const t = hi > lo && w.display != null ? (w.display - lo) / (hi - lo) : 0.5; return `rgb(${Math.round(232 - 203 * t)},${Math.round(238 - 179 * t)},${Math.round(246 - 50 * t)})`; };
  const multi = plate?.wells.filter((w) => w.n > 1).length ?? 0;
  return (
    <div className="modal-back" onMouseDown={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal wide" role="dialog" aria-label={lbl("インデックスソートのプレート")}>
        <div className="modal-head">{lbl("インデックスソートのプレート")}: {sample.name}</div>
        <div className="unmix-body">
          <Help>{pick(<>インデックスソートで記録されたファイルでは、各イベントがどのウェルに入ったかが分かります(FCS のキーワード INDEX SORTING LOCATIONS。i 番目の位置が i 番目のイベントに対応します)。四角 1 つが 1 ウェルで、選んだ項目の値(複数イベントのウェルは中央値)で色を付けます。色は軸と同じ尺度で、このプレートの最小から最大までを薄い色から濃い色に割り当てます。赤い枠は 2 イベント以上入ったウェル、灰色は記録の無いウェルです。集団を選んで開くと、その集団に入らないイベントだけのウェルは斜線になります。ウェルの位置は「Index Row」「Index Column」という項目としても使えるので、軸に選んでゲートを描いたり、CSV に書き出したりできます。</>,
            <>In a file recorded with index sorting, the well each event went into is known (FCS keyword INDEX SORTING LOCATIONS; the i-th location belongs to the i-th event). Each square is one well, coloured by the value of the chosen parameter (the median for wells with several events). The colour uses the same scale as the axis and runs from light to dark over the minimum to maximum of this plate. A red border marks a well with 2 or more events; grey marks a well with no record. When the plate is opened with a population selected, wells holding only events outside that population are crossed out. The well position is also available as the parameters &quot;Index Row&quot; and &quot;Index Column&quot;, so it can be chosen for an axis to draw gates on, or exported to CSV.</>)}</Help>
          {error && <div className="modal-error">{error}</div>}
          <div className="unmix-row">
            <label className="check"><span>{lbl("色を付ける項目")}</span>
              <select aria-label={lbl("プレートに色を付ける項目")} value={channel} onChange={(e) => setChannel(e.target.value)}>
                {params.map((c) => <option key={c.name} value={c.name}>{c.label ? `${c.label} : ${c.name}` : c.name}</option>)}
              </select>
            </label>
            {plate && <span className="note">{pick(<>{plate.rows} × {plate.columns} ウェル、記録のあるウェル {plate.wells.length}、イベント {plate.n_events.toLocaleString()}{multi ? `、2 イベント以上のウェル ${multi}` : ""}{pop ? `、集団「${pop.name}」に入るウェル ${plate.wells.filter((w) => w.n_in > 0).length}` : ""}</>,
              <>{plate.rows} × {plate.columns} wells, wells with records {plate.wells.length}, events {plate.n_events.toLocaleString()}{multi ? `, wells with 2 or more events ${multi}` : ""}{pop ? `, wells in population "${pop.name}" ${plate.wells.filter((w) => w.n_in > 0).length}` : ""}</>)}</span>}
          </div>
          {plate && (
            <svg className="index-plate" viewBox={`0 0 ${(plate.columns + 1) * cell + 4} ${(plate.rows + 1) * cell + 4}`} style={{ width: (plate.columns + 1) * cell + 4 }} role="img" aria-label={lbl("プレート")}>
              {Array.from({ length: plate.columns }, (_, c) => <text key={`c${c}`} x={(c + 1.5) * cell} y={cell * 0.7} textAnchor="middle" fontSize={Math.min(11, cell * 0.5)} fill="#5B6570">{c + 1}</text>)}
              {Array.from({ length: plate.rows }, (_, r) => <text key={`r${r}`} x={cell * 0.5} y={(r + 1.65) * cell} textAnchor="middle" fontSize={Math.min(11, cell * 0.5)} fill="#5B6570">{rowName(r + 1)}</text>)}
              {Array.from({ length: plate.rows }, (_, r) => Array.from({ length: plate.columns }, (_, c) => {
                const w = at.get(`${r + 1},${c + 1}`);
                const x = (c + 1) * cell + 1, y = (r + 1) * cell + 1, s = cell - 2;
                if (!w) return <rect key={`${r},${c}`} x={x} y={y} width={s} height={s} rx={3} fill="#F1F3F5" stroke="#E3E6EA" />;
                return (
                  <g key={`${r},${c}`}>
                    <rect x={x} y={y} width={s} height={s} rx={3} fill={shade(w)} stroke={w.n > 1 ? "#D62728" : "#C3C9D0"} strokeWidth={w.n > 1 ? 2 : 1}>
                      <title>{pick(`${rowName(r + 1)}${c + 1}: ${w.n} イベント${w.value != null ? `、${channel} = ${fmt(w.value)}` : ""}${pop ? `、集団内 ${w.n_in}` : ""}`,
                        `${rowName(r + 1)}${c + 1}: ${w.n} events${w.value != null ? `, ${channel} = ${fmt(w.value)}` : ""}${pop ? `, in population ${w.n_in}` : ""}`)}</title>
                    </rect>
                    {pop && w.n_in === 0 && <line x1={x + 2} y1={y + s - 2} x2={x + s - 2} y2={y + 2} stroke="#5B6570" strokeWidth={1.2} pointerEvents="none" />}
                  </g>
                );
              }))}
            </svg>
          )}
        </div>
        <div className="modal-foot"><button type="button" className="primary" onClick={onClose}>{lbl("閉じる")}</button></div>
      </div>
    </div>
  );
}
