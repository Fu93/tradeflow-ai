"""Post-study diagnostic. Replay submitted bids, holding seller and terms fixed as price varies.

This is deliberately separate from training and the frozen purchasing comparison. An
alternative reply is used only to check the simulator's monotonicity, never as evidence.
"""

from collections import Counter, defaultdict
from itertools import pairwise
import json

from research.acceptance_study import BIDS, ORDERS, PANELS, RESULTS, SEATS, STREAMS, assignments, jobs, load, market
from src.config.heuristics import DRIFT_WINDOW
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Proposal
from src.engine.joint import observe
from src.engine.market import Move
from src.engine.position import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import resolve_step

OUTPUT = RESULTS / "acceptance_inspection.json"


def inspect_bid(case, pos, menus, baseline, row):
    seller = row["seller"]
    bundle = ("delivery",) if row["delivery"] else ()
    move = Move(seller, row["price"], True)
    state = pos.board.check(move).local
    model = menus.for_seller(seller, state, bundle)
    prices = [
        (price, baseline.forecast(state, price, bundle)[1], rate) for price, rate, *_ in model.menu(state, bundle)
    ]
    # Hold fixed the actual public position. Only the submitted action continues.
    replies = [resolve_step(case, pos, Proposal(Move(seller, p, True), bundle))[0] for p, *_ in prices]
    hit = next(i for i, (p, *_) in enumerate(prices) if p == move.price)
    step = replies[hit]
    if (state.turn, state.ask, pos.board.clock, *prices[hit][1:], step.outcome) != (
        row["turn"],
        row["ask"],
        row["clock"],
        row["raw"],
        row["calibrated"],
        row["outcome"],
    ):
        raise ValueError("Different bid or reply on replay")
    if any(a.outcome == "deal" and b.outcome != "deal" for a, b in pairwise(replies)):
        raise ValueError("Simulator acceptance changed in the wrong direction")
    results = Counter(bids=1, comparable=int(len(prices) > 1))
    for j, field in enumerate(("raw", "calibrated"), 1):
        drops = [a[j] - b[j] for a, b in pairwise(prices)]
        results[field + "_inversions"] = int(any(d > 1e-12 for d in drops))
        results[field + "_over_10pp"] = int(any(d > 0.1 for d in drops))
        results[field + "_lower_more_likely"] = int(any(a[j] > prices[hit][j] + 1e-12 for a in prices[:hit]))
    return results, step


def audit(events):
    grouped = defaultdict(list)
    for row in events:
        if row["arm"] == "new":
            grouped[row["mode"], row["seed"], row["index"]].append(row)
    counts = {str(start): {"first": Counter(), "follow": Counter()} for start in PANELS}
    baseline = ClosingMenus()
    for mode, seed in jobs():
        block = counts[str(next(s for s in PANELS if s <= seed < s + STREAMS))]
        past: list = []
        for i in range(ORDERS):
            rows = grouped.pop((mode, seed, i), [])
            record = (None, None)
            if rows:
                ids = assignments(seed, i)
                case = market(mode, seed, i, ids)
                pos = conservative(Book(case.board, case.packages, LIMITS)).start()
                aliases = dict(zip(ids, SEATS, strict=True))
                model = AcceptanceMenus([(aliases.get(k), obs) for k, obs in past])
                for r in rows:
                    result, step = inspect_bid(case, pos, model, baseline, r)
                    block["follow" if r["turn"] else "first"].update(result)
                    action = step.action
                    if pos.board.clock == 0:
                        q = pos.board.check(action.move)
                        obs = observe(q.local, action.move.price, action.bundle, step.outcome, step.reply)
                        if obs:
                            record = ids[SEATS.index(q.seller)], obs
                    if step.outcome != "deal":
                        pos = pos.advance(action, step.reply, declined=step.outcome == "deadline")
            past.append(record)
            del past[:-DRIFT_WINDOW]
    if grouped:
        raise ValueError("Unknown scenarios")
    return counts


if __name__ == "__main__":
    OUTPUT.write_text(json.dumps(audit(load(BIDS)), indent=2) + "\n")
