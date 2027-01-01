"""Fit conditional opening likelihoods from randomized synthetic sellers, plus patient pricing."""

from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from multiprocessing import get_context
from random import Random

from research.train_drift import train
from src.engine.joint import ARTIFACT, EVENTS, PROFILES, event_bin
from src.sim.arena import scenario
from src.sim.market import Vendor


def fit(job):
    name, mode = job
    rng = Random("profiles-6400")
    counts = defaultdict(lambda: [0] * len(EVENTS))
    for i in range(60000):
        state, seller = scenario(6400, i)
        bonus = rng.choice((0, 0, 12, 30, 55, 75))
        if mode == "slack":
            seller = replace(seller, floor=seller.floor - bonus)
        vendor = Vendor(seller, "original" if name == "rc2" else name)
        for action in state.actions():
            if action.kind == "bid":
                p = action.price
                event, reply = vendor.respond(state, p)
                counts[(1000 - p) // 10][EVENTS.index(event_bin(1000, p, event, reply))] += 1
    return name, mode, dict(counts)


if __name__ == "__main__":
    modes = ("price", "slack")
    data = {k: {} for k in PROFILES}
    with get_context("spawn").Pool(4) as pool:
        for k, m, c in pool.map(fit, [(k, m) for k in PROFILES for m in modes]):
            data[k][m] = dict(sorted(c.items()))
        pricing = {m: rows for _, m, rows in pool.map(train, [("patient", m) for m in modes])}
    raw = json.dumps(dict(counts=data, pricing=pricing), separators=(",", ":"), allow_nan=False).encode()
    ARTIFACT.write_bytes(raw)
    print(sha256(raw).hexdigest())
