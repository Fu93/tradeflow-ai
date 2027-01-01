"""Offline study, pilot journal and integration with a temporary real desk schema."""

import json
import sys
import time
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from src.engine.market import Move
from src.engine.packages import Order, Terms
from src.engine.v3 import State
from src.sim.drift import guard, observed
from src.sim.field_audit import audit, clustered, evaluate, extract
from src.sim.market import fit, ladder, play, world
from src.sim.response_selection import Predictor, histories, select
from src.sim.shadow_pilot import advise, build, cents, main, record, review, snapshot, summary

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def demo():
    fixture = json.loads((ROOT / "data/eval/core_v33_demo.json").read_text())
    return fixture["snapshot"], fixture["plan"], fixture["as_of"]


@pytest.fixture(scope="module")
def base():
    return fit(5000)


def test_extract_orders_by_actual_time_and_separates_market_events():
    t = datetime(2013, 2, 1)
    a, b = (t, 0, 7, 700.0), (t + timedelta(minutes=1), 2, 7, 900.0)
    for code, label in [
        (0, "expire"),
        (1, "accept"),
        (2, "decline"),
        (7, "counter"),
        (8, "sold_elsewhere"),
        (9, "accept"),
    ]:
        c = (t + timedelta(minutes=2), 1, code, 800.0)
        assert extract([b, c, a], "s") == ("test", ("s", 2, 5, label))
    assert extract([a, b], "s") == ("incomplete", None)
    assert extract([a, b, (t, 1, 7, 800.0)], "s") == ("nonstandard", None)
    assert extract([(datetime(2012, 12, 28), 0, 7, 700.0), b, c], "s") == ("buffer_or_crossing", None)


def test_temporal_audit_handles_sparse_and_unseen_sellers(tmp_path):
    result = evaluate([("X", 2, 2, "accept")] * 40, [("X", 2, 3, "accept"), ("Z", 4, 2, "counter")])
    assert result["unseen"]["cases"] == 1
    assert result["test"]["brier"]["base"] == result["test"]["brier"]["history"]
    assert clustered([("x", 2, 2, "accept")] * 2, [0, 1], [1, 0]) is None
    p = tmp_path / "data"
    p.write_bytes(b"truncated")
    with pytest.raises(ValueError):
        audit(p)


def test_packages_charge_full_moq_and_reject_unaffordable_orders():
    order = Order(100, 120, 110000, 20, 35, 1000, 500)
    terms = Terms(110, 2000, 25, 5)
    cost = order.cost(terms, 900)
    assert (cost.units, cost.cash, cost.funding, cost.delay) == (110, 101000, 543, 2500)
    assert cost.per_unit == 1040.43
    assert order.cost(replace(terms, pay_day=26), 900).funding == 0
    for field in [dict(moq=130), dict(lead_days=36), dict(freight=30000), dict(pay_day=-1), dict(moq=True)]:
        with pytest.raises(ValueError):
            order.cost(replace(terms, **field), 900)


def test_budget_is_hard_and_terminal_policy_can_choose_higher_unit_price(demo, base):
    snap, plan, now = demo
    board, terms = build(snap, plan, now, demo=True)
    assert board.buy() == Move("A", 940)
    policy = Predictor("frozen", base, False).planner(75, terms)
    assert policy.purchase(board).move == Move("B", 976)
    assert policy(replace(board, clock=3, quotes=tuple(replace(q, through=3) for q in board.quotes))) == Move("B", 976)
    plan["order"]["max_units"] = 100
    board, _ = build(snap, plan, now, demo=True)
    assert [q.seller for q in board.quotes] == ["B", "C"]
    plan["order"]["budget"] = 100000
    with pytest.raises(ValueError):
        build(snap, plan, now, demo=True)


@pytest.mark.parametrize(
    "field,value",
    [
        ("origin", "simulated"),
        ("quote_confirmed", False),
        ("blocked", True),
        ("walked_away", True),
        ("currency", "EUR"),
        ("counter_held", True),
        ("accepted_event_ids", ["old"]),
        ("supplier_moq", {"status": "stated", "quantity": 200}),
        ("supplier_lead_time", {"status": "conflict"}),
        ("quote_validity", {"status": "stated", "valid_until": "2026-12-01"}),
    ],
)
def test_no_stale_or_inconsistent_input(demo, field, value):
    snap, plan, now = demo
    snap["suppliers"][0][field] = value
    with pytest.raises(ValueError):
        build(snap, plan, now, demo=True)


def test_reject_wrong_currency_expiry_and_fixtures(demo):
    snap, plan, now = demo
    with pytest.raises(ValueError):
        build(snap, plan, now)
    with pytest.raises(ValueError):
        build(snap, plan, now + 3600, demo=True)
    snap["events"][0]["parsed"]["currency"] = "CNY"
    with pytest.raises(ValueError):
        build(snap, plan, now, demo=True)
    for v in [1.001, -1, 0, True, "NaN", None]:
        with pytest.raises(ValueError):
            cents(v)


def test_selection_requires_independent_history_and_support(base, tmp_path):
    p = tmp_path / "records"
    a = dict(episode="x", start=1, end=2, opening=1000, turns=[[800, "deal", None]])
    b = dict(a, episode="y", start=3, end=4)

    def check(row):
        p.write_text(json.dumps(a) + "\n" + json.dumps(row))
        return histories(p, 3, 5)

    train, valid = check(b)
    assert select(base, train, valid)[0].name == "frozen"
    assert select(base, train * 50, valid * 50)[0].name == "local"
    for bad in [dict(b, start=2), dict(b, episode="x"), dict(b, end=5), dict(b, extra="private"), dict(b, start=5)]:
        with pytest.raises(ValueError, match="line 2"):
            check(bad)


