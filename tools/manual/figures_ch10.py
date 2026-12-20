#!/usr/bin/env python3
"""Screenshots for chapter 10 of the manual. Usage and requirements: see irisshot.py.

The data are written here: six markers and five kinds of cells, two samples."""
import asyncio, json
import flowio
import numpy as np
from irisshot import LANG, WORK, run

L = {"en": dict(rect="Rectangle", analysis="Analysis", reduce="Dimensionality reduction", cluster="Clustering", results="Cluster results", calc="Calculate", steps="Show the analysis steps"),
     "ja": dict(rect="矩形", analysis="解析", reduce="次元圧縮", cluster="クラスタリング", results="クラスタの結果を見る", calc="計算", steps="解析の手順を表示")}[LANG]


HD = WORK / "highdim"
MARKERS = ["CD3", "CD4", "CD8", "CD19", "CD14", "CD56"]
DET = ["BV421-A", "FITC-A", "PE-A", "PE-Cy7-A", "APC-A", "APC-Cy7-A"]
KINDS = [  # share, FSC, SSC, markers that are positive
    (0.34, 80_000, 35_000, (0, 1)), (0.20, 80_000, 35_000, (0, 2)), (0.16, 78_000, 33_000, (3,)), (0.18, 125_000, 85_000, (4,)), (0.12, 85_000, 40_000, (5,))]


def write(path, n, seed, shift=0.0):
    rng = np.random.default_rng(seed)
    share = np.array([k[0] for k in KINDS]); share[1] += shift; share[0] -= shift
    kind = rng.choice(len(KINDS), n, p=share)
    fsc = rng.normal(np.array([k[1] for k in KINDS])[kind], 7_000); ssc = rng.normal(np.array([k[2] for k in KINDS])[kind], 5_000)
    fl = rng.normal(60, 150, (n, 6))
    for i, k in enumerate(KINDS):
        for m in k[3]:
            fl[kind == i, m] = rng.lognormal(np.log(18_000), 0.35, int((kind == i).sum()))
    ev = np.column_stack([fsc, ssc, fl, np.sort(rng.uniform(0, 600, n))])
    with open(path, "wb") as fh:
        flowio.create_fcs(fh, ev.astype(np.float32).flatten(), ["FSC-A", "SSC-A", *DET, "Time"], opt_channel_names=["", "", *MARKERS, ""])


async def body(p):
    await p.open_demo(HD, "Control.fcs", 2)

    async def menu(group, item):
        await p.click(L["analysis"], "button"); await p.click(L[group], "[role=menuitem]", wait=0.6)
        await p.click(item, "[role=menuitem]", wait=1.5)

    async def calc():
        await p.click(L["calc"], ".modal button", wait=1)
        await p.until("document.querySelector('.modal')===null", 600); await asyncio.sleep(2.5)

    # 1 the window of a method
    await menu("reduce", "UMAP")
    await p.shot("ch10-1-umap")
    await calc()

    # 2 clusters on the map
    await menu("cluster", "FlowSOM")
    await calc()
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch10-2-clusters")

    # 3 what the clusters are
    await p.click(L["analysis"], "button"); await p.click(L["results"], "[role=menuitem]", wait=4)
    await p.shot("ch10-3-results")

    # 4 the steps of the advanced analysis
    await p.js("[...document.querySelectorAll('button')].filter(e=>e.offsetParent)[%d].click()" % (await p.js("[...document.querySelectorAll('button')].filter(e=>e.offsetParent).findIndex(e=>e.textContent.trim()===%s)" % json.dumps(L["steps"]))))
    await asyncio.sleep(2)
    await p.js("[...document.querySelectorAll('button')].filter(e=>e.offsetParent&&e.textContent.trim().startsWith('1.'))[0].click()"); await asyncio.sleep(2.5)
    await p.shot("ch10-4-advanced")

HD.mkdir(parents=True, exist_ok=True)
write(HD / "Control.fcs", 20_000, 60)
write(HD / "Treated.fcs", 20_000, 61, shift=0.10)
run(body, size="1400,1000")
