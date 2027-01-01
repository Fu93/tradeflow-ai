"""Fresh paired tests after v3.2's midpoint and supplier exit failures."""

from __future__ import annotations

import argparse
import json

from src.engine.market import Coordinator, RangeModel
from src.sim.market import EXIT_COST, SCHEDULE, Buyer, Result, cheapest, fit, ladder, play, world
from src.sim.market_report import summarize

BAND = 0.02
SPLITS = {"standard": (3207, 3000), "midpoint": (3208, 1000), "rounded": (3209, 1000)}


def strategies(model: RangeModel) -> dict[str, Buyer]:
    return {
        "trained_ladder": ladder(SCHEDULE),
        "joint": Coordinator(model, walk_cost=EXIT_COST),
        "prior_only": Coordinator(model, walk_cost=EXIT_COST, update=False),
        "filtered": Coordinator(model, walk_cost=EXIT_COST, midpoint_band=BAND),
        "conservative": Coordinator(model, walk_cost=2 * EXIT_COST, midpoint_band=BAND),
    }


def followup(model: RangeModel, regime: str) -> dict:
    seed, cases = SPLITS[regime]
    policies = strategies(model)
    scores: dict[str, list[Result]] = {k: [] for k in policies}
    types = []
    for i in range(cases):
        case = world(seed, i, regime)
        types.append(case.vendors[cheapest(case.initial).seller].supplier.style)
        for name, policy in policies.items():
            scores[name].append(play(case, policy))
    return dict(
        simulation=True,
        seed=seed,
        regime=regime,
        cases=cases,
        reference="conservative",
        policies={
            name: summarize(rows, scores["conservative"], types, name="conservative") for name, rows in scores.items()
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regime", choices=tuple(SPLITS))
    print(json.dumps(followup(fit(), parser.parse_args().regime), indent=2))
