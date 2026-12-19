/** Files of a drop, including those inside dropped folders (any depth). Only the kinds the app reads. */
export const DROP_TYPES = [".fcs", ".csv", ".cwb", ".zip", ".acs", ".wsp", ".wspt", ".flowjo", ".xml"];  // .xml: a FACSDiva experiment
const wanted = (name: string) => DROP_TYPES.some((t) => name.toLowerCase().endsWith(t)) && !name.startsWith(".");

interface Entry { isFile: boolean; isDirectory: boolean; name: string; file?(ok: (f: File) => void, err: (e: unknown) => void): void; createReader?(): { readEntries(ok: (e: Entry[]) => void, err: (e: unknown) => void): void } }

async function walk(entry: Entry, out: File[]): Promise<void> {
  if (entry.isFile && entry.file) {
    const f = await new Promise<File>((ok, err) => entry.file!(ok, err));
    if (wanted(f.name)) out.push(f);
  } else if (entry.isDirectory && entry.createReader) {
    const reader = entry.createReader();
    for (;;) {  // readEntries hands out the folder in batches
      const batch = await new Promise<Entry[]>((ok, err) => reader.readEntries(ok, err));
      if (!batch.length) break;
      for (const e of batch) await walk(e, out);
    }
  }
}

export async function droppedFiles(dt: DataTransfer): Promise<File[]> {
  const out: File[] = [];
  const items = Array.from(dt.items ?? []);
  const entries = items.map((i) => (i.kind === "file" ? (i as unknown as { webkitGetAsEntry?(): Entry | null }).webkitGetAsEntry?.() ?? null : null));
  if (entries.some(Boolean)) {
    for (const e of entries) if (e) await walk(e, out);
  } else {
    for (const f of Array.from(dt.files ?? [])) if (wanted(f.name)) out.push(f);
  }
  // FlowJo workspaces and templates last: their gates go onto the samples dropped with them
  const late = (f: File) => (/\.(wspt?|flowjo|xml)$/i.test(f.name) ? 1 : 0);
  return out.sort((a, b) => late(a) - late(b) || a.name.localeCompare(b.name));
}
