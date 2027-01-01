"""Check every selectable path against the same arena used for held-out costs."""

import json
from pathlib import Path

from playwright.sync_api import sync_playwright
import pytest

from research.lab import EXAMPLES, OUTPUT, build, render, scenario
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import settle
from src.sim.market import EXIT_COST


def test_bundled_lab_is_reproducible():
    html = OUTPUT.read_text(encoding="utf-8")
    assert html == render()
    assert "/*SCENARIOS*/" not in html
    assert "default-src 'none'" in html
    assert '"floor":' not in html and '"draws":' not in html


@pytest.mark.parametrize("example", EXAMPLES)
def test_every_path_replays_in_the_arena(example):
    c = scenario(*example)
    initial = conservative(Book(c.board, c.packages, LIMITS)).start()
    agent = Negotiator(ClosingMenus(), EXIT_COST)
    tree = build(*example)
    nodes = tree["nodes"]
    seen = set()

    def verify(key, pos, path):
        assert key not in seen
        seen.add(key)
        node = nodes[key]
        assert node["clock"] == pos.board.clock == len(path)
        ranked = agent.rank(pos)
        assert node["considered"] == len(ranked)
        for i, action in enumerate(node["actions"]):
            [decision] = [
                d
                for d in ranked
                if (d.proposal.move.seller, d.proposal.move.bid, d.proposal.move.price, bool(d.proposal.bundle))
                == (action["seller"], action["bid"], action["price"], action["delivery"])
            ]
            assert (decision == ranked[0]) == (i == node["pick"])
            assert action["score"] == round(decision.score * c.packages.order.quantity)
            assert action["total"] == action["cash"] + action["funding"] + action["delay"]
            moves = path + [(decision.proposal, action["outcome"], action["reply"])]
            if "next" in action:
                verify(action["next"], pos.advance(decision.proposal, action["reply"]), moves)
            else:
                outcome = settle(c, lambda state, seq=moves: seq[state.board.clock][0], initial)
                assert moves == [(s.action, s.outcome, s.reply) for s in outcome.trace]
                assert action["total"] == outcome.cost.cash + outcome.cost.funding + outcome.cost.delay

    verify(0, initial, [])
    assert seen == set(range(len(nodes)))


@pytest.mark.parametrize(
    "path, separator, minus, translation",
    [
        ("README.md", "to", "-", "docs/README.zh-TW.md"),
        ("docs/README.zh-TW.md", "至", "−", "../README.md"),
    ],
)
def test_readme_claims_follow_reports(path, separator, minus, translation):
    def report(name):
        return json.loads(Path(f"results/core_v38_{name}.json").read_text())["groups"]

    test = report("replication")["all"]
    market = report("closing")
    improvement = 1 - test["brier"]["personal"] / test["brier"]["history"]
    readme = Path(path).read_text(encoding="utf-8")
    assert f"]({translation})" in readme
    assert f"{test['n']:,}" in readme and f"{improvement:.2%}" in readme
    for mode in ("original", "midpoint", "clearance"):
        mean, low, high = market[mode]["net"]
        row = f"| {mean:+.2f} | {low:+.2f} {separator} {high:+.2f} |"
        assert row.replace("-", minus) in readme
    assert f"{sum(v['wins'] + v['ties'] + v['losses'] for v in market.values()):,}" in readme


def test_local_ui_and_language_switch():
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 920}, offline=True)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(OUTPUT.as_uri())
        assert "$7.12" in page.inner_text("#preview")
        page.click("#play")
        assert "$8.85" in page.inner_text(".history")
        page.click("#lang")
        assert "已鎖定" in page.inner_text(".options")
        page.click("#play")
        page.click("#play")
        assert page.locator(".result .price").all_inner_texts() == ["$827.12", "$827.12"]
        page.click("#next")
        page.click("#play")
        assert "供應商退出" in page.inner_text(".history")
        page.click("#reset")
        assert not page.locator(".history").count()
        page.click("#lang")
        for width in (320, 390, 768, 1280):
            page.set_viewport_size({"width": width, "height": 930})
            for _ in range(2):
                for case in range(3):
                    page.select_option("#case", str(case))
                    assert page.evaluate("document.body.scrollWidth<=innerWidth"), (width, case)
                page.click("#lang")
        page.click(".choice:has(.plain)")
        page.click("#play")
        assert "$1,200.00" in page.inner_text(".result")
        assert "You spent less" in page.inner_text(".banner")
        page.click("#again")
        for _ in range(4):
            page.click("#play")
        assert page.locator(".result .price").all_inner_texts() == ["$1,200.00", "$1,200.00"]
        assert not errors
        browser.close()


