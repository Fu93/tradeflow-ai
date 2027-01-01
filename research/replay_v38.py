"""Bridge tests on public intermediate positions. Stored v3.7 costs are only for scoring."""

from dataclasses import asdict
from pathlib import Path
from statistics import median
from time import perf_counter_ns
import argparse
import json
from multiprocessing import get_context
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS
from src.pilot.review import review
from src.sim.exchange import market, settle
from src.sim.reputation import Game
from src.sim.reputation_trials import measures
from src.engine.inquiry import Channel
from research.procurement_v38 import MODES, SEEDS, N
from research.validate_streams import compare

NOW = 1798761600
STAMP = "2026-12-31T23:59:00+00:00"


def encode(pos):
    board = pos.board
    plan = dict(
        order=asdict(next(iter(pos.book.contracts.values()))[()].packages.order),
        offers={},
        slot_seconds=3600,
        deal_id="replay",
        currency="USD",
        exit_cost=75,
        clock=board.clock,
        emergency=board.emergency,
        allowed=["delivery"],
        terms_confirmed=True,
        locked_delivery=sorted(k for k, v in pos.locked.items() if v),
    )
    snap = dict(
        deal=dict(id="replay", currency="USD", include_unverified=False, quantity=100, ceiling_price=12),
        anchor_pending=False,
        review=[],
        unconfirmed_numbers_used=0,
        stop=False,
        suppliers=[],
        events=[],
    )
    for q in board.quotes:
        k = q.seller
        s = q.local
        amount = f"{s.ask / 100:.2f}"
        terms = pos.book.contracts[k][pos.locked.get(k, ())].terms
        plan["offers"][k] = dict(
            id=k,
            event_id=k,
            received_at=STAMP,
            expires_at=NOW + 3600 * (q.through - board.clock) + 600,
            opening=s.opening,
            history=[list(pair) for pair in s.history],
            confirmed=True,
            terms=asdict(terms),
        )
        snap["suppliers"].append(
            dict(
                id=k,
                origin="fixture",
                blocked=False,
                needs_keep_confirmation=False,
                excluded_from_decision=False,
                walked_away=False,
                counter_held=False,
                accepted_event_ids=[k],
                currency="USD",
                quote_received_at=STAMP,
                latest_quote=amount,
                quote_confirmed=True,
            )
        )
        snap["events"].append(
            dict(id=k, supplier_id=k, status="accepted", received_at=STAMP, parsed={"unit_price": amount})
        )
    return snap, plan


def check(pos, step):
    if not pos.board.quotes:
        assert step.outcome == "cover"
        return None
    snap, plan = encode(pos)
    start = perf_counter_ns()
    decision = review(snap, plan, NOW, demo=True)
    elapsed = (perf_counter_ns() - start) / 1e6
    action = decision["suggestion"]
    p = step.action
    assert (action["seller"], action["price"], action["action"] == "bid", tuple(action["terms"])) == (
        p.move.seller,
        p.move.price,
        p.move.bid,
        p.bundle,
    )
    c = pos.check(p)
    if c:
        cost = c.cost(p.move.price)
        assert action["total"] == cost.cash + cost.funding + cost.delay
        assert (action["lead"], action["pay"]) == (c.terms.lead_days, c.terms.pay_day)
    return elapsed


def batch(seed):
    outputs = {}
    times = []
    fallback = 0
    for m in ("standard", "half"):
        series = []
        for i in range(N):
            case = market(seed, i, m)
            pos = conservative(Book(case.board, case.packages, LIMITS)).start()
            game = settle(case, Negotiator(ClosingMenus(), 75), pos)
            series.append(measures(Game(game, ()), Channel(0, 0)))
            if m == "standard" and seed == SEEDS.start:
                for step in game.trace:
                    ms = check(pos, step)
                    if ms is None:
                        fallback += 1
                    else:
                        times.append(ms)
                    if step.outcome in ("counter", "walk", "deadline"):
                        pos = pos.advance(step.action, step.reply)
        outputs[m] = series
    return seed, outputs, times, fallback


def report(folder):
    lookup = {}
    with get_context("fork").Pool(4) as pool:
        for seed, results, times, fallback in pool.imap(batch, SEEDS):
            lookup[seed] = results
            if times:
                latency = dict(
                    seed=seed,
                    orders=N,
                    positions=len(times),
                    no_live_quote=fallback,
                    median_ms=median(times),
                    p95_ms=sorted(times)[int(0.95 * len(times))],
                )
    groups = {}
    for m in MODES:
        blocks = []
        for seed in SEEDS:
            rows = [json.loads(line) for line in (folder / f"{m}-{seed}.jsonl").read_text().splitlines()]
            assert len(rows) == N and all((r["mode"], r["seed"], r["i"]) == (m, seed, i) for i, r in enumerate(rows))
            data = lookup[seed]["half" if m == "half" else "standard"]
            blocks.append([{**r["arms"], "final": x} for r, x in zip(rows, data, strict=True)])
        groups[m] = {k: compare(blocks, k, "final") for k in ("v34", "v37", "basic")}
    return dict(simulation=True, reused_seeds=list(SEEDS), latency=latency, groups=groups)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(report(parser.parse_args().folder), indent=2))
