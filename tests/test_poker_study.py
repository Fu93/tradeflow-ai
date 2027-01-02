"""Paired replay, participant assignment, local export and buyer-visible risk."""

from dataclasses import astuple
import json

from playwright.sync_api import sync_playwright
import pytest

from research import buyer_pilot as trial
from research import lab, poker_llm, poker_report as report, poker_study as study
from src.pilot import __main__ as cli
from src.pilot.card import render
from src.pilot.review import review


def test_study_matches_saved_orders_and_replays():
    result = report.report()
    assert result == json.loads(report.REPORT.read_text())
    assert result["primary_positive"] and not result["robust"]
    assert len(result["replication"]["checks"]) == 6
    assert result["replication"]["all_confirmed"]
    assert set(study.SEEDS).isdisjoint(study.REPEAT)
    archived = report.read_panel(report.PANEL)
    for market in study.MODES:
        rows, times = study.batch((market, 4101, 2))
        assert len(rows) == len(study.ARMS) * 2
        assert len(times) >= len(rows)
        for mode, seed, index, arm, *values in rows:
            assert tuple(values) == astuple(archived[mode][seed, index][arm])
    assert trial.render() == trial.OUTPUT.read_text()


def test_no_silent_repair_of_missing_or_altered_data(tmp_path):
    row = json.loads(report.MODEL.read_text().splitlines()[0])
    row["calls"][0]["prompt"] = "changed"
    with pytest.raises(ValueError, match="does not replay"):
        poker_llm.session(*poker_llm.sample()[0], recorded=row)
    path = tmp_path / "duplicate.csv"
    path.write_text(",".join(study.FIELDS) + "\n" + "standard,4101,0,buy,100,0,0,0,0,0\n" * 2)
    with pytest.raises(ValueError, match="Duplicate"):
        report.read_panel(path)


def test_counterbalance_and_validation():
    cases = trial.cases()
    sessions = []
    for slot in range(1, 9):
        choices = []
        for case, aided in trial.schedule(slot, cases):
            choices.append(
                dict(
                    index=case["index"],
                    assisted=aided,
                    bid=trial.average(case) < case["now"],
                    reason="cost",
                    ms=1000 if aided else 3000,
                )
            )
        assert len({a["index"] for a in choices}) == 8
        assert sum(a["bid"] and a["assisted"] for a in choices) == 2
        sessions.append(dict(slot=slot, version="buyer-1", choices=choices))
    for case in cases:
        assert sum(a["assisted"] for s in sessions for a in s["choices"] if a["index"] == case["index"]) == 4
    assert trial.aggregate(sessions) == dict(
        participants=8,
        balanced=True,
        median_seconds_saved=2,
        median_model_gap_reduction_usd=0,
        reasons_for_disagreement={},
    )
    with pytest.raises(ValueError, match="Repeated"):
        trial.aggregate(sessions[:1] * 2)
    with pytest.raises(ValueError):
        trial.schedule(0, cases)
    for change in [dict(ms=-1), dict(index=1000000), dict(assisted=False), dict(bid=1), dict(reason="")]:
        first = sessions[0]
        bad = dict(first, choices=[dict(first["choices"][0], **change), *first["choices"][1:]])
        with pytest.raises(ValueError):
            trial.score(bad, cases)


def test_offline_business_case_and_consent(tmp_path):
    with sync_playwright() as driver:
        browser = driver.chromium.launch()
        page = browser.new_page(offline=True)
        page.set_default_timeout(4000)
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(trial.OUTPUT.as_uri())

        def fits():
            for width in (320, 390, 768, 1280):
                page.set_viewport_size(dict(width=width, height=900))
                assert page.evaluate("document.body.scrollWidth<=innerWidth"), (width, page.title())

        for _ in range(2):
            page.click('[data-tab="0"]')
            assert "$165.93" in page.inner_text("#page")
            assert "$1,042.62" in page.inner_text("#page")
            fits()
            page.click("#goto")
            fits()
            assert page.inner_text("#need") == "$2.00"
            assert page.inner_text("#net") == "-$200.00"
            for key, amount in [("0", "$293.00"), ("1", "-$503.00")]:
                page.select_option("#preset", key)
                assert page.inner_text("#net") == amount
            page.fill("#f0", "0")
            assert page.is_visible("#invalid")
            page.click("#reset")
            page.click('[data-tab="2"]')
            fits()
            page.click("#start")
            fits()
            page.click("#stop")
            assert not page.is_visible("#save")
            page.click("#lang")
        page.goto(trial.OUTPUT.as_uri() + "#trial-en")
        page.reload()
        assert not page.is_visible("#tabs")
        page.select_option("#slot", "8")
        page.click("#start")
        for i in range(8):
            assert ("Decision aid" in page.inner_text("aside")) == (i >= 4)
            page.click('[data-bid="0"]')
            page.click("#next")
            assert page.is_visible("#reason")
            page.select_option("#reason", "expiry")
            page.click("#next")
        with page.expect_download() as saved:
            page.click("#save")
        saved.value.save_as(tmp_path / "export.json")
        s = json.loads((tmp_path / "export.json").read_text())
        assert s["slot"] == 8
        assert trial.aggregate([s])["reasons_for_disagreement"] == {"expiry": 2}
        page.click("#discard")
        assert page.is_visible("#start")
        page.goto(lab.OUTPUT.as_uri())
        for case, loss in [("0", "$162.69"), ("2", "$221.59")]:
            page.select_option("#case", case)
            page.click("#play")
            page.click("#play")
            assert loss in page.inner_text("#lastRisk")
            if case == "0":
                assert "less than $1" in page.inner_text("#lastRisk")
        assert not errors
        browser.close()


