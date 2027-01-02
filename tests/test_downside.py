"""End-to-end downside pricing, unit, audit and timing checks."""

from copy import deepcopy
from dataclasses import replace
import json
from math import fsum

import pytest

from research.downside_demo import example, project
from research.downside_study import assignments, market, prepare, timeline
from research.downside_report import tail_mean
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.downside import DynamicMenus, DynamicNegotiator
from src.engine.exchange import Negotiator
from src.engine.policy import TurnPlanner
from src.pilot.card import render
from src.pilot.loop import DynamicSession, QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify
from tests.test_drift import order, bid, close


def test_zero_loss_weight_preserves_the_expected_cost_buyer():
    observed = set()
    for i in range(8):
        seed = 10472
        ids = assignments(seed, i)
        case = market("sell", seed, i, ids)
        settings = timeline(seed, i)
        observed.add(settings[0])
        timed = prepare(case, *settings)
        for pos in (timed, replace(timed, timing=None)):
            for lookahead in (False, True):
                ref = Negotiator(AcceptanceMenus([]), 0).rank(pos, lookahead=lookahead)
                actual = DynamicNegotiator(DynamicMenus([]), 0).rank(pos, lookahead=lookahead)
                assert [d.proposal for d in actual] == [d.proposal for d in ref]
                for d, b in zip(actual, ref, strict=True):
                    assert (d.score, d.expected, d.exits) == pytest.approx((b.score, b.expected, b.exits))
                    assert d.loss >= 0 and d.loss <= d.worst + 1e-8
    assert len(observed) == 4


@pytest.mark.parametrize("bad", [-1, 10001, True, None, "0", 0.5])
def test_only_explicit_valid_preference_for_the_dynamic_policy(bad):
    snap, plan, t = order(0)
    with pytest.raises(ValueError):
        review(snap, dict(plan, strategy="dynamic", exit_cost=0, loss_weight_bps=bad), t, demo=True)
    with pytest.raises(ValueError):
        TurnPlanner(75, "dynamic")
    with pytest.raises(ValueError):
        TurnPlanner(0, "rc2", loss_weight_bps=2500)


def test_last_bid_reacts_to_expiry_hold_cost_and_buyer_preference():
    def fixed(hold, wait, freight=0, weight=2500):
        return project(example(hold, wait, freight, weight))

    instant = fixed("confirmed", 0)
    early = fixed("released", 299)
    at = fixed("released", 300)
    expensive = fixed("released", 299, 14000)
    held = fixed("confirmed", 300)
    assert instant["downside"]["worst"] == 1231
    assert expensive["downside"]["worst"] == 15231
    assert at["downside"]["worst"] == 21000
    assert (
        instant["downside"]["loss"] < early["downside"]["loss"] < expensive["downside"]["loss"] < at["downside"]["loss"]
    )
    assert held["downside"]["loss"] < at["downside"]["loss"]
    assert at["downside"]["probability"] == pytest.approx(1 - at["branches"][0]["probability"])
    assert at["suggested"]["action"] == "bid"
    cautious = fixed("released", 300, weight=10000)
    assert cautious["suggested"]["action"] == "accept"
    assert at["expected"] == cautious["expected"]
    assert at["score"] == pytest.approx(at["expected"] + at["downside"]["loss"] / 4)
    assert cautious["score"] == pytest.approx(at["expected"] + at["downside"]["loss"])


def leaves(row, mass=1):
    if not row["bid"]:
        yield mass, row["total"]
        return
    for branch in row["branches"]:
        prob = branch["probability"] * mass
        if "then" in branch:
            yield from leaves(branch["then"], prob)
        else:
            yield prob, branch["cost"]


def test_use_the_same_anchor_across_leaves_but_refresh_it_after_a_real_counter():
    snap, plan, t = order(0)
    plan.update(strategy="dynamic", exit_cost=0, loss_weight_bps=3600)
    plan["offers"]["C"].update(hold="confirmed", reply_seconds=0, late_seconds=600, late_bps=4000, refusal_bps=3000)
    loop = QuoteLoop(snap, plan, t, demo=True)
    r = loop.explain()
    assert verify(json.loads(json.dumps(r))) == 1
    assert r["downside"] == loop.current()["downside"]
    assert round(r["downside"]["premium"]) == loop.current()["risk_charge"]
    assert "風險加價" in render(r) and "每次退出按" not in render(r)
    base = r["immediate"]["total"]
    strict = False
    for row in r["audit"]["ranking"]:
        paths = list(leaves(row))
        exp = row["downside"]
        assert exp["anchor"] == base
        assert fsum(w for w, _ in paths) == pytest.approx(1)
        loss = fsum(w * max(0, c - base) for w, c in paths)
        assert exp["loss"] == pytest.approx(loss)
        assert exp["worst"] == pytest.approx(max(max(0, c - base) for w, c in paths if w > 0))
        assert exp["probability"] == pytest.approx(fsum(w for w, c in paths if c > base))
        assert row["score"] == pytest.approx(fsum(w * c for w, c in paths) + 0.36 * loss)
        if row["bid"]:
            strict |= loss > fsum(b["probability"] * max(0, b["cost"] - base) for b in row["branches"]) + 1
            for b in row["branches"]:
                if "then" in b:
                    assert b["then"]["downside"]["anchor"] == base
    assert strict
    loop.receive(bid(loop), clock=0, at=t, event="counter", price=900)
    r2 = loop.explain()
    assert r2["immediate"]["total"] < base
    assert r2["downside"]["anchor"] == r2["immediate"]["total"] and verify(r2) == 1
    for target in ("downside", "branch", "weight"):
        altered = deepcopy(r)
        if target == "downside":
            altered["downside"]["premium"] += 1
        elif target == "branch":
            row = next(d for d in altered["audit"]["ranking"] if d["bid"])
            row["branches"][0]["loss"] += 1
        else:
            altered["audit"]["inputs"]["loss_weight_bps"] = 0
        with pytest.raises(ValueError):
            verify(altered)


def test_desk_loss_cap_blocks_even_at_zero_weight_and_history_is_private():
    session = DynamicSession(demo=True)
    snap, plan, t = order(0)
    plan.update(exit_cost=0, loss_weight_bps=0, max_extra=0)
    private = {k: "secret-" + k for k in plan["offers"]}
    q = session.start(snap, plan, t, supplier_keys=private)
    r = q.explain()
    assert r["downside"]["weight_bps"] == 0
    assert any(x["reason"] == "loss" for x in r["audit"]["unsupported"])
    assert verify(r)
    q.receive(bid(q), clock=0, at=t, event="counter", price=900)
    assert not session.evidence()["history"]
    close(q)
    session.finish()
    snap, plan, t = order(1)
    plan.update(exit_cost=0)
    r = session.start(snap, plan, t, supplier_keys=private).explain()
    assert r["market"]["samples"] == {"C": 1} and r["downside"]["weight_bps"] == 2500
    assert "secret-" not in json.dumps(r) and verify(r) == 1


def test_tail_average_includes_fractional_boundary():
    assert tail_mean([90, 30] + [0] * 28) == pytest.approx(70)
    assert tail_mean([3, 0, 0, 0]) == 3
