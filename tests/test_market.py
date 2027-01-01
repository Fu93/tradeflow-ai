"""Contracts, inference, planning and restricted self-play for the offline three-supplier arena."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

import pytest

from src.engine.adaptive import Observations
from src.engine.market import Coordinator, Market, Move, Quote, RangeModel
from src.engine.v3 import State
from src.sim.arena import Supplier
from src.sim.league import assess, learn, payoff_table
from src.sim.market import SCHEDULE, Vendor, World, buyers, fit, play, world
from src.sim.market_report import identify, select, summarize


def quote(name="A", price=1000, through=3):
    return Quote(name, through, State(price, 1200, (1200,) * 4))


def room(*quotes):
    return Market(0, quotes, 1200, 1200)


def simple():
    public = quote().local
    pooled = Observations(width=3, bins=4)
    groups = {}
    for label, reply in [("soft", 900), ("firm", 995)]:
        data = Observations(width=3, bins=4)
        for table in (pooled, data):
            for _ in range(8):
                table.add(public, 800, "counter", reply)
            table.add(public, 850, "deal")
            table.add(public, 750, "walk")
        groups[label] = data.fit(minimum=1, walk_cost=0)
    return RangeModel(pooled.fit(minimum=1, walk_cost=0), groups, bins=4)


def test_clock_expires_untouched_sellers_and_preserves_other_histories():
    board = room(quote(), quote("B", 910, 0), quote("C", 1020))
    board = board.advance(Move("A", 800, True), 900)
    assert [q.seller for q in board.quotes] == ["A", "C"]
    assert board.quotes[0].local.history == ((800, 900),)
    assert board.quotes[1].local.history == ()
    assert board.buy() == Move("A", 900)
    with pytest.raises(ValueError):
        board.check(Move("B", 910))
    board = board.advance(Move("A", 810, True), None)
    assert board.buy() == Move("C", 1020)


def test_only_live_bids_are_legal():
    board = room(quote())
    for action in [
        Move("A", 800),
        Move("A", 799, True),
        Move("A", 800.0, True),
        Move(None, 1000),
        Move(None, 1200, True),
        Move("B", 800, True),
    ]:
        with pytest.raises(ValueError):
            board.check(action)
    with pytest.raises(ValueError):
        board.advance(board.buy(), None)
    with pytest.raises(ValueError):
        room(quote(), quote())
    with pytest.raises(ValueError):
        replace(board, emergency=1201)
    with pytest.raises(ValueError):
        replace(board, clock=4)
    with pytest.raises(ValueError):
        replace(board, clock=3).check(Move("A", 800, True))
    assert room(quote(through=0)).advance(Move("A", 800, True), 900).buy() == Move(None, 1200)


def test_one_purchase_even_with_three_willing_sellers():
    vendor = Vendor(Supplier("test", 650, 1, 0, 0, ((1, 1, 1),) * 3))
    market = room(*(quote(k) for k in "ABC"))
    result = play(World(market, dict.fromkeys("ABC", vendor)), lambda _: Move("B", 800, True))
    assert result.winner == "B" and result.cost == 800 and len(result.trace) == 1


def test_all_three_can_walk_before_emergency_purchase():
    vendor = Vendor(Supplier("test", 995, 0, 0, 0, ((0, 0, 0),) * 3))
    market = room(*(quote(k) for k in "ABC"))
    result = play(World(market, dict.fromkeys("ABC", vendor)), lambda b: Move(b.quotes[0].seller, 750, True))
    assert (result.winner, result.cost, result.walks) == (None, 1200, 3)


def test_counter_is_evidence_only_for_this_thread():
    model = simple()
    state = quote().local
    soft, firm = state.after(800, 900), state.after(800, 995)
    assert model.posterior(soft)[0] > model.posterior(firm)[0]
    assert model.posterior(soft, 0.02) == model.prior()
    assert model.posterior(firm, 0.02) == model.posterior(firm)
    assert model.posterior(state) == (0.5, 0.5)
    assert model.posterior(state.after(950, 970)) == model.prior()
    for p in [model.prior(), model.posterior(firm)]:
        f = model.mix(state, 800, p)
        assert sum(x for x, _ in f.counters) + f.accept + f.walk == pytest.approx(1)


def test_best_rival_price_and_expiry_change_a_walk_branch():
    policy = Coordinator(simple(), depth=1, walk_cost=75)

    def walk(board):
        return next(c for c in policy.rank(board) if c.move == Move("A", 750, True))

    live = walk(room(quote(), quote("B", 920, 1)))
    gone = walk(room(quote(), quote("B", 920, 0)))
    assert (live.cost, live.walks, live.score) == (920, 1, 995)
    assert gone.cost == 1200
    assert policy(room()) == Move(None, 1200)


def test_can_switch_after_failure_and_score_future_bids():
    board = room(quote(), quote("B"))

    def branch(depth):
        return next(
            c for c in Coordinator(simple(), depth=depth, walk_cost=0).rank(board) if c.move == Move("A", 750, True)
        )

    assert branch(1).cost == 1000
    assert branch(2).cost == 850
    assert branch(3).cost == 850
    for depth in [0, 4]:
        with pytest.raises(ValueError):
            Coordinator(simple(), depth=depth, walk_cost=0)


def test_hidden_preferences_are_inaccessible_to_buyer_and_market_replays():
    case = world(123, 3)
    assert case.initial == case.opponent("B", "hold").initial
    assert case == world(123, 3)
    assert set(vars(case.initial)) == {"quotes", "ceiling", "clock", "emergency"}
    assert all(set(vars(q)) == {"seller", "through", "local"} for q in case.initial.quotes)
    for buyer in buyers(simple(), SCHEDULE).values():
        outcome = play(case, buyer)
        assert play(case, buyer) == outcome
        assert 0 < outcome.cost <= 1200
        assert len(outcome.trace) <= 4


def test_population_uses_simultaneous_best_responses():
    table = {
        "a": {"x": {"score": 1, "margin": 3}, "y": {"score": 1, "margin": 2}},
        "b": {"x": {"score": 5, "margin": 0}, "y": {"score": 5, "margin": 3}},
    }
    buyer, seller, path = learn(table, 1)
    assert path == [("a", "y")]
    assert buyer == Counter(a=2, b=1) and seller == Counter(x=1, y=2)
    result = assess(table, buyer, seller)
    assert result["buyer_deviation_gain"] == pytest.approx(4 / 3)
    with pytest.raises(ValueError):
        learn(table, 0)


def test_small_experiment_is_reproducible_and_counts_every_market():
    model = fit(2500)
    assert len(select(4)) == 84
    assert identify(model, 100) == identify(model, 100)
    assert payoff_table(model, 11, 3) == payoff_table(model, 11, 3)
    sample = [play(world(88, i), Market.buy) for i in range(10)]
    s = summarize(sample, sample, ["fixed"] * 10)
    assert s["joint_wins_ties_losses"] == [0, 10, 0]
    assert s["joint_saves_cents"]["ci95"] == [0, 0]


def test_language_model_menu_and_verified_replay():
    from src.sim.market_llm import MODEL, SEED, cheapest_terminal, prompt, replay

    case = world(SEED, 0)
    content, menu = prompt(case.initial)
    assert "floor" not in content and "style" not in content
    for move in menu.values():
        case.initial.check(move)
    row = dict(model=MODEL, seed=SEED, index=0, decisions=["E"], cost=1200, walks=0)
    result = replay(row, 0)
    assert result.winner is None
    assert cheapest_terminal(result, 0) == play(case, Market.buy)
    for change in [dict(cost=1), dict(seed=0), dict(decisions=["A1"]), dict(decisions=[]), dict(decisions=["E", "E"])]:
        with pytest.raises(ValueError):
            replay(row | change, 0)


def test_followup_uses_its_own_reference_and_common_exit_cost():
    from src.sim.market import EXIT_COST, Result

    a = Result(900, "A", 1, ())
    b = Result(910, "B", 0, ())
    scores = summarize([a, a], [b, b], ["x", "x"], name="conservative")
    assert "joint_saves_cents" not in scores
    assert scores["conservative_saves_cents"]["mean"] == -10
    assert scores["conservative_avoids_exits_pp"]["mean"] == 100
    assert scores["conservative_score_improvement"]["mean"] == EXIT_COST - 10


def test_risk_tail_includes_worst_prices_and_nearest_rank():
    from src.sim.market_tail import tails

    assert tails(list(range(40, 0, -1))) == {"median": 20.5, "p95": 38, "worst_five_pct_mean": 39.5}


def test_replay_panel_shows_only_prior_public_information():
    from src.sim.market_html import trace

    case = world(3207, 0)
    board = case.initial
    q = board.quotes[0]
    bid = next(a.price for a in q.local.actions() if a.kind == "bid")
    move = Move(q.seller, bid, True)
    result = play(case, lambda b: move if b.clock == 0 else b.buy())
    panel = trace(case, result, Coordinator(simple(), walk_cost=75))
    assert panel[2][0]["live"] == {q.seller: q.local.opening for q in board.quotes}
    assert panel[2][0]["belief"] == {}
    assert len(panel[2]) == len(result.trace)


def test_every_saved_model_action_replays_and_matches_summary():
    import json
    from pathlib import Path
    from statistics import fmean

    from src.sim.market_llm import CASES, cheapest_terminal, replay

    folder = Path(__file__).resolve().parents[1] / "results"
    log = [json.loads(line) for line in (folder / "core_v32_7b.jsonl").read_text().splitlines()]
    summary = json.loads((folder / "core_v32_llm.json").read_text())
    assert len(log) == summary["cases"] == CASES
    assert sum(len(row["decisions"]) for row in log) == summary["calls"]
    raw = [replay(row, i) for i, row in enumerate(log)]
    corrected = [cheapest_terminal(result, i) for i, result in enumerate(raw)]
    for name, series in [("llm", raw), ("llm_cheapest_terminal", corrected)]:
        stats = summary["policies"][name]
        assert fmean(x.cost for x in series) == stats["mean_cents"]
        assert sum(x.walks > 0 for x in series) == stats["any_walk"]
        assert sum(x.winner is None for x in series) == stats["emergency"]
