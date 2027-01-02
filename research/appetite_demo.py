"""Publish a standalone buyer exercise using actual last-round decisions."""

from itertools import product
import json
from pathlib import Path

from research.downside_demo import HOLDS, WAITS, project
from src.pilot.__main__ import DEMO
from src.pilot.review import review

PAGE = Path(__file__).resolve().parents[1] / "docs/demo/appetite.html"
IMPORTANCE = (0, 1)
LEADS = (10, 17)
TOLERANCES = (5000, 10000, 20000)


def example(critical, lead, wait, tolerance, hold, *, fixed=False):
    """Vary B's lead time while keeping immediate costs and the target date constant."""
    sample = json.loads(DEMO.read_text(encoding="utf-8"))
    plan = sample["plan"]
    plan.update(strategy="dynamic", clock=2, allowed=[], exit_cost=0)
    if fixed:
        plan["loss_weight_bps"] = 2500
    else:
        plan["appetite"] = dict(critical=bool(critical), loss_tolerance=tolerance)
    offers = plan["offers"]
    offers["B"].update(history=[[816, 980], [882, 976]], hold=hold, reply_seconds=wait)
    offers["B"]["terms"]["lead_days"] = lead
    for seller in ("A", "C"):
        offers[seller]["reply_seconds"] = 4200
    return review(sample["snapshot"], plan, sample["as_of"], demo=True)


def examples():
    # The 25% control ignores importance and tolerance. Reuse that exact ranking.
    controls = {}
    for lead, wait, hold in product(LEADS, WAITS, HOLDS):
        fixed = project(example(0, lead, wait, 0, hold, fixed=True))
        controls[lead, wait, hold] = dict(
            score=fixed["score"], premium=fixed["downside"]["premium"], action=fixed["suggested"]["action"]
        )
    cases = {}
    for values in product(IMPORTANCE, LEADS, WAITS, TOLERANCES, HOLDS):
        _, lead, wait, _, hold = values
        report = example(*values)
        item = project(report)
        cases["-".join(map(str, values))] = dict(
            appetite=report["appetite"],
            action=item["suggested"]["action"],
            expected=item["expected"],
            score=item["score"],
            loss=item["downside"]["loss"],
            premium=item["downside"]["premium"],
            branches=item["branches"],
            control=controls[lead, wait, hold],
        )
    return cases


def build():
    encoded = json.dumps(examples(), separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text(encoding="utf-8").replace("__CASES__", encoded)


if __name__ == "__main__":
    PAGE.write_bytes(build().encode("utf-8"))
