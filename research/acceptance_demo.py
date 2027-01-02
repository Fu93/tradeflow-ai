"""Build the self-contained teaching page with python -m research.acceptance_demo."""

import json
from math import fsum
from pathlib import Path

from src.config.heuristics import (
    ACCEPTANCE_BINS,
    ACCEPTANCE_MIDPOINT,
    ACCEPTANCE_MIN,
    ACCEPTANCE_PRIOR,
    READING_PROGRESS,
)
from src.engine.acceptance_rates import AcceptanceMenus, keys
from src.engine.closing import ClosingMenus
from src.engine.joint import PROFILES, observe
from src.engine.v3 import State

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/demo/acceptance.html"
OPENING = State(970, 1200, (1200,) * 4)
FIRST = 776
COUNTERS = (788, 873, 940)


def examples():
    """Show every legal next bid for three public counters, with or without past orders."""
    baseline = ClosingMenus()
    split = observe(OPENING, FIRST, (), "counter", 873)
    cases = {}
    for orders in (0, 4):
        prior = [("B", split)] * orders
        menus = AcceptanceMenus(prior)
        responses = {}
        for reply in COUNTERS:
            state = OPENING.after(FIRST, reply)
            seller = menus.for_seller("B", state, ())
            bids = {}
            for action in state.actions():
                if action.kind != "bid":
                    continue
                price = action.price
                row = baseline.forecast(state, price, ())
                result = seller.calibrate(state, price, (), row, explain=True)
                # Display the attempted groups, including those below the weighted minimum.
                attempts = []
                for key in keys(state, price, row[1]):
                    counts = seller.counts["price"].get(key)
                    support = None
                    if counts:
                        support = fsum(w * c[0] for w, c in zip(seller.relative, counts, strict=True))
                    attempts.append(support)
                    if support is not None and support >= ACCEPTANCE_MIN:
                        break
                bids[price] = dict(result, attempts=attempts, features=next(keys(state, price, row[1])))
            responses[reply] = bids
        cases[orders] = dict(responses=responses, weights=seller.weights)
    return cases


def build():
    probe = json.loads((ROOT / "results/acceptance_probe.json").read_text(encoding="utf-8"))["all"]
    payload = dict(
        opening=OPENING.opening,
        first=FIRST,
        cases=examples(),
        profiles=PROFILES,
        minimum=ACCEPTANCE_MIN,
        prior=ACCEPTANCE_PRIOR,
        bins=ACCEPTANCE_BINS,
        progress=READING_PROGRESS,
        midpoint=ACCEPTANCE_MIDPOINT,
        replay={key: probe[key] for key in ("n", "deals", "actual", "forecast")},
    )
    encoded = json.dumps(payload, allow_nan=False, separators=(",", ":")).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text(encoding="utf-8").replace("__PAYLOAD__", encoded)


if __name__ == "__main__":
    PAGE.write_bytes(build().encode("utf-8"))
