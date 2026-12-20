"""Starts an IrisFlow of its own, drives it in headless Chrome and takes screenshots for the manual (docs/manual).

Used by figures_ch<n>.py:  <script> <work dir> <out dir> [en|ja] [port]

- <work dir>: a folder for the synthetic FCS files, the browser profile and everything the server writes
- <out dir>: where the PNG files go (docs/manual/images/en or .../ja)
- port: a free port for the server that the script starts and stops (default 8799)

Every run starts from an empty workspace. The data are four synthetic files written with
backend/tests/synth.py. Needs google-chrome and the Python package websockets; run it with the Python
that has IrisFlow's requirements installed."""
import asyncio, base64, json, os, subprocess, sys, time, urllib.request
from pathlib import Path
import websockets

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend" / "tests"))
import synth  # noqa: E402

WORK, OUT = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
LANG = sys.argv[3] if len(sys.argv) > 3 else "en"
URL = f"http://127.0.0.1:{sys.argv[4] if len(sys.argv) > 4 else 8799}"
PORT = 9342
DATA = WORK / "demo"
_L = {"en": dict(switch="English", file="File", open="Open / Add", addall="Add all FCS files in this folder"),
      "ja": dict(switch="日本語", file="ファイル", open="開く / 追加", addall="このフォルダ内の FCS をすべて追加")}[LANG]
_CLICK = "(t,sel)=>{const e=[...document.querySelectorAll(sel||'button,[role=menuitem],li,a')].filter(e=>e.offsetParent!==null&&e.textContent.trim().includes(t)).sort((a,b)=>a.textContent.length-b.textContent.length)[0]; if(!e) return false; e.click(); return true}"
_TEXT = "input:not([type=checkbox]):not([type=radio])"


