import { pick } from "./i18n";

/** Colour palettes for populations: "colour by population" on the plots and the layers of a layout plot. */
// Colours of the populations marked on plots: one per population, however many are chosen. The palette is the user's
// choice (display menu of a plot, "colour by population"); none of them has black or grey, which would be mistaken for
// the unmarked events. tab20 (matplotlib) is the default: its 10 strong colours first, then the 10 light ones, without
// the two greys. Beyond the end of a palette, hues step by the golden angle (137.5 degrees) with three lightness levels in turn.
// "backgate": the five colours used for backgating from the start, chosen to stand out on the pseudo-colour scale (black
// included); they stay in use wherever the marks lie on top of another display (pseudo-colour, contours, ...).
const BACKGATE_BASE = ["#E6007E", "#111111", "#00B3B8", "#7A3EF0", "#F08C00"];
export const MARK_PALETTES: Record<string, { name: string; colors: string[] }> = {
  tab20: { name: "tab20", colors: ["#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD", "#8C564B", "#E377C2", "#BCBD22", "#17BECF",
    "#AEC7E8", "#FFBB78", "#98DF8A", "#FF9896", "#C5B0D5", "#C49C94", "#F7B6D2", "#DBDB8D", "#9EDAE5"] },
  tab10: { name: "tab10", colors: ["#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD", "#8C564B", "#E377C2", "#BCBD22", "#17BECF"] },
  okabe: { name: "Okabe-Ito", colors: ["#E69F00", "#56B4E9", "#009E73", "#F0E442", "#0072B2", "#D55E00", "#CC79A7"] },
  set1: { name: "Set1 (ColorBrewer)", colors: ["#E41A1C", "#377EB8", "#4DAF4A", "#984EA3", "#FF7F00", "#FFFF33", "#A65628", "#F781BF"] },
  classic: { name: pick("従来の 5 色(黒を含む)", "Classic five (with black)"), colors: BACKGATE_BASE },
  custom: { name: pick("独自", "My own"), colors: [] },  // the colours are the user's (kept in the browser)
};
export const CUSTOM_START = ["#1F77B4", "#FF7F0E", "#2CA02C", "#D62728", "#9467BD"];  // what "My own" starts from
export const paletteColor = (i: number, palette: string, custom: string[]): string => {
  const base = palette === "custom" ? custom : (MARK_PALETTES[palette] ?? MARK_PALETTES.tab20).colors;
  if (i < base.length) return base[i];
  const k = i - base.length, h = (k * 137.508 + 20) % 360, l = [0.42, 0.6, 0.3][k % 3], sat = 0.75;
  const f = (n: number) => { const t = (n + h / 30) % 12, a = sat * Math.min(l, 1 - l); return Math.round(255 * (l - a * Math.max(-1, Math.min(t - 3, 9 - t, 1)))).toString(16).padStart(2, "0"); };
  return `#${f(0)}${f(8)}${f(4)}`.toUpperCase();
};

/** The user's own palette (key "custom"), kept in the browser. */
export function readCustomPalette(): string[] {
  try { const v = JSON.parse(localStorage.getItem("irisflow.customPalette") ?? "null"); return Array.isArray(v) && v.length && v.every((c) => typeof c === "string" && /^#[0-9a-fA-F]{6}$/.test(c)) ? v : CUSTOM_START; } catch { return CUSTOM_START; }
}

/** Names given to the clusters of a cluster parameter (kept with the sample: keyword CYTOWB_CLUSTER_NAMES). */
export function clusterNames(sample: { keywords: Record<string, string> }, cluster: string | null | undefined): Record<number, string> {
  try { return (cluster && (JSON.parse(sample.keywords.CYTOWB_CLUSTER_NAMES ?? "{}") as Record<string, Record<number, string>>)[cluster]) || {}; } catch { return {}; }
}
/** A cluster as it is written in legends and lists: its number, with its name when it has one ("3 CD8 T"). */
export const clusterText = (names: Record<number, string>, id: number) => (names[id] ? `${id} ${names[id]}` : String(id));
/** Cluster-number parameters added by the clustering methods (derive.METHODS), and those of a sample: the ones it
 * has, with the clusters kept under a name of their own (the run notes of the sample). */
export const CLUSTER_PARAMS = ["FlowSOM", "FlowSOM_node", "Leiden", "PhenoGraph", "flowMeans", "SPADE"];
export function clusterParamsOf(sample: { channels: { name: string }[]; keywords: Record<string, string> }): string[] {
  let kept: string[] = [];
  try {
    const runs = JSON.parse(sample.keywords.CYTOWB_RUNS ?? "[]") as { k?: number | null; kept?: boolean; parameters?: string[] }[];
    kept = runs.filter((r) => r.k && r.kept).flatMap((r) => r.parameters ?? []);
  } catch { /* not a list */ }
  return [...new Set([...CLUSTER_PARAMS, ...kept])].filter((n) => sample.channels.some((c) => c.name === n));
}
/** The colour of cluster number index + 1, in the palette chosen for "colour by population" (kept in the browser). */
export function clusterColorNow(): { color(index: number): string; look: string } {
  let palette = "tab20";
  try { const v = localStorage.getItem("irisflow.markPalette") ?? ""; if (v in MARK_PALETTES) palette = v; } catch { /* storage unavailable */ }
  const custom = readCustomPalette();
  return { color: (i) => paletteColor(i, palette, custom), look: `${palette}|${custom.join("")}` };
}
