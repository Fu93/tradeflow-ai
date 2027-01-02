"""The paired record, exact replay, independent checks and offline charts must agree."""

import json

from playwright.sync_api import sync_playwright
import pytest

from research import appetite_study as trial, appetite_report as report, appetite_dashboard as dashboard
from research import appetite_verify as independent


def test_paired_results_replay_and_corruption_guards():
    rows = trial.load()
    assert len(rows) == 20480
    public = json.loads(report.REPORT.read_text())
    assert report.summarize(rows) == public
    assert dashboard.build() == dashboard.PAGE.read_text()
    # Replay a complete chronological history in a market with a single change.
    key = trial.jobs()[-1]
    assert trial.block(key) == rows[-trial.ORDERS :]
    for panel in public["panels"].values():
        assert panel["overall"]["n"] == 10240
        for k in ("critical", "routine", "14", "28", "5000", "20000"):
            assert panel["profiles"][k]["n"] == 5120
        for m in panel["overall"]["metrics"].values():
            assert m["disrupted"] == m["cover"] + m["late"]
            assert m["late_days"] >= m["late"]
    for field in ("critical", "weight", "tolerance", "appetite_first_bid", "tight"):
        with pytest.raises(ValueError):
            report.check([dict(rows[0], **{field: 9999999}), *rows[1:]])
    for row in rows[::317]:
        independent.check_public(row)
        for arm in trial.ARMS:
            independent.check_arm(row, arm)
    with pytest.raises(ValueError):
        independent.check_arm(dict(rows[0], appetite_cents=1), "appetite")


def test_offline_comparisons_all_controls():
    report_data = json.loads(report.REPORT.read_text())
    with sync_playwright() as api:
        browser = api.chromium.launch()
        page = browser.new_page(offline=True)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(dashboard.PAGE.as_uri())
        passed = sum(report_data["passes"].values())
        assert page.locator("#passes").inner_text() == f"{passed} / 20"
        assert page.locator("#matrix td.ok").count() == passed
        choices = page.locator("#group option").evaluate_all("els=>els.map(e=>e.value)")
        assert len(choices) == 21
        for width in (320, 768, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            for name in ("dynamic", "rc2", "pure"):
                page.select_option("#arm", name)
                for choice in choices:
                    page.select_option("#group", choice)
                    values = page.locator("article").all_inner_texts()
                    for body, panel in zip(values, report_data["panels"].values(), strict=True):
                        selected = panel
                        for key in choice.split("/"):
                            selected = selected[key]
                        for measure, verbs in (("savings", ("多花", "省下")), ("less_loss", ("增加", "減少"))):
                            avg = selected[measure][name]["mean"]
                            assert f"{verbs[avg >= 0]} ${abs(avg):,.2f}" in body
                        for a in (name, "appetite"):
                            assert f"{selected['metrics'][a]['cost']:,.2f}" in body
                    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        assert not errors
        browser.close()
