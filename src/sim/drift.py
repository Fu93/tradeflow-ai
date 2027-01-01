"""Revalidate on observed actions only, under unannounced synthetic behaviour changes."""

from __future__ import annotations

import argparse
import json
from statistics import fmean

from src.engine.market import Market, RangeModel
from src.sim.adaptive import Record
from src.sim.market import EXIT_COST, Result, fit, play, world
from src.sim.response_selection import Predictor, select


def observed(board: Market, result: Result) -> list[Record]:
    rows = []
    for move, outcome, reply in result.trace:
        if not move.bid:
            break
        quote = board.check(move)
        assert quote is not None
        rows.append((quote.local, move.price, outcome, reply))
        if outcome == "deal":
            break
        board = board.advance(move, reply)
    return rows


def guard(current: str, rows: list[list[Record]]) -> tuple[str, dict]:
    signals = [
        abs(s.ask + bid - 2 * reply) <= 0.06 * (s.ask - bid)
        for episode in rows
        for s, bid, _, reply in episode
        if reply is not None and s.ask - bid >= 0.04 * s.ask
    ]
    if len(signals) >= 10:
        if fmean(signals) >= 0.25:
            current = "frozen"
        elif fmean(signals) <= 0.10:
            current = "updated"
    return current, dict(selected=current, counters=len(signals), near=sum(signals))


def stream(base: RangeModel, seed: int, block: int = 200, *, targeted: bool = False) -> dict:
    pool = {key: Predictor(key, base, key == "updated").planner(EXIT_COST) for key in ("updated", "frozen")}
    current = "updated"
    blocks = []
    phases = ("standard", "rounded" if targeted else "midpoint", "standard")
    for i, regime in enumerate(p for p in phases for _ in range(12 if targeted else 3)):
        rows = []
        results: dict[str, list[Result]] = {key: [] for key in pool}
        for j in range(block):
            case = world(seed, i * block + j, regime)
            for name, buyer in pool.items():
                results[name].append(play(case, buyer))
            replies = observed(case.initial, results[current][-1])
            if replies:
                rows.append(replies)
        results["rolling"] = results[current]
        if targeted:
            next_name, report = guard(current, rows)
        else:
            next_policy, report = select(base, [], rows)
            next_name = next_policy.name
        blocks.append(
            dict(
                used=current,
                regime=regime,
                check=report,
                mean={k: fmean(r.cost for r in v) for k, v in results.items()},
                any_walk={k: sum(r.walks > 0 for r in v) for k, v in results.items()},
            )
        )
        current = next_name
    return dict(seed=seed, block_size=block, blocks=blocks)


def study(base: RangeModel, targeted: bool = False) -> dict:
    seeds = (3308, 3309, 3310) if targeted else (3305, 3306, 3307)
    runs = [stream(base, i, 50 if targeted else 200, targeted=targeted) for i in seeds]
    size = 12 if targeted else 3
    summary = {}
    for phase, start, end in (("before", 0, 3), ("shift", 3, 6), ("after", 6, 9), ("all", 0, 9)):
        blocks = [b for r in runs for b in r["blocks"][start * size // 3 : end * size // 3]]
        summary[phase] = {
            k: dict(cost=fmean(b["mean"][k] for b in blocks), walks=sum(b["any_walk"][k] for b in blocks))
            for k in ("updated", "frozen", "rolling")
        }
    return dict(simulation=True, summary=summary, runs=runs)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--targeted", action="store_true")
    args = parser.parse_args()
    print(json.dumps(study(fit(), args.targeted), indent=2))
