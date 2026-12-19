#!/usr/bin/env python3
"""Screenshots for chapter 1 of the manual (docs/manual), taken from a running IrisFlow.

Usage: figures_ch1.py <work dir> <out dir> [en|ja] [url]

- <work dir>: an empty folder for the synthetic FCS files and the browser profile
- <out dir>: where the PNG files go (docs/manual/images/en or .../ja)
- url: an IrisFlow started for this purpose with no samples open (default http://localhost:8799).
  The script opens samples and draws gates there, so do not point it at a server in use.

The data are four synthetic files written with backend/tests/synth.py. Needs google-chrome and the
Python package websockets."""
import asyncio, base64, json, subprocess, sys, time, urllib.request
from pathlib import Path
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import synth  # noqa: E402

WORK, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
LANG = sys.argv[3] if len(sys.argv) > 3 else "en"
URL = sys.argv[4] if len(sys.argv) > 4 else "http://localhost:8799"
PORT = 9342
L = {"en": dict(switch="English", file="File", open="Open / Add", addall="Add all FCS files in this folder", rect="Rectangle", quad="Quad",
                gate="Gate", apply="Apply to group", expand="Expand all", table="Table Editor", name="Lymphocytes"),
     "ja": dict(switch="日本語", file="ファイル", open="開く / 追加", addall="このフォルダ内の FCS をすべて追加", rect="矩形", quad="四分割",
                gate="ゲート", apply="グループへ適用", expand="すべて開く", table="統計テーブル", name="Lymphocytes")}[LANG]
CLICK = "(t,sel)=>{const e=[...document.querySelectorAll(sel||'button,[role=menuitem],li,a')].filter(e=>e.offsetParent!==null&&e.textContent.trim().includes(t)).sort((a,b)=>a.textContent.length-b.textContent.length)[0]; if(!e) return false; e.click(); return true}"

data = WORK / "demo"
data.mkdir(parents=True, exist_ok=True)
OUT.mkdir(parents=True, exist_ok=True)
for i, name in enumerate(["Control_1", "Control_2", "Treated_1", "Treated_2"]):
    if not (data / f"{name}.fcs").exists():
        synth.write_fcs(data / f"{name}.fcs", 60000, seed=i)
if json.load(urllib.request.urlopen(URL + "/api/state"))["samples"]:
    sys.exit("The server has samples open. Start an IrisFlow for this script alone.")


