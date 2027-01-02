"""Reproductions from the independent review, through buyer-facing interfaces."""

from copy import deepcopy
from dataclasses import replace
import json
import subprocess
import sys

import pytest

from research import lab
from src.engine.exchange import purchase
from src.engine.timing import Timing, Window
from src.pilot import __main__ as cli
from src.pilot.card import render
from src.pilot.intake import prepare
from src.pilot.journal import save
from src.pilot.loop import QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify
from src.sim.exchange import describe, resolve_step, settle


@pytest.fixture
def order():
    d = json.loads(cli.DEMO.read_text())
    for card in d["snapshot"]["suppliers"]:
        card["origin"] = "live"
    return d["snapshot"], d["plan"], d["as_of"]


@pytest.mark.parametrize("reason", ["expired", "blocked", "exit"])
def test_removed_quotes_never_refund_previous_bids(order, reason):
    snap, plan, now = order
    offer = plan["offers"]["B"]
    offer["history"] = [[800, 1005], [840, 995], [850, 976]]
    if reason == "expired":
        offer["expires_at"] = now
    else:
        snap["suppliers"][1]["blocked" if reason == "blocked" else "walked_away"] = True
    plan["offers"]["C"]["reply_seconds"] = 0
    with pytest.raises(ValueError, match="Impossible public history"):
        review(snap, dict(plan, clock=2), now)
    report = review(snap, dict(plan, clock=3), now)
    assert report["suggestion"]["action"] == "accept" and report["excluded"]["B"] == reason
    assert verify(report)


@pytest.mark.parametrize("timed", [True, False])
def test_roundoff_cannot_make_a_dominated_bid_beat_immediate_purchase(order, timed):
    snap, plan, now = order
    plan.update(clock=2, allowed=[], exit_cost=0)
    plan["offers"]["A"].update(opening=992, history=[], reply_seconds=0)
    plan["offers"]["B"].update(opening=930, history=[[700, 744], [743, 744]], declines=[1], hold="confirmed")
    for k, price in enumerate([9.92, 7.44]):
        snap["suppliers"][k]["latest_quote"] = price
        snap["events"][k]["parsed"]["unit_price"] = price
        plan["offers"]["AB"[k]]["terms"].update(moq=100, freight=0, lead_days=5, pay_day=5)
    plan["offers"]["C"]["expires_at"] = now
    pos, _, _ = prepare(snap, plan, now)
    if not timed:
        pos = replace(pos, timing=None)
    agent = lab.Negotiator(lab.ClosingMenus(), 0)
    assert agent(pos) == purchase(pos).proposal
    if timed:
        record = review(snap, plan, now)
        a, b = record["audit"]["ranking"][:2]
        assert a["seller"] == "B" and not a["bid"] and a["exits"] == 0
        assert b["bid"] and b["exits"] > 0 and {x["cost"] for x in b["branches"]} == {74400}
        assert verify(record)


def test_retries_ignore_unused_slot_boundaries_but_still_check_real_expiry(order, tmp_path):
    snap, plan, t = order
    for q in plan["offers"].values():
        q["reply_seconds"] = 0
    plan["offers"]["A"]["expires_at"] = t + plan["slot_seconds"] + 1
    first = review(snap, plan, t)
    assert save(tmp_path, "case", "source", first) == first
    assert save(tmp_path, "case", "source", review(snap, plan, t + 1)) == first
    plan["offers"]["A"]["expires_at"] += 1
    with pytest.raises(ValueError, match="Case changed"):
        save(tmp_path, "case", "source", review(snap, plan, t + 1))


