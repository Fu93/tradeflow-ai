"""Paired v3.4 experiments. No published model weights or personal records required."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from statistics import fmean, median
from time import perf_counter_ns

from src.engine.exchange import BUNDLES, ISSUES, Book, Bundle, Negotiator
from src.sim.adaptive_report import paired
from src.sim.exchange import LIMITS, REGIMES, Result, describe, market, play, train
from src.sim.market import EXIT_COST


def measures(r: Result) -> dict[str, float]:
    c = r.cost
    return dict(
        economic=c.per_unit,
        cash=c.cash / c.required,
        unit_price=r.winner.move.price,
        funding=c.funding / c.required,
        delay=c.delay / c.required,
        score=r.score,
        walk_pp=100 * int(r.walks > 0),
        cover_pp=100 * int(r.winner.move.seller is None),
        late_pp=100 * int(r.late),
        prepaid_pp=100 * int(r.pay < r.lead),
        excess=c.units - c.required,
    )


def summarize(results: list[Result], baseline: list[Result]) -> dict:
    values = [measures(r) for r in results]
    base = [measures(r) for r in baseline]
    diff = {k: [a[k] - b[k] for a, b in zip(base, values, strict=True)] for k in values[0]}
    gains = diff["economic"]
    bundles = Counter("+".join(r.winner.bundle) or "unchanged" for r in results)
    return dict(
        mean={k: fmean(row[k] for row in values) for k in values[0]},
        baseline_minus_policy={k: paired(v) for k, v in diff.items()},
        wins_ties_losses=[sum(x > 0 for x in gains), gains.count(0), sum(x < 0 for x in gains)],
        median_saving=median(gains),
        proposed=sum(any(t.action.bundle for t in r.trace) for r in results),
        contracts=bundles,
        cheaper_unit_but_costlier_order=sum(x > 0 and y < 0 for x, y in zip(diff["unit_price"], gains, strict=True)),
        worst_5pct_mean=fmean(sorted(row["economic"] for row in values)[-max(1, len(values) // 20) :]),
    )


def evaluate(policy: Negotiator, mode: str, n: int) -> dict:
    if n < 2:
        raise ValueError("Need at least two paired markets")
    ablation = mode == "ablation"
    seed = 3403 if ablation else 3402 if mode == "standard" else 3404
    regime = "standard" if ablation else mode
    variants: dict[str, Bundle] = {"price": (), "exchange": ISSUES}
    if ablation:
        variants.update({k: (k,) for k in ISSUES})
    rows: dict[str, list[Result]] = {name: [] for name in variants}
    for i in range(n):
        case = market(seed, i, regime)
        for name, allowed in variants.items():
            rows[name].append(play(case, policy, allowed))
    return dict(
        simulation=True,
        seed=seed,
        cases=n,
        mode=mode,
        policies={k: summarize(v, rows["price"]) for k, v in rows.items()},
    )


def replays(policy: Negotiator, n: int) -> list:
    games = []
    for i in range(n):
        case = market(3402, i)
        pos = Book(case.board, case.packages, LIMITS).start()
        quotes = {
            q.seller: dict(ask=q.local.ask, through=q.through, **asdict(case.packages.terms[q.seller]))
            for q in pos.board.quotes
        }
        games.append(
            dict(
                index=i,
                quotes=quotes,
                price=describe(case, play(case, policy, ()), ()),
                exchange=describe(case, play(case, policy), ISSUES),
                slack=describe(case, play(case, policy, ("delivery",), protect_target=True), ("delivery",)),
                alternatives={
                    "+".join(b): describe(case, play(case, policy, b), b) for b in BUNDLES if b and b != ISSUES
                },
            )
        )
    return games


def latency(policy: Negotiator, n: int) -> dict:
    timings = []
    for i in range(n):
        case = market(3402, i)
        policy.responses.menu.cache_clear()
        start = perf_counter_ns()
        policy(Book(case.board, case.packages, LIMITS).start())
        timings.append((perf_counter_ns() - start) / 1e6)
    return dict(
        simulation=True, seed=3402, cases=n, median_ms=median(timings), p95_ms=sorted(timings)[(95 * n - 1) // 100]
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=(*REGIMES, "ablation", "replay", "latency"))
    parser.add_argument("--cases", type=int)
    args = parser.parse_args()
    if args.cases is not None and args.cases < 2:
        parser.error("at least two cases required")
    policy = Negotiator(train(), EXIT_COST)
    if args.mode == "replay":
        report = dict(simulation=True, seed=3402, games=replays(policy, args.cases or 80))
    elif args.mode == "latency":
        report = latency(policy, args.cases or 500)
    else:
        report = evaluate(policy, args.mode, args.cases or (3000 if args.mode == "standard" else 1000))
    print(json.dumps(report, indent=2 if args.mode != "replay" else None))


if __name__ == "__main__":
    main()
