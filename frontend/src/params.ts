import type { Sample } from "./types";

/** Parameters that an ordinary analysis does not use are left out of the parameter menus unless asked for:
 *  raw spectral detectors, pulse shape (-H / -W / -T of the detectors) and the instrument's bookkeeping columns. */
export const ALL_PARAMS = "cytowb.allParams";
// instrument bookkeeping columns of a FACSDiscover file (the list SCALA leaves out of an analysis)
const BOOKKEEPING = /^(Saturated|Sorted|Row|Column|Protocol|EventLabel|Gates|IndexSort|PhaseOffset|PlateLocation[XY]|DropId|SpectralEventWidth|EventWidthInDrops|MergedTriggerCount|WaveformPresent|Regions\d.*|EventNumber.*|SaturatedChannels.*)$/;

export const showAllParams = () => { try { return localStorage.getItem(ALL_PARAMS) === "1"; } catch { return false; } };
export const isUnused = (c: { name: string; kind: string }) =>
  c.kind === "pulse" || c.kind === "detector" || (c.kind === "other" && BOOKKEEPING.test(c.name));
/** Channels offered in a menu; `keep` = names in use, which stay selectable. */
export const offered = (s: Sample, all: boolean, keep: (string | null | undefined)[] = []) =>
  s.channels.filter((c) => all || !isUnused(c) || keep.includes(c.name));