def test_last_expiry_has_a_replayable_backup_but_no_quote_to_log(order, tmp_path):
    snap, plan, t = order
    loop = QuoteLoop(snap, plan, t)
    quick = loop.receive(loop.ranked[0].proposal, clock=1, at=t + 8000, event="exit")
    d = loop.explain()
    assert quick["expected_cost"] == d["expected_cost"] == plan["emergency"] * plan["order"]["quantity"]
    assert quick["valid_until_exclusive"] is d["valid_until_exclusive"] is None
    assert d["suggestion"]["action"] == "cover" and "verify_cover" in d["flags"]
    assert "已無有效報價" in render(d) and verify(d)
    with pytest.raises(ValueError, match="without active quotes"):
        save(tmp_path, "case", "source", d)
    with pytest.raises(ValueError, match="timing"):
        verify(dict(d, valid_until_exclusive=t + 9999))


def test_settlement_pairs_late_and_immediate_refusals_at_the_exact_expiry():
    case = lab.scenario(*lab.EXAMPLES[0])
    pos = lab.conservative(lab.Book(case.board, case.packages, lab.LIMITS)).start()
    action = lab.Negotiator(lab.ClosingMenus(), 75)(pos)
    assert resolve_step(case, pos, action)[0].outcome == "counter"
    windows = tuple(Window(q.seller, 2, 0, "confirmed", 2, 5000, 10000) for q in pos.board.quotes)
    pos = replace(pos, timing=Timing(0, windows))

    def policy(state):
        return action if state is pos else purchase(state).proposal

    for seed, elapsed, event in [(0, 2, "cover"), (1, 0, "accept")]:
        step = resolve_step(case, pos, action, timing_seed=seed)[0]
        assert step.elapsed == elapsed and step.outcome == "deadline" and step.reply is None
        result = settle(case, policy, pos, timing_seed=seed)
        assert result.trace[0] == step and result.trace[1].outcome == event and result.walks == 0
        trace = describe(case, result, pos.book.limits.allowed, initial=pos)["trace"]
        assert trace[0]["elapsed"] == elapsed and trace[1]["time"] == 1
        # Sampling a wait does not depend on whether a counter becomes a refusal.
        quotes = tuple(replace(w, refusal_bps=0) for w in windows)
        other = replace(pos, timing=Timing(0, quotes))
        counter = resolve_step(case, other, action, timing_seed=seed)[0]
        assert counter.elapsed == elapsed and counter.outcome == "counter"


def test_five_supplier_review_round_trips_through_both_cli_formats(order, tmp_path, monkeypatch, capsys):
    snap, plan, t = order
    plan["clock"] = 0
    offer = plan["offers"]["C"]
    seller, event = snap["suppliers"][2], snap["events"][2]
    snap.update(suppliers=[], events=[])
    for i, c in enumerate("ABCDE"):
        name, eid = "supplier-" + c, "event-" + c
        ask = 1000 + i
        a = deepcopy(offer)
        a.update(
            id=name,
            event_id=eid,
            opening=ask,
            reply_seconds=10,
            late_seconds=20,
            late_bps=5000,
            refusal_bps=1200,
            hold="confirmed",
        )
        a["terms"]["lead_days"] = 6
        plan["offers"][c] = a
        snap["suppliers"].append(dict(seller, id=name, accepted_event_ids=[eid], latest_quote=ask / 100))
        snap["events"].append(dict(event, id=eid, supplier_id=name, parsed=dict(event["parsed"], unit_price=ask / 100)))
    record = review(snap, plan, t)
    path = tmp_path / "input.json"
    path.write_text("{}")
    monkeypatch.setattr(cli, "predict", lambda *args: record)
    monkeypatch.setattr(sys, "argv", ["pilot", "review", "sample", str(path), "desk.sqlite"])
    cli.main()
    compact = capsys.readouterr().out
    pretty = json.dumps(record, indent=2)
    assert len(compact) < 8_000_000 < len(pretty)
    for data in (compact, pretty):
        path.write_text(data)
        result = subprocess.run(
            [sys.executable, "-S", "-m", "src.pilot.verify", str(path)], check=True, capture_output=True
        )
        assert b"Reproduced 1 round" in result.stdout
