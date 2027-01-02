"""Build the offline comparison or run the actual interactive Python loop on demo data."""

import argparse
from html import escape
import json
from pathlib import Path

from src.pilot.__main__ import DEMO
from src.pilot.card import audit_panel
from src.pilot.loop import QuoteLoop
from src.pilot.verify import verify


def start(strategy):
    sample = json.loads(DEMO.read_text())
    plan = sample["plan"]
    plan["strategy"] = strategy
    for q in plan["offers"].values():
        q.update(reply_seconds=0, hold="confirmed")
    return QuoteLoop(sample["snapshot"], plan, sample["as_of"], demo=True)


def play(strategy):
    loop = start(strategy)
    print("離線模擬 · 價格單位為美分 · 不會送出訊息")
    while not loop.closed:
        current = loop.current()
        print(json.dumps(current, ensure_ascii=False, indent=2))
        proposal = loop.ranked[0].proposal
        if not proposal.move.bid:
            break
        text = input("輸入供應商還價（整數美分）、deal、decline、exit 或 q，後面可加等待秒數，例如 960 0\n> ")
        if text.strip() == "q":
            break
        try:
            value, *seconds = text.split()
            wait = int(seconds[0]) if seconds else 0
            if wait < 0 or len(seconds) > 1:
                raise ValueError("Invalid delay")
            state = loop.receive(
                proposal,
                clock=current["clock"],
                at=current["as_of"] + wait,
                event="counter" if value.isdecimal() else value,
                price=int(value) if value.isdecimal() else None,
            )
            if state["closed"]:
                print("模擬成交，停止議價。")
        except ValueError as e:
            print(e)


def panel(strategy, event, price, wait):
    loop = start(strategy)
    sent = loop.ranked[0].proposal
    assert sent.move.seller == "C" and sent.move.price == 800 and sent.move.bid and not sent.bundle
    state = loop.receive(sent, clock=1, at=loop.pos.timing.now + wait, event=event, price=price)
    report = loop.explain()
    assert verify(report) == 1
    action = state["suggestion"]
    seat = escape(action["seller"])
    verb = "出價" if action["action"] == "bid" else "接受"
    title = "讀牌＋期望值" if strategy == "reader" else "只算期望值"
    first = report["audit"]["ranking"][0]
    line = "直接購買" if not first["bid"] else (f"接受 {first['accept_rate']:.1%}　退出 {first['walk_rate']:.1%}")
    return (
        f"""<article class="{strategy}"><small>{title}</small>
    <h2>{verb}給 {seat}　${action["price"] / 100:.2f}</h2>
    <p>{line}</p><hr><div>預期整單支出 <b>${first["expected"] / 100:,.2f}</b></div>
    <div>退出風險成本 <b>＋ ${first["risk"] / 100:,.2f}</b></div>
    <div>決策評分 <b>${first["score"] / 100:,.2f}</b></div></article>""",
        (f"<details><summary>核對{title}的每一步</summary>{audit_panel(report['audit'])}</details>"),
    )


def build():
    cases = [
        (
            "還 9.60",
            "counter",
            960,
            0,
            "只讓了 20% 的價差。若向 C 出 8.64，讀牌版估計接受率從整體的 30.4% 降至 24.9%，轉向 B。",
        ),
        ("還 9.00", "counter", 900, 0, "剛好各退一半。這可能是談判習慣，系統會參考同樣對半分的紀錄。"),
        ("還 8.50", "counter", 850, 0, "C 讓了 75% 的價差。兩個版本都選 C，但對再堅持一次原出價的風險判斷不同。"),
        (
            "拒絕但保價",
            "decline",
            None,
            0,
            "C 不接受 8 元，原價 10 元仍可買。系統記住這次拒絕，下一次向 C 出價必須高於 8 元。",
        ),
        ("五分鐘後拒絕", "decline", None, 300, "C 的報價剛好到期。A 和 B 還有兩小時與一小時有效，系統只移除 C。"),
        ("立即退出", "exit", None, 0, "C 主動退出，即使原本確認保價也不能再買。A 和 B 仍有效。"),
    ]
    buttons, views = [], []
    for i, (label, event, price, wait, note) in enumerate(cases):
        buttons.append(f'<button aria-pressed="{str(i == 0).lower()}">{label}</button>')
        ev, evidence = panel("ev", event, price, wait)
        reader, detail = panel("reader", event, price, wait)
        hidden = "hidden" if i else ""
        views.append(f"""<section {hidden}><p class="note">{note}</p>
        <div class="grid">{ev}{reader}</div><p>評分越低越好。兩個版本的機率估計不同，
        跨版本的評分差距不能當作實際省下的錢。</p>{detail}{evidence}</section>""")
    template = Path(__file__).with_name("reading_demo.html").read_text()
    return template.replace("<!--buttons-->", "".join(buttons)).replace("<!--views-->", "".join(views))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--play", choices=["reader", "ev", "rc2", "adaptive"])
    args = parser.parse_args()
    if args.play:
        play(args.play)
    else:
        Path("docs/demo/reading.html").write_text(build())
