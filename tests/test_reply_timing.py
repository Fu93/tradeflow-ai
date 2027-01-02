"""Changing reply time must change the live options, not the bid budget."""

from copy import deepcopy
from dataclasses import replace
import json

import pytest

from research import lab
from src.engine.exchange import purchase
from src.engine.timing import Timing, Window
from src.pilot import __main__ as cli
from src.pilot.card import render
from src.pilot.journal import save
from src.pilot.review import decision_record, review
from src.pilot.verify import verify
from src.sim.exchange import settle


@pytest.fixture
def closing():
    case = lab.scenario(*lab.EXAMPLES[0])
    limits = replace(lab.LIMITS, allowed=("delivery",))
    pos = lab.conservative(lab.Book(case.board, case.packages, limits)).start()
    agent = lab.Negotiator(lab.ClosingMenus(), lab.EXIT_COST)
    for _ in range(2):
        action = agent(pos)
        step, _ = lab.resolve_step(case, pos, action)
        pos = pos.advance(action, step.reply)
    assert agent(pos).move.price == 783
    return case, pos, agent


def timed(pos, wait, hold):
    windows = tuple(
        Window(q.seller, 10800 if q.seller == "A" else 3600, wait, hold if q.seller == "B" else "unknown")
        for q in pos.board.quotes
    )
    return replace(pos, timing=Timing(0, windows))


@pytest.mark.parametrize(
    "wait,hold,live,cost,price",
    [
        (0, "confirmed", "ABC", 82855, 752),
        (3599, "confirmed", "ABC", 82855, 752),
        (3600, "confirmed", "A", 84296, 783),
        (3601, "confirmed", "A", 84296, 783),
        (0, "released", "AC", 84296, 783),
        (0, "unknown", "AC", 84296, 783),
    ],
)
def test_same_last_bid_and_reranking(closing, wait, hold, live, cost, price):
    case, pos, agent = closing
    action = agent(pos)
    pos = timed(pos, wait, hold)
    refused = pos.advance(action, None, declined=True)
    assert refused.board.clock == 3 and refused.timing.now == wait
    assert "".join(q.seller for q in refused.board.quotes) == live
    assert len(agent.rank(refused)) == 1
    assert purchase(refused).expected == (843.21 if "B" in live else 1005.9)
    assert "B" not in {q.seller for q in pos.advance(action, None).board.quotes}
    assert agent(pos).move.price == price
    data = decision_record(pos, case.packages.order, lab.EXIT_COST, "USD")
    row = next(r for r in data["audit"]["ranking"] if r["seller"] == "B" and r["price"] == 783)
    assert round(row["expected"]) == cost
    assert row["branches"][-1]["available"] == list(live)
    assert row["branches"][-1]["event"] == ("held" if "B" in live else "no_deal")
    data.update(recorded_at=0, valid_until_exclusive=pos.timing.valid_until(2), demo=True)
    assert verify(data) == 1
    assert "拒絕後原價" in render(data)
    edited = deepcopy(data)
    edited["valid_until_exclusive"] += 1
    with pytest.raises(ValueError):
        verify(edited)


def test_settlement_distinguishes_exit_from_refusal(closing):
    case, pos, agent = closing
    pos = timed(pos, 0, "confirmed")
    # Force an ordinary refusal, then a walkout for the same buyer and offer.
    vendor = case.vendors["B"]
    for walk, expected, exits in [(1.0, "B", 0), (0.0, "A", 1)]:
        forced = replace(vendor, floor=1050, patience=0, draws=((0.0, walk, 0.0),) * 3)
        result = settle(replace(case, vendors={**case.vendors, "B": forced}), agent, pos)
        assert result.winner.move.seller == expected
        assert result.walks == exits
        assert result.trace[0].outcome == ("walk" if exits else "deadline")
        assert result.trace[-1].outcome == "accept"


def test_expiry_and_replacement_across_two_waits(closing):
    case, _, agent = closing
    pos = lab.conservative(lab.Book(case.board, case.packages, lab.LIMITS)).start()
    pos = timed(pos, 1800, "confirmed")
    p = agent(pos)
    assert p.move.seller == "B"
    after = pos.advance(p, 885)
    assert after.timing.get("B").hold == "unknown"
    assert after.timing.now == 1800
    second = agent(after)
    assert set(q.seller for q in after.advance(second, None).board.quotes) <= {"A"}
    assert after.board.clock == 1
    # The timed two-step trace recomputes every priced branch, including counter expiry.
    report = lab.audit(pos, case.packages.order, agent.responses, agent.walk_cost, agent.rank(pos))
    assert report["schema"] == "timed-round-1"


