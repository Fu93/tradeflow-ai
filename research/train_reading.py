"""Fit public response counts on disjoint synthetic sellers. python -m research.train_reading"""

from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from multiprocessing import get_context
from random import Random

from src.engine.reading import ARTIFACT, BINS, OFFSET, keys, signal
from src.config.heuristics import READING_SUPPORT as MIN_SUPPORT
from src.sim.arena import scenario
from src.sim.market import Vendor

SEED = 5100
N = 200_000


def fit(mode, *, seed=SEED, size=N, tactic=None, opening_signal=signal):
    rng = Random(f"read-training-{seed}")
    counts = defaultdict(lambda: [0] * (OFFSET + 2 * len(BINS)))
    for i in range(size):
        state, seller = scenario(seed, i)
        bonus = rng.choice((0, 0, 12, 30, 55, 75))
        if mode == "slack":
            seller = replace(seller, floor=seller.floor - bonus)
        vendor = Vendor(seller, tactic or rng.choice(("original",) * 6 + ("clearance", "hold", "midpoint", "patient")))
        draws = [rng.random() for _ in range(3)]
        while state.remaining:
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            chosen = bids[int(draws[state.turn] * len(bids))]
            seen = set()
            for bid in bids:
                event, reply = vendor.respond(state, bid)
                if bid == chosen:
                    following = reply if event == "counter" else None
                if event == "counter":
                    cut = (state.ask - reply) / (state.ask - bid)
                    classifier = signal if state.turn else opening_signal
                    bucket = BINS.index(classifier(state.ask, bid, reply))
                for key in keys(state, bid):
                    if key in seen:
                        continue
                    seen.add(key)
                    c = counts[key]
                    c[0] += 1
                    c[1] += int(event == "deal")
                    c[2] += int(event == "walk")
                    if event == "counter":
                        c[OFFSET + bucket] += 1
                        c[OFFSET + len(BINS) + bucket] += cut
            if following is None:
                break
            state = state.after(chosen, following)
    return [(key, c) for key, c in sorted(counts.items()) if c[0] >= MIN_SUPPORT]


if __name__ == "__main__":
    modes = ("price", "slack")
    with get_context("spawn").Pool(2) as pool:
        data = dict(zip(modes, pool.map(fit, modes), strict=True))
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    ARTIFACT.write_bytes(raw)
    print(sha256(raw).hexdigest())