async def main():
    for _ in range(50):
        try:
            tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json")); break
        except Exception:
            await asyncio.sleep(0.2)
    page = next(t for t in tabs if t["type"] == "page")
    async with websockets.connect(page["webSocketDebuggerUrl"], max_size=80_000_000) as ws:
        n = 0

        async def cmd(method, **params):
            nonlocal n
            n += 1; me = n
            await ws.send(json.dumps({"id": me, "method": method, "params": params}))
            while True:
                m = json.loads(await ws.recv())
                if m.get("id") == me:
                    if "error" in m: raise RuntimeError(m["error"])
                    return m["result"]

        async def js(e):
            r = await cmd("Runtime.evaluate", expression=e, awaitPromise=True, returnByValue=True)
            if "exceptionDetails" in r: raise RuntimeError(r["exceptionDetails"])
            return r["result"].get("value")

        async def until(e, secs=30):
            t = time.time()
            while time.time() - t < secs:
                if await js(e): return
                await asyncio.sleep(0.3)
            raise TimeoutError(e)

        async def shot(name):
            r = await cmd("Page.captureScreenshot", format="png")
            (OUT / f"{name}.png").write_bytes(base64.b64decode(r["data"]))
            print("wrote", OUT / f"{name}.png")

        async def click(t, sel=None):
            if not await js(f"({CLICK})({json.dumps(t)}{',' + json.dumps(sel) if sel else ''})"): raise RuntimeError(f"not on the screen: {t}")

        async def mouse(kind, x, y, buttons=1, button="left", cc=1):
            await cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button=button, buttons=buttons, clickCount=cc)

        async def canvas():
            return json.loads(await js("JSON.stringify((()=>{const r=document.querySelector('canvas').getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height}})())"))

        async def choose(idx, text):  # the idx-th visible <select>: 1 = Y axis, 2 = X axis
            await js("(()=>{const s=[...document.querySelectorAll('select')].filter(e=>e.offsetParent)[%d]; const o=[...s.options].find(o=>o.textContent===%s); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (idx, json.dumps(text)))

        await cmd("Page.enable"); await cmd("Runtime.enable")
        await cmd("Page.navigate", url=URL + "/"); await until("document.querySelector('.status')!==null"); await asyncio.sleep(1)
        if await js(f"[...document.querySelectorAll('button')].some(e=>e.textContent.trim()==={json.dumps(L['switch'])})"):
            await click(L["switch"], "button"); await asyncio.sleep(2)   # the button shows the other language
        # bottom panels closed, so that the whole plot is in view
        await js("[...document.querySelectorAll('button,summary')].filter(e=>e.offsetParent&&/^▾/.test(e.textContent.trim())&&e.textContent.length<60).forEach(e=>e.click())")

        # 1 open the four files
        await click(L["file"], "button"); await asyncio.sleep(0.3); await click(L["open"])
        await until("document.querySelector('.path-row input')!==null", 10)
        await js("(()=>{const i=document.querySelector('.path-row input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,%s); i.dispatchEvent(new Event('input',{bubbles:true})); i.form.requestSubmit(); return 1})()" % json.dumps(str(data)))
        await until("[...document.querySelectorAll('button.entry')].some(e=>e.textContent.includes('Control_1.fcs'))", 15)
        await click(L["addall"]); await until("document.querySelectorAll('.row.sample').length>=4", 30); await asyncio.sleep(2)
        await shot("ch1-1-main")

        # 2 a rectangle around the lymphocytes; the name box opens
        c = await canvas()
        px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))
        await js(f"document.querySelector('button[title^={json.dumps(L['rect'])}]').click()"); await asyncio.sleep(0.3)
        (x0, y0), (x1, y1) = px(40000, 68000), px(118000, 14000)
        await mouse("mouseMoved", x0, y0, 0, "none"); await mouse("mousePressed", x0, y0)
        for i in range(1, 9):
            await mouse("mouseMoved", x0 + (x1 - x0) * i / 8, y0 + (y1 - y0) * i / 8); await asyncio.sleep(0.03)
        await mouse("mouseReleased", x1, y1, 0); await asyncio.sleep(1)
        await js("(()=>{const i=[...document.querySelectorAll('input:not([type=checkbox]):not([type=radio])')].filter(e=>e.offsetParent).pop(); i.focus(); i.select(); return 1})()")
        await cmd("Input.insertText", text=L["name"]); await asyncio.sleep(0.3)
        await shot("ch1-2-gate-name")
        await click("OK", "button"); await asyncio.sleep(1)

        # 3 into the population, CD4 against CD8, a quadrant gate
        x, y = px(80000, 40000)
        for cc in (1, 2):
            await mouse("mousePressed", x, y, cc=cc); await mouse("mouseReleased", x, y, 0, cc=cc)
        await asyncio.sleep(1.5)
        await choose(2, "Comp-CD4 : BV421-A"); await asyncio.sleep(0.8); await choose(1, "Comp-CD8 : APC-A"); await asyncio.sleep(1.5)
        c = await canvas()
        await js(f"document.querySelector('button[title^={json.dumps(L['quad'])}]').click()"); await asyncio.sleep(0.3)
        x, y = c["x"] + c["w"] * 0.5, c["y"] + c["h"] * 0.5
        await mouse("mouseMoved", x, y, 0, "none"); await mouse("mousePressed", x, y); await mouse("mouseReleased", x, y, 0); await asyncio.sleep(1.5)
        await mouse("mouseMoved", 5, 5, 0, "none")
        await shot("ch1-3-quadrants")

        # 4 the same gates on the other samples
        await click(L["gate"], "button"); await asyncio.sleep(0.3); await click(L["apply"], "[role=menuitem]"); await asyncio.sleep(2.5)
        await click(L["expand"]); await asyncio.sleep(1)
        await shot("ch1-4-group")

        # 5 the table of statistics
        await click(L["table"], "button"); await asyncio.sleep(2)
        await shot("ch1-5-table")


chrome = subprocess.Popen(["google-chrome", "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={WORK / 'profile'}", f"--lang={LANG}",
                           "--window-size=1400,900", "--no-first-run", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    asyncio.run(main())
finally:
    chrome.terminate()
