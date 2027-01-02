"""Show a proposed price cut and the evidence for staying with the RC2 bid."""

import json

from src.engine.calibration import CalibratedMenus
from src.pilot.__main__ import DEMO
from src.pilot.card import render
from src.pilot.loop import QuoteLoop
from src.pilot.verify import verify


def example(exit_cost=75):
    sample = json.loads(DEMO.read_text())
    plan = sample["plan"]
    plan.update(strategy="calibrated", clock=0, exit_cost=exit_cost)
    plan["offers"]["B"].update(history=[], opening=976)
    split = ("price", 20, "split")
    model = CalibratedMenus([("A", split), ("C", split)] * 4)
    loop = QuoteLoop(sample["snapshot"], plan, sample["as_of"], demo=True, market=model)
    record = loop.explain()
    verify(record)
    return record


if __name__ == "__main__":
    print(render(example()))
