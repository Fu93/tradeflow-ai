"""Follow-up on a new split. Keep extensions inside the target and never advance payment."""

from __future__ import annotations

import argparse
import json

from src.engine.exchange import Negotiator
from src.sim.adaptive_report import paired
from src.sim.exchange import Result, market, play, train
from src.sim.exchange_report import summarize
from src.sim.market import EXIT_COST


def evaluate(policy: Negotiator, regime: str) -> dict:
    normal = regime == "standard"
    seed, n = (3405, 2000) if normal else (3406, 1000)
    data: dict[str, list[Result]] = {"price": [], "slack": []}
    if normal:
        data.update(delivery=[], exchange=[])
    for i in range(n):
        case = market(seed, i, regime)
        data["price"].append(play(case, policy, ()))
        data["slack"].append(play(case, policy, ("delivery",), protect_target=True))
        if normal:
            data["delivery"].append(play(case, policy, ("delivery",)))
            data["exchange"].append(play(case, policy))
    return dict(
        simulation=True,
        seed=seed,
        cases=n,
        mode=regime,
        policies={k: summarize(v, data["price"]) for k, v in data.items()},
        exchange_saves_vs_delivery=paired(
            [d.cost.per_unit - e.cost.per_unit for d, e in zip(data["delivery"], data["exchange"], strict=True)]
        )
        if normal
        else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regime", choices=("standard", "indifferent", "half"))
    args = parser.parse_args()
    print(json.dumps(evaluate(Negotiator(train(), EXIT_COST), args.regime), indent=2))
