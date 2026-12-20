#!/usr/bin/env python3
"""Screenshots for chapter 13 of the manual. Usage and requirements: see irisshot.py."""
import asyncio, json
from irisshot import LANG, run

L = {"en": dict(rect="Rectangle", quad="Quad", gate="Gate", apply="Apply to group", file="File", methods="Draft the Methods text",
                analysis="Analysis", addstat="Add Statistic", add="Add", close="Close"),
     "ja": dict(rect="矩形", quad="四分割", gate="ゲート", apply="グループへ適用", file="ファイル", methods="方法の文の下書き",
                analysis="解析", addstat="Add Statistic", add="追加", close="閉じる")}[LANG]
MODAL = ".modal"


async def body(p):
    await p.open_demo()
    c = await p.box("canvas")
    px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))
    tool = lambda name: p.js(f"document.querySelector('button[title^={json.dumps(L[name])}]').click()")

    # the gates of chapter 1 on all samples, and one kept statistic
    await tool("rect"); await asyncio.sleep(0.3)
    await p.drag(*px(40000, 68000), *px(118000, 14000)); await asyncio.sleep(1)
    await p.type("Lymphocytes"); await p.click("OK", "button", wait=1)
    await p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
    await p.double(*px(80000, 40000)); await asyncio.sleep(1.5)
    await p.choose(2, "Comp-CD4 : BV421-A"); await asyncio.sleep(0.8); await p.choose(1, "Comp-CD8 : APC-A"); await asyncio.sleep(1.5)
    c = await p.box("canvas")
    await tool("quad"); await asyncio.sleep(0.3)
    await p.press(c["x"] + c["w"] * 0.5, c["y"] + c["h"] * 0.5); await asyncio.sleep(1.5)
    await p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
    await p.click(L["gate"], "button"); await p.click(L["apply"], "[role=menuitem]", wait=2.5)
    await p.click(L["analysis"], "button"); await p.click(L["addstat"], "[role=menuitem]", wait=1.2)
    await p.click(L["add"], MODAL + " button", wait=1.2); await p.click(L["close"], MODAL + " button", wait=0.8)

    # the draft of the Methods text
    await p.click(L["file"], "button"); await p.click(L["methods"], "[role=menuitem]", wait=2.5)
    await p.until("document.querySelector('.methods-text') && document.querySelector('.methods-text').value.length > 100")
    await p.shot("ch13-1-methods")


run(body)
