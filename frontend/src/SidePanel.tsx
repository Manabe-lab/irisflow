import { useEffect, useRef, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { lbl, pick } from "./i18n";

/** A side panel of the main screen that can stay docked, be folded away, float over the plots, or move
 *  into a window of its own (e.g. on a second monitor). The content is the same React tree in every mode,
 *  so everything in it keeps working on the main window's state. */

type Mode = "dock" | "hidden" | "float" | "window";
interface Saved { mode: Mode; x: number; y: number; w: number; h: number; dw?: number }  // dw: width while docked (dragged at its inner edge)

const load = (id: string, fallback: Saved): Saved => {
  try { return { ...fallback, ...(JSON.parse(localStorage.getItem(`cytowb.side.${id}`) ?? "{}") as Partial<Saved>) }; } catch { return fallback; }
};

/** A window of its own for a part of the screen (rendered into it with a React portal): an empty page of this site
 *  with the styles of the main window. Resolves to null when the browser blocks the window. */
/** `tab`: open as an ordinary browser tab instead of a separate (popup) window. */
export function openPanelWindow(id: string, title: string, width: number, height: number, tab = false): Promise<Window | null> {
  const w = tab ? window.open("./panel.html", `irisflow-${id}-tab`) : window.open("./panel.html", `irisflow-${id}`, `popup=yes,width=${width},height=${height}`);
  if (!w) { window.alert(pick("別ウィンドウを開けませんでした。ブラウザでこのページのポップアップを許可してください。", "Could not open a separate window. Allow pop-ups for this page in the browser.")); return Promise.resolve(null); }
  return new Promise((ok) => {
    const ready = () => {
      if (!w.document.body.classList.contains("side-window")) {
        document.querySelectorAll('link[rel="stylesheet"], style').forEach((n) => w.document.head.appendChild(n.cloneNode(true)));
        w.document.title = `${title} - IrisFlow`;
        w.document.body.innerHTML = "";
        w.document.body.className = "side-window";
      }
      ok(w);
    };
    if (w.document.readyState === "complete" && w.location.href !== "about:blank") ready();
    else w.addEventListener("load", ready, { once: true });
  });
}

/** `inline`: a part of the top bar instead of a side panel. Docked, it stays in the flow of the bar (class
 *  `inline`) with two small buttons to float or detach it; it cannot be folded away. */
export function SidePanel({ id, title, className, side, children, inline, floatSize, before, minWidth }: {
  minWidth?: number;  // docked: never narrower than this (e.g. the sample list with keyword columns), whatever width was dragged
  before?: ReactNode; // inline panels: shown left of the "浮かせる" button
  id: string; title: string; className: string; side: "left" | "right"; children: ReactNode; inline?: string; floatSize?: [number, number];
}) {
  const [st, setSt] = useState<Saved>(() => {
    const s = load(id, { mode: "dock", x: side === "left" ? 16 : Math.max(16, window.innerWidth - 300), y: 110, w: floatSize?.[0] ?? (side === "left" ? 320 : 280), h: floatSize?.[1] ?? 560 });
    return s.mode === "window" ? { ...s, mode: "dock" } : s;  // a detached window does not survive a reload
  });
  const [popup, setPopup] = useState<Window | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const save = (next: Saved) => { setSt(next); try { localStorage.setItem(`cytowb.side.${id}`, JSON.stringify(next)); } catch { /* ignore */ } };
  const setMode = (mode: Mode) => save({ ...st, mode });

  const detach = () => {
    // an empty page of this site, so that the window's address line shows the site and not "about:blank"
    const w = window.open("./panel.html", `irisflow-${id}`, `popup=yes,width=${Math.max(st.w, 300)},height=${inline ? Math.max(st.h, 120) : Math.max(st.h, 500)}`);
    if (!w) { window.alert(pick("別ウィンドウを開けませんでした。ブラウザでこのページのポップアップを許可してください。", "Could not open a separate window. Allow pop-ups for this page in the browser.")); return; }
    const ready = () => {
      if (w.document.body.classList.contains("side-window")) return;
      // the same styles as the main window
      document.querySelectorAll('link[rel="stylesheet"], style').forEach((n) => w.document.head.appendChild(n.cloneNode(true)));
      w.document.title = `${title} - IrisFlow`;
      w.document.body.innerHTML = "";
      w.document.body.className = "side-window";
      setPopup(w);
      save({ ...st, mode: "window" });
    };
    if (w.document.readyState === "complete" && w.location.href !== "about:blank") ready();
    else w.addEventListener("load", ready, { once: true });
  };
  // closing the detached window (or the main one) brings the panel back / closes the detached window
  useEffect(() => {
    if (!popup) return;
    const back = () => { setPopup(null); setSt((s) => (s.mode === "window" ? { ...s, mode: "dock" } : s)); };
    const closeChild = () => popup.close();
    popup.addEventListener("pagehide", back);
    window.addEventListener("pagehide", closeChild);
    const timer = window.setInterval(() => { if (popup.closed) back(); }, 700);
    return () => { popup.removeEventListener("pagehide", back); window.removeEventListener("pagehide", closeChild); window.clearInterval(timer); };
  }, [popup]);
  const attach = (mode: Mode) => { const p = popup; setPopup(null); save({ ...st, mode }); p?.close(); };

  const drag = (e: React.PointerEvent) => {
    if ((e.target as HTMLElement).closest("button")) return;
    const sx = e.clientX, sy = e.clientY, ox = st.x, oy = st.y;
    let last = st;
    const move = (ev: PointerEvent) => {
      last = { ...st, x: Math.min(Math.max(0, ox + ev.clientX - sx), window.innerWidth - 80), y: Math.min(Math.max(0, oy + ev.clientY - sy), window.innerHeight - 40) };
      setSt(last);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", () => { window.removeEventListener("pointermove", move); save(last); }, { once: true });
  };
  const keepSize = () => { const r = box.current?.getBoundingClientRect(); if (r && (Math.abs(r.width - st.w) > 2 || Math.abs(r.height - st.h) > 2)) save({ ...st, w: Math.round(r.width), h: Math.round(r.height) }); };

  const bar = (mode: Mode) => (
    <div className="side-bar" onPointerDown={mode === "float" ? drag : undefined} style={mode === "float" ? { cursor: "move" } : undefined}>
      <span className="side-title">{title}</span>
      {mode !== "dock" && <button type="button" title={pick("元の位置(画面の端)に戻します", "Puts the panel back in its place (the edge of the screen)")} onClick={() => (mode === "window" ? attach("dock") : setMode("dock"))}>{lbl("戻す")}</button>}
      {mode === "dock" && <button type="button" title={pick("たたんで、プロットの領域を広げます", "Collapses the panel to give the plots more room")} onClick={() => setMode("hidden")}>{lbl("たたむ")}</button>}
      {mode !== "float" && <button type="button" title={pick("プロットの上に浮かせて、好きな位置に動かせるようにします", "Floats the panel over the plots so it can be moved anywhere")} onClick={() => (mode === "window" ? attach("float") : setMode("float"))}>{lbl("浮かせる")}</button>}
      {mode !== "window" && <button type="button" title={pick("別のウィンドウに切り離します(別のモニターに置けます)。そのウィンドウを閉じると元に戻ります", "Detaches the panel into a separate window (it can go on another monitor). Closing that window puts it back")} onClick={detach}>{lbl("切り離す")}</button>}
    </div>
  );

  if (st.mode === "window" && popup && !popup.closed) {
    // nothing is left in the main window: the detached window has its own "戻す", and closing it brings the panel back
    return createPortal(<div className={`${className} side-detached`}>{bar("window")}{children}</div>, popup.document.body);
  }
  if (inline && st.mode !== "float") {
    return (
      <div className={inline}>
        {children}
        {before}
        <span className="inline-ctl">
          <button type="button" aria-label={pick(`${title}を浮かせる`, `Float ${title}`)} title={pick(`${title}を、プロットの上に浮かせて好きな位置に置きます`, `Floats ${title} over the plots, to be placed anywhere`)} onClick={() => setMode("float")}>{lbl("浮かせる")}</button>
          <button type="button" aria-label={pick(`${title}を切り離す`, `Detach ${title}`)} title={pick(`${title}を、別のウィンドウに切り離します(別のモニターに置けます)`, `Detaches ${title} into a separate window (it can go on another monitor)`)} onClick={detach}>{lbl("切り離す")}</button>
        </span>
      </div>
    );
  }
  if (st.mode === "hidden") {
    return <div className={`side-stub ${side}`}><span>{title}</span><button type="button" title={pick("パネルを開きます", "Opens the panel")} onClick={() => setMode("dock")}>{lbl("開く")}</button></div>;
  }
  if (st.mode === "float") {
    return (
      <div ref={box} className={`${className} side-float`} style={{ left: st.x, top: st.y, width: st.w, height: st.h }} onPointerUp={keepSize}>
        {bar("float")}{children}
      </div>
    );
  }
  // docked: the inner edge can be dragged to make the panel wider or narrower (double-click: back to the default width)
  const resize = (e: React.PointerEvent) => {
    e.preventDefault();
    const sx = e.clientX, start = (e.currentTarget.parentElement?.querySelector(`aside.${side}`) as HTMLElement | null)?.getBoundingClientRect().width ?? 300;
    let last = st;
    const move = (ev: PointerEvent) => {
      const w = start + (side === "left" ? ev.clientX - sx : sx - ev.clientX);
      last = { ...st, dw: Math.round(Math.min(Math.max(w, 200), Math.max(240, window.innerWidth * 0.6))) };
      setSt(last);
    };
    document.body.classList.add("col-resizing");
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", () => { window.removeEventListener("pointermove", move); document.body.classList.remove("col-resizing"); save(last); }, { once: true });
  };
  const handle = <div className={`side-resize ${side}`} role="separator" aria-orientation="vertical" aria-label={pick(`${title} の幅`, `Width of ${title}`)}
    title={pick("ドラッグで幅を変えます。ダブルクリックで元の幅に戻します", "Drag to change the width. Double-click to restore the default width")} onPointerDown={resize} onDoubleClick={() => save({ ...st, dw: undefined })} />;
  const panel = <aside className={className} style={st.dw || minWidth ? { width: Math.max(st.dw ?? 0, minWidth ?? 0) || undefined } : undefined}>{bar("dock")}{children}</aside>;
  return side === "left" ? <>{panel}{handle}</> : <>{handle}{panel}</>;
}