class Page:
    def __init__(self, ws): self.ws, self.n = ws, 0

    async def cmd(self, method, **params):
        self.n += 1; me = self.n
        await self.ws.send(json.dumps({"id": me, "method": method, "params": params}))
        while True:
            m = json.loads(await self.ws.recv())
            if m.get("id") == me:
                if "error" in m: raise RuntimeError(m["error"])
                return m["result"]

    async def js(self, e):
        r = await self.cmd("Runtime.evaluate", expression=e, awaitPromise=True, returnByValue=True)
        if "exceptionDetails" in r: raise RuntimeError(r["exceptionDetails"])
        return r["result"].get("value")

    async def until(self, e, secs=30):
        t = time.time()
        while time.time() - t < secs:
            if await self.js(e): return
            await asyncio.sleep(0.3)
        raise TimeoutError(e)

    async def shot(self, name):
        r = await self.cmd("Page.captureScreenshot", format="png")
        (OUT / f"{name}.png").write_bytes(base64.b64decode(r["data"]))
        print("wrote", OUT / f"{name}.png")

    async def click(self, t, sel=None, wait=0.4):
        if not await self.js(f"({_CLICK})({json.dumps(t)}{',' + json.dumps(sel) if sel else ''})"): raise RuntimeError(f"not on the screen: {t}")
        await asyncio.sleep(wait)

    async def mouse(self, kind, x, y, buttons=1, button="left", cc=1):
        await self.cmd("Input.dispatchMouseEvent", type=kind, x=x, y=y, button=button, buttons=buttons, clickCount=cc)

    async def press(self, x, y, button="left"):
        await self.mouse("mouseMoved", x, y, 0, "none")
        await self.mouse("mousePressed", x, y, 2 if button == "right" else 1, button); await self.mouse("mouseReleased", x, y, 0, button)

    async def double(self, x, y):
        for cc in (1, 2):
            await self.mouse("mousePressed", x, y, cc=cc); await self.mouse("mouseReleased", x, y, 0, cc=cc)

    async def drag(self, x0, y0, x1, y1, steps=8):
        await self.mouse("mouseMoved", x0, y0, 0, "none"); await self.mouse("mousePressed", x0, y0)
        for i in range(1, steps + 1):
            await self.mouse("mouseMoved", x0 + (x1 - x0) * i / steps, y0 + (y1 - y0) * i / steps); await asyncio.sleep(0.03)
        await self.mouse("mouseReleased", x1, y1, 0)

    async def box(self, sel, idx=0):
        """Position of the idx-th element matching sel: {x, y, w, h}."""
        return json.loads(await self.js("JSON.stringify((()=>{const r=[...document.querySelectorAll(%s)][%d].getBoundingClientRect(); return {x:r.x,y:r.y,w:r.width,h:r.height}})())" % (json.dumps(sel), idx)))

    async def type(self, text, idx=-1, within=""):
        """Replace the content of a visible text field (idx among those inside `within`; -1 = the last)."""
        await self.js("(()=>{const a=[...document.querySelectorAll(%s)].filter(e=>e.offsetParent); const i=a.at(%d); i.focus(); i.select(); return 1})()" % (json.dumps((within + " " + _TEXT).strip()), idx))
        await self.cmd("Input.insertText", text=text); await asyncio.sleep(0.2)

    async def choose(self, idx, text):
        """Choose an option, by its text or its value, of the idx-th visible <select> (main screen: 1 = Y axis, 2 = X axis)."""
        await self.js("(()=>{const s=[...document.querySelectorAll('select')].filter(e=>e.offsetParent)[%d]; const o=[...s.options].find(o=>o.textContent===%s||o.value===%s); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (idx, json.dumps(text), json.dumps(text)))

    async def axis(self, which, text):
        """Choose a parameter (by its text or value) on the "x" or "y" axis of the main plot. The Y axis list is the
        one that offers the histogram; the X axis list follows it."""
        r = await self.js("(()=>{const a=[...document.querySelectorAll('select')].filter(e=>e.offsetParent); const y=a.findIndex(s=>[...s.options].some(o=>o.value==='__hist__')); const s=a[y+%d]; const o=[...s.options].find(o=>o.textContent===%s||o.value===%s); if(!o) return [...s.options].map(o=>o.textContent).join('|'); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (1 if which == "x" else 0, json.dumps(text), json.dumps(text)))
        if r != 1: raise RuntimeError(f"{text} is not in the list: {r}")
        await asyncio.sleep(1)

    async def open_demo(self, folder=None, first="Control_1.fcs", count=4):
        """File > Open / Add: the four synthetic files, or every FCS file of another folder."""
        await self.click(_L["file"], "button"); await self.click(_L["open"])
        await self.until("document.querySelector('.path-row input')!==null", 10)
        await self.js("(()=>{const i=document.querySelector('.path-row input'); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value').set.call(i,%s); i.dispatchEvent(new Event('input',{bubbles:true})); i.form.requestSubmit(); return 1})()" % json.dumps(str(folder or DATA)))
        await self.until("[...document.querySelectorAll('button.entry')].some(e=>e.textContent.includes(%s))" % json.dumps(first), 15)
        await self.click(_L["addall"]); await self.until("document.querySelectorAll('.row.sample').length>=%d" % count, 120); await asyncio.sleep(2)
        # the panels under the plot closed (the browser profile remembers them), so that the whole plot is in view
        await self.js("[...document.querySelectorAll('button,summary')].filter(e=>e.offsetParent&&/^▾/.test(e.textContent.trim())&&e.textContent.trim().length>1&&e.textContent.length<60).forEach(e=>e.click())")
        await asyncio.sleep(0.8)


def run(body, size="1400,900"):
    """Write the data, open the screen in LANG, then run `await body(page)`."""
    DATA.mkdir(parents=True, exist_ok=True); OUT.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(["Control_1", "Control_2", "Treated_1", "Treated_2"]):
        if not (DATA / f"{name}.fcs").exists():
            synth.write_fcs(DATA / f"{name}.fcs", 60000, seed=i)
    try:
        urllib.request.urlopen(URL + "/api/state", timeout=2)
        sys.exit(f"Something already answers at {URL}. Choose another port.")
    except OSError:
        pass
    env = dict(os.environ, CYTOWB_DERIVED_DIR=str(WORK / "derived"), CYTOWB_UPLOAD_DIR=str(WORK / "uploads"), CYTOWB_CONFIG=str(WORK / "config"))
    server = subprocess.Popen([sys.executable, "-m", "cytowb.app", "--serve", "--port", URL.rsplit(":", 1)[1]], cwd=ROOT / "backend", env=env,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            urllib.request.urlopen(URL + "/api/state", timeout=2); break
        except OSError:
            time.sleep(0.3)
    else:
        server.terminate(); sys.exit("The server did not start.")
    chrome = subprocess.Popen(["google-chrome", "--headless=new", f"--remote-debugging-port={PORT}", f"--user-data-dir={WORK / 'profile'}", f"--lang={LANG}",
                               f"--window-size={size}", "--no-first-run", "about:blank"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    async def main():
        for _ in range(50):
            try:
                tabs = json.load(urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json")); break
            except Exception:
                await asyncio.sleep(0.2)
        page = next(t for t in tabs if t["type"] == "page")
        async with websockets.connect(page["webSocketDebuggerUrl"], max_size=80_000_000) as ws:
            p = Page(ws)
            await p.cmd("Page.enable"); await p.cmd("Runtime.enable")
            await p.cmd("Page.navigate", url=URL + "/"); await p.until("document.querySelector('.status')!==null"); await asyncio.sleep(1)
            if await p.js(f"[...document.querySelectorAll('button')].some(e=>e.textContent.trim()==={json.dumps(_L['switch'])})"):
                await p.click(_L["switch"], "button", wait=2)   # the button shows the other language
            await body(p)

    try:
        asyncio.run(main())
    finally:
        chrome.terminate(); server.terminate()
