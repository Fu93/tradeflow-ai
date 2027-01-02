"""Fixed-price diagnostic. Compare both forecasts on the very same replies, even on screened bids."""

from collections import defaultdict
import json
from statistics import fmean, stdev

from research.validate_confidence import brier
from src.engine.confidence import ConfidenceMenus
from src.engine.reading import ReadingMenus
from src.sim.arena import scenario
from src.sim.market import Vendor


def probe(tactic, seed, n=500):
    model = ConfidenceMenus()
    ev, reader = ReadingMenus(False), ReadingMenus()
    cells = defaultdict(list)
    for i in range(n):
        state, seller = scenario(seed, i)
        supplier = Vendor(seller, tactic)
        event, reply = supplier.respond(state, 800)
        if event != "counter":
            continue
        state = state.after(800, reply)
        price = min((a.price for a in state.actions() if a.kind == "bid"), key=lambda p: abs(10 * p - 9 * reply))
        choice = model.assess(state, price, ())["choice"]
        event, _ = supplier.respond(state, price)
        pooled, local = (m.forecast(state, price, ()) for m in (ev, reader))
        cells[choice].append((brier(pooled, event), brier(local, event), pooled[1], local[1], int(event == "deal")))
    return {
        choice: dict(n=len(rows), means=list(map(fmean, zip(*rows, strict=True)))) for choice, rows in cells.items()
    }


def summarize(tactic):
    blocks = [probe(tactic, seed) for seed in range(5801, 5817)]
    summary = {}
    for choice in ("reader", "ev", "blocked"):
        active = [b[choice] for b in blocks if choice in b]
        if active:
            cols = zip(*(r["means"] for r in active), strict=True)
            ev, reader, ev_yes, read_yes, yes = map(fmean, cols)
            gain = ev - reader
            ci = None
            if len(active) == 16:
                half = 2.131449546 * stdev(r["means"][0] - r["means"][1] for r in active) / 4
                ci = [gain - half, gain + half]
            summary[choice] = dict(
                n=sum(r["n"] for r in active),
                seeds=len(active),
                gain=gain,
                ci=ci,
                ev_yes=ev_yes,
                reader_yes=read_yes,
                yes=yes,
            )
    return dict(groups=summary, blocks=blocks)


if __name__ == "__main__":
    print(
        json.dumps(
            {k: summarize(k) for k in ("original", "clearance", "hold", "midpoint", "rounded", "patient")}, indent=2
        )
    )
