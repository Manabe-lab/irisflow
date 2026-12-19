import { useState, type ReactNode } from "react";
import { lbl } from "./i18n";

/** An explanation that stays out of the way: a small "?" that shows the text when asked. */
export function Help({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <span className={`help${open ? " open" : ""}`}>
      <button type="button" className="help-q" aria-label={open ? lbl("説明を隠す") : lbl("説明を表示")} aria-expanded={open} title={open ? lbl("説明を隠す") : lbl("説明を表示")} onClick={() => setOpen(!open)}>?<span> {lbl("説明")}</span></button>
      {open && <span className="note help-text">{children}</span>}
    </span>
  );
}