def test_review_shows_final_bid_downside():
    d = json.loads(cli.DEMO.read_text())
    plan = d["plan"]
    plan["clock"] = 2
    for q in plan["offers"].values():
        q["expires_at"] = d["as_of"] + 7200
    plan["offers"]["B"]["expires_at"] = d["as_of"] + 40
    decision = review(d["snapshot"], plan, d["as_of"], demo=True)
    assert decision["forecast"]["last_bid"] == dict(
        fallback_total=120000, extra_if_lost=21000, score_margin=3995, expires_now=False
    )
    assert "比現在直接買多 210.00" in render(decision)


def test_field_ledger_preserves_all_assigned_orders(tmp_path):
    import csv
    from research import field_pilot as field

    src = tmp_path / "eligible.csv"
    ledger = tmp_path / "ledger.csv"
    out = tmp_path / "out.csv"
    src.write_text("pair,order\nP1,A1\nP1,A2\nP2,A3\nP2,A4\n")
    field.assign(src, ledger)
    with pytest.raises(FileExistsError):
        field.assign(src, ledger)
    assert field.summarize(ledger, ledger)["pending_pairs"] == 2
    rows = field.read(ledger, field.HEADER)
    for row in rows:
        aided = row["arm"] == "aid"
        row.update(
            total_cents="10000" if not aided else "9700" if row["pair"] == "P1" else "10100",
            work_seconds=120 if aided else 180,
            late=0,
            backup=0,
            exit=0,
            followed=int(aided and row["pair"] == "P1"),
            incident=0,
        )

    def report_rows():
        with out.open("w", newline="") as f:
            writer = csv.DictWriter(f, field.HEADER)
            writer.writeheader()
            writer.writerows(reversed(rows))
        return field.summarize(ledger, out)

    r = report_rows()
    assert r["followed"] == 1 and r["mean_saved_usd"] == 1
    assert r["worst_five_pct_mean_saving"] == -1 and r["mean_seconds_saved"] == 60
    rows[0].update(incident=1, total_cents="")
    r = report_rows()
    assert r["pause"] and "mean_saved_usd" not in r
    rows[0]["arm"] = "usual" if rows[0]["arm"] == "aid" else "aid"
    with pytest.raises(ValueError, match="Reconcile"):
        report_rows()
    rows.pop()
    with pytest.raises(ValueError):
        report_rows()


def test_public_figures_match_the_replayed_report():
    s = json.loads(report.REPORT.read_text())
    for path in ("README.md", "docs/README.zh-TW.md"):
        doc = (trial.ROOT / path).read_text()
        for effect in ("history", "planning"):
            row = " | ".join(
                f"{panel['markets'][market]['effects'][effect]['mean_ci'][0]:+.2f}"
                for market in ("standard", "clearance")
                for panel in (s, s["replication"])
            )
            assert row.replace("-", "−") in doc
        tail = s["markets"]["clearance"]["effects"]["history"]["worst5_added"]
        assert f"{tail:.2f}" in doc


def test_style_panel_replay_and_paired_planning_effects():
    styles = report.style_report()
    assert styles == json.loads(report.STYLE_REPORT.read_text())
    assert set(study.STYLE_SEEDS).isdisjoint([*study.SEEDS, *study.REPEAT])
    archived = report.read_panel(report.STYLE_PANEL, study.STYLE_SEEDS, study.STYLES)
    assert not styles["all_positive"]
    for mode, group in styles["markets"].items():
        for _, seed, index, arm, *values in study.batch((mode, 4401, 2))[0]:
            assert tuple(values) == astuple(archived[mode][seed, index][arm])
        for name, effect in group["planning"].items():
            base, candidate = effect["baseline"], effect["candidate"]
            assert (base, candidate) == (("history_now", "full") if name == "history" else ("pooled_now", "pooled"))
            mean, lo, hi = effect["simultaneous"]
            assert mean == effect["mean_ci"][0]
            assert lo < effect["mean_ci"][1] < effect["mean_ci"][2] < hi
            if mode == "hold":
                assert lo < 0 < hi
            else:
                assert lo > 0


def test_opening_bid_story_and_bid_counts():
    from src.engine.closing import ClosingMenus
    from src.engine.exchange import Book, Negotiator
    from src.engine.inquiry import conservative
    from src.engine.response_table import LIMITS
    from src.sim.exchange import settle

    case = study.scenario("standard", 4101, 3)
    pos = conservative(Book(case.board, case.packages, LIMITS)).start()
    assert next(q.local.ask for q in pos.board.quotes if q.seller == "B") == 920
    planner = Negotiator(ClosingMenus(), study.EXIT_USD)
    for ahead, price, total in [(False, 828, 92634), (True, 782, 88031)]:
        result = settle(case, lambda p, ahead=ahead: planner.rank(p, lookahead=ahead)[0].proposal, pos)
        (step,) = result.trace
        assert step.outcome == "deal" and step.action.move.seller == "B" and not step.action.bundle
        assert step.action.move.price == price and study.measure(result)[0] == total
    for path, seeds, counts in [
        (report.PANEL, study.SEEDS, (1641, 318, 41)),
        (report.SECOND, study.REPEAT, (1659, 306, 35)),
    ]:
        panel = report.read_panel(path, seeds)["standard"]
        diff = [g["full"].bids - g["history_now"].bids for g in panel.values()]
        assert (diff.count(0), sum(x > 0 for x in diff), sum(x < 0 for x in diff)) == counts
    for path in ("README.md", "docs/README.zh-TW.md"):
        doc = (trial.ROOT / path).read_text()
        assert all(value in doc for value in ("9.20", "8.28", "7.82", "926.34", "880.31", "46.03"))
