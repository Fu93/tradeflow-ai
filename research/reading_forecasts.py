"""Paired response predictions under one common bid schedule, independent of either planner."""

import json
from statistics import fmean, stdev

from src.engine.reading import ReadingMenus
from src.sim.arena import scenario
from src.sim.market import Vendor


def probe(tactic, seed, n=500):
    models = ReadingMenus(False), ReadingMenus(True)
    values = []
    for i in range(n):
        state, seller = scenario(seed, i)
        supplier = Vendor(seller, tactic)
        event, reply = supplier.respond(state, 800)
        if event != "counter":
            continue
        state = state.after(800, reply)
        price = min((a.price for a in state.actions() if a.kind == "bid"), key=lambda p: abs(10 * p - 9 * reply))
        forecasts = [m.forecast(state, price, ()) for m in models]
        if not all(forecasts):
            raise ValueError("Missing common support")
        event, _ = supplier.respond(state, price)
        observed = [int(event == kind) for kind in ("deal", "walk", "counter")]
        if sum(observed) != 1:
            raise ValueError("Unexpected second response")
        losses = []
        for _, accept, walk, cuts in forecasts:
            prediction = (accept, walk, sum(mass for mass, _ in cuts))
            losses.append(sum((a - b) ** 2 for a, b in zip(prediction, observed, strict=True)))
        values.append((*losses, forecasts[0][1], forecasts[1][1], observed[0]))
    return dict(n=len(values), means=[fmean(col) for col in zip(*values, strict=True)])


def summarize(tactic):
    blocks = [probe(tactic, seed) for seed in range(5401, 5417)]
    cols = zip(*(r["means"] for r in blocks), strict=True)
    pooled, reader, ev_yes, read_yes, yes = map(fmean, cols)
    gain = pooled - reader
    half = 2.131449546 * stdev(r["means"][0] - r["means"][1] for r in blocks) / 4
    return dict(
        n=sum(r["n"] for r in blocks),
        ev_brier=pooled,
        reader_brier=reader,
        gain=gain,
        ci=[gain - half, gain + half],
        ev_yes=ev_yes,
        reader_yes=read_yes,
        observed_yes=yes,
        blocks=blocks,
    )


if __name__ == "__main__":
    print(
        json.dumps(
            {name: summarize(name) for name in ("original", "clearance", "hold", "midpoint", "rounded", "patient")},
            indent=2,
        )
    )
