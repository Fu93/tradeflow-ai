"""Out-of-model check using supplier setup, finance and rush cost instead of random rebates."""

from __future__ import annotations

import json
from dataclasses import replace
from random import Random

from src.engine.exchange import Negotiator
from src.sim.exchange import LIMITS, Case, Preferences, Result, market, play, train
from src.sim.exchange_report import summarize
from src.sim.market import EXIT_COST


def credits(
    floor: int, opening: int, units: int, lead: int, fixed_share: int, annual: int, normal: int, rush: int
) -> Preferences:
    """Convert avoided cents per shipped unit into basis points of the opening price."""
    fixed = floor * fixed_share / 100
    volume = fixed * LIMITS.extra_units / (units + LIMITS.extra_units)
    payment = floor * annual / 100 * LIMITS.earlier_days / 365
    saved_days = min(LIMITS.later_days, max(0, normal - lead))
    delivery = rush * saved_days
    return Preferences(*(round(10000 * value / opening) for value in (volume, payment, delivery)))


def cost_market(i: int) -> Case:
    case = market(3407, i)
    rng = Random(f"supply-cost/{i}")
    benefits = {}
    for q in case.board.quotes:
        t = case.packages.terms[q.seller]
        benefits[q.seller] = credits(
            case.vendors[q.seller].floor,
            q.local.ask,
            max(t.moq, case.packages.order.quantity),
            t.lead_days,
            rng.randint(5, 25),
            rng.randint(6, 24),
            rng.randint(14, 28),
            rng.randint(0, 5),
        )
    return replace(case, benefits=benefits)


def evaluate(policy: Negotiator, n: int = 2000) -> dict:
    data: dict[str, list[Result]] = {"price": [], "exchange": [], "slack": []}
    for i in range(n):
        case = cost_market(i)
        data["price"].append(play(case, policy, ()))
        data["exchange"].append(play(case, policy))
        data["slack"].append(play(case, policy, ("delivery",), protect_target=True))
    return dict(
        simulation=True,
        seed=3407,
        cases=n,
        mode="costs",
        policies={k: summarize(v, data["price"]) for k, v in data.items()},
    )


if __name__ == "__main__":
    print(json.dumps(evaluate(Negotiator(train(), EXIT_COST)), indent=2))
