"""Reproduce the offline page and verify every public example against the buyer's forecast."""

import json

from playwright.sync_api import sync_playwright
import pytest

from research.acceptance_demo import FIRST, OPENING, PAGE, ROOT, build, examples
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.closing import ClosingMenus


def test_offline_acceptance_examples_are_reproducible_legal_and_explained():
    assert PAGE.read_bytes() == build().encode("utf-8")
    assert FIRST in {a.price for a in OPENING.actions() if a.kind == "bid"}
    cases = examples()
    assert set(cases) == {0, 4}
    for orders, scenario in cases.items():
        menus = AcceptanceMenus([("B", ("price", 20, "split"))] * orders)
        for reply, bids in scenario["responses"].items():
            state = OPENING.after(FIRST, reply)
            assert set(bids) == {a.price for a in state.actions() if a.kind == "bid"}
            for price, case in bids.items():
                row = ClosingMenus().forecast(state, price, ())
                revised = menus.for_seller("B", state, ()).forecast(state, price, ())
                assert case["raw"] == row[1] and case["deal"] == revised[1] and case["walk"] == revised[2]
                if case["reason"] == "matched":
                    assert case["attempts"][case["level"]] == case["support"] >= 60
                    assert case["deal"] == pytest.approx((case["deals"] + 20 * row[1]) / (case["support"] + 20))
                else:
                    assert case["reason"] == "sparse" and revised == row
                    assert all(n is None or n < 60 for n in case["attempts"])
    assert cases[0]["responses"][873][829]["deal"] < cases[0]["responses"][873][829]["raw"]
    assert cases[0]["responses"][940][799]["deal"] > cases[0]["responses"][940][799]["raw"]
    assert cases[4]["responses"][788][776]["reason"] == "sparse"


def test_acceptance_page_works_offline_with_details_open():
    cases = examples()
    probe = json.loads((ROOT / "results/acceptance_probe.json").read_text())["all"]
    with sync_playwright() as api:
        browser = api.chromium.launch()
        page = browser.new_page(offline=True)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(PAGE.as_uri())
        for summary in page.locator("summary").all():
            summary.click()
        for width in (320, 768, 1280):
            page.set_viewport_size({"width": width, "height": 920})
            for orders, scenario in cases.items():
                page.locator(f'#histories button[value="{orders}"]').click()
                for reply, bids in scenario["responses"].items():
                    page.locator(f'#replies button[value="{reply}"]').click()
                    assert page.locator("#bids button").count() == len(bids)
                    for price, case in bids.items():
                        page.locator(f'#bids button[value="{price}"]').click()
                        assert f"${price / 100:.2f}" in page.locator("#question").inner_text()
                        assert f"{case['raw']:.1%}" in page.locator("#bars").inner_text()
                        assert f"{case['deal']:.1%}" == page.locator("#rate").inner_text()
                        assert f"{case['deal']:.1%}" in page.locator("#formula").inner_text()
                        assert page.locator("#levels li").count() == 5
                        assert page.locator("#levels li.selected").count() == int(case["reason"] == "matched")
                        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            for rate in (*probe["forecast"].values(), probe["actual"]):
                assert f"{rate:.1%}" in page.locator("#archive").inner_text()
        assert not errors
        browser.close()
