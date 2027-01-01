"""Rebuild the offline package explorer. No user database or live input is read."""

from __future__ import annotations

import json
import sys
from itertools import product
from pathlib import Path

from src.sim.market import fit
from src.sim.response_selection import Predictor
from src.sim.shadow_pilot import advise, build

ROOT = Path(__file__).resolve().parents[2]


def render() -> str:
    fixture = json.loads((ROOT / "data/eval/core_v33_demo.json").read_text())
    pred = Predictor("frozen", fit(), False)
    plan = fixture["plan"]
    variants = {}
    for moq, freight, lead, pay, exit_cost in product(
        (100, 110, 120, 130), (0, 2200, 6000), (14, 21, 30, 40), (0, 30), (0, 75, 150)
    ):
        plan["offers"]["A"]["terms"] = dict(moq=moq, freight=freight, lead_days=lead, pay_day=pay)
        board, packages = build(fixture["snapshot"], plan, fixture["as_of"], demo=True)
        result = advise(board, packages, pred, exit_cost)
        variants[f"{moq}-{freight}-{lead}-{pay}-{exit_cost}"] = result
    reports = {
        key: json.loads((ROOT / f"results/core_v33_{key}.json").read_text())
        for key in ("field", "standard", "midpoint", "rounded", "shared", "terms", "guard", "drift")
    }
    template = (ROOT / "docs/pilot_template.html").read_text()
    return template.replace(
        "__PILOT_DATA__", json.dumps([variants, reports], separators=(",", ":")).replace("<", r"\u003c")
    )


if __name__ == "__main__":
    sys.stdout.write(render())
