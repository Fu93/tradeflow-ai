"""Freeze conditional final-action responses using a mixture of concession behaviors."""

from collections import defaultdict
from dataclasses import replace
import json
from multiprocessing import get_context
from random import Random
from src.engine.closing import closing_keys
from src.sim.arena import scenario
from src.sim.market import Vendor


def fit(job):
    mode, seed = job
    rng = Random(f"closing/{seed}")
    counts = defaultdict(lambda: [0, 0, 0])
    for i in range(160000):
        state, seller = scenario(seed, i)
        bonus = rng.choice((0, 0, 12, 30, 55, 75))
        if mode == "slack":
            seller = replace(seller, floor=seller.floor - bonus)
        vendor = Vendor(seller, rng.choice(("original",) * 6 + ("clearance", "midpoint", "patient", "hold")))
        for choices in ((75, 80, 80, 85, 85, 90, 95, 98), None):
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            bid = 10 * rng.choice(choices) if choices else rng.choice(bids)
            event, value = vendor.respond(state, bid)
            if event != "counter":
                break
            state = state.after(bid, value)
        if state.turn != 2:
            continue
        seen = set()
        for a in state.actions():
            if a.kind != "bid":
                continue
            event, _ = vendor.respond(state, a.price)
            for key in closing_keys(state, a.price):
                if key in seen:
                    continue
                seen.add(key)
                c = counts[key]
                c[0] += 1
                c[1] += int(event == "deal")
                c[2] += int(event == "walk")
    return mode, dict(counts)


if __name__ == "__main__":
    groups = ("price", "slack")
    data = {}
    with get_context("fork").Pool(4) as pool:
        tasks = [(mode, seed) for mode in groups for seed in (3896, 3897)]
        results = pool.map(fit, tasks)
    for mode in groups:
        totals: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0])
        for k, counts in results:
            if k == mode:
                for key, c in counts.items():
                    for i in range(3):
                        totals[key][i] += c[i]
        data[mode] = [(k, n, a / n, w / n) for k, (n, a, w) in sorted(totals.items()) if n >= 60]
    print(json.dumps(data, separators=(",", ":")))
