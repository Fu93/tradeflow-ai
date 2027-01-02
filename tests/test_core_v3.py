"""Invariants for the public information set, expectimax and paired replay."""

import json
from dataclasses import replace
from io import BytesIO
from pathlib import Path

import pytest

from src.engine.v3 import Action, State, decide, posterior, rank
from src.sim import arena_llm
from src.sim.arena import BASELINES, Supplier, fixed, play, scenario
from src.sim.arena_report import benchmark, replay


def test_expiring_backup_changes_first_bid_and_depth_changes_strategy():
    base = State(1000, 1200, (1005,) * 4)
    expiring = replace(base, cover=(1005, 1200, 1200, 1200))
    assert decide(base).price < decide(expiring).price
    tight = replace(base, cover=(920, 920, 920, 1150))
    assert decide(tight) != rank(tight, depth=1)[0].action


def test_rejection_updates_range_without_hard_floor():
    initial = State(1000, 1200, (1000,) * 4)
    firm = posterior(initial.after(850, 997))
    flexible = posterior(initial.after(850, 900))
    assert firm != flexible
    for belief in (firm, flexible):
        assert sum(h.weight for h in belief) == pytest.approx(1)
        assert any(h.floor < 850 and h.weight > 0 for h in belief)
    assert max(h.floor for h in flexible) <= 900
    assert sum(h.weight * h.hold for h in firm) > sum(h.weight * h.hold for h in flexible)


def test_last_bid_has_no_free_retry():
    state = State(1000, 1200, (980, 1170))
    for e in rank(state):
        if e.action.kind == "bid":
            assert e.cost == pytest.approx(e.accept * e.action.price + (1 - e.accept) * 1170)
        assert 0 <= e.accept + e.walk <= 1


def test_ceiling_risk_and_edge_prices():
    s = State(1000, 770, (760, 765, 770))
    assert all(a.price <= 770 and a.kind != "accept" for a in s.actions())
    assert rank(s, max_walk=0)[0].action == Action("cover", 760)
    assert all(e.action.kind != "bid" for e in rank(s, max_walk=0))
    assert decide(State(1, 1, (1, 1))).price == 1
    tiny = State(2, 2, (2, 2, 2))
    assert all(e.cost > 0 for e in rank(tiny))
    assert sum(h.weight for h in posterior(tiny.after(1, 2))) == pytest.approx(1)
    with pytest.raises(ValueError):
        rank(s, max_walk=float("nan"))
    with pytest.raises(ValueError):
        rank(s, depth=4)


@pytest.mark.parametrize(
    "change",
    [
        dict(opening=0),
        dict(cover=[980, 980]),
        dict(history=((800,),)),
        dict(cover=(1000,)),
        dict(cover=(1000, 1201)),
        dict(ceiling=True),
        dict(history=((800, 800),)),
        dict(history=((850, 990), (800, 880))),
        dict(history=((850, 1010),)),
        dict(history=((0, 980),)),
    ],
)
def test_invalid_mandates(change):
    with pytest.raises(ValueError):
        replace(State(1000, 1200, (980,) * 4), **change)


def test_walk_and_last_round_failure_use_next_backup():
    state = State(1000, 1200, (910, 1100))
    seller = Supplier("test", 980, 0, 0, 0, ((0, 0, 0),))
    for opponent, expected in [(seller, "walk"), (replace(seller, patience=1), "deadline")]:
        result = play(state, opponent, fixed(80))
        assert (result["cost"], result["saved"], result["outcome"]) == (1100, -190, expected)
    with pytest.raises(ValueError, match="Illegal"):
        play(state, seller, lambda s: Action("bid", 9999))


def test_no_hidden_supplier_fields_and_common_random_draws():
    state, seller = scenario(17, 1)
    assert (state, seller) == scenario(17, 1)
    assert set(vars(state)) == {"opening", "ceiling", "cover", "history", "declines"}
    for policy in (*BASELINES.values(), decide):
        result = play(state, seller, policy)
        assert len(result["trace"]) <= state.remaining
        assert replay(state, seller, dict(cover=state.cover, **result)) == result
        assert result["cost"] <= state.ceiling


