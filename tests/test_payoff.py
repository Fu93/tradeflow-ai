"""Test the actual cross-priced actions and the paired analysis, including abstentions."""

import csv
from copy import deepcopy
import gzip
import json
from pathlib import Path

import pytest

from research.payoff_study import CASES, PANELS, assignments, market, stream, summarize
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.joint import PROFILES, pricing
from src.engine.payoff import PayoffMenus, PayoffAgent, ThisTurn, compare, frequencies
from src.engine.response_table import LIMITS
from src.engine.v3 import State
from src.pilot.card import render
from src.pilot.loop import PayoffSession, QuoteLoop
from src.pilot.verify import verify
from tests.test_drift import order, bid, close
from tests.test_joint import KEYS


def history(event="split"):
    return [("A", ("price", 20, event)), ("C", ("price", 20, event))] * 4


def loop(fee=75, *, timed=False):
    snap, plan, now = order(0)
    plan.update(strategy="payoff", exit_cost=fee)
    if timed:
        plan["offers"]["B"].update(reply_seconds=0, hold="confirmed", late_seconds=300, late_bps=5000, refusal_bps=2000)
    return QuoteLoop(snap, plan, now, demo=True, market=PayoffMenus(history()))


def test_payoff_table_counts_opportunity_once_and_includes_profitable_errors():
    rows = [
        dict(mass=p, correct=c, safe_cost=100, read_cost=v, safe_exits=0, read_exits=0.1)
        for p, c, v in [(0.6, True, 90), (0.3, False, 120), (0.1, False, 95)]
    ]
    v = compare(rows, 10)
    assert v["right_gain"] == 10
    assert v["wrong_loss"] == pytest.approx(13.75)
    assert v["wrong_downside"] == pytest.approx(15)
    assert v["worst_loss"] == 20
    assert v["opportunity"] == 6.5 and v["downside"] == 6
    assert v["expected_saving"] == 0.5
    assert v["extra_charge"] == 1 and v["net"] == pytest.approx(-0.5)
    assert v["break_even"] == pytest.approx(14.75 / 23.75)
    with pytest.raises(ValueError):
        compare(rows[:1], 0)


def test_no_false_break_even_or_forced_loss_for_profitable_mistakes():
    v = compare(
        [dict(mass=0.5, correct=c, safe_cost=100, read_cost=90, safe_exits=0, read_exits=0) for c in [True, False]], 0
    )
    assert v["wrong_loss"] == -10 and v["wrong_downside"] == 0 and v["break_even"] is None


@pytest.mark.parametrize("fee,expected", [(180, True), (185, False)])
def test_same_estimated_accuracy_different_stakes(fee, expected):
    q = loop(fee)
    d = json.loads(json.dumps(q.explain()))
    r = d["payoff"]
    v = r["value"]
    assert r["take"] is expected
    assert (v["probability"] > v["break_even"]) is expected
    assert v["probability"] == pytest.approx(0.9144385026737968)
    assert len(r["scenarios"]) == 5
    point = d["audit"] if expected else d["payoff_audit"]["alternative"]
    assert point["ranking"][0]["profile"] == "rounded"
    assert all("profile" not in b.get("then", {}) for b in point["ranking"][0]["branches"])
    assert d["suggestion"]["price"] == r["read" if expected else "safe"]["price"]
    assert d["expected_cost"] == round(v["read_cost" if expected else "safe_cost"]) == q.current()["expected_cost"]
    assert q.current()["payoff"] == r and verify(d) == 1
    assert "機會成本已計入一次" in render(d)
    current = q.current()
    current["payoff"]["estimates"]["B"]["counts"].clear()
    assert q.current()["payoff"] == r
    d["payoff"]["scenarios"][0]["mass"] = 0
    with pytest.raises(ValueError):
        verify(d)


def test_timed_repricing_and_explanation_match_for_every_branch():
    q = loop(timed=True)
    d = q.explain()
    assert verify(d) == 1
    r = d["payoff"]
    assert r["value"] is not None
    for w in r["scenarios"]:
        check = d["payoff_audit"]["checks"][w["world"]["B"]]
        for row, side in zip(check, ("safe", "read"), strict=True):
            assert row["expected"] == pytest.approx(w[side + "_cost"])
            assert row["exits"] == pytest.approx(w[side + "_exits"])
            assert all("profile" not in b.get("then", {}) for b in row["branches"])
    d["payoff_audit"]["checks"]["patient"][0]["expected"] += 1
    with pytest.raises(ValueError):
        verify(d)


def test_two_targets_integrate_separate_profiles_and_share_the_same_future():
    case = market("split", 7300, 37, assignments(7300, 37))
    pos = conservative(Book(case.board, case.packages, LIMITS)).start()
    m = PayoffMenus([("A", ("price", 20, "split")), ("B", ("price", 20, "split"))] * 5)
    agent = PayoffAgent(m, 75)
    agent(pos)
    r = agent.last
    assert len(r["scenarios"]) == 25
    assert sum(w["mass"] for w in r["scenarios"]) == pytest.approx(1)
    assert len({tuple(w["world"].items()) for w in r["scenarios"]}) == 25
    assert r["safe"]["seller"] != r["read"]["seller"]
    # Compare the focused calculation with full rankings for all bids at each possible profile.
    for name in PROFILES:
        full = ThisTurn(pricing(name), Negotiator(ClosingMenus(), 75)).rank(pos)
        for row in agent.repriced[name]:
            assert row == next(x for x in full if x.proposal == row.proposal)
    assert r["value"]["expected_saving"] == pytest.approx(r["value"]["opportunity"] - r["value"]["downside"])


