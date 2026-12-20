#!/usr/bin/env python3
"""Screenshots for chapter 8 of the manual. Usage and requirements: see irisshot.py.

Besides the four demo files, a bead file is written here: a blank bead and four peaks of known brightness."""
import asyncio, json, sys, urllib.request
import flowio
import numpy as np
from irisshot import LANG, ROOT, URL, WORK, run, synth
sys.path.insert(0, str(ROOT / "backend"))
from cytowb.transforms import TransformSpec, to_display  # noqa: E402

L = {"en": dict(analysis="Analysis", derived="Derived parameters", kinetics="Kinetics", dname="Name of the derived parameter", dexpr="Expression of the derived parameter",
                table="Table Editor", calib="Calibration (MESF / ABC)", new="New", range="Range", ok="OK", close="Close", bead="Bead sample", param="Parameter of the calibration"),
     "ja": dict(analysis="解析", derived="派生パラメータ", kinetics="キネティクス", dname="派生パラメータの名前", dexpr="派生パラメータの数式",
                table="統計テーブル", calib="検量線(MESF / ABC)", new="新規", range="範囲", ok="OK", close="閉じる", bead="ビーズのサンプル", param="検量線のパラメータ")}[LANG]
QUANT = WORK / "quant"
PEAKS = [("Blank", 60, None), ("Peak 1", 900, "4100"), ("Peak 2", 4_500, "20500"), ("Peak 3", 21_000, "98000"), ("Peak 4", 95_000, "445000")]   # name, brightness, molecules on the sheet


def write_beads(path, n=25_000, seed=7):
    rng = np.random.default_rng(seed)
    k = rng.integers(0, len(PEAKS), n)
    mu = np.array([b for _, b, _ in PEAKS], dtype=float)[k]
    pe = np.where(k == 0, rng.normal(60, 45, n), rng.lognormal(np.log(mu), 0.07))
    ev = np.column_stack([rng.normal(60_000, 4_000, n), rng.normal(30_000, 3_000, n), pe, rng.normal(40, 150, n), np.sort(rng.uniform(0, 1e5, n))])
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.astype(np.float32).flatten(), synth.CHANNELS, opt_channel_names=synth.LABELS)


async def body(p):
    await p.open_demo(QUANT, "Beads.fcs", 5)

    async def field(label, text):
        await p.js("(()=>{const i=document.querySelector('.modal [aria-label=%s]'); i.focus(); i.select&&i.select(); return 1})()" % json.dumps(label))
        await p.cmd("Input.insertText", text=text); await asyncio.sleep(0.3)

    async def sample(name):
        i = await p.js("[...document.querySelectorAll('.row.sample')].findIndex(e=>e.innerText.includes(%s))" % json.dumps(name))
        r = await p.box(".row.sample", i)
        await p.press(r["x"] + 120, r["y"] + r["h"] / 2); await asyncio.sleep(1.5)

    async def axis(which, text):
        r = await p.js("(()=>{const a=[...document.querySelectorAll('select')].filter(e=>e.offsetParent); const y=a.findIndex(s=>[...s.options].some(o=>o.value==='__hist__')); const s=a[y+%d]; const o=[...s.options].find(o=>o.textContent===%s||o.value===%s); if(!o) return [...s.options].map(o=>o.value).join('|'); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (1 if which == "x" else 0, json.dumps(text), json.dumps(text)))
        if r != 1: raise RuntimeError(f"{text} is not in the list: {r}")
        await asyncio.sleep(1)

    # 1 a derived parameter
    await sample("Control_1")
    await p.click(L["analysis"], "button"); await p.click(L["derived"], "[role=menuitem]", wait=1.2)
    await field(L["dname"], "CD4 / CD8"); await field(L["dexpr"], "[BV421-A] / [APC-A]")
    await p.shot("ch8-1-derived")
    await p.click(L["close"], ".modal button", wait=0.8)

    # 2 kinetics
    await p.click(L["analysis"], "button"); await p.click(L["kinetics"], "[role=menuitem]", wait=2.5)
    await p.shot("ch8-2-kinetics")
    await p.click(L["close"], ".modal button", wait=0.8)

    # 3 the bead peaks gated on a histogram, then the calibration line
    await sample("Beads"); await axis("x", "BV421-A"); await axis("y", "__hist__")
    spec = TransformSpec(**{k: v for k, v in json.load(urllib.request.urlopen(URL + "/api/state"))["transforms"]["BV421-A"].items() if k in TransformSpec.model_fields})
    c = await p.box("canvas")
    for name, b, _ in PEAKS:
        lo, hi = to_display(spec, np.array([-150.0, 250.0] if name == "Blank" else [b * 0.72, b * 1.4]))
        await p.js(f"document.querySelector('button[title^={json.dumps(L['range'])}]').click()"); await asyncio.sleep(0.3)
        await p.drag(c["x"] + c["w"] * lo, c["y"] + c["h"] * 0.4, c["x"] + c["w"] * hi, c["y"] + c["h"] * 0.4)
        await asyncio.sleep(1); await p.type(name); await p.click(L["ok"], "button", wait=1)
        await p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch8-3-beads")
    await p.click(L["table"], "button", wait=1.5); await p.click(L["calib"], ".modal button", wait=1.5)
    top = "[...document.querySelectorAll('.modal')].at(-1)"
    await p.js("[..." + top + ".querySelectorAll('button')].find(e=>e.textContent.trim().endsWith(%s)).click()" % json.dumps(L["new"])); await asyncio.sleep(1.5)
    for label, text in ((L["bead"], "Beads"), (L["param"], "BV421-A")):
        await p.js("(()=>{const s=%s.querySelector('select[aria-label=%s]'); const o=[...s.options].find(o=>o.textContent.includes(%s)); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (top, json.dumps(label), json.dumps(text)))
        await asyncio.sleep(1.2)
    for i, (_, _, value) in enumerate(PEAKS):
        if value:
            await p.js("(()=>{const i=[...%s.querySelectorAll('input.calib-value')][%d]; i.focus(); i.select(); return 1})()" % (top, i))
            await p.cmd("Input.insertText", text=value)
            await p.js("document.activeElement.blur()"); await asyncio.sleep(1)
    await asyncio.sleep(1.5)
    await p.shot("ch8-4-calibration")


QUANT.mkdir(parents=True, exist_ok=True)
for i, name in enumerate(["Control_1", "Control_2", "Treated_1", "Treated_2"]):
    if not (QUANT / f"{name}.fcs").exists():
        synth.write_fcs(QUANT / f"{name}.fcs", 60000, seed=i)
write_beads(QUANT / "Beads.fcs")
run(body, size="1400,1000")
