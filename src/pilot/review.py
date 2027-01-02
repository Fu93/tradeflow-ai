"""Create a one-off recommendation from a confirmed buyer snapshot."""

from src.engine.policy import DEFAULT_STRATEGY, VERSION as VERSION, TurnPlanner, response_model as response_model
from src.pilot.intake import prepare
from src.pilot.report import (
    confidence_for as confidence_for,
    decision_record as decision_record,
    timed_record,
)


def review(snap: dict, plan: dict, now: int, *, demo: bool = False) -> dict:
    pos, order, excluded = prepare(snap, plan, now, demo=demo)
    planner = TurnPlanner(
        plan["exit_cost"],
        plan.get("strategy", DEFAULT_STRATEGY),
        loss_weight_bps=plan.get("loss_weight_bps"),
        appetite=plan.get("appetite"),
    )
    return timed_record(planner.evaluate(pos, order), plan["currency"], demo, excluded)