def test_buyer_brief_last_bid_matches_planner():
    nodes = build(*EXAMPLES[0])["nodes"]
    node = nodes[0]
    for _ in range(2):
        node = nodes[node["actions"][node["pick"]]["next"]]
    bid = node["actions"][node["pick"]]
    assert (bid["price"], bid["samples"], bid["walk"]) == (783, 79, 0)
    assert round(bid["deal"] * bid["samples"]) == 72
    fallback, current = node["quotes"][:2]
    assert (fallback["total"], current["total"], bid["total"]) == (100590, 84321, 82712)
    assert bid["expected"] == bid["score"] == round((72 * 82712 + 7 * 100590) / 79) == 84296


def test_buyer_brief_compares_the_first_two_quotes_offline():
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(offline=True)
        page.goto(OUTPUT.with_name("brief.html").as_uri())
        for width in (320, 1280):
            page.set_viewport_size({"width": width, "height": 920})
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            assert "$13.03" in page.inner_text("#difference")
            assert page.locator(".win").get_attribute("id") == "b"
            page.locator("#days").press("Home")
            assert "$4.47" in page.inner_text("#difference")
            assert page.locator(".win").get_attribute("id") == "a"
            page.click("#reset")
            page.click("details summary")
            assert "$842.96" in page.inner_text("#formula")
            assert page.inner_text("#saved") == "$1,158.48"
            assert page.inner_text("#extra") == "$1,138.83"
            assert page.locator("#gainBar").bounding_box()["width"] > page.locator("#lossBar").bounding_box()["width"]
            assert "$0.25" in page.inner_text("#advice")
            page.locator("#wins").press("ArrowLeft")
            assert "$845.22" in page.inner_text("#formula")
            assert "$2.01" in page.inner_text("#advice")
            assert page.inner_text("#saved") == "$1,142.39"
            assert page.inner_text("#extra") == "$1,301.52"
            assert page.locator("#gainBar").bounding_box()["width"] < page.locator("#lossBar").bounding_box()["width"]
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            page.select_option("#hold", "confirmed")
            assert "$845.22" in page.inner_text("#formula")
            page.select_option("#wait", "0")
            assert "$0.00" in page.inner_text("#extra")
            assert "A, B, C" in page.inner_text("#fallback")
            page.locator("#wins").press("ArrowRight")
            assert "$828.55" in page.inner_text("#formula")
            assert "$14.66" in page.inner_text("#advice")
            page.locator("#wins").press("Home")
            assert page.locator("#gainBar").bounding_box()["width"] == 0
            page.select_option("#hold", "unknown")
            assert "A, C" in page.inner_text("#fallback")
            assert "$162.69" in page.inner_text("#advice")
            assert page.evaluate("document.body.scrollWidth <= innerWidth")
            page.click("details summary")
            page.click("#restore")
            page.click("#language")
        browser.close()


@pytest.mark.parametrize("language", ["zh-TW", "en"])
def test_buyer_journey_diagram_matches_negotiation(language):
    from xml.etree import ElementTree

    diagram = Path(f"docs/diagrams/negotiation-{language}.svg")
    root = ElementTree.parse(diagram).getroot()
    content = " ".join(t.text or "" for t in root.iter("{http://www.w3.org/2000/svg}text"))
    for concept in ("Simulation", "Probability", "Decision Tree", "Expected Value"):
        assert concept in content
    if language == "zh-TW":
        for concept in ("模擬運算", "機率估計", "決策樹", "期望值"):
            assert concept in content

    nodes = build(*EXAMPLES[0])["nodes"]
    node = nodes[0]
    for _ in range(2):
        bid = node["actions"][node["pick"]]
        assert bid["outcome"] == "counter"
        assert f"${bid['price'] / 100:.2f}" in content
        assert f"${bid['reply'] / 100:.2f}" in content
        node = nodes[bid["next"]]
    bid = node["actions"][node["pick"]]
    assert bid["outcome"] == "deal"
    now = min(q["total"] for q in node["quotes"])
    backup = min(q["total"] for q in node["quotes"] if q["through"] > node["clock"])
    for amount in (bid["price"], bid["total"], now, backup, bid["expected"], now - bid["expected"], backup - now):
        assert f"${amount / 100:,.2f}" in content
    for chance in (bid["deal"], 1 - bid["deal"]):
        assert f"{chance:.1%}" in content