def test_replay_detects_edited_outcomes_and_incomplete_logs(tmp_path):
    state, seller = scenario(11, 0)
    row = dict(index=0, seed=11, mode="letter", model="test", cover=state.cover, **play(state, seller, fixed(80)))
    row["trace"][0]["result"] += 1
    with pytest.raises(ValueError, match="transition"):
        replay(state, seller, row)
    path = tmp_path / "trace.jsonl"
    path.write_text(json.dumps(row))
    with pytest.raises(ValueError, match="exactly"):
        benchmark(11, 2, (path,))
    path.write_text((json.dumps(row) + "\n") * 2)
    with pytest.raises(ValueError, match="metadata"):
        benchmark(11, 2, (path,))


def test_model_uses_legal_actions_and_fails_closed(monkeypatch):
    state = State(1000, 1200, (980,) * 4).after(800, 940)
    response = {"model": "test", "choices": [{"message": {"content": "800"}}]}

    def request(req, timeout):
        body = json.loads(req.data)
        assert "Bid 800 rejected" in body["messages"][1]["content"]
        assert req.full_url.startswith("http://127.0.0.1:")
        assert body["temperature"] == 0 and body["grammar"]
        return BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(arena_llm, "urlopen", request)
    assert arena_llm.choose(state, "test", 8099, "price") == Action("bid", 800)
    with pytest.raises(ValueError, match="Invalid model"):
        arena_llm.choose(state, "test", 8099)
    with pytest.raises(ValueError, match="alias"):
        arena_llm.choose(state, "wrong", 8099)


def test_deterministic_report():
    first = benchmark(7, 8)
    assert first == benchmark(7, 8)
    for line in first["policies"].values():
        assert sum(line["v3_wins_ties_losses"]) == 8
        assert sum(line[k] for k in ("deals", "walks", "expired", "covers")) == 8


def test_ranked_search_obeys_public_constraints():
    def buyer(state):
        best = rank(state, max_walk=0.15)[0]
        assert best.walk <= 0.15
        assert best.cost <= min(state.ask, state.cover[state.turn])
        assert best.action.price <= state.ceiling
        return best.action

    for i in range(25):
        initial, seller = scenario(71, i)
        trace = play(initial, seller, buyer)["trace"]
        prices = [step["price"] for step in trace if step["action"] == "bid"]
        assert prices == sorted(prices)


def test_real_model_recordings_replay_against_published_scores():
    results = Path(__file__).resolve().parents[1] / "results"
    logs = (results / "core_v3_llm.jsonl", results / "core_v3_price.jsonl")
    expected = json.loads((results / "core_v3_paired.json").read_text())
    assert benchmark(2027, 100, logs) == expected


def test_demo_shows_supplier_only_after_last_choice(capsys):
    from src.sim.arena_demo import inspect

    inspect(2027, 3, 1)
    text = capsys.readouterr().out
    assert text.index("Round 3") < text.index("Seller revealed")
    assert "trained_ladder" in text


def test_bad_trace_cannot_silently_end_early():
    state, seller = scenario(2027, 3)
    result = play(state, seller, decide)
    result["trace"].pop()
    with pytest.raises(ValueError, match="ended early"):
        replay(state, seller, dict(cover=state.cover, **result))


def test_training_and_invalid_schedules():
    from src.sim.arena import train_ladder

    schedule = train_ladder(cases=4)
    assert len(schedule) == 3 and tuple(sorted(schedule)) == schedule
    with pytest.raises(ValueError):
        fixed()


def test_model_cli_records_only_successful_turns(monkeypatch, tmp_path):
    import sys

    path = tmp_path / "new.jsonl"
    monkeypatch.setattr(sys, "argv", ["arena_llm", str(path), "--model", "test", "--cases", "2"])
    monkeypatch.setattr(arena_llm, "choose", lambda state, *args: state.actions()[0])
    arena_llm.main()
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    assert [r["index"] for r in rows] == [0, 1]
    assert all(r["outcome"] == "cover" for r in rows)
    with pytest.raises(FileExistsError):
        arena_llm.main()
