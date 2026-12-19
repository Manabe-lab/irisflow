#!/usr/bin/env python3
"""Screenshots for chapter 4 of the manual. Usage and requirements: see irisshot.py."""
import asyncio, json
from irisshot import LANG, run

L = {"en": dict(rect="Rectangle", ellipse="Ellipse", polygon="Polygon", active="Active Gate", gate="Gate", apply="Apply to group", expand="Expand all"),
     "ja": dict(rect="矩形", ellipse="楕円", polygon="ポリゴン", active="選択中のゲート", gate="ゲート", apply="グループへ適用", expand="すべて開く")}[LANG]


async def body(p):
    c = await p.box("canvas")
    px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))

    async def tool(name):
        await p.js(f"document.querySelector('button[title^={json.dumps(L[name])}]').click()"); await asyncio.sleep(0.3)

    async def panel(want):  # open or close the panel of the selected gate under the plot
        head = "[...document.querySelectorAll('button')].filter(e=>e.offsetParent&&/^[▸▾]/.test(e.textContent.trim())&&e.textContent.includes(%s))[0]" % json.dumps(L["active"])
        if (await p.js(f"{head}.textContent.trim().startsWith('▾')")) != want:
            await p.js(f"{head}.click()"); await asyncio.sleep(1)

    async def named(name):
        await asyncio.sleep(1); await p.type(name); await p.click("OK", "button", wait=1)

    # 1 three kinds of gates on one plot
    await tool("rect"); await p.drag(*px(40000, 68000), *px(118000, 14000)); await named("Lymphocytes")
    await tool("ellipse"); await p.drag(*px(95000, 125000), *px(175000, 72000)); await named("Monocytes")
    await tool("polygon")
    pts = [(120000, 128000), (232000, 150000), (238000, 240000), (150000, 245000), (104000, 180000)]
    for q in pts[:-1]:
        await p.press(*px(*q)); await asyncio.sleep(0.25)
    await p.double(*px(*pts[-1])); await named("Granulocytes")
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch4-1-kinds")

    # 2 the right-click menu of a gate
    await panel(False)
    await p.press(*px(80000, 40000), "right"); await asyncio.sleep(0.7)
    await p.shot("ch4-2-menu")
    await p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
    await p.press(1330, 760); await asyncio.sleep(0.4)

    # 3 the panel of the selected gate, with the Boolean gates at its end
    await p.press(*px(80000, 40000)); await asyncio.sleep(0.6)
    await panel(True)
    await p.shot("ch4-3-active-gate")
    await panel(False)

    # 4 the gates on all samples; on the second sample one gate is then moved
    await p.click(L["gate"], "button"); await p.click(L["apply"], "[role=menuitem]", wait=2.5)
    await p.click(L["expand"], wait=1)
    i = await p.js("[...document.querySelectorAll('.row')].findIndex(e=>e.innerText.includes('Control_2'))")
    r = await p.box(".row", i)
    await p.press(r["x"] + 120, r["y"] + 14); await asyncio.sleep(1.5)   # the sample row: all events, with the gates
    await p.press(*px(55000, 22000)); await asyncio.sleep(0.5)            # select the gate (away from its label), then move it
    await p.drag(*px(55000, 22000), *px(67000, 30000)); await asyncio.sleep(1.5)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch4-4-per-sample")


async def start(p):
    await p.open_demo()
    await body(p)


run(start, size="1400,1000")
