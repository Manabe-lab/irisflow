#!/usr/bin/env python3
"""Screenshots for chapter 3 of the manual. Usage and requirements: see irisshot.py."""
import asyncio, json
from irisshot import LANG, run

L = {"en": dict(rect="Rectangle", display="Display:", cbp="Colour by population", pseudo="Pseudocolor", xform="Transform of the X axis", custom="Customize Axis",
                cancel="Cancel", overlay="Overlay the group", analysis="Analysis", nxn="N × N plots", gate="Gate", apply="Apply to group"),
     "ja": dict(rect="矩形", display="表示方法:", cbp="集団で色分け", pseudo="擬似カラー", xform="X 軸", custom="軸をカスタマイズ",
                cancel="キャンセル", overlay="グループを重ねる", analysis="解析", nxn="N × N", gate="ゲート", apply="グループへ適用")}[LANG]


async def body(p):
    async def button(title):  # a button of the plot, found by the start of its tool tip
        if not await p.js("(()=>{const b=[...document.querySelectorAll('button')].filter(e=>e.offsetParent&&(e.title||'').startsWith(%s))[0]; if(!b) return false; b.click(); return true})()" % json.dumps(title)):
            raise RuntimeError(f"no button: {title}")
        await asyncio.sleep(0.8)

    async def close_menu():
        await p.cmd("Input.dispatchKeyEvent", type="keyDown", key="Escape", code="Escape", windowsVirtualKeyCode=27)
        await p.press(1330, 700); await asyncio.sleep(0.4)

    await p.open_demo()
    c = await p.box("canvas")
    px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))
    await p.js(f"document.querySelector('button[title^={json.dumps(L['rect'])}]').click()"); await asyncio.sleep(0.3)
    await p.drag(*px(40000, 68000), *px(118000, 14000)); await asyncio.sleep(1)
    await p.type("Lymphocytes"); await p.click("OK", "button", wait=1)
    await p.click(L["gate"], "button"); await p.click(L["apply"], "[role=menuitem]", wait=2.5)   # every sample has the gate, for the overlay

    # 1 the list of displays
    await button(L["display"])
    await p.shot("ch3-1-display")

    # 2 the events of a population in colour on the plot of its parent
    await p.click(L["cbp"], "*", wait=1.2)
    # the population in the list of the menu (the same name is in the tree at the left and on the gate)
    await p.js("(()=>{const t=[...document.querySelectorAll('*')].filter(e=>e.offsetParent&&e.children.length==0&&e.textContent.trim()==='Lymphocytes'&&!e.closest('.row')&&e.getBoundingClientRect().y<520).pop(); const box=t.parentElement.querySelector('input[type=checkbox]')||t.parentElement.parentElement.querySelector('input[type=checkbox]'); (box||t).click(); return 1})()")
    await asyncio.sleep(1.5)
    await p.shot("ch3-2-colour-by-population")
    # "◂ Display" at the top of the menu goes back to the list of displays (the Y axis box has a ◂ too, further left)
    back = "[...document.querySelectorAll('button,div,span')].filter(e=>e.offsetParent&&e.textContent.trim().startsWith('◂')&&e.textContent.trim().length<24&&e.getBoundingClientRect().x>700).pop()"
    if not await p.js(f"!!{back}"):   # the menu closed: open it again
        await button(L["display"])
    if await p.js(f"!!{back}"):
        await p.js(f"{back}.click()"); await asyncio.sleep(0.6)
    await p.click(L["pseudo"], "*", wait=1); await close_menu()

    # 3 the axis window, for a fluorescence parameter inside the gate
    await p.double(*px(80000, 40000)); await asyncio.sleep(1.5)
    await p.choose(2, "Comp-CD4 : BV421-A"); await asyncio.sleep(1)
    await button(L["xform"]); await p.click(L["custom"], "*", wait=1.5)
    await p.shot("ch3-3-axis")
    await p.click(L["cancel"], ".modal button", wait=0.8)

    # 4 a histogram with all samples of the group overlaid
    await p.choose(1, "__hist__")   # the Y axis box: "Histogram"; await asyncio.sleep(1.5)
    await p.js("[...document.querySelectorAll('label')].filter(e=>e.offsetParent&&e.textContent.includes(%s))[0].querySelector('input').click()" % json.dumps(L["overlay"])); await asyncio.sleep(2)
    await p.shot("ch3-4-histogram-overlay")

    # 5 all pairs of parameters
    await p.click(L["analysis"], "button"); await p.click(L["nxn"], "[role=menuitem]", wait=1.5)
    await p.js("[...document.querySelectorAll('.modal input[type=checkbox]')].filter(e=>!e.checked).forEach(e=>e.click())")   # the scatter parameters too
    await asyncio.sleep(3)
    await p.shot("ch3-5-nxn")


run(body, size="1400,1000")
