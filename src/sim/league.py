"""Two-sided empirical fictitious play over a finite set of whole negotiation policies."""

from __future__ import annotations

import json
from collections import Counter
from functools import lru_cache
from statistics import fmean

from src.engine.market import Coordinator, RangeModel
from src.sim.market import EXIT_COST, SCHEDULE, TACTICS, buyers, fit, play, world

Matrix = dict[str, dict[str, dict[str, float]]]


def payoff_table(model: RangeModel, seed: int, cases: int) -> Matrix:
    """Change one seller strategy per cell. Other sellers stay in the market."""
    pool = buyers(model, SCHEDULE)
    pool["cash_only"] = Coordinator(model, walk_cost=0)
    pool["cautious"] = Coordinator(model, walk_cost=2 * EXIT_COST)
    markets = [world(seed, i) for i in range(cases)]
    cells: Matrix = {}
    for name, policy in pool.items():
        cells[name] = {}
        cached = lru_cache(maxsize=4096)(policy)
        for tactic in TACTICS:
            margins = []
            outcomes = []
            for i, case in enumerate(markets):
                seat = "ABC"[i % 3]
                result = play(case.opponent(seat, tactic), cached)
                profit = result.cost - case.vendors[seat].supplier.floor if result.winner == seat else 0
                margins.append(profit)
                outcomes.append(result)
            cells[name][tactic] = dict(
                score=fmean(r.score for r in outcomes),
                cash=fmean(r.cost for r in outcomes),
                exits=fmean(r.walks for r in outcomes),
                margin=fmean(margins),
            )
    return cells


def responses(table: Matrix, buyer: Counter, seller: Counter) -> tuple[dict[str, float], dict[str, float]]:
    costs = {b: sum(seller[s] * table[b][s]["score"] for s in seller) / seller.total() for b in buyer}
    profits = {s: sum(buyer[b] * table[b][s]["margin"] for b in buyer) / buyer.total() for s in seller}
    return costs, profits


def learn(table: Matrix, epochs: int) -> tuple[Counter, Counter, list]:
    """Both roles respond to the previous empirical mixture, then update together."""
    if epochs < 1:
        raise ValueError("Need a positive epoch count")
    buyer = Counter(table.keys())
    seller = Counter(next(iter(table.values())).keys())
    path = []
    for _ in range(epochs):
        costs, profits = responses(table, buyer, seller)
        b = min(costs, key=lambda k: (costs[k], k))
        s = min(profits, key=lambda k: (-profits[k], k))
        buyer[b] += 1
        seller[s] += 1
        path.append((b, s))
    return buyer, seller, path


def assess(table: Matrix, buyer: Counter, seller: Counter) -> dict:
    costs, profits = responses(table, buyer, seller)
    cost = sum(buyer[b] * costs[b] for b in buyer) / buyer.total()
    margin = sum(seller[s] * profits[s] for s in seller) / seller.total()
    return dict(
        expected_score=cost,
        expected_margin=margin,
        buyer_deviation_gain=cost - min(costs.values()),
        seller_deviation_gain=max(profits.values()) - margin,
        score_against_seller_mix=costs,
        margin_against_buyer_mix=profits,
    )


def main() -> None:
    model = fit()
    training = payoff_table(model, 3204, 300)
    buyer, seller, path = learn(training, 50)
    test = payoff_table(model, 3205, 600)
    report = dict(
        simulation=True,
        train_cases=300,
        test_cases=600,
        training_seed=3204,
        test_seed=3205,
        buyer_counts=buyer,
        seller_counts=seller,
        responses=path,
        training=training,
        held_out=test,
        test_mix=assess(test, buyer, seller),
        test_uniform=assess(test, Counter(buyer.keys()), Counter(seller.keys())),
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
