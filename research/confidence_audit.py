"""Post-study checks on executed bids and the worst paired outcomes. No refitting."""

from collections import Counter
import csv
import gzip
import json
from multiprocessing import get_context
from statistics import fmean

from research.confidence_study import ARMS, BATCHES, MODES, N
from research.poker_study import scenario, measure, EXIT_USD
from src.engine.confidence import ConfidenceMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import settle


def audit_market(job):
    market, records = job
    reasons = Counter()
    for (seed, index), arms in records.items():
        case = scenario(market, seed, index)
        model = ConfidenceMenus()
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        policy = Negotiator(model, EXIT_USD)
        result = settle(case, policy, pos)
        if measure(result) != arms["adaptive"]:
            raise ValueError("Outcome mismatch")
        for step in result.trace:
            move = step.action.move
            if not move.bid:
                break
            q = pos.board.check(move)
            info = model.assess(q.local, move.price, step.action.bundle)
            reasons[info["reason"]] += 1
            if step.outcome == "deal":
                break
            pos = pos.advance(step.action, step.reply, declined=step.outcome == "deadline")
    if len(records) != 16 * N or sum(reasons.values()) != sum(a["adaptive"][-1] for a in records.values()):
        raise ValueError("Missing decisions")
    n_tail = round(len(records) * 0.05)
    absolute = {arm: fmean(sorted(a[arm][0] / 100 for a in records.values())[-n_tail:]) for arm in ARMS}
    tail = {}
    for arm in ARMS[1:]:
        excess = sorted((a[arm][0] - a["ev"][0]) / 100 for a in records.values())
        tail[arm] = dict(worst5=fmean(excess[-n_tail:]), maximum=max(excess))
    return dict(bid_reasons=reasons, added_cost_vs_ev=tail, most_expensive_5pct=absolute)


def main():
    records = {(start, mode): {} for start in BATCHES for mode in MODES}
    with gzip.open("results/confidence.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            seed = int(row["seed"])
            start = next(s for s in BATCHES if s <= seed < s + 16)
            arms = records[start, row["market"]].setdefault((seed, int(row["index"])), {})
            arms[row["arm"]] = tuple(int(row[k]) for k in ("cents", "walks", "cover", "late", "bids"))
    with get_context("fork").Pool(3) as workers:
        reports = workers.map(audit_market, [(m, orders) for (_, m), orders in records.items()])
    return {f"{s}-{m}": result for (s, m), result in zip(records, reports, strict=True)}


if __name__ == "__main__":
    print(json.dumps(main(), indent=2))
