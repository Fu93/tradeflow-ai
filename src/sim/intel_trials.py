"""Run the frozen study. The scorer sees private values only after all policies settle."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from multiprocessing import get_context
from pathlib import Path

from src.engine.exchange import ISSUES
from src.engine.intel import available
from src.sim.exchange import describe
from src.sim.intel import MODEL, build, run

SEEDS = range(3511, 3519)
STRESS = ("half", "indifferent", "costs", "expensive", "rotated", "noisy", "bluff", "silent", "timed")
SIZE = 800
SAMPLE = 60


def evidence(book, histories, benefits):
    data = []
    for seller, history in histories.items():
        issues = available(book, seller)
        truth = [getattr(benefits[seller], i) for i in issues]
        unique = truth.count(max(truth)) == 1
        actual = truth.index(max(truth)) if unique and len(issues) > 1 else None
        estimates = []
        for wave in range(4):
            belief = MODEL.infer(issues, history[:wave])
            guess = belief.top.index(max(belief.top))
            estimates.append(
                dict(
                    guess=issues[guess],
                    probability=round(belief.top[guess], 6),
                    brier=round(sum((p - int(j == actual)) ** 2 for j, p in enumerate(belief.top)), 6)
                    if actual is not None
                    else None,
                    means=[round(v) for v in belief.means],
                )
            )
        data.append(
            dict(
                seller=seller,
                issues=issues,
                values=truth,
                actual=issues[actual] if actual is not None else None,
                estimates=estimates,
                history=[asdict(step) for step in history],
            )
        )
    return data


def score(results, latest_days):
    arms = {}
    for key, (r, count) in results.items():
        assert r.cost.required == 100 and r.lead <= latest_days
        arms[key] = dict(
            cents=r.cost.cash + r.cost.funding + r.cost.delay,
            questions=count,
            walks=r.walks,
            late=r.late,
            prepaid=r.pay < r.lead,
            cover=r.winner.move.seller is None,
            bundle=r.winner.bundle,
        )
    return arms


def trial(base, tables, seed, index, mode, *, replay=False):
    case, book, histories, results = run(base, tables, seed, index, mode, mode == "standard")
    arms = score(results, case.packages.order.latest_days)
    info = evidence(book, histories, case.benefits)
    row = dict(seed=seed, index=index, arms=arms, info=info)
    if replay:
        row["paths"] = {k: describe(case, results[k][0], ISSUES) for k in ("slack", "active", "one")}
    return row


def batch(task):
    seed, mode, n, directory = task
    path = directory / f"{mode}-{seed}.jsonl"
    with path.open("w") as out:
        for i in range(n):
            row = trial(*models, seed, i, mode, replay=seed == SEEDS.start and i < SAMPLE)
            out.write(json.dumps(row, separators=(",", ":")) + "\n")
    return path.name


def jobs(directory):
    return [(s, "standard", SIZE, directory) for s in SEEDS] + [(3520, m, 1000, directory) for m in STRESS]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    args.directory.mkdir(parents=True, exist_ok=True)
    models = build()
    with get_context("fork").Pool(4) as pool:
        for name in pool.imap_unordered(batch, jobs(args.directory)):
            print(name, flush=True)
