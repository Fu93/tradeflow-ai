"""Rebuild the standalone examples, verifying every recommendation against public inputs."""

from pathlib import Path

from research.reading_demo import start
from src.pilot.card import audit_panel, confidence_note
from src.pilot.verify import verify

CASES = (
    ("回 9.00", 800, 900, 0, "各退一半。看看以往遇到這種回覆時，參考讓步模式能否看得更準。"),
    ("回 9.20", 800, 920, 0, "對方讓了價差的四成。這次採用整體機率，因為過去讀牌的平均誤差反而較大。"),
    ("回 8.50", 800, 850, 0, "大幅讓價也有可能看錯。檢查過往的成交與退出預測，看看平均差了多少。"),
    ("回 8.10", 800, 810, 0, "對方幾乎接受我方的價錢。類似出價的驗證紀錄太少，先保留判斷。"),
    ("改出 7.50", 750, 878, 0, "買方改出 7.50。兩種方法都高估重出 7.50 的成交機會，因此排除這個選項。"),
    ("拒絕但保價", 800, None, 0, "C 立即拒絕折扣，仍願按原價出售。不能將拒絕當成新一輪讓價。"),
    ("等五分鐘", 800, None, 300, "同樣拒絕折扣，這次 C 的原價已到期。只比較仍有效的選項。"),
)


def example(arm, bid, reply, wait):
    loop = start(arm)
    sent = next(
        d.proposal
        for d in loop.ranked
        if d.proposal.move.seller == "C" and d.proposal.move.price == bid and not d.proposal.bundle
    )
    loop.receive(
        sent, clock=1, at=loop.pos.timing.now + wait, event="decline" if reply is None else "counter", price=reply
    )
    record = loop.explain()
    if verify(record) != 1:
        raise ValueError("Unverified scenario")
    return record


def build():
    buttons, views = [], []
    for i, (label, bid, reply, wait, note) in enumerate(CASES):
        buttons.append(f'<button aria-pressed="{str(i == 0).lower()}">{label}</button>')
        cards, details = [], []
        for arm, title in (("adaptive", "逐筆檢查讀牌"), ("ev", "只算整體期望值"), ("rc2", "RC2 原策略")):
            report = example(arm, bid, reply, wait)
            audit = report["audit"]
            row = audit["ranking"][0]
            verb = "出價" if row["bid"] else "接受"
            tag = ""
            if arm == "adaptive":
                info = report["confidence"]
                tag = {"reader": "採用讀牌", "ev": "採用整體機率", "purchase": "直接購買"}[info["choice"]]
                reason = confidence_note(info)
                for excluded in audit["unsupported"]:
                    if excluded.get("reason") == "both_optimistic":
                        reason += (
                            f"<h3>為何不再向 {excluded['seller']} 出 {excluded['price'] / 100:.2f}？</h3>"
                            + confidence_note(excluded["confidence"])
                        )
            cards.append(f"""<article><small>{title}</small><h2>{verb} {row["seller"]}　${row["price"] / 100:.2f}</h2>
            <b>{tag}</b><p>預期支出　${row["expected"] / 100:,.2f}<br>
            退出風險　${row["risk"] / 100:,.2f}<br>合計評分　${row["score"] / 100:,.2f}</p></article>""")
            details.append(f"<details><summary>核對{title}的出價與計算</summary>{audit_panel(audit)}</details>")
        response = f"回 ${reply / 100:.2f}" if reply is not None else "拒絕折扣"
        hidden = "hidden" if i else ""
        views.append(f"""<section {hidden}><p class="note">我方出 ${bid / 100:.2f} → C {response}。{note}</p>
        <div class="grid">{"".join(cards)}</div><h2>這次推薦的理由</h2>{reason}
        <p>同一個版本內，合計評分越低越好。各版本的預測會不同，評分差距不能當作實際節省。</p>{"".join(details)}</section>""")
    template = Path(__file__).with_suffix(".html").read_text()
    return template.replace("<!--buttons-->", "".join(buttons)).replace("<!--views-->", "".join(views))


if __name__ == "__main__":
    Path("docs/demo/confidence.html").write_text(build())
