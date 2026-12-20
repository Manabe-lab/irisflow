#!/usr/bin/env python3
"""Screenshots for chapter 7 of the manual. Usage and requirements: see irisshot.py."""
import asyncio, json
from irisshot import LANG, run

L = {"en": dict(rect="Rectangle", quad="Quad", gate="Gate", apply="Apply to group", table="Table Editor", addkw="Add / edit keyword", save="Save",
                heat="Heat map (", mean="Mean", choose="Choose columns", auto="Automatic (", graph="Graph…", xkw="Keyword of the X axis", split="Keyword that splits the lines",
                close="Close", analysis="Analysis", addstat="Add Statistic", add="Add"),
     "ja": dict(rect="矩形", quad="四分割", gate="ゲート", apply="グループへ適用", table="統計テーブル", addkw="キーワードを追加・変更", save="保存",
                heat="ヒートマップ(", mean="平均", choose="列を選ぶ", auto="自動(", graph="グラフ…", xkw="横軸のキーワード", split="線を分けるキーワード",
                close="閉じる", analysis="解析", addstat="Add Statistic", add="追加")}[LANG]
MODAL = ".modal"


async def body(p):
    await p.open_demo()
    c = await p.box("canvas")
    px = lambda fx, fy: (c["x"] + c["w"] * fx / 262144, c["y"] + c["h"] * (1 - fy / 262144))
    tool = lambda name: p.js(f"document.querySelector('button[title^={json.dumps(L[name])}]').click()")

    # keywords: a condition and a dose for every sample
    for i, (cond, dose) in enumerate([("Control", "1"), ("Control", "10"), ("Treated", "1"), ("Treated", "10")]):
        for key, value in (("Condition", cond), ("Dose", dose)):
            r = await p.box(".row.sample", i)
            await p.press(r["x"] + 120, r["y"] + r["h"] / 2, "right"); await asyncio.sleep(0.5)
            await p.click(L["addkw"], "*", wait=0.8)
            await p.type(key, 0, MODAL); await p.type(value, 1, MODAL)
            await p.click(L["save"], MODAL + " button", wait=1.2)
    r = await p.box(".row.sample", 0)
    await p.press(r["x"] + 120, r["y"] + r["h"] / 2); await asyncio.sleep(1.2)

    # the gates of chapter 1 on all samples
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

    # a statistic kept under a population (the fourth picture of the chapter)
    await p.click(L["analysis"], "button"); await p.click(L["addstat"], "[role=menuitem]", wait=1.2)
    await p.shot("ch7-4-add-statistic")

    await p.click(L["add"], MODAL + " button", wait=1.2); await p.click(L["close"], MODAL + " button", wait=0.8)

    async def tick(text, nth=0):   # a check box or radio button of the window, by the start of its label
        ok = await p.js("(()=>{const a=[...document.querySelectorAll('.modal label')].filter(e=>e.offsetParent&&e.textContent.trim().startsWith(%s)); const i=a[%d]&&a[%d].querySelector('input'); if(!i) return false; i.click(); return true})()" % (json.dumps(text), nth, nth))
        if not ok: raise RuntimeError(f"no box: {text}")
        await asyncio.sleep(0.7)

    async def pick(label, text):
        await p.js("(()=>{const s=document.querySelector('.modal select[aria-label=%s]'); const o=[...s.options].find(o=>o.textContent.includes(%s)); Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype,'value').set.call(s,o.value); s.dispatchEvent(new Event('change',{bubbles:true})); return 1})()" % (json.dumps(label), json.dumps(text)))
        await asyncio.sleep(0.6)

    # 1 the automatic table with a channel, a heat map and summary rows
    await p.click(L["table"], "button", wait=2)
    await tick("CD4"); await tick(L["heat"]); await tick(L["mean"], 1); await tick("SD", 1)
    await p.shot("ch7-1-automatic")

    # 2 the graph against a keyword
    await p.click(L["graph"], MODAL + " button", wait=1.5)
    await pick(L["xkw"], "Dose"); await pick(L["split"], "Condition")
    top = "[...document.querySelectorAll('.modal')].at(-1)"   # the graph window lies over the table
    await p.js(top + ".querySelectorAll('label input')[0].click()"); await asyncio.sleep(0.4)
    await p.js("[..." + top + ".querySelectorAll('label')].filter(e=>e.textContent.includes('Q3')&&e.textContent.includes('%'))[0].querySelector('input').click()"); await asyncio.sleep(1)
    await p.shot("ch7-2-graph")
    await p.js("[..." + top + ".querySelectorAll('button')].at(-1).click()"); await asyncio.sleep(0.8)

    # 3 a table whose columns are chosen one by one
    await tick(L["choose"]); await asyncio.sleep(0.5)
    for i in (1, 2, 4, 5):   # double-click: Lymphocytes, its statistic node, two quadrants
        r = await p.box(".modal .tt-row", i)
        await p.double(r["x"] + r["w"] / 2, r["y"] + r["h"] / 2); await asyncio.sleep(0.8)
    await p.mouse("mouseMoved", 5, 5, 0, "none")
    await p.shot("ch7-3-columns")
    await p.click(L["close"], MODAL + " button", wait=0.8)

run(body, size="1400,1300")
