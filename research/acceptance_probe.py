"""Score two forecasts on fixed Payoff-to-RC2 raises from the old development audit.

Run from the project root. The archive selects orders, never the response model.
Archived hit labels are joined only after forecasting and checking the realized replies.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from functools import partial
import gzip
import json
from math import fsum
from multiprocessing import get_context
from pathlib import Path
from random import Random
from statistics import fmean

from research.calibration_data import AUDIT, ORDERS
from research.calibration_diagnosis import ROOT
from research.payoff_study import CASES, EXIT_USD, SEATS, assignments, market, opening
from src.config.heuristics import DRIFT_WINDOW
from src.engine.exchange import Book
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.position import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import resolve_step, settle

ARCHIVE = ROOT / "continuation_review.jsonl.gz"
OUTPUT = ROOT / "acceptance_probe"


def jobs():
    groups = defaultdict(dict)
    with gzip.open(ARCHIVE, "rt") as f:
        for line in f:
            row = json.loads(line)
            bid = row["bids"]["read"]
            if not bid or bid["kind"] != "raise":
                continue
            mode, seed, i = row["mode"], row["seed"], row["index"]
            if mode not in CASES or seed not in AUDIT or i not in range(ORDERS) or i in groups[mode, seed]:
                raise ValueError("Unexpected or duplicate archived raise")
            groups[mode, seed][i] = row["turn"], bid["p"], bid["deal"], row["hit"]
    if sum(map(len, groups.values())) != 813 or {s for _, s in groups} != set(AUDIT):
        raise ValueError("Incomplete development archive")
    return [(m, s, rows) for (m, s), rows in groups.items()]


def probe(case, pos, first, baseline, model):
    """Hold both bids fixed, revealing the next reply only after scoring the public position."""
    step, _ = resolve_step(case, pos, first)
    follow = pos.advance(first, step.reply, declined=step.outcome == "deadline")
    action = baseline.rank(follow, lookahead=False)[0].proposal
    q = follow.board.check(action.move)
    price, bundle = action.move.price, action.bundle
    if not action.move.bid or not q.local.history or price <= q.local.history[-1][0]:
        raise ValueError("Expected a raise on the one-step RC2 continuation")
    raw = baseline.responses.forecast(q.local, price, bundle)[1]
    calibrated = model.for_seller(q.seller, q.local, bundle).forecast(q.local, price, bundle)[1]
    if not 0 <= calibrated <= 1:
        raise ValueError("Invalid acceptance probability")
    result, _ = resolve_step(case, follow, action)
    return pos.board.clock, raw, int(result.outcome == "deal"), calibrated


def replay_order(case, pos, prior, factory):
    agent = PayoffAgent(PayoffMenus(prior), EXIT_USD)
    prediction = None

    def choose(state):
        nonlocal prediction
        action = agent(state)
        if factory and prediction is None and agent.last["value"] is not None:
            if not agent.last["take"] or action != agent.read_rank[0].proposal:
                raise ValueError("First priced disagreement was not adopted")
            prediction = probe(case, state, action, agent.baseline, factory(prior))
        return action

    return settle(case, choose, pos), prediction


def stream(job, factory=None):
    if factory is None:
        from src.engine.acceptance_rates import AcceptanceMenus

        factory = AcceptanceMenus
    mode, seed, targets = job
    history, rows = [], []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        prior = [(aliases.get(k), obs) for k, obs in history]
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        result, prediction = replay_order(case, pos, prior, factory if i in targets else None)
        history = (history + [opening(pos, ids, result)])[-DRIFT_WINDOW:]
        if i in targets:
            if prediction is None or prediction[:3] != targets[i][:3]:
                raise ValueError(f"Archived turn, probability or outcome mismatch at {(mode, seed, i)}")
            _, raw, actual, calibrated = prediction
            rows.append(
                dict(mode=mode, seed=seed, index=i, hit=targets[i][3], raw=raw, calibrated=calibrated, actual=actual)
            )
    return rows


def collect(factory=None, workers=4):
    run = partial(stream, factory=factory)
    if workers == 1:
        return [row for job in jobs() for row in run(job)]
    with get_context("fork").Pool(workers) as pool:
        return [row for batch in pool.imap(run, jobs()) for row in batch]


def metrics(rows):
    def loss(row, field):
        return (row[field] - row["actual"]) ** 2

    groups = [[r for r in rows if r["seed"] == seed] for seed in AUDIT]
    totals = [(len(g), fsum(loss(r, "raw") - loss(r, "calibrated") for r in g)) for g in groups]
    rng = Random(8502)
    draws = []
    for _ in range(4096):
        sample = rng.choices(totals, k=len(totals))
        draws.append(fsum(d for _, d in sample) / sum(n for n, _ in sample))
    draws.sort()
    return dict(
        n=len(rows),
        deals=sum(r["actual"] for r in rows),
        actual=fmean(r["actual"] for r in rows),
        forecast={k: fmean(r[k] for r in rows) for k in ("raw", "calibrated")},
        brier={k: fmean(loss(r, k) for r in rows) for k in ("raw", "calibrated")},
        brier_reduction=fsum(d for _, d in totals) / len(rows),
        brier_reduction_ci=[draws[int(len(draws) * p)] for p in (0.025, 0.975)],
    )


def summarize(rows):
    expected = {(m, s, i): values[1:] for m, s, targets in jobs() for i, values in targets.items()}
    for row in rows:
        key = row["mode"], row["seed"], row["index"]
        if expected.pop(key, None) != (row["raw"], row["actual"], row["hit"]) or not 0 <= row["calibrated"] <= 1:
            raise ValueError("Unexpected or inconsistent probe record")
    correct = [r for r in rows if r["hit"]]
    if expected or len(correct) != 546:
        raise ValueError("Incomplete archived comparison")
    return dict(all=metrics(rows), correct=metrics(correct))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=OUTPUT, help="Output filename without extension")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    rows = collect(workers=args.workers)
    report = summarize(rows)
    with gzip.GzipFile(args.output.with_suffix(".jsonl.gz"), "wb", mtime=0) as f:
        for row in rows:
            f.write((json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n").encode())
    args.output.with_suffix(".json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