def test_pilot_uses_each_sellers_wait_and_checks_timing_on_replay(tmp_path):
    sample = json.loads(cli.DEMO.read_text())
    plan, snap, now = sample["plan"], sample["snapshot"], sample["as_of"]
    plan["offers"]["B"].update(reply_seconds=0, hold="confirmed")
    plan["offers"]["C"].update(reply_seconds=299)
    for card in snap["suppliers"]:
        card["origin"] = "live"
    data = review(snap, plan, now)
    assert data["valid_until_exclusive"] == now + 1
    assert verify(data) == 1
    rows = data["audit"]["ranking"]
    for name, delay in (("B", 0), ("C", 299), ("A", plan["slot_seconds"])):
        row = next(r for r in rows if r["bid"] and r["seller"] == name)
        assert {b["wait_seconds"] for b in row["branches"] if b["event"] != "accept"} == {delay}
    data["audit"]["inputs"]["timing"]["windows"][1]["reply_seconds"] += 10
    with pytest.raises(ValueError):
        verify(data)
    plan["offers"]["C"]["reply_seconds"] = 0
    a = review(snap, plan, now)
    b = review(snap, plan, now + 1)
    save(tmp_path, "case", "source", a)
    assert save(tmp_path, "case", "source", b) == a


@pytest.mark.parametrize("change", [{"reply_seconds": -1}, {"reply_seconds": True}, {"hold": True}, {"hold": "maybe"}])
def test_invalid_timing(change):
    d = json.loads(cli.DEMO.read_text())
    d["plan"]["offers"]["B"].update(change)
    with pytest.raises(ValueError):
        review(d["snapshot"], d["plan"], d["as_of"], demo=True)


def test_reproduce_what_if_table():
    from research.reply_timing import comparison

    rows = [summary for summary, _ in comparison()]
    assert rows == json.loads((lab.ROOT / "results/reply_timing.json").read_text())
    assert len(rows) == 9
    assert all(row["fixed_bid"] == 783 for row in rows)


def test_immediate_reply_preserves_cheaper_rival_even_when_seller_exits(closing):
    _, pos, agent = closing
    # Bid elsewhere. B stays available until its own expiry regardless of A's reaction.
    immediate = timed(pos, 0, "released")
    other = next(d.proposal for d in agent.rank(immediate) if d.proposal.move.seller == "A")
    now = immediate.advance(other, None)
    assert purchase(now).proposal.move.seller == "B"
    assert not timed(pos, 3600, "released").advance(other, None).board.quotes


def test_terminal_purchase_without_any_live_offer(closing):
    case, pos, agent = closing
    expired = timed(pos, 10800, "confirmed")
    bid = agent(pos)
    after = expired.advance(bid, None, declined=True)
    assert not after.board.quotes
    assert agent(after).move.seller is None
    assert purchase(after).expected == case.board.emergency


@pytest.mark.parametrize("example", lab.EXAMPLES)
def test_fixed_duration_matches_frozen_prices_at_every_lab_position(example):
    from src.pilot.verify import public_position

    agent = lab.Negotiator(lab.ClosingMenus(), lab.EXIT_COST)
    for node in lab.build(*example)["nodes"]:
        pos = public_position(node["audit"]["inputs"])
        if not pos.board.quotes:
            continue
        # One second per turn, strict expiry the first second after the last usable slot.
        windows = tuple(Window(q.seller, q.through + 1, 1) for q in pos.board.quotes)
        live = replace(pos, timing=Timing(pos.board.clock, windows))
        before = {d.proposal: d.score for d in agent.rank(pos)}
        after = {d.proposal: d.score for d in agent.rank(live)}
        assert after == pytest.approx(before)
        # Exercise the fast terminal pricing path against independent step-by-step replay.
        mixed = tuple(
            replace(w, reply_seconds=i, hold="confirmed" if i != 2 else "released")
            for i, w in enumerate(windows)
        )
        varied = replace(pos, timing=Timing(pos.board.clock, mixed))
        order = pos.book.contracts[pos.board.quotes[0].seller][()].packages.order
        lab.audit(varied, order, agent.responses, agent.walk_cost, agent.rank(varied))
