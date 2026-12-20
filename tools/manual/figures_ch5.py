#!/usr/bin/env python3
"""Screenshots for chapter 5 of the manual. Usage and requirements: see irisshot.py.

The data are written here: three single-stain controls, an unstained control and one fully stained tube,
three detectors, no matrix in the files."""
import asyncio, json
import flowio
import numpy as np
from irisshot import LANG, WORK, run

L = {"en": dict(tools="Tools", wizard="Compensation from single-stain controls", apply="Apply the computed matrix", ssm="Compute the spillover spreading matrix",
                matrix="Compensation matrix", close="Close"),
     "ja": dict(tools="ツール", wizard="単染色コントロールから補正行列を計算", apply="計算した行列を適用", ssm="広がりの行列を計算",
                matrix="蛍光補正の行列", close="閉じる")}[LANG]
DET = ["FITC-A", "PE-A", "APC-A"]
TRUE = np.array([[1.0, 0.22, 0.01], [0.04, 1.0, 0.08], [0.0, 0.03, 1.0]])   # rows = dyes, columns = detectors
COMP = WORK / "comp"


def write(path, n, seed, stained):
    rng = np.random.default_rng(seed)
    ab = np.zeros((n, 3))
    for k in stained:
        ab[:, k] = np.where(rng.random(n) < 0.4, rng.lognormal(np.log(25_000), 0.4, n), 0.0)
    raw = ab @ TRUE + rng.normal(120, 60, (n, 3))
    ev = np.column_stack([rng.normal(90_000, 9_000, n), rng.normal(45_000, 6_000, n), raw])
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.astype(np.float32).flatten(), ["FSC-A", "SSC-A", *DET], opt_channel_names=["", "", "CD3", "CD4", "CD8"])


async def body(p):
    await p.open_demo(COMP, "Comp_APC.fcs", 5)
    modal = lambda: p.js("document.querySelector('.modal')!==null")

    # 1 the wizard: controls and the lines that separate positive from negative
    await p.click(L["tools"], "button"); await p.click(L["wizard"], "[role=menuitem]", wait=1)
    await p.until("document.querySelectorAll('.wiz-hist').length>=3", 30); await asyncio.sleep(1)
    await p.shot("ch5-1-wizard")

    # 2 the matrix and the spillover spreading matrix
    await p.click(L["ssm"], ".modal button", wait=3)
    await p.js("(()=>{const b=document.querySelector('.modal .unmix-body'); b.scrollTop=b.scrollHeight; return 1})()"); await asyncio.sleep(0.6)
    await p.shot("ch5-2-matrix")
    await p.click(L["apply"], ".modal button", wait=2.5)
    if await modal():
        await p.click(L["close"], ".modal button", wait=0.8)

    # 3 the matrix editor on the fully stained tube, with the plots for checking
    i = await p.js("[...document.querySelectorAll('.row.sample')].findIndex(e=>e.innerText.includes('Tube_001'))")
    r = await p.box(".row.sample", i)
    await p.press(r["x"] + 120, r["y"] + r["h"] / 2); await asyncio.sleep(1.5)
    await p.click(L["tools"], "button"); await p.click(L["matrix"], "[role=menuitem]", wait=2.5)
    await p.shot("ch5-3-editor")
    await p.click(L["close"], ".modal button", wait=0.8)

    # 4 the same tube on PE against FITC, compensated
    names = await p.js("JSON.stringify([...document.querySelectorAll('select')].filter(e=>e.offsetParent).map(s=>[...s.options].map(o=>o.value).slice(0,12)))")
    print(names)
    await p.choose(1, "PE-A"); await asyncio.sleep(0.8); await p.choose(2, "FITC-A"); await asyncio.sleep(2)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch5-4-plot")


COMP.mkdir(parents=True, exist_ok=True)
for k, name in enumerate(["Comp_FITC", "Comp_PE", "Comp_APC"]):
    write(COMP / f"{name}.fcs", 20_000, 10 + k, (k,))
write(COMP / "Unstained.fcs", 20_000, 20, ())
write(COMP / "Tube_001.fcs", 30_000, 30, (0, 1, 2))
run(body, size="1400,1000")
