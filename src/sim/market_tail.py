"""Explain the paired cash advantage or loss on the follow-up standard markets."""

from __future__ import annotations

import json
from math import ceil
from statistics import fmean, median

from src.sim.market import fit, play, world
from src.sim.market_followup import SPLITS, strategies


def tails(prices: list[int]) -> dict:
    ordered = sorted(prices)
    return dict(
        median=median(ordered),
        p95=ordered[ceil(len(ordered) * 0.95) - 1],
        worst_five_pct_mean=fmean(ordered[-ceil(len(ordered) * 0.05) :]),
    )


def compare() -> dict:
    seed, cases = SPLITS["standard"]
    buyers = strategies(fit())
    prices: dict[str, list[int]] = {"trained_ladder": [], "conservative": []}
    for i in range(cases):
        case = world(seed, i)
        for name, costs in prices.items():
            costs.append(play(case, buyers[name]).cost)
    differences = [a - b for a, b in zip(prices["trained_ladder"], prices["conservative"], strict=True)]
    return dict(
        simulation=True,
        seed=seed,
        cases=cases,
        policies={name: tails(costs) for name, costs in prices.items()},
        median_savings=median(differences),
        mean_win_cents=fmean(d for d in differences if d > 0),
        mean_loss_cents=fmean(-d for d in differences if d < 0),
    )


if __name__ == "__main__":
    print(json.dumps(compare(), indent=2))
