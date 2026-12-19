// The language of the screen: Japanese (the language the app is written in) or English.
//
// A label is written in Japanese where it is used and passed through lbl(); in English mode lbl() looks it up in
// i18n.en.ts and falls back to the Japanese text when there is no entry. So a new label works at once in both
// modes, and i18n.en.ts lists what has an English wording so far: menus, tool bars, buttons, field labels and
// table headings. Longer text (explanations, notices, messages) is written in both languages in place, with pick().
// i18n.en.ts merges the per-screen tables i18n.en.<part>.ts. The server writes its own messages in the language
// of the cookie set below (backend lang.py).
// The choice is kept in the browser; changing it reloads the page, so nothing has to re-render on its own.
import EN from "./i18n.en";

export type Lang = "ja" | "en";
const KEY = "cytowb.lang";

export const lang: Lang = (() => {
  try { return localStorage.getItem(KEY) === "en" ? "en" : "ja"; } catch { return "ja"; }
})();
try { document.documentElement.lang = lang; } catch { /* no document (tests) */ }
// the server writes its messages (errors, warnings, column names of downloads) in the language of this cookie
try { document.cookie = `irisflow_lang=${lang}; path=/; max-age=31536000; samesite=lax`; } catch { /* no document (tests) */ }

/** The label in the language of the screen. */
export function lbl(ja: string): string {
  return lang === "en" ? EN[ja] ?? ja : ja;
}

/** Longer text - explanations, notices, messages, anything with values or elements inside - is written in both
 *  languages where it is used: pick(<>日本語…</>, <>English…</>), or pick(`…${n}…`, `…${n}…`) for a string. */
export function pick<T>(ja: T, en: T): T {
  return lang === "en" ? en : ja;
}

/** A label with values in it: "{0}", "{1}" ... in the text are replaced by the arguments. */
export function lblf(ja: string, ...values: (string | number)[]): string {
  return lbl(ja).replace(/\{(\d+)\}/g, (_, i) => String(values[Number(i)] ?? ""));
}

export function setLang(next: Lang): void {
  try { localStorage.setItem(KEY, next); } catch { /* storage unavailable: the choice cannot be kept */ }
  window.location.reload();
}
