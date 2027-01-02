"""Simulate random, legal bid histories to learn acceptance counts for each prior component."""

from collections import defaultdict
from dataclasses import replace
import hashlib
import json
from multiprocessing import get_context
from random import Random

from src.engine.acceptance_rates import keys
from src.engine.closing import ClosingMenus
from src.engine.joint import PROFILES
from src.engine.response_table import PATH
from src.engine.v3 import State
from src.sim.arena import scenario
from src.sim.market import Vendor

SEED = 10801
N = 80000
OUTPUT = PATH.with_name("core_acceptance.json")


def train(job):
    style, mode = job
    seed = SEED + PROFILES.index(style) + len(PROFILES) * int(mode == "slack")
    rng = Random(f"acceptance/{seed}")
    counts = defaultdict(lambda: [0, 0])
    model = ClosingMenus()
    bundle = () if mode == "price" else ("delivery",)
    for index in range(N):
        _, seller = scenario(seed, index)
        opening = rng.randrange(910, 1100, 10)
        state = State(opening, 1200, (1200,) * 4)
        bonus = rng.choice((0, 0, 120, 300, 550, 750)) if bundle else 0
        floor = round(opening * seller.floor / 1000) - round(bonus * opening / 10000)
        vendor = Vendor(replace(seller, floor=floor), "original" if style == "rc2" else style)
        while state.remaining:
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            chosen = rng.choice(bids)
            follow = None
            for price in bids:
                outcome, reply = vendor.respond(state, price)
                if price == chosen and outcome == "counter":
                    follow = reply
                forecast = model.forecast(state, price, bundle)
                if forecast is None:
                    continue
                for key in keys(state, price, forecast[1]):
                    group = counts[key]
                    group[0] += 1
                    group[1] += int(outcome == "deal")
            if follow is None:
                break
            state = state.after(chosen, follow)
    return style, mode, dict(counts)


def fit():
    jobs = [(style, mode) for mode in ("price", "slack") for style in PROFILES]
    with get_context("fork").Pool(4) as pool:
        tables = {(s, m): c for s, m, c in pool.map(train, jobs)}
    data = {}
    for mode in ("price", "slack"):
        groups = [tables[s, mode] for s in PROFILES]
        union = set().union(*groups)
        data[mode] = []
        for key in sorted(union, key=str):
            values = [g.get(key, [0, 0]) for g in groups]
            if sum(n for n, _ in values) >= 60:
                data[mode].append([key, values])
    return dict(seed=SEED, n=N, profiles=PROFILES, counts=data)


if __name__ == "__main__":
    raw = json.dumps(fit(), separators=(",", ":"), allow_nan=False).encode()
    OUTPUT.write_bytes(raw)
    print(len(raw), hashlib.sha256(raw).hexdigest())
