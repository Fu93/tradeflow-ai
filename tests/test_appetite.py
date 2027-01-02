"""Guard the buyer inputs, pressure calculation and full reply loop."""

from copy import deepcopy
from dataclasses import replace
import json
from math import fsum

import pytest

from research.appetite_demo import example
from research.downside_demo import project
from src.engine.appetite import Appetite
from src.engine.policy import TurnPlanner
from src.pilot.card import render
from src.pilot.intake import prepare
from src.pilot.loop import DynamicSession, QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify
from tests.test_downside import leaves
from tests.test_drift import bid, close, order


def inputs(i=0):
    snap, plan, now = order(i)
    plan.update(strategy="dynamic", exit_cost=0, appetite=dict(critical=True, loss_tolerance=10000))
    plan["offers"]["B"].update(reply_seconds=0, hold="confirmed")
    return snap, plan, now


@pytest.mark.parametrize(
    "bad",
    [
        None,
        {},
        [],
        False,
        {"critical": 1, "loss_tolerance": 5000},
        {"critical": True, "loss_tolerance": False},
        {"critical": True, "loss_tolerance": -1},
        {"critical": False, "loss_tolerance": 10.25},
        {"critical": False, "loss_tolerance": 20, "gap": 5000},
    ],
)
def test_reject_ambiguous_or_fabricated_policy(bad):
    snap, plan, t = inputs()
    with pytest.raises(ValueError):
        review(snap, dict(plan, appetite=bad), t, demo=True)


def test_reject_stacked_weights_and_missing_timing():
    snap, plan, t = inputs()
    for extra in (dict(loss_weight_bps=2500), dict(exit_cost=75), dict(strategy="rc2")):
        with pytest.raises(ValueError):
            review(snap, dict(plan, **extra), t, demo=True)
    pos, o, _ = prepare(snap, plan, t, demo=True)
    with pytest.raises(ValueError):
        TurnPlanner(0, "dynamic", appetite=plan["appetite"]).evaluate(replace(pos, timing=None), o)


def test_holding_price_forecast_fixed_changes_the_final_call():
    def evaluate(critical, lead=17, tolerance=10000):
        return example(critical, lead, 600, tolerance, "released")

    routine, critical = evaluate(0), evaluate(1)
    fixed = [project(d) for d in (routine, critical)]
    assert fixed[0]["expected"] == fixed[1]["expected"]
    assert fixed[0]["branches"] == fixed[1]["branches"]
    assert [d["appetite"]["weight_bps"] for d in (routine, critical)] == [6774, 8077]
    assert [d["suggestion"]["action"] for d in (routine, critical)] == ["bid", "accept"]
    assert "動態風險偏好" in render(critical) and "80.77%" in render(critical)
    assert evaluate(1, 11)["suggestion"]["action"] == "bid"
    assert evaluate(1, 12)["suggestion"]["action"] == "accept"
    assert evaluate(1, 18)["appetite"]["tight"]
    assert not evaluate(1, 19)["appetite"]["tight"]
    assert evaluate(1, tolerance=20000)["suggestion"]["action"] == "bid"


def test_only_executable_rivals_dilute_exposure_and_cost_is_not_counted_twice():
    snap, plan, t = inputs()

    def context():
        pos, _, _ = prepare(snap, plan, t, demo=True)
        return Appetite.parse(plan["appetite"]).assess(pos)

    b = plan["offers"]["B"]
    a = plan["offers"]["A"]
    # A becomes a second affordable, on-target option without changing the backup price.
    one = context()
    assert one["alternatives"] == ["C"]
    a["terms"].update(moq=100, lead_days=16, freight=8000)
    two = context()
    assert two["alternatives"] == ["A", "C"]
    assert two["gap"] == one["gap"] == 1231
    assert two["weight_bps"] < one["weight_bps"]
    a["terms"]["lead_days"] = 19
    assert context()["alternatives"] == ["C"]
    a["terms"]["lead_days"] = 16
    plan["appetite"]["loss_tolerance"] = 1231
    assert context()["alternatives"] == ["C"]
    plan["appetite"]["loss_tolerance"] = 1230
    assert context()["alternatives"] == []
    plan["appetite"]["loss_tolerance"] = 10000
    b.update(late_seconds=299, late_bps=1)
    assert context()["alternatives"] == ["A", "C"]
    b.update(late_seconds=300)
    assert context()["alternatives"] == ["A"]
    plan["appetite"]["loss_tolerance"] = 0
    assert context()["weight_bps"] == 10000


