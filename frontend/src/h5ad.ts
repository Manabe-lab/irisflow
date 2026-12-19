import type { Sample } from "./types";

/** Download a sample (or one population) as .h5ad: X = transformed values, raw = linear values (as SCALA).
 *  The transforms and cofactors are those of the guided preparation of this sample, when the browser has
 *  one; otherwise the server uses the defaults. Returns a note on which of the two was used. */
export async function exportH5ad(sample: Sample, pop?: string | null): Promise<string> {
  let rows: unknown[] = [];
  try {
    const saved = JSON.parse(localStorage.getItem(`cytowb.guided2.${sample.name}`) ?? "null") as { rows?: { name: string; include: boolean }[] } | null;
    const names = new Set(sample.channels.map((c) => c.name));
    if (saved?.rows?.length) rows = saved.rows.filter((r) => r.include && (names.has(r.name) || / \((OLS|WLS|AutoSpectral|Poisson|NNLS)\)$/.test(r.name)));
  } catch { /* storage unavailable */ }
  const r = await fetch(`/api/samples/${sample.id}/export-h5ad`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ rows, pop: pop ?? null }) });
  if (!r.ok) throw new Error((await r.json().catch(() => ({ detail: r.statusText }))).detail);
  const name = decodeURIComponent(/filename\*=UTF-8''([^;]+)/.exec(r.headers.get("Content-Disposition") ?? "")?.[1] ?? "export.h5ad");
  const url = URL.createObjectURL(await r.blob());
  const a = document.createElement("a");
  a.href = url; a.download = name; a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
  return `${name} を書き出しました(X = 変換後の値、raw = 線形値。変換と cofactor は${rows.length ? "多次元解析の手順 2 の表のとおり" : "既定のまま"}、${rows.length || "採用の既定の"} 項目)`;
}
