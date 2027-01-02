"""Rebuild the offline last-bid example with python -m research.downside_demo."""

from itertools import product
import json
from pathlib import Path

from src.pilot.__main__ import DEMO
from src.pilot.review import review

PAGE = Path(__file__).resolve().parents[1] / "docs/demo/downside.html"
BID = 927
HOLDS = ("confirmed", "released")
WAITS = (0, 600)
FREIGHTS = (0, 14000)
WEIGHTS = (0, 2500, 10000)


def example(hold, wait, freight, weight, *, cap=None):
    """Reprice one public snapshot. C's offer expires five minutes from now."""
    sample = json.loads(DEMO.read_text(encoding="utf-8"))
    plan = sample["plan"]
    plan.update(strategy="dynamic", clock=2, allowed=[], exit_cost=0, loss_weight_bps=weight)
    if cap is not None:
        plan["max_extra"] = cap
    offers = plan["offers"]
    offers["B"].update(history=[[816, 980], [882, 976]], hold=hold, reply_seconds=wait)
    offers["C"]["terms"]["freight"] = freight
    # Keep rival bids in the ranking. A response from either would arrive after B expires.
    for seller in ("A", "C"):
        offers[seller]["reply_seconds"] = 4200
    return review(sample["snapshot"], plan, sample["as_of"], demo=True)


def project(report):
    """Keep the same B bid visible even when the planner recommends buying immediately."""
    rows = report["audit"]["ranking"]
    fixed = next(row for row in rows if row["bid"] and row["seller"] == "B" and row["price"] == BID)
    branches = [
        dict(
            event=b["event"],
            probability=b["probability"],
            seller=b["then"]["seller"] if "then" in b else fixed["seller"],
            cost=b["cost"],
            loss=b["loss"],
        )
        for b in fixed["branches"]
    ]
    return dict(
        bid=fixed["price"],
        expected=fixed["expected"],
        score=fixed["score"],
        downside=fixed["downside"],
        branches=branches,
        suggested=report["suggestion"],
        best_score=rows[0]["score"],
        immediate=report["immediate"],
        purchases={r["seller"] or "backup": r["total"] for r in report["audit"]["purchases"]},
    )


def build():
    cases = {}
    for hold, wait, freight in product(HOLDS, WAITS, FREIGHTS):
        choices = {}
        for weight in WEIGHTS:
            item = project(example(hold, wait, freight, weight))
            capped = example(hold, wait, freight, weight, cap=5000)
            blocked = any(
                u["seller"] == "B" and u["price"] == BID and u["reason"] == "loss"
                for u in capped["audit"]["unsupported"]
            )
            item.update(capped=dict(suggested=capped["suggestion"], blocked=blocked))
            choices[weight] = item
        cases[f"{hold}-{wait}-{freight}"] = choices
    encoded = json.dumps(cases, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text(encoding="utf-8").replace("__PAYLOAD__", encoded)


if __name__ == "__main__":
    PAGE.write_bytes(build().encode("utf-8"))