def test_guard_uses_observed_actions_only():
    s = State(1000, 1200, (1200,) * 4)
    mid = [(s, 800, "counter", 902)]
    firm = [(s, 800, "counter", 995)]
    assert guard("updated", [mid] * 9)[0] == "updated"
    assert guard("updated", [mid] * 12)[0] == "frozen"
    assert guard("frozen", [firm] * 15)[0] == "updated"
    case = world(88, 1)
    assert observed(case.initial, play(case, ladder((100,)))) == []


def test_journal_no_overwrite_and_missing_outcomes_are_unscored(demo, base, tmp_path):
    snap, plan, now = demo
    board, terms = build(snap, plan, now, demo=True)
    pred = dict(recorded_at=now, **advise(board, terms, Predictor("frozen", base, False), 75))
    record(tmp_path / "predictions", "case1", pred)
    with pytest.raises(FileExistsError):
        record(tmp_path / "predictions", "case1", pred)
    with pytest.raises(ValueError):
        record(tmp_path, "../escape", pred)
    assert summary(tmp_path)["pending"] == 1
    human = dict(at=now + 10, bid=True, seller="A", price=840, outcome=None)
    with pytest.raises(ValueError):
        review(pred, dict(human, at=now))
    record(tmp_path / "observations", "case1", review(pred, human))
    assert summary(tmp_path)["matched_deal_brier"] is None
    assert summary(tmp_path)["pending"] == 0


def test_real_desk_schema_read_only_and_cli(tmp_path, monkeypatch, capsys, base):
    for name in ("TRADEFLOW_LLM_API_KEY", "OPENAI_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DESK_N_SAMPLES", "200")
    monkeypatch.setenv("DESK_N_GRID", "8")
    from src.desk import service
    from src.desk.store import DeskStore
    from src.sim import shadow_pilot

    db = tmp_path / "desk.db"
    store = DeskStore(str(db))
    try:
        opened = service.create_deal(
            store,
            product="test",
            quantity=100,
            target_price=8,
            ceiling_price=12,
            risk_tolerance=0.5,
            seed=11,
            currency="CNY",
            suppliers=[
                dict(name=f"demo factory {i}", address=f"factory{i}@example.test", channel="email") for i in range(4)
            ],
        )
        deal = opened["deal"]["id"]
        seat = opened["suppliers"][0]["id"]
        event = service.ingest_message(store, deal, source="paste", raw_text="单价 9.40 元/把。", supplier_id=seat)[
            "event"
        ]
        token = event["provenance"].get("suggested_token") or event["provenance"]["candidates"][0]
        service.accept_review(store, deal, event["id"], seat, chosen_token=token)
        before = snapshot(db, deal)
        assert before == store.get_snapshot(deal)
        card = before["suppliers"][0]
        plan = dict(
            deal_id=deal,
            currency="CNY",
            clock=0,
            slot_seconds=1800,
            emergency=1200,
            exit_cost=75,
            order=dict(
                quantity=100,
                max_units=100,
                budget=125000,
                target_days=20,
                latest_days=30,
                annual_bps=1000,
                late_per_day=200,
            ),
            offers=dict(
                A=dict(
                    id=seat,
                    event_id=event["id"],
                    received_at=card["quote_received_at"],
                    confirmed=True,
                    expires_at=int(time.time()) + 7200,
                    opening=940,
                    history=[],
                    terms=dict(moq=80, freight=500, lead_days=14, pay_day=15, duty_bps=0),
                )
            ),
        )
        now = int(time.time()) + 1
        build(before, plan, now)
        from src.pilot import __main__ as pilot38

        monkeypatch.setattr(pilot38, "time", lambda: now)
        current = dict(plan, allowed=[], locked_delivery=[], terms_confirmed=True)
        result = pilot38.predict(tmp_path / "v38", "first", db, current)
        assert result["quotes"]["A"]["price"] == 940
        assert "outside_benchmark_scale" in result["flags"]
        assert not result["automatic_execution"] and snapshot(db, deal) == before
        folder = tmp_path / "journal"
        path = tmp_path / "plan"
        path.write_text(json.dumps(plan))
        monkeypatch.setattr(shadow_pilot, "fit", lambda: base)
        monkeypatch.setattr(shadow_pilot, "time", lambda: now)

        def cli(*args):
            monkeypatch.setattr(sys, "argv", ["shadow", "--folder", str(folder), *map(str, args)])
            capsys.readouterr()
            main()
            return json.loads(capsys.readouterr().out)

        assert cli("predict", "x", path, db) == {"recorded": True}
        raw = (folder / "predictions/x.json").read_text()
        assert "factory" not in raw and seat not in raw and "单价" not in raw
        action = json.loads(raw)["suggestion"]
        now += 10
        path.write_text(json.dumps(dict(at=now, outcome="deal" if action["bid"] else "purchase", **action)))
        assert cli("resolve", "x", path) == {"resolved": True}
        assert cli("summary")["exact"] == 1
        assert store.get_snapshot(deal) == before
    finally:
        store.close()
