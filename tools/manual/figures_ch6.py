#!/usr/bin/env python3
"""Screenshots for chapter 6 of the manual. Usage and requirements: see irisshot.py.

The data are written here with backend/tests/synth.py: 16 detectors, four dyes with overlapping spectra and
autofluorescence; four single-stain controls, an unstained control and one fully stained sample."""
import asyncio, json
from irisshot import LANG, WORK, run, synth

L = {"en": dict(tools="Tools", spectra="Spectra", range="Range", dye="Dye name", neg="Negative sample", add="Add as a dye", af="Add as autofluorescence",
                close="Close", resid="Compute residuals", ssm="Compute the spreading matrix", ok="OK"),
     "ja": dict(tools="ツール", spectra="スペクトル", range="範囲", dye="色素の名前", neg="陰性のサンプル", add="色素として追加", af="自家蛍光として追加",
                close="閉じる", resid="残差を計算", ssm="広がりの行列を計算", ok="OK")}[LANG]
SPEC = WORK / "spectral"
DYES = [("BV421", "D3-A"), ("FITC", "D6-A"), ("PE", "D9-A"), ("APC", "D13-A")]   # name given to each synthetic dye, its peak detector


async def body(p):
    await p.open_demo(SPEC, "Unstained.fcs", 6)

    async def sample(name):
        i = await p.js("[...document.querySelectorAll('.row.sample')].findIndex(e=>e.innerText.includes(%s))" % json.dumps(name))
        r = await p.box(".row.sample", i)
        await p.press(r["x"] + 120, r["y"] + r["h"] / 2); await asyncio.sleep(1.5)

    async def window():
        await p.click(L["tools"], "button"); await p.click(L["spectra"], "[role=menuitem]", wait=1.5)

    async def pick(label, text):   # a <select> of the window, found by its label
        await p.js("(()=>{const s=document.querySelector('.modal select[aria-label=%s]'); const o=[...s.options].find(o=>o.textContent.includes(%s)); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (json.dumps(label), json.dumps(text)))
        await asyncio.sleep(0.4)

    async def name(text):
        await p.js("(()=>{const i=document.querySelector('.modal input[aria-label=%s]'); i.focus(); i.select(); return 1})()" % json.dumps(L["dye"]))
        await p.cmd("Input.insertText", text=text); await asyncio.sleep(0.3)

    async def axis(which, text):   # the Y axis list is the one that offers the histogram; the X axis list follows it
        r = await p.js("(()=>{const a=[...document.querySelectorAll('select')].filter(e=>e.offsetParent); const y=a.findIndex(s=>[...s.options].some(o=>o.value==='__hist__')); const s=a[y+%d]; const o=[...s.options].find(o=>o.textContent===%s||o.value===%s); if(!o) return [...s.options].map(o=>o.textContent).join('|'); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (1 if which == "x" else 0, json.dumps(text), json.dumps(text)))
        if r != 1: raise RuntimeError(f"{text} is not in the list: {r}")
        await asyncio.sleep(1)

    for k, (dye, det) in enumerate(DYES):
        await sample(f"Single_{dye}")
        await axis("x", det); await axis("y", "__hist__"); await asyncio.sleep(0.8)
        c = await p.box("canvas")
        await p.js(f"document.querySelector('button[title^={json.dumps(L['range'])}]').click()"); await asyncio.sleep(0.3)
        await p.drag(c["x"] + c["w"] * 0.60, c["y"] + c["h"] * 0.5, c["x"] + c["w"] * 0.985, c["y"] + c["h"] * 0.5)
        await asyncio.sleep(1); await p.type(f"{dye}+"); await p.click(L["ok"], "button", wait=1.2)
        await p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        if k == 0:
            await p.mouse("mouseMoved", 5, 5, 0, "none"); await p.shot("ch6-1-positive")
        i = await p.js("[...document.querySelectorAll('.row')].findIndex(e=>e.innerText.trim().startsWith(%s))" % json.dumps(f"{dye}+"))
        r = await p.box(".row", i)
        await p.press(r["x"] + 140, r["y"] + r["h"] / 2); await asyncio.sleep(1.2)     # the population of the gate
        await window(); await name(dye); await pick(L["neg"], "Unstained")
        if k == 0:
            await p.shot("ch6-2-add")
        await p.click(L["add"], ".modal button", wait=1.5)
        await p.click(L["close"], ".modal button", wait=0.8)

    await sample("Unstained"); await window(); await name("AF")
    await p.click(L["af"], ".modal button", wait=1.5)
    await p.js("(()=>{const b=document.querySelector('.modal .unmix-body'); const s=b.querySelector('svg.spectra'); b.scrollTop+=s.getBoundingClientRect().top-b.getBoundingClientRect().top-40; return 1})()"); await asyncio.sleep(0.8)
    await p.shot("ch6-3-spectra")
    await p.click(L["close"], ".modal button", wait=0.8)

    # the fully stained sample: residuals and spreading
    await sample("Sample_1"); await window()
    await p.click(L["resid"], ".modal button", wait=3); await p.click(L["ssm"], ".modal button", wait=4)
    await p.js("(()=>{const b=document.querySelector('.modal .unmix-body'); const s=[...b.querySelectorAll('svg.spectra')].at(-1); b.scrollTop+=s.getBoundingClientRect().top-b.getBoundingClientRect().top-110; return 1})()"); await asyncio.sleep(0.8)
    await p.shot("ch6-4-residuals")
    await p.click(L["close"], ".modal button", wait=0.8)

    await axis("x", "BV421 (OLS)"); await axis("y", "FITC (OLS)"); await asyncio.sleep(1.5)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch6-5-unmixed")


SPEC.mkdir(parents=True, exist_ok=True)
for k, (dye, _) in enumerate(DYES):
    synth.write_spectral(SPEC / f"Single_{dye}.fcs", 20_000, 40 + k, (k,))
synth.write_spectral(SPEC / "Unstained.fcs", 20_000, 50, ())
synth.write_spectral(SPEC / "Sample_1.fcs", 40_000, 51)
run(body, size="1400,1000")
