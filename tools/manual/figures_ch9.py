#!/usr/bin/env python3
"""Screenshots for chapter 9 of the manual. Usage and requirements: see irisshot.py."""
import asyncio, json
from irisshot import LANG, run

L = {"en": dict(rect="Rectangle", quad="Quad", gate="Gate", apply="Apply to group", tolayout="To layout", back="Back to graphs", arrange="Arrange", batch="Create batch report", one="Show one sample", anc="Ancestry", backgate="Backgate"),
     "ja": dict(rect="矩形", quad="四分割", gate="ゲート", apply="グループへ適用", tolayout="レイアウトへ", back="グラフに戻る", arrange="整列", batch="バッチレポートを作る", one="1 サンプル表示にする", anc="上流", backgate="バックゲート")}[LANG]


async def body(p):
    await p.open_demo()
    c = await p.box("canvas")
    px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))
    tool = lambda name: p.js(f"document.querySelector('button[title^={json.dumps(L[name])}]').click()")
    esc = lambda: p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)

    await tool("rect"); await asyncio.sleep(0.3)
    await p.drag(*px(40000, 68000), *px(118000, 14000)); await asyncio.sleep(1)
    await p.type("Lymphocytes"); await p.click("OK", "button", wait=1); await esc()
    await p.click(L["tolayout"], "button", wait=2); await p.click(L["back"], "button", wait=2.5)   # the scatter plot with its gate
    await p.double(*px(80000, 40000)); await asyncio.sleep(2.5)
    await p.axis("x", "Comp-CD4 : BV421-A"); await p.axis("y", "Comp-CD8 : APC-A"); await asyncio.sleep(1)
    c = await p.box("canvas")
    await tool("quad"); await asyncio.sleep(0.3)
    await p.press(c["x"] + c["w"] * 0.5, c["y"] + c["h"] * 0.5); await asyncio.sleep(1.5); await esc()
    await p.click(L["gate"], "button"); await p.click(L["apply"], "[role=menuitem]", wait=2.5)

    top = lambda: p.js("[...document.querySelectorAll('*')].filter(e=>e.scrollTop>0).forEach(e=>{e.scrollTop=0}); 1")

    # 1 the two plots on the page
    await p.click(L["tolayout"], "button", wait=2)
    await p.click(L["arrange"], "button", wait=1.5); await top(); await asyncio.sleep(0.6)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch9-1-layout")

    # 2 the gates that lead to the population, with the population overlaid in colour
    await p.click(L["anc"], "button", wait=2); await p.click(L["backgate"], "button", wait=2.5); await top(); await asyncio.sleep(0.5)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch9-2-ancestry")

    # 3 the same page for every sample of the group
    await p.click(L["batch"], "button", wait=4); await top(); await asyncio.sleep(0.6)
    await p.shot("ch9-3-batch")


run(body, size="1400,1000")
