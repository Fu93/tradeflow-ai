"""Rebuild the trust arm without any reuse of other arms, measuring warm local decision time."""

import csv
import gzip
import json
from statistics import median
from time import perf_counter_ns

from research.trust_study import PANELS, SEATS, STATS, assignments, market
from research.poker_study import EXIT_USD, measure
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.joint import observe, pricing, PROFILES, load_joint
from src.engine.response_table import LIMITS
from src.engine.trust import TrustMenus
from src.sim.exchange import settle


def run():
    times = []
    orders = 0
    load_joint()
    for name in PROFILES:
        pricing(name)
    with gzip.open("results/trust.csv.gz", "rt") as f:
        for r in csv.DictReader(f):
            seed, i = int(r["seed"]), int(r["index"])
            if seed not in PANELS:
                continue
            if i == 0:
                past = []
            ids = assignments(seed, i)
            aliases = dict(zip(ids, SEATS, strict=True))
            case = market(r["mode"], seed, i, ids)
            pos = conservative(Book(case.board, case.packages, LIMITS)).start()
            t = perf_counter_ns()
            model = TrustMenus([(aliases.get(k), obs) for k, obs in past])
            policy = Negotiator(model, EXIT_USD)
            elapsed = perf_counter_ns() - t

            def decide(state, policy=policy, elapsed=elapsed):
                start = perf_counter_ns()
                action = policy(state)
                times.append(perf_counter_ns() - start + (elapsed if state.board.clock == 0 else 0))
                return action

            result = settle(case, decide, pos)
            first = result.trace[0]
            p = first.action
            obs = None
            if p.move.bid:
                q = pos.board.check(p.move)
                obs = observe(q.local, p.move.price, p.bundle, first.outcome, first.reply)
            key = ids[SEATS.index(p.move.seller)] if obs else "-"
            if (
                key != r["trust_id"]
                or (obs or ("-", 0, "-")) != (r["trust_terms"], int(r["trust_gap"]), r["trust_event"])
                or measure(result) != tuple(int(r["trust_" + k]) for k in STATS)
            ):
                raise ValueError("Settlement or opening differs from saved trial")
            past = (past + [(key, obs)])[-24:]
            orders += 1
    times.sort()
    return dict(
        orders=orders, decisions=len(times), p50_ms=median(times) / 1e6, p95_ms=times[int(len(times) * 0.95)] / 1e6
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
