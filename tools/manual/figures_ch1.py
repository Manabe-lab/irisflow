#!/usr/bin/env python3
"""Screenshots for chapter 1 of the manual. Usage and requirements: see irisshot.py."""
import asyncio, json
from irisshot import LANG, run

L = {"en": dict(rect="Rectangle", quad="Quad", gate="Gate", apply="Apply to group", expand="Expand all", table="Table Editor"),
     "ja": dict(rect="矩形", quad="四分割", gate="ゲート", apply="グループへ適用", expand="すべて開く", table="統計テーブル")}[LANG]


async def body(p):
    # 1 open the four files
    await p.open_demo()
    await p.shot("ch1-1-main")

    # 2 a rectangle around the lymphocytes; the name box opens
    c = await p.box("canvas")
    px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))
    await p.js(f"document.querySelector('button[title^={json.dumps(L['rect'])}]').click()"); await asyncio.sleep(0.3)
    await p.drag(*px(40000, 68000), *px(118000, 14000)); await asyncio.sleep(1)
    await p.type("Lymphocytes")
    await p.shot("ch1-2-gate-name")
    await p.click("OK", "button", wait=1)

    # 3 into the population, CD4 against CD8, a quadrant gate
    await p.double(*px(80000, 40000)); await asyncio.sleep(1.5)
    await p.choose(2, "Comp-CD4 : BV421-A"); await asyncio.sleep(0.8); await p.choose(1, "Comp-CD8 : APC-A"); await asyncio.sleep(1.5)
    c = await p.box("canvas")
    await p.js(f"document.querySelector('button[title^={json.dumps(L['quad'])}]').click()"); await asyncio.sleep(0.3)
    await p.press(c["x"] + c["w"] * 0.5, c["y"] + c["h"] * 0.5); await asyncio.sleep(1.5)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch1-3-quadrants")

    # 4 the same gates on the other samples
    await p.click(L["gate"], "button"); await p.click(L["apply"], "[role=menuitem]", wait=2.5)
    await p.click(L["expand"], wait=1)
    await p.shot("ch1-4-group")

    # 5 the table of statistics
    await p.click(L["table"], "button", wait=2)
    await p.shot("ch1-5-table")


run(body)
