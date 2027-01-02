"""Reconcile the last-bid demo with independent branch arithmetic and offline rendering."""

from itertools import product
from math import fsum

from playwright.sync_api import sync_playwright
import pytest

from research.downside_demo import BID, FREIGHTS, HOLDS, PAGE, WAITS, WEIGHTS, build, example, project


def test_last_bid_demo_rebuilds_and_prices_only_positive_deviations():
    assert PAGE.read_bytes() == build().encode("utf-8")
    for hold, wait, freight in product(HOLDS, WAITS, FREIGHTS):
        previous = None
        for weight in WEIGHTS:
            record = example(hold, wait, freight, weight)
            assert record["strategy"] == "dynamic" and record["clock"] == 2
            assert record["audit"]["exit_fee"] == 0 and not record["automatic_execution"]
            case = project(record)
            branches, d = case["branches"], case["downside"]
            assert d["anchor"] == record["immediate"]["total"] == 99000
            assert d["weight_bps"] == weight
            assert case["bid"] == BID
            assert previous is None or branches == previous
            previous = branches
            assert fsum(b["probability"] for b in branches) == pytest.approx(1)
            assert {b["event"] for b in branches} == {"accept", "held" if hold == "confirmed" else "no_deal", "exit"}
            for b in branches:
                assert b["loss"] == pytest.approx(max(0, b["cost"] - d["anchor"]))
                if b["event"] == "accept":
                    assert b["cost"] == 94100 and b["seller"] == "B"
                elif b["event"] == "held":
                    assert b["cost"] == 99000 and b["seller"] == "B"
                elif wait:
                    assert b["cost"] == 120000 and b["seller"] is None
                else:
                    assert b["cost"] == 100231 + freight and b["seller"] == "C"
            total = fsum(b["probability"] * b["cost"] for b in branches)
            loss = fsum(b["probability"] * b["loss"] for b in branches)
            assert case["expected"] == pytest.approx(total)
            assert d["loss"] == pytest.approx(loss)
            assert d["worst"] == pytest.approx(max(b["loss"] for b in branches))
            assert d["probability"] == pytest.approx(fsum(b["probability"] for b in branches if b["loss"] > 0))
            assert d["premium"] == pytest.approx(weight / 10000 * loss)
            assert case["score"] == pytest.approx(total + d["premium"])
            assert case["best_score"] == pytest.approx(min(case["score"], d["anchor"]))
            assert record["suggestion"]["action"] == ("bid" if case["score"] < d["anchor"] else "accept")
    assert example("released", 600, 0, 2500)["suggestion"]["action"] == "bid"
    assert example("released", 600, 0, 10000)["suggestion"]["action"] == "accept"


def test_last_bid_demo_switches_every_scenario_offline():
    def money(cents):
        return f"${cents / 100:,.2f}"

    with sync_playwright() as api:
        browser = api.chromium.launch()
        page = browser.new_page(offline=True)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(PAGE.as_uri())
        page.locator("summary").click()
        for width in (320, 768, 1280):
            page.set_viewport_size({"width": width, "height": 920})
            for hold, wait, freight in product(HOLDS, WAITS, FREIGHTS):
                for name, value in (("hold", hold), ("wait", wait), ("freight", freight)):
                    page.locator(f'#{name} button[value="{value}"]').click()
                for weight in WEIGHTS:
                    page.locator(f'#weight button[value="{weight}"]').click()
                    case = project(example(hold, wait, freight, weight))
                    for key in ("expected", "score", "premium", "worst", "loss"):
                        value = case[key] if key in case else case["downside"][key]
                        assert money(value) in page.locator("#" + key).inner_text()
                    assert f"{case['downside']['probability']:.2%}" == page.locator("#probability").inner_text()
                    assert money(case["score"]) in page.locator("#comparison .selected").inner_text()
                    action = "立即向 B 買入" if case["suggested"]["action"] == "accept" else "向 B 出 $9.27"
                    assert page.locator("#recommendation").inner_text() == action
                    assert page.locator("#branches article").count() == 3
                    branch_text = page.locator("#branches").inner_text()
                    for b in case["branches"]:
                        assert f"{b['probability']:.2%}" in branch_text and money(b["cost"]) in branch_text
                    page.locator('#cap button[value="on"]').click()
                    capped = example(hold, wait, freight, weight, cap=5000)
                    expected = "立即向 B 買入" if capped["suggestion"]["action"] == "accept" else "向 B 出 $9.27"
                    assert page.locator("#recommendation").inner_text() == expected
                    assert ("超出 $50" in page.locator("#reason").inner_text()) == (case["downside"]["worst"] > 5000)
                    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
                    page.locator('#cap button[value="off"]').click()
        assert not errors
        browser.close()
