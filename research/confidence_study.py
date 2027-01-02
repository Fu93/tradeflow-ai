"""Reproduce the paired confidence experiment from docs/CONFIDENCE_PROTOCOL.md."""

import csv
import gzip
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import fmean, stdev
from time import perf_counter_ns

from research.poker_study import scenario, measure, EXIT_USD
from src.engine.confidence import ConfidenceMenus, load_confidence
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.reading import ReadingMenus, load_reading
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

MODES = ("standard", "clearance", "hold", "midpoint", "rounded", "short")
BATCHES = (5601, 5701)
N = 64
ARMS = ("ev", "reader", "rc2", "switch", "adaptive")


def batch(job):
    mode, seed = job
    rows, times = [], {arm: [] for arm in ARMS}
    for i in range(N):
        case = scenario(mode, seed, i)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        assert case.packages.order.quantity == 100
        for arm in ARMS[i % len(ARMS) :] + ARMS[: i % len(ARMS)]:
            model = ClosingMenus() if arm == "rc2" else ReadingMenus(arm == "reader")
            if arm in ("adaptive", "switch"):
                model = ConfidenceMenus(guard=arm == "adaptive")
            counts = dict(reader=0, ev=0)
            policy = Negotiator(model, EXIT_USD)

            def decide(state, policy=policy, arm=arm, counts=counts):
                start = perf_counter_ns()
                proposal = policy(state)
                times[arm].append(perf_counter_ns() - start)
                if proposal.move.bid and isinstance(policy.responses, ConfidenceMenus):
                    q = state.board.check(proposal.move)
                    choice = policy.responses.assess(q.local, proposal.move.price, proposal.bundle)["choice"]
                    counts[choice] += 1
                return proposal

            result = settle(case, decide, pos)
            first = result.trace[0].action
            rows.append(
                (
                    mode,
                    seed,
                    i,
                    arm,
                    *measure(result),
                    first.move.seller or "-",
                    first.move.price,
                    int(first.move.bid),
                    int(bool(first.bundle)),
                    counts["reader"],
                    counts["ev"],
                )
            )
    return rows, times


def summarize(groups, base):
    costs, adjusted, blocks = [], [], []
    different = 0
    for group in groups:
        cases = {}
        for _, seed, i, arm, cents, walks, *tail in group:
            cases.setdefault((seed, i), {})[arm] = cents, walks, tail[3:7]
        assert len(cases) == N
        block = []
        for paired in cases.values():
            before, after = paired[base], paired["adaptive"]
            saving = (before[0] - after[0]) / 100
            different += before[2] != after[2]
            block.append(saving)
            adjusted.append(saving + EXIT_USD * (before[1] - after[1]))
        costs.extend(block)
        blocks.append(fmean(block))
    assert len(blocks) == 16
    avg = fmean(blocks)
    margin = 2.131449546 * stdev(blocks) / 4
    return dict(
        n=len(costs),
        mean=avg,
        ci=[avg - margin, avg + margin],
        adjusted=fmean(adjusted),
        worst5=-fmean(sorted(costs)[: round(len(costs) * 0.05)]),
        wins=sum(x > 0 for x in costs),
        ties=costs.count(0),
        losses=sum(x < 0 for x in costs),
        opening_changed=different,
        positive_seeds=sum(x > 0 for x in blocks),
    )


def main():
    for table in load_reading().values():
        assert all(k[:2] in table for k in table)
    load_confidence()
    ClosingMenus()
    report = {}
    times = {a: [] for a in ARMS}
    with get_context("fork").Pool(3) as pool, gzip.GzipFile("results/confidence.csv.gz", "wb", mtime=0) as out:
        import io

        with io.TextIOWrapper(out, newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                "market seed index arm cents walks cover late bids seller price bid delivery trusted pooled".split()
            )
            for start in BATCHES:
                for mode in MODES:
                    groups = []
                    for group, elapsed in pool.imap(batch, [(mode, s) for s in range(start, start + 16)]):
                        writer.writerows(group)
                        groups.append(group)
                        for a in ARMS:
                            times[a].extend(elapsed[a])
                    row = {base: summarize(groups, base) for base in ARMS[:-1]}
                    for a in ARMS:
                        sample = [r for g in groups for r in g if r[3] == a]
                        row[a + "_stats"] = dict(
                            mean=fmean(r[4] for r in sample) / 100,
                            exits=sum(r[5] > 0 for r in sample),
                            cover=sum(r[6] for r in sample),
                            late=sum(r[7] for r in sample),
                            trusted=sum(r[13] for r in sample),
                            pooled=sum(r[14] for r in sample),
                            bids=sum(r[8] for r in sample),
                        )
                    report[f"{start}-{mode}"] = row
                    print(start, mode, row["ev"], flush=True)
    for a, v in times.items():
        v.sort()
        report[a + "_ms"] = dict(n=len(v), p50=v[len(v) // 2] / 1e6, p95=v[int(0.95 * len(v))] / 1e6)
    Path("results/confidence.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
