"""Measure out-of-sample paired forecast errors, one observation per seller path per cell."""

from collections import defaultdict
from dataclasses import replace
from hashlib import sha256
import json
from multiprocessing import get_context
from random import Random

from src.engine.confidence import ARTIFACT, evidence_key
from src.engine.reading import ReadingMenus
from src.sim.arena import scenario
from src.sim.market import Vendor

SEED = 5500
N = 180_000
TACTICS = ("original", "original", "original", "clearance", "hold", "midpoint", "rounded", "patient")


def brier(row, event):
    _, a, w, cuts = row
    c = sum(m for m, _ in cuts)
    return (
        (a - (event == "deal")) ** 2
        + (w - (event == "walk")) ** 2
        + (c - (event == "counter")) ** 2
        + (1 - a - w - c - (event == "deadline")) ** 2
    )


def fit(mode):
    bundle = () if mode == "price" else ("delivery",)
    rng = Random("paired-validation-5500")
    cells = defaultdict(lambda: [0] * 9)
    read, ev = ReadingMenus(), ReadingMenus(False)
    for i in range(N):
        state, vendor = scenario(SEED, i)
        bonus = rng.choice((0, 0, 12, 30, 55, 75))
        if bundle:
            vendor = replace(vendor, floor=vendor.floor - bonus)
        seller = Vendor(vendor, rng.choice(TACTICS))
        draws = [rng.random() for _ in range(3)]
        while state.remaining:
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            pick = bids[int(draws[state.turn] * len(bids))]
            if state.history:
                seen = set()
                for price in bids:
                    key = evidence_key(state, price)
                    if key in seen:
                        continue
                    seen.add(key)
                    reader = read.forecast(state, price, bundle)
                    pooled = ev.forecast(state, price, bundle)
                    if not reader or not pooled:
                        continue
                    event, _ = seller.respond(state, price)
                    lr, le = brier(reader, event), brier(pooled, event)
                    totals = cells[key]
                    for j, x in enumerate(
                        (
                            1,
                            lr,
                            le,
                            (le - lr) ** 2,
                            int(event == "deal"),
                            int(event == "walk"),
                            reader[1],
                            reader[2],
                            pooled[1],
                        )
                    ):
                        totals[j] += x
            event, value = seller.respond(state, pick)
            if event != "counter":
                break
            state = state.after(pick, value)
    return sorted(cells.items())


if __name__ == "__main__":
    modes = ("price", "slack")
    with get_context("spawn").Pool(2) as pool:
        data = dict(zip(modes, pool.map(fit, modes), strict=True))
    raw = json.dumps(data, allow_nan=False, separators=(",", ":")).encode()
    ARTIFACT.write_bytes(raw)
    print(sha256(raw).hexdigest())
