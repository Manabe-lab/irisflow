import { lbl } from "./i18n";
export interface Channel { name: string; label: string; kind: string; range: number; voltage?: string; gain?: string }
export type GateKind = "rect" | "polygon" | "ellipse" | "range" | "quad" | "bool" | "bisect" | "curly"; // "bisect", "curly" only as creation requests
export type PlotMode = "pseudo" | "contour" | "dot" | "density" | "zebra" | "feature" | "pop"; // feature: dots coloured by another parameter; pop: grey dots, the marked populations in colour
export interface OverlayItem { sid: string; pop: string | null; name: string; color: string; sig?: string; dash?: string; depth?: number } // sig: popSignature of the population; dash: SVG dash pattern
/** How a layout plot is drawn (FlowJo's Graph Definition): grid, axis text, and the look of overlaid histograms. */
export interface PlotLook { grid?: boolean; font?: number; fcolor?: string; yscale?: "auto" | "modal" | "area"; offset?: number; weight?: number; fill?: boolean; compact?: boolean; legend?: "in" | "side" | "below"; dotOrder?: "depth" | "level" | "all"; margins?: boolean }  // margins: a 2-D plot with the histogram of each axis above it and at its right  // legend "side": to the right of the plot instead of on it; "below": under the plot (the plots of the main window, whose panel has no room at the right)
export interface Gate {
  id: string; name: string; kind: GateKind;
  x_channel: string | null; y_channel: string | null;
  op: "and" | "or" | "not" | null; operands: string[];
  quadrant: number | null; link_id: string | null; curly?: boolean; // curly: FlowJo's Curly Quad (a quad with curved arms)
  lineage_id: string; detached: boolean; linked: number; label_offset: number[];
  stat_nodes: StatNode[]; stat_values: (StatNode & { value: number | null; of_name?: string | null; shared?: number })[];
  vertices: number[][]; vertices_display: number[][];
  parent_id: string | null; color: string;
  flipped?: boolean; // a copy for display on a plot whose axes are the other way round than the gate was drawn (geometry.ts flipGate)
  count: number; pct_parent: number | null; pct_total: number | null;
}
export interface StatNode { stat: string; channel: string; of?: string | null; amount?: number | null }  // of: "Freq. of" - lineage id of the ancestor population
/** Acquisition quality check (the circle badge): PeacoQC with its defaults; percentages of all events. */
export interface Quality { method: string; version: string | null; removed_pct: number; it_pct: number | null; mad_pct: number | null; consecutive_pct: number | null; channels: number }
/** Badge colour by the share of events the check would remove. The cut-offs (5 / 15 / 30 %) are Irisflow's own
 * rule of thumb, not PeacoQC's and not FlowJo's. */
export const qualityLevel = (q: Quality | null): { color: string; label: string } | null =>
  !q ? null : q.removed_pct < 5 ? { color: "#0072B2", label: lbl("良好") } : q.removed_pct < 15 ? { color: "#009E73", label: lbl("おおむね良好") }
    : q.removed_pct < 30 ? { color: "#E69F00", label: lbl("注意") } : { color: "#D55E00", label: lbl("不良") };
/** Medians per bin of equal event count along the acquisition, on the display axis (0–1). x: median Time (s) per bin, empty without a usable Time. */
export interface TimeMedians { bins: number; n_events: number; time: string | null; x: number[]; channels: { name: string; label: string; kind: string; overall: number; medians: number[] }[] }
export interface Compensation { enabled: boolean; detectors: string[]; matrix: number[][]; acquisition: number[][] }
export interface Sample { id: string; name: string; path: string; group: string; groups: string[]; quality: Quality | null; keywords: Record<string, string>; user_keywords: string[]; file_labels?: Record<string, string>; spectral: { method: string | null; probes: string[]; detectors: number } | null; n_events: number; channels: Channel[]; gates: Gate[]; compensation: Compensation | null }
export interface StatRow {
  channel: string; n: number; mean: number | null; median: number | null; geomean: number | null;
  sd: number | null; cv: number | null; robust_cv: number | null; mad: number | null; rsd: number | null; rcv: number | null; mode: number | null; n_nonpositive: number;
}
export interface TransformSpec { kind: "linear" | "log" | "logicle" | "asinh" | "biex"; t: number; m: number; w: number; a: number; width: number; pos: number; neg: number; lo: number; shown?: [number, number] }
/** FlowJo's groups: the first is always "All Samples" (every sample, colour null); a sample can be in several of the others. */
/** One condition of a live group: field "name" is the sample name, anything else a keyword. */
export interface Criterion { field: string; op: "has" | "hasnt" | "eq" | "ne"; value: string }
export interface GroupInfo { name: string; color: string | null; count: number; criteria?: Criterion[] }
export const ALL_SAMPLES = "All Samples";
export interface AppState { samples: Sample[]; transforms: Record<string, TransformSpec>; synced: string[]; groups: GroupInfo[]; unresolved?: string[] }
export type CompScope = "sample" | "group" | "all";
export interface Tick { pos: number; value: number; major: boolean }
export interface Axis { transform: TransformSpec; ticks: Tick[] }
export interface Listing { dir: string; parent: string; folders: string[]; files: string[]
  roots?: { name: string; path: string; writable: boolean }[];  // multi-user server mode: the folders this user may open
  writable?: boolean;
  upload_dir?: string;  // single-user mode: the folder dropped files are copied to
}
export type Tool = "select" | "rect" | "polygon" | "pencil" | "auto" | "ellipse" | "quad" | "spider" | "curly" | "range" | "bisect"; // "spider": a quad whose arm handles show at once