def test_reject_when_support_is_missing_and_do_not_mutate_history(monkeypatch):
    q = loop()
    model = q.market
    before = deepcopy(model.history)
    s = State(1000, 1200, (1200,) * 4)
    assert model.estimate("A", s.declined(800), ())["profile"] == "rc2"
    assert model.estimate("A", s.after(800, 995), ())["reason"] == "conflict"
    assert model.estimate("A", s, ())["profile"] == "rounded"
    assert model.history == before
    monkeypatch.setattr(model.models["patient"], "menu", lambda *_: ())
    assert q.agent(q.pos) == q.agent.baseline(q.pos)
    assert q.agent.last["reason"] == "unsupported"


def test_closed_orders_only_and_anonymous_seats():
    session = PayoffSession(demo=True)
    for i in range(6):
        args = order(i)
        q = session.start(*args, supplier_keys=KEYS)
        q.receive(bid(q), clock=0, at=args[2], event="counter", price=900)
        assert session.evidence()["n"] == i
        assert verify(q.explain()) == 1
        close(q)
        session.finish()
    q = session.start(*order(10), supplier_keys={"A": KEYS["C"], "B": KEYS["B"], "C": "new-co"})
    r = q.explain()
    assert not any(k in json.dumps(r) for k in (*KEYS.values(), "new-co"))
    assert r["market"]["samples"] == {"A": 6} and verify(r) == 1
    assert r["strategy"] == "payoff" and not r["automatic_execution"]


def test_calibration_and_reports():
    from research.train_payoff import fit

    assert fit() == {k: list(v) for k, v in frequencies().items()}
    report = json.loads(Path("results/payoff.json").read_text())
    with gzip.open("results/payoff.csv.gz", "rt") as f:
        reader = csv.DictReader(f)
        for panel in PANELS:
            for mode in CASES:
                groups = []
                for seed in range(panel, panel + 16):
                    rows = [next(reader) for _ in range(128)]
                    for i, r in enumerate(rows):
                        assert (r["mode"], int(r["seed"]), int(r["index"]), r["ids"]) == (
                            mode,
                            seed,
                            i,
                            assignments(seed, i),
                        )
                        if r["probability"]:
                            assert float(r["net"]) == pytest.approx(
                                float(r["opportunity"]) - float(r["downside"]) - float(r["extra_charge"])
                            )
                            assert int(r["take"]) == (float(r["expected_saving"]) > 0 and float(r["net"]) > 0)
                        else:
                            assert int(r["clock"]) == -1
                    if seed == panel and mode == "single":
                        assert rows == [
                            {k: "" if v is None else str(v) for k, v in x.items()} for x in stream((mode, seed))
                        ]
                    groups.append(rows)
                assert report[f"{panel}-{mode}"] == summarize(groups)
        assert next(reader, None) is None


def test_payoff_replay_phone_and_desktop():
    from playwright.sync_api import sync_playwright
    from research.payoff_replay import build, replay

    path = Path("docs/demo/payoff.html").resolve()
    samples, _ = replay(PANELS[:1])
    assert path.read_text() == build(samples)
    assert {x["mode"] for x in samples} == set(CASES)
    assert {x["take"] for x in samples} == {True, False}
    with sync_playwright() as client:
        browser = client.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(path.as_uri())
        for width in (320, 768, 1080):
            page.set_viewport_size({"width": width, "height": 960})
            page.locator("#evidence").evaluate("el=>el.open=true")
            for i, sample in enumerate(samples):
                page.select_option("#case", str(i))
                assert page.locator("#worlds tr").count() == len(sample["scenarios"])
                assert ("值得改出價" in page.locator("#verdict").inner_text()) == sample["take"]
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            page.select_option("#case", "0")
            original = page.locator("#math").inner_text()
            page.locator("#p").fill("0")
            zero = page.locator("#math").inner_text()
            page.locator("#p").fill("100")
            assert page.locator("#math").inner_text() != zero
            page.locator("#reset").click()
            assert page.locator("#math").inner_text() == original
            page.locator("#answer summary").click()
            assert "RC2" in page.locator("#observed").inner_text()
        browser.close()
        assert not errors


def test_sensitivity_reconciles_with_decision_penalty_and_no_repriced_actions():
    from research.payoff_risk import sensitivity

    data = json.loads(Path("results/payoff_risk.json").read_text())
    assert data == sensitivity()
    study = json.loads(Path("results/payoff.json").read_text())
    for key, report in data.items():
        for baseline, entry in report.items():
            amount = study[key]["savings"][baseline]["mean"]
            assert entry["adjusted"]["mean"] == pytest.approx(
                amount - entry["penalty"] * entry["extra_exits_per_order"]
            )
