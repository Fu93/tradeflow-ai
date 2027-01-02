"""Separate immediate bid predictions, contingent costs and realized savings."""

import json
from math import fsum, inf, nan
from pathlib import Path

import pytest

from research import decision_audit, tree_audit
from research.payoff_study import assignments, market
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.payoff import PayoffAgent, PayoffMenus, compare
from src.engine.position import conservative
from src.engine.response_table import LIMITS, check_forecast
from src.engine.trace import decision_rates
from src.pilot.__main__ import DEMO
from src.pilot.card import render
from src.pilot.journal import resolve, save
from src.pilot.loop import QuoteLoop
from src.pilot.report import decision_record
from src.pilot.review import review
from src.pilot.verify import verify
from tests.test_drift import order
from tests.test_payoff import history, loop

RESULTS = Path(__file__).resolve().parents[1] / "results"


@pytest.mark.parametrize(
    "field,value",
    [
        ("mass", 1.2),
        ("mass", nan),
        ("mass", True),
        ("correct", 1),
        ("read_exits", -0.01),
        ("safe_cost", inf),
        ("read_cost", -10),
    ],
)
def test_payoff_rejects_impossible_rows_even_if_masses_sum_to_one(field, value):
    rows = [dict(mass=0.5, correct=c, safe_cost=10, read_cost=9, safe_exits=0, read_exits=0) for c in (True, False)]
    rows[0][field] = value
    if field == "mass":
        rows[1]["mass"] = 1 - value
    with pytest.raises(ValueError):
        compare(rows, 0)
    assert "saving" not in rows[0]


@pytest.mark.parametrize(
    "row",
    [
        (True, 0.5, 0.5, ()),
        (100, nan, 0.5, ()),
        (100, 0.4, 0.2, ((0.4, 1.1),)),
        (100, 0.9, 0.2, ((-0.1, 0.5),)),
        (100, 0.8, 0.3, ()),
    ],
)
def test_invalid_forecast_rows(row):
    with pytest.raises(ValueError):
        check_forecast(row, terminal=False)


def test_missing_outcomes_only_allowed_for_terminal_refusals():
    check_forecast((100, 0.4, 0.3, ()), terminal=True)
    with pytest.raises(ValueError):
        check_forecast((100, 0.4, 0.3, ()), terminal=False)


def test_one_rounding_unit_does_not_create_negative_exits():
    class FullDistribution(Negotiator):
        def menu(self, seller, state, bundle):
            bid = next(a.price for a in state.actions() if a.kind == "bid")
            return [(bid, 0.9, 0, ((0.1, state.ask),))] if seller == "A" else [(bid, 0.99, 0.01, ())]

    case = market("split", 7300, 6, assignments(7300, 6))
    pos = conservative(Book(case.board, case.packages, LIMITS)).start()
    ranked = FullDistribution(ClosingMenus(), 0).rank(pos)
    assert 1 - 0.9 - 0.1 < 0
    assert any(d.proposal.move.seller == "A" and d.proposal.move.bid for d in ranked)
    assert all(d.exits >= 0 for d in ranked)


@pytest.mark.parametrize(
    "hold,wait,held",
    [
        ("confirmed", 0, True),
        ("unknown", 0, False),
        ("released", 0, False),
        ("confirmed", 300, False),
    ],
)
def test_last_buyer_turn_can_be_first_supplier_bid(hold, wait, held):
    sample = json.loads(DEMO.read_text())
    plan = dict(sample["plan"], clock=2)
    for spec in plan["offers"].values():
        spec.update(hold=hold, reply_seconds=wait, refusal_bps=10000)
    d = review(sample["snapshot"], plan, sample["as_of"], demo=True)
    assert verify(d) == 1 and d["suggestion"]["seller"] == "C" and d["quotes"]["C"]["turn"] == 0
    refusal = d["forecast"]["if_declined"]
    assert refusal == dict(seller="B", total=99000, held=held)
    assert ("仍可按原價買" in render(d)) == held
    assert ("held" in {b["event"] for b in d["audit"]["ranking"][0]["branches"]}) == held
    for spec in plan["offers"].values():
        spec.update(refusal_bps=0)
    assert "if_declined" not in review(sample["snapshot"], plan, sample["as_of"], demo=True)["forecast"]


