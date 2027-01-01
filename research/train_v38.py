"""Train reproducible, de-identified branch frequencies outside the runtime."""

from collections import defaultdict
from dataclasses import replace
import json
from multiprocessing import get_context
from random import Random
from src.engine.response_table import features
from src.sim.arena import scenario

SEED = 3850
N = 80000


def fit(mode):
    rng = Random("training/v38")
    counts = defaultdict(lambda: [0] * 11)
    for i in range(N):
        state, seller = scenario(SEED, i)
        benefit = rng.choice((0, 0, 12, 30, 55, 75))
        bonus = {"price": 0, "slack": benefit, "strong": 80, "weak": 10}[mode]
        seller = replace(seller, floor=seller.floor - bonus)
        draws = [rng.random() for _ in range(3)]
        while state.remaining:
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            chosen = bids[int(draws[state.turn] * len(bids))]
            seen = set()
            for bid in bids:
                event, reply = seller.reply(state, bid)
                if bid == chosen:
                    following = reply if event == "counter" else None
                if event == "counter":
                    cut = (state.ask - reply) / (state.ask - bid)
                    bucket = min(3, int(4 * cut))
                for key in features(state, bid):
                    if key in seen:
                        continue
                    seen.add(key)
                    cell = counts[key]
                    cell[0] += 1
                    cell[1] += int(event == "deal")
                    cell[2] += int(event == "walk")
                    if event == "counter":
                        cell[3 + bucket] += 1
                        cell[7 + bucket] += cut
            if following is None:
                break
            state = state.after(chosen, following)
    rows = []
    for key, c in sorted(counts.items()):
        n = c[0]
        if n >= 60:
            cuts = [(c[3 + b] / n, c[7 + b] / c[3 + b]) for b in range(4) if c[3 + b]]
            rows.append((key, n, c[1] / n, c[2] / n, cuts))
    return mode, rows


if __name__ == "__main__":
    with get_context("fork").Pool(4) as pool:
        modes = dict(pool.map(fit, ("price", "slack", "strong", "weak")))
    print(json.dumps(dict(format=1, n=N, seed=SEED, modes=modes), separators=(",", ":"), allow_nan=False))
