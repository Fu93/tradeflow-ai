"""Check all public scenarios against engine rankings and an independent price calculation."""

from math import fsum

from playwright.sync_api import sync_playwright
import pytest

from research.appetite_demo import PAGE, build, example, examples
from src.pilot.verify import verify


def test_appetite_demo_rebuilds_and_reconciles():
    assert PAGE.read_bytes() == build().encode("utf-8")
    cases = examples()
    assert len(cases) == 48
    for key, x in cases.items():
        critical, lead, wait, tolerance, hold = key.split("-")
        app = x["appetite"]
        assert app["critical"] is (critical == "1")
        assert app["seller"] == "B" and app["immediate"] == 99000
        assert app["wait_seconds"] == int(wait) and app["loss_tolerance"] == int(tolerance)
        backups = [] if int(wait) else ["C"]
        gap = 21000 if int(wait) else 1231
        assert app["alternatives"] == backups and app["gap"] == gap
        assert app["fallback"] == gap + 99000
        assert app["slack_days"] == 18 - int(lead) and app["tight"] == (lead == "17")
        exposure = gap * (1 + int(critical))
        buffer = int(tolerance) * (1 + len(backups)) * (1 if lead == "17" else 2)
        weight = int(10000 * exposure / (exposure + buffer) + 0.5)
        assert (app["exposure"], app["buffer"], app["weight_bps"]) == (exposure, buffer, weight)
        paths = x["branches"]
        refused = "held" if hold == "confirmed" else "no_deal"
        assert {p["event"] for p in paths} == {"accept", "exit", refused}
        assert fsum(p["probability"] for p in paths) == pytest.approx(1)
        for p in paths:
            price = {"accept": 94100, "held": 99000}.get(p["event"], gap + 99000)
            assert p["cost"] == pytest.approx(price)
            assert p["loss"] == pytest.approx(max(0, price - 99000))
        loss = fsum(p["loss"] * p["probability"] for p in paths)
        expected = fsum(p["cost"] * p["probability"] for p in paths)
        assert x["loss"] == pytest.approx(loss) and x["expected"] == pytest.approx(expected)
        for result, rate in ((x, weight / 10000), (x["control"], 0.25)):
            score = expected + rate * loss
            assert result["premium"] == pytest.approx(rate * loss)
            assert result["score"] == pytest.approx(score)
            assert result["action"] == ("bid" if score < 99000 else "accept")
    for critical, action in ((0, "bid"), (1, "accept")):
        report = example(critical, 17, 600, 10000, "released")
        assert verify(report) == 1
        assert report["suggestion"]["action"] == action
        assert report["suggestion"]["seller"] == "B"
        assert report["suggestion"]["price"] == (927 if action == "bid" else 976)


def test_appetite_demo_every_option_offline():
    def money(cents):
        return f"${cents / 100:,.2f}"

    cases = examples()
    with sync_playwright() as api:
        browser = api.chromium.launch()
        page = browser.new_page(offline=True)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(PAGE.as_uri())
        assert page.locator("#decision").inner_text() == "以 $990 立即買入"
        assert "向 B 出 $9.27" in page.locator("#fixed").inner_text()
        for name in ("critical", "lead", "wait", "tolerance"):
            page.reload()
            page.locator(f"#change-{name}").click()
            assert page.locator("#decision").inner_text() == "向 B 出 $9.27"
        page.locator("details:not([open]) summary").click()
        for width in (320, 768, 1280):
            page.set_viewport_size({"width": width, "height": 920})
            for key, x in cases.items():
                # Dispatch actual button clicks without waiting on 720 separate layout cycles.
                view = page.evaluate(
                    """key => {
                      const groups = ['critical','lead','wait','tolerance','hold'];
                      groups.forEach((id,i) => document.querySelector(
                        '#' + id + ' button[value="' + key.split('-')[i] + '"]').click());
                      return {
                        pressed: groups.map(id => document.querySelector(
                          '#' + id + ' [aria-pressed=true]').value).join('-'),
                        fits: document.documentElement.scrollWidth <= window.innerWidth,
                        ...Object.fromEntries(['decision','weight','gap','premium','expected','score','fixed','routes',
                          'short-action','short-weight','formula']
                            .map(id => [id,document.getElementById(id).textContent]))
                      };
                    }""",
                    key,
                )
                assert view["pressed"] == key and view["fits"]
                action = "向 B 出 $9.27" if x["action"] == "bid" else "以 $990 立即買入"
                assert view["short-action"] == view["decision"] == action
                weight = f"{x['appetite']['weight_bps'] / 100:.2f}%"
                assert view["weight"] == weight and weight in view["short-weight"] and weight in view["formula"]
                assert money(x["appetite"]["gap"]) == view["gap"]
                assert money(x["control"]["score"]) in view["fixed"]
                for field in ("premium", "expected", "score"):
                    assert money(x[field]) in view[field]
                for path in x["branches"]:
                    assert f"{path['probability']:.2%}" in view["routes"] and money(path["cost"]) in view["routes"]
        assert not errors
        browser.close()