def test_separate_hard_limit_and_emergency_tie():
    snap, plan, t = inputs()
    plan.update(max_extra=0)
    plan["appetite"]["loss_tolerance"] = 999999
    d = review(snap, plan, t, demo=True)
    assert any(r["seller"] == "B" and r["reason"] == "loss" for r in d["audit"]["unsupported"])
    assert verify(d) == 1
    pos, _, _ = prepare(snap, plan, t, demo=True)
    empty = replace(pos, board=replace(pos.board, quotes=()), timing=replace(pos.timing, windows=()))
    p = Appetite(True, 0)
    assert p.assess(empty)["weight_bps"] == 0
    assert p.assess(empty)["seller"] is None


def test_replay_recomputes_context_and_loops_share_one_weight_only_within_a_turn():
    snap, plan, t = inputs()
    loop = QuoteLoop(snap, plan, t, demo=True)
    before = loop.explain()
    quick = loop.current()
    assert before["appetite"] == quick["appetite"]
    assert "loss_weight_bps" not in before["audit"]["inputs"]
    assert before["audit"]["inputs"]["appetite"] == plan["appetite"]
    quick["appetite"]["alternatives"].clear()
    plan["appetite"]["critical"] = False
    assert loop.explain() == before and verify(json.loads(json.dumps(before))) == 1
    weight = before["appetite"]["weight_bps"]
    assert before["appetite"]["alternatives"] == ["C"]
    for row in before["audit"]["ranking"]:
        paths = list(leaves(row))
        loss = fsum(p * max(0, c - before["immediate"]["total"]) for p, c in paths)
        assert row["score"] == pytest.approx(row["expected"] + weight / 10000 * loss)
        for branch in row.get("branches", []):
            if "then" in branch:
                assert branch["then"]["downside"]["weight_bps"] == weight
    loop.receive(bid(loop), clock=0, at=t, event="counter", price=900)
    after = loop.explain()
    assert after["appetite"]["weight_bps"] != weight
    assert after["appetite"]["seller"] == "C"
    assert verify(after) == 1
    for key in ("critical", "weight_bps", "rivals", "slack_days", "loss_tolerance"):
        broken = deepcopy(before)
        broken["appetite"][key] = None
        with pytest.raises(ValueError):
            verify(broken)
    forged = deepcopy(after)
    forged["audit"]["inputs"]["appetite"]["critical"] = False
    with pytest.raises(ValueError):
        verify(forged)


def test_cross_order_supplier_history_does_not_copy_buyer_tolerance():
    session = DynamicSession(demo=True)
    snap, plan, t = inputs()
    private = {name: f"internal-{name}" for name in plan["offers"]}
    loop = session.start(snap, plan, t, supplier_keys=private)
    loop.receive(bid(loop), clock=0, at=t, event="counter", price=900)
    close(loop)
    session.finish()
    snap, plan, t = inputs(1)
    plan["appetite"] = dict(critical=False, loss_tolerance=5000)
    d = session.start(snap, plan, t, supplier_keys=private).explain()
    assert d["appetite"]["loss_tolerance"] == 5000 and not d["appetite"]["critical"]
    assert d["market"]["samples"] == {"C": 1}
    assert "internal-" not in json.dumps(d)
    assert verify(d) == 1


def test_independent_enumerator_reprices_both_depths():
    from research.appetite_audit import run
    from research.appetite_report import REPORT

    outcome = run()
    assert outcome == json.loads(REPORT.with_name("appetite_audit.json").read_text())
    assert outcome["candidates"] == 1520 and len(outcome["weights"]) > 10
    assert max(outcome["max_errors"].values()) < 1e-7
