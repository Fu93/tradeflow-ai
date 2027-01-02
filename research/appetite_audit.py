"""Cross-check every candidate on 24 timed positions with both types of purchase."""

import json
from research.tree_audit import examples, inspect
from src.engine.downside import DynamicMenus
from src.engine.policy import TurnPlanner


def run():
    errors: dict[str, float] = {}
    counts = 0
    weights = set()
    history = [("A", ("price", 20, "split")), ("C", ("price", 20, "split"))] * 4
    positions = 0
    for pos, order in examples():
        positions += 1
        for critical in (False, True):
            for tolerance in (5000, 20000):
                planner = TurnPlanner(
                    0, "dynamic", DynamicMenus(history), appetite=dict(critical=critical, loss_tolerance=tolerance)
                )
                turn = planner.evaluate(pos, order)
                n, err = inspect(turn, errors)
                errors["cost_cents"] = max(errors.get("cost_cents", 0), err)
                counts += n
                weights.add(turn.ranked[0].weight_bps)
    return dict(positions=positions, candidates=counts, weights=sorted(weights), max_errors=errors)


if __name__ == "__main__":
    print(json.dumps(run(), allow_nan=False, indent=2))
