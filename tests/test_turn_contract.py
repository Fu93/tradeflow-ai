"""The fast answer, buyer explanation and independent replay must agree."""

from copy import deepcopy
import json

import pytest

from src.engine.drift import Window
from src.engine.exchange import Negotiator
from src.engine.joint import JointMenus
from src.engine.payoff import PayoffMenus
from src.engine.downside import DynamicMenus
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.calibration import CalibratedMenus
from src.engine.policy import POLICIES, TurnPlanner, policy_for
from src.engine.trust import TrustMenus
from src.pilot.loop import QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify
from tests.test_drift import bid, order


def history(strategy):
    signal = ("price", 20, "split")
    if strategy == "dynamic":
        return DynamicMenus([("A", signal), ("C", signal)] * 4)
    if strategy == "acceptance":
        return AcceptanceMenus([("A", signal), ("C", signal)] * 4)
    if strategy == "stream":
        return Window((signal,) * 8)
    if strategy in ("joint", "trust", "payoff", "calibrated"):
        factory = {"joint": JointMenus, "trust": TrustMenus, "payoff": PayoffMenus, "calibrated": CalibratedMenus}[
            strategy
        ]
        return factory([("A", signal), ("C", signal)] * 4)
    return None


@pytest.mark.parametrize("strategy", list(POLICIES))
def test_one_ranking_drives_both_views_and_replay_recomputes(strategy, monkeypatch):
    snap, plan, now = order(0)
    plan["strategy"] = strategy
    if strategy == "dynamic":
        plan["exit_cost"] = 0
    loop = QuoteLoop(snap, plan, now, demo=True, market=history(strategy))
    if not policy_for(strategy).history:
        assert review(snap, plan, now, demo=True) == loop.explain()

    original = Negotiator.rank
    evaluate = TurnPlanner.evaluate
    calls = []

    def check(self, pos, **kwargs):
        assert pos.board.clock > loop.pos.board.clock, "The explanation reranked this turn"
        return original(self, pos, **kwargs)

    def replay(self, pos, order):
        calls.append(pos.board.clock)
        return evaluate(self, pos, order)

    for clock in (0, 1):
        with monkeypatch.context() as context:
            context.setattr(Negotiator, "rank", check)
            quick = loop.current()
            report = loop.explain()
            assert report["clock"] == quick["clock"] == clock
            assert report["expected_cost"] == quick["expected_cost"]
            assert all(report["suggestion"][k] == v for k, v in quick["suggestion"].items())
            assert report["audit"]["inputs"].get("strategy", "rc2") == strategy
            for key in ("market", "payoff", "confidence"):
                assert report.get(key) == quick.get(key)
            original_record = deepcopy(report)
            report["suggestion"]["terms"].append("tampered")
            for key in ("market", "confidence", "payoff"):
                quick.get(key, {}).clear()
                report.get(key, {}).clear()
            assert original_record == loop.explain()
        with monkeypatch.context() as context:
            context.setattr(TurnPlanner, "evaluate", replay)
            assert verify(json.loads(json.dumps(original_record))) == 1
            assert calls == list(range(clock + 1))
        if not clock:
            loop.receive(bid(loop), clock=clock, at=now, event="counter", price=900)


def test_payoff_evidence_is_independent_of_agent_scratch_state():
    snap, plan, now = order(0)
    loop = QuoteLoop(snap, dict(plan, strategy="payoff"), now, demo=True, market=history("payoff"))
    expected = loop.explain()
    loop.agent.last.clear()
    loop.agent.read_rank.clear()
    loop.agent.safe_rank.clear()
    loop.agent.repriced.clear()
    assert loop.explain() == expected
    assert loop.current()["payoff"] == expected["payoff"]


@pytest.mark.parametrize(
    "strategy,wrong",
    [
        ("ev", "stream"),
        ("stream", "joint"),
        ("joint", "payoff"),
        ("trust", "joint"),
        ("payoff", "rc2"),
        ("missing", "rc2"),
    ],
)
def test_reject_foreign_or_missing_history(strategy, wrong):
    with pytest.raises(ValueError):
        TurnPlanner(0, strategy, history(wrong))


@pytest.mark.parametrize("field", ["strategy", "profiles", "confidence", "market", "payoff", "payoff_audit"])
def test_rc2_replay_rejects_foreign_policy_labels_and_evidence(field):
    record = review(*order(0), demo=True)
    record[field] = "reader" if field == "strategy" else {}
    with pytest.raises(ValueError, match="evidence mismatch"):
        verify(record)


def test_single_review_cannot_redirect_replay_to_lab_rounds():
    record = review(*order(0), demo=True)
    record["rounds"] = []
    with pytest.raises(ValueError, match="Ambiguous"):
        verify(record)
