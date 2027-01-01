"""Core v3.1 tests. No model server and no private data required."""

import json

import pytest

from src.engine.adaptive import Observations
from src.engine.v3 import Action, State, predict_bid, rank
from src.sim.adaptive import calibration, explore, train, tuned_schedules
from src.sim.adaptive_report import evaluate
from src.sim.arena import fixed, play, scenario
from src.sim.arena_demo import inspect
from src.sim.observed import audit, parse


def initial():
    return State(1000, 1200, (950, 950, 950, 1100))


def test_walk_penalty_is_separate_from_cash_cost_and_controls_decision():
    state = initial()
    counts = Observations(width=3, bins=4)
    counts.add(state, 850, "walk")
    counts.add(state, 850, "deal")
    free = counts.fit(minimum=1, walk_cost=0)
    expensive = counts.fit(minimum=1, walk_cost=0.15)
    best = free.rank(state)[0]
    assert (best.action, best.cost, best.walk) == (Action("bid", 850), 900, 0.5)
    assert expensive(state) == Action("cover", 950)
    assert expensive.rank(state)[1].cost == 900
    counts.add(state, 850, "deal")
    assert free.predict(state, 850).accept == 0.5


def test_continuation_cost_and_whole_path_exit_probability():
    s = initial()
    data = Observations(width=3, bins=4)
    data.add(s, 800, "deal")
    data.add(s, 800, "counter", 960)
    data.add(s.after(800, 960), 864, "deal")
    data.add(s.after(800, 960), 864, "walk")
    model = data.fit(minimum=1, walk_cost=0)
    chosen = model.rank(s)[0]
    assert chosen.action.price == 800
    assert chosen.cost == pytest.approx(0.5 * 800 + 0.25 * (864 + 950))
    assert chosen.walk == 0.25
    assert chosen.forecast.walk == 0


def test_deadline_and_walk_both_pay_for_backup():
    state = initial().after(750, 980).after(800, 960)
    data = Observations(width=3, bins=4)
    for outcome in ("deal", "deadline", "walk"):
        data.add(state, 912, outcome)
    model = data.fit(minimum=3, walk_cost=0)
    bid = next(p for p in model.rank(state) if p.action.kind == "bid")
    assert bid.cost == pytest.approx((912 + 1100 * 2) / 3)
    assert bid.walk == pytest.approx(1 / 3)


def test_condition_on_seller_move_then_back_off_on_low_support():
    data = Observations(width=3, bins=4)
    tight = initial().after(750, 1000)
    loose = initial().after(750, 900)
    for _ in range(3):
        data.add(tight, 900, "walk")
        data.add(loose, 810, "deal")
    data.add(initial().after(800, 1000), 900, "deal")
    model = data.fit(minimum=3, walk_cost=0)
    assert model.predict(tight, 900).walk == 1
    assert model.predict(loose, 810).walk == 0
    assert model.predict(initial().after(800, 1000), 900).walk == 0.75
    assert model.predict(initial().after(800, 950), 855).count == 7
    assert model.predict(tight, 850) is None
    assert model(initial()) == Action("cover", 950)


@pytest.mark.parametrize(
    "bad",
    [
        (initial(), 800, "counter", 799),
        (initial(), 800, "counter", None),
        (initial(), 800, "walk", 810),
        (initial(), 800, "deadline", None),
        (initial(), 800, "timeout", None),
        (initial(), True, "walk", None),
        (initial().after(900, 910), 850, "walk", None),
        (initial().after(750, 950).after(800, 930), 900, "counter", 920),
    ],
)
def test_never_learn_invalid_events(bad):
    data = Observations(width=3, bins=4)
    with pytest.raises(ValueError):
        data.add(*bad)
    assert not data.counts


def test_grid_estimates_and_historical_scoring_match():
    for state in (initial(), initial().after(800, 920)):
        for e in rank(state):
            if e.action.kind == "bid":
                assert predict_bid(state, e.action.price) == (e.accept, e.walk)
    with pytest.raises(ValueError):
        predict_bid(initial(), 1001)
    with pytest.raises(ValueError):
        predict_bid(initial().after(900, 910), 850)


def test_tuning_matches_full_enumeration():
    episodes = [scenario(82, i) for i in range(8)]
    scores = tuned_schedules(82, 8)
    assert len(scores) == 84
    for cost, walk, schedule in scores:
        rows = [play(s, b, fixed(*schedule)) for s, b in episodes]
        assert cost == sum(r["cost"] for r in rows) / 8
        assert walk == sum(r["outcome"] == "walk" for r in rows) / 8


def test_observed_prediction_split_is_chronological_and_aggregate_only(tmp_path):
    # Includes an off-grid price. The held-out episode must not affect the fitted probability.
    p = tmp_path / "tiny.private.jsonl"

    def row(label):
        return json.dumps({"opening": 1000, "turns": [[823, label, None]]}) + "\n"

    p.write_text(row("deal") * 30 + row("walk"))
    result = audit(p, 30)
    assert result["comparable"] == 1
    assert result["accept"]["adaptive_prediction"] == 1
    assert result["walk"]["adaptive_brier"] == 1
    assert "823" not in json.dumps(result)
    assert audit(p, 29)["comparable"] == 0
    with pytest.raises(ValueError):
        audit(p, 31)
    p.write_text('{"raw":"sensitive"}')
    with pytest.raises(ValueError, match="line 1") as info:
        audit(p, 1)
    assert "sensitive" not in str(info.value)


def test_terminal_and_censored_histories():
    assert len(parse('{"opening":1000,"turns":[[800,"counter",920]]}')) == 1
    assert len(parse('{"opening":1000,"turns":[[800,"counter",920],[870,"deal",null]]}')) == 2
    with pytest.raises(ValueError):
        parse('{"opening":1000,"turns":[[800,"walk",null],[850,"deal",null]]}')


def test_training_and_evaluation_splits_are_distinct(capsys):
    model = train(300, 1000).fit(minimum=5, walk_cost=0.075)
    assert calibration(model, explore(301, 20))["comparable"] > 0
    for seed in (3101, 3102):
        with pytest.raises(ValueError):
            evaluate(model, seed, 2)
    for regime in ("standard", "impatient", "patient"):
        report = evaluate(model, 303, 6, regime=regime)
        assert sum(report["policies"]["v3"]["adaptive_wins_ties_losses"]) == 6
    inspect(2027, 3, 1, model)
    assert "P(walk by end)" in capsys.readouterr().out


def test_reproduce_paired_model_results():
    from pathlib import Path

    from src.sim.adaptive import adaptive_policy

    root = Path(__file__).resolve().parents[1] / "results"
    traces = (root / "core_v3_price.jsonl", root / "core_v31_7b.jsonl")
    expected = json.loads((root / "core_v31_llm.json").read_text())
    model = adaptive_policy()
    assert {"simulation": True, **evaluate(model, 2027, 40, traces=traces)} == expected
    with pytest.raises(ValueError, match="Truncated"):
        evaluate(model, 2027, 41, traces=traces)
    with pytest.raises(ValueError, match="Mismatched"):
        evaluate(model, 2028, 40, traces=traces)
