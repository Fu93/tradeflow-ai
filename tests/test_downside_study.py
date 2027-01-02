"""Keep the public results, report, sampled event streams and dashboard in sync."""

from copy import deepcopy
import json

from playwright.sync_api import sync_playwright
import pytest

from research import downside_dashboard as dashboard, downside_report as report, downside_study as study


def test_downside_experiment_is_complete_and_replays_public_cases():
    rows = study.load()
    assert len(rows) == 20480
    published = json.loads(report.REPORT.read_text())
    assert report.summarize(rows) == published
    assert dashboard.build() == dashboard.PAGE.read_text()
    # Re-run an uninterrupted 128-order stream, preserving history and timing draws.
    assert study.block(study.jobs()[0]) == rows[: study.ORDERS]
    for bad in (rows[1:], rows + [rows[0]]):
        with pytest.raises(ValueError):
            report.check(bad)
    altered = deepcopy(rows[0])
    altered["dynamic_retained"] = altered["dynamic_refused"] + 1
    with pytest.raises(ValueError):
        report.check([altered, *rows[1:]])
    assert all(p["overall"]["n"] == 10240 for p in published["panels"].values())
    assert sum(p["overall"]["metrics"]["dynamic"]["bids"] for p in published["panels"].values()) == published["actions"]


def test_dashboard_all_controls_and_intervals():
    data = json.loads(report.REPORT.read_text())
    with sync_playwright() as api:
        browser = api.chromium.launch()
        page = browser.new_page(offline=True)
        failures = []
        page.on("pageerror", lambda error: failures.append(str(error)))
        page.goto(dashboard.PAGE.as_uri())
        assert page.locator("#count").inner_text() == f"{sum(data['passes'].values())} / 20"
        assert page.locator("#matrix td.yes").count() == sum(data["passes"].values())
        for width in (320, 768, 1280):
            page.set_viewport_size({"width": width, "height": 880})
            for arm in ("rc2", "pure", "fixed", "zero"):
                page.select_option("#arm", arm)
                choices = page.locator("#group option").evaluate_all("els=>els.map(e=>e.value)")
                assert len(choices) == 12
                for choice in choices:
                    page.select_option("#group", choice)
                    cards = page.locator(".panel").all_inner_texts()
                    for text, panel in zip(cards, data["panels"].values(), strict=True):
                        t = panel
                        for part in choice.split("/"):
                            t = t[part]
                        mean = t["savings"][arm]["mean"]
                        assert ("多花" if mean < 0 else "省下") + f" ${abs(mean):.2f}" in text
                        assert f"{t['metrics']['dynamic']['cost']:,.2f}" in text
                        assert f"{t['metrics'][arm]['tail']:,.2f}" in text
                    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        assert not failures
        browser.close()