@pytest.mark.parametrize("fee,take,outcome", [(75, True, "deal"), (185, False, "counter")])
def test_journal_and_buyer_card_use_weighted_immediate_forecast(tmp_path, fee, take, outcome):
    snap, plan, now = order(0)
    for card in snap["suppliers"]:
        card["origin"] = "live"
    q = QuoteLoop(snap, dict(plan, strategy="payoff", exit_cost=fee), now, market=PayoffMenus(history()))
    d = q.explain()
    report = d["payoff"]
    assert report["take"] is take and verify(d) == 1
    point, weighted = decision_audit.first_quote(q.pos, q.ranked[0].proposal, report)
    rates = decision_rates(d)
    assert point == d["forecast"]["deal"] and point != weighted
    assert rates["deal"] == pytest.approx(weighted)
    assert rates["walk"] < report["value"]["read_exits" if take else "safe_exits"]
    assert len(rates["components"]) == 5 and f"{weighted:.2%}" in render(d)
    save(tmp_path, "order", "key", d)
    actual = dict(at=now, outcome=outcome, **{k: d["suggestion"][k] for k in ("seller", "action", "terms", "price")})
    item = resolve(tmp_path, "order", actual, now)
    assert item["score_basis"] == "profile_mixture"
    assert item["scored_probability"] == pytest.approx(weighted)
    assert item["brier"] == pytest.approx((weighted - int(outcome == "deal")) ** 2)
    assert resolve(tmp_path, "order", actual, now) == item


def test_two_seller_worlds_reconcile_with_independent_estimate_and_replay():
    case = market("split", 7300, 37, assignments(7300, 37))
    full = Book(case.board, case.packages, LIMITS)
    pos = conservative(full).start()
    model = PayoffMenus([("A", ("price", 20, "split")), ("B", ("price", 20, "split"))] * 5)
    agent = PayoffAgent(model, 75)
    bid = agent(pos)
    d = decision_record(pos, case.packages.order, 75, "USD", strategy="payoff", market=model)
    assert d["allowed"] == ["delivery"] and "volume" in full.limits.allowed
    assert len(d["payoff"]["scenarios"]) == 25 and verify(d) == 1
    _, weighted = decision_audit.first_quote(pos, bid, agent.last)
    assert decision_rates(d)["deal"] == pytest.approx(weighted)
    d["payoff"]["scenarios"][0]["mass"] = -0.01
    with pytest.raises(ValueError):
        decision_rates(d)


def test_rate_checks_reconcile_cost_and_distinguish_waits():
    d = loop(timed=True).explain()
    rates = decision_rates(d)
    assert fsum(r["weight"] for r in rates["components"]) == pytest.approx(1)
    for row in rates["components"]:
        assert 0 <= row["walk"] <= 1 - row["deal"]
    d["payoff"]["value"]["read_cost" if d["payoff"]["take"] else "safe_cost"] += 1
    with pytest.raises(ValueError):
        decision_rates(d)


def test_reference_tree_checks_all_bids_and_frozen_response_tables():
    audit = tree_audit.run()
    frozen = json.loads((RESULTS / "tree_audit.json").read_text())
    assert audit["positions"] == frozen["positions"] == 24
    assert audit["candidates"] == frozen["candidates"] and sum(audit["candidates"].values()) == 4180
    assert audit["cells"] == frozen["cells"] and sum(audit["cells"].values()) == 20598
    assert audit["candidates"]["acceptance"] == 380 and audit["cells"]["acceptance"] == 7188
    assert audit["candidates"]["dynamic"] == 380
    errors = audit["dynamic_max_error"]
    assert (
        set(errors)
        == set(frozen["dynamic_max_error"])
        == {"anchor_cents", "loss_cents", "probability", "worst_cents", "score_cents"}
    )
    assert errors["probability"] < 1e-10 and max(errors.values()) < 1e-7
    assert audit["max_error_cents"] < 1e-7


def test_replay_one_fresh_stream_and_check_denominators():
    report = json.loads((RESULTS / "decision_audit.json").read_text())
    mode, seed, rows = decision_audit.stream(("split", 8101))
    assert len({r["index"] for r in rows}) == len(rows)
    assert decision_audit.summarize(rows) == pytest.approx(report["by_seed"][mode][str(seed)])
    for key in ("changed", "comparisons", "scored"):
        assert report["aggregate"][key] == sum(g[key] for g in report["by_panel"].values())
    assert report["aggregate"]["changed"] == sum(v["n"] for v in report["changed_by_hit"].values())
