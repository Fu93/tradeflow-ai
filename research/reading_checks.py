"""Stress held refusals and time a warm reply-to-next-decision cycle on synthetic orders."""

from dataclasses import replace
import json
from time import perf_counter_ns

from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.engine.timing import Timing, Window
from src.sim.exchange import market


def check(strategy, size=300):
    elapsed = []
    repeats = lower = 0
    for i in range(size):
        case = market(59183, i)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        windows = tuple(Window(q.seller, 3600 * (q.through + 1), 0, "confirmed") for q in pos.board.quotes)
        pos = replace(pos, timing=Timing(0, windows))
        agent = Negotiator(ReadingMenus() if strategy == "reader" else ClosingMenus(), 75)
        p = agent(pos)
        if not p.move.bid:
            continue
        start = perf_counter_ns()
        after = pos.advance(p, None, declined=True, elapsed=0)
        ranked = agent.rank(after)
        elapsed.append((perf_counter_ns() - start) / 1e6)
        repeats += ranked[0].proposal == p
        lower += any(r.proposal.move.seller == p.move.seller and r.proposal.move.price < p.move.price for r in ranked)
        q = next(q for q in after.board.quotes if q.seller == p.move.seller)
        assert q.local.history == ((p.move.price, q.local.opening),) and q.local.declines == (0,)
    elapsed.sort()
    return dict(
        orders=size,
        bids=len(elapsed),
        repeated=repeats,
        lower_available=lower,
        p50_ms=elapsed[len(elapsed) // 2],
        p95_ms=elapsed[int(len(elapsed) * 0.95)],
    )


if __name__ == "__main__":
    print(json.dumps({k: check(k) for k in ("rc2", "reader")}, indent=2))
