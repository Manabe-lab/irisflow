import type { AppState, Axis, CompScope, GateKind, Listing, Sample, StatRow, TimeMedians, TransformSpec } from "./types";

export async function json<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let detail = r.statusText;
    try {
      const d = (await r.json()).detail;
      // a refused value (422) comes as a list of problems: show the first one in words
      detail = Array.isArray(d) ? String(d[0]?.msg ?? detail).replace(/^Value error, /, "") : typeof d === "string" ? d : detail;
    } catch { /* keep status text */ }
    throw new Error(detail);
  }
  return r.json();
}
const body = (method: string, data: unknown): RequestInit => ({
  method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(data),
});
const q = (params: Record<string, string | number | null | undefined>) =>
  Object.entries(params).filter(([, v]) => v !== null && v !== undefined && v !== "")
    .map(([k, v]) => `${k}=${encodeURIComponent(String(v))}`).join("&");

export const api = {
  state: () => json<AppState>("/api/state"),
  addSample: (path: string, csv = false) => json<{ added: Sample[]; presets: Record<string, number>; skipped: { name: string; reason: string }[] }>("/api/samples", body("POST", { path, csv })),
  removeSample: (sid: string) => json<unknown>(`/api/samples/${sid}`, { method: "DELETE" }),
  axis: (channel: string) => json<Axis>(`/api/axis?${q({ channel })}`),
  setTransform: (channel: string, spec: TransformSpec, also: string[] = []) => json<AppState>("/api/transforms", body("POST", { channel, spec, also })),
  setSync: (group: string, on: boolean) => json<AppState & { differs: boolean }>("/api/groups/sync", body("POST", { group, on })),
  importCompensation: (sid: string, text: string, scope: CompScope) =>
    json<Sample & { changed: string[] }>(`/api/samples/${sid}/compensation/import`, body("POST", { text, scope })),
  addGate: (sid: string, g: { name: string; kind: GateKind; x_channel: string | null; y_channel: string | null; vertices_display?: number[][]; parent_id: string | null; op?: "and" | "or" | "not"; operands?: string[] }) =>
    json<Sample & { shared: string[]; skipped: string[] }>(`/api/samples/${sid}/gates`, body("POST", g)),
  patchGate: (sid: string, gid: string, patch: { name?: string; color?: string; vertices_display?: number[][]; vertices?: number[][]; detached?: boolean; label_offset?: number[]; stat_nodes?: { stat: string; channel: string }[] }) =>
    json<Sample>(`/api/samples/${sid}/gates/${gid}`, body("PATCH", patch)),
  deleteGate: (sid: string, gid: string, linked = false) => json<Sample>(`/api/samples/${sid}/gates/${gid}${linked ? "?linked=true" : ""}`, { method: "DELETE" }),
  setCompensation: (sid: string, patch: { enabled?: boolean; matrix?: number[][]; scope?: CompScope; group?: string }) =>
    json<Sample & { changed: string[] }>(`/api/samples/${sid}/compensation`, body("POST", patch)),
  stats: (sid: string, channels: string[], pop: string | null) =>
    json<{ stats: StatRow[] }>(`/api/samples/${sid}/stats?${channels.map((c) => `channel=${encodeURIComponent(c)}`).join("&")}${pop ? `&pop=${pop}` : ""}`),
  applyGroup: (sid: string, scope: "group" | "all" = "group", group?: string) =>
    json<AppState & { applied: string[]; skipped: string[] }>(`/api/samples/${sid}/apply-group?scope=${scope}${group ? `&group=${encodeURIComponent(group)}` : ""}`, { method: "POST" }),
  checkQuality: (sid: string) => json<Sample>(`/api/samples/${sid}/quality`, { method: "POST" }),
  timeMedians: (sid: string) => json<TimeMedians>(`/api/samples/${sid}/time-medians`),
  saveGroup: (g: { name: string; old: string | null; color?: string; members?: string[]; synced?: boolean; criteria?: { field: string; op: string; value: string }[] }) => json<AppState>("/api/groups/save", body("POST", g)),
  deleteGroup: (name: string) => json<AppState>("/api/groups/delete", body("POST", { name })),
  setMembers: (group: string, sample_ids: string[], on: boolean) => json<AppState>("/api/groups/members", body("POST", { group, sample_ids, on })),
  moveSample: (sid: string, before: string | null) => json<AppState>(`/api/samples/${sid}/move`, body("POST", { before })),
  sortSamples: (by: string, descending: boolean, group: string | null) => json<AppState>("/api/samples/sort", body("POST", { by, descending, group })),
  renameGroup: (old: string, next: string) => json<AppState>("/api/groups/rename", body("POST", { old, new: next })),
  saveTemplate: (path: string, sample_id: string) => json<{ path: string }>("/api/template/save", body("POST", { path, sample_id })),
  loadTemplate: (path: string, sample_id: string) => json<AppState & { gates: number }>("/api/template/load", body("POST", { path, sample_id })),
  undo: () => json<AppState>("/api/undo", { method: "POST" }),
  redo: () => json<AppState>("/api/redo", { method: "POST" }),
  saveWorkspace: (path: string) => json<{ path: string }>("/api/workspace/save", body("POST", { path })),
  openBundle: (path: string) => json<AppState & { missing: string[]; comp_order?: string[]; data_changed?: string[]; client: Record<string, string>; folder: string; bundle: boolean; added: string[]; skipped: { name: string; reason: string }[]; flowjo?: { file: string; gates?: number; samples?: number; skipped?: string[]; unmatched?: string[]; error?: string } | null }>("/api/workspace/bundle/open", body("POST", { path })),
  closeWorkspace: () => json<AppState>("/api/workspace/close", { method: "POST" }),
  loadWorkspace: (path: string) => json<AppState & { missing: string[]; comp_order?: string[]; data_changed?: string[] }>("/api/workspace/load", body("POST", { path })),
  relinkWorkspace: (path: string) => json<AppState & { found: string[]; missing: string[]; data_changed?: string[] }>("/api/workspace/relink", body("POST", { path })),
  loadWspTemplate: (path: string, sample_id: string) => json<AppState & { group: string; gates: number; skipped: string[] }>("/api/wsp/template", body("POST", { path, sample_id })),
  saveFlowJo: (path: string, sample_id: string | null) => json<{ path: string; samples: number; gates: number; skipped: string[]; axes: string[]; approximated?: number; differing?: string[]; renamed?: number }>("/api/flowjo/save", body("POST", { path, sample_id })),
  importWsp: (path: string, sample_id?: string | null) => json<AppState & { imported: { name: string; gates: number; worksheet?: string | null }[]; source?: string; skipped: string[]; unmatched: string[]; opened?: string[]; absent?: string[]; hint?: string | null; counts?: { checked: number; equal: number; differ: { sample: string; gate: string; flowjo: number; here: number }[] }; approximated?: number; differing?: string[]; axes?: string[]; compensation?: string | null; replaced?: number }>("/api/wsp/import", body("POST", { path, sample_id: sample_id ?? null })),
  deleteGates: (items: { sample_id: string; gate_id: string }[]) => json<AppState & { deleted: number }>("/api/gates/delete", body("POST", { items })),
  importChorus: () => json<AppState & { imported: { name: string; gates: number }[]; approximate: string[]; skipped: string[]; none: string[] }>("/api/chorus/import", body("POST", {})),
  listDir: (dir: string) => json<Listing>(`/api/fs?${q({ dir })}`),
  async grid(sid: string, x: string, y: string, pop: string | null, bins: number, also?: string | null): Promise<Uint32Array> {
    const r = await fetch(`/api/samples/${sid}/grid?${q({ x, y, pop, bins, also })}`);
    if (!r.ok) throw new Error(r.statusText);
    return new Uint32Array(await r.arrayBuffer());
  },
  async hist(sid: string, x: string, pop: string | null, bins: number, also?: string | null): Promise<Uint32Array> {
    const r = await fetch(`/api/samples/${sid}/hist?${q({ x, pop, bins, also })}`);
    if (!r.ok) throw new Error(r.statusText);
    return new Uint32Array(await r.arrayBuffer());
  },
  /** Which layer of a 2-D overlay each pixel shows (0 = none, k = layer k of `layers`, front to back), over all events. */
  async overlayGrid(x: string, y: string, bins: number, order: string, layers: { sid: string; pop: string | null; depth: number }[]): Promise<Uint8Array> {
    const r = await fetch("/api/overlay-grid", body("POST", { x, y, bins, order, layers }));
    if (!r.ok) throw new Error(r.statusText);
    return new Uint8Array(await r.arrayBuffer());
  },
  async points(sid: string, x: string, y: string, pop: string | null): Promise<Float32Array> {
    const r = await fetch(`/api/samples/${sid}/points?${q({ x, y, pop })}`);
    if (!r.ok) throw new Error(r.statusText);
    return new Float32Array(await r.arrayBuffer());
  },
};
