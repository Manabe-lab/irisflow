#!/usr/bin/env python3
"""Screenshots for chapter 2 of the manual. Usage and requirements: see irisshot.py."""
import asyncio
from irisshot import LANG, run

L = {"en": dict(newgroup="New group", match="Select matches", create="Create", addkw="Add / edit keyword", save="Save", all="All Samples"),
     "ja": dict(newgroup="グループ作成", match="一致を選ぶ", create="作成", addkw="キーワードを追加・変更", save="保存", all="All Samples")}[LANG]
MODAL = ".modal"


async def body(p):
    await p.open_demo()

    # 1 a group made from a condition on the sample name
    await p.click(L["newgroup"], "button", wait=0.8)
    await p.type("Treated", 0, MODAL); await p.type("Treated", 1, MODAL)
    await p.click(L["match"], "button", wait=0.5)
    await p.shot("ch2-1-group")
    await p.click(L["create"], MODAL + " button", wait=1.5)
    await p.click(L["all"], ".row", wait=1)

    # 2 a keyword on every sample, shown as a column
    for i in range(4):
        r = await p.box(".row.sample", i)
        await p.press(r["x"] + 120, r["y"] + r["h"] / 2, "right"); await asyncio.sleep(0.5)
        await p.click(L["addkw"], "*", wait=0.8)
        await p.type("Condition", 0, MODAL); await p.type("Control" if i < 2 else "Treated", 1, MODAL)
        if i == 0:
            await p.shot("ch2-2-keyword")
        await p.click(L["save"], MODAL + " button", wait=1.2)
    await p.mouse("mouseMoved", 700, 500, 0, "none")
    await p.shot("ch2-3-list")


run(body)
