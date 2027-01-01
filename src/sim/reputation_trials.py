"""Evaluate complete chronological streams. Score after routing and committing chosen feedback."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from multiprocessing import get_context
from pathlib import Path

from src.engine.exchange import ISSUES
from src.engine.inquiry import Result
from src.engine.reputation import Ledger
from src.sim.exchange import describe
from src.sim.inquiry_streams import DUAL
from src.sim.reputation import step, train

SEEDS = range(3711, 3719)
MODES = ("coherent", "standard", "mixed", "high", "reverse")
N = 500


def jobs(folder):
    return [(folder, s, m) for m in MODES for s in SEEDS]


def measures(game, channel):
    r = game.result
    return dict(
        total=r.cost.cash + r.cost.funding + r.cost.delay + channel.charge * len(game.records),
        q=len(game.records),
        walks=r.walks,
        late=r.late,
        early=r.pay < r.lead,
    )


def stream(models, seed, mode, n=N):
    memory = {k: Ledger() for k in ("v37", "static", "rate")}
    monitor = DUAL
    for i in range(n):
        before = len(memory["v37"].evidence)
        games, choices, ch, aliases, types, case = step(models, seed, i, mode, memory)
        games["dual"] = games["v34"] if monitor.paused else games["v36"]
        monitor = monitor.update(Result(None, games["dual"].records, "complete", 0, 0))
        chosen = games["v37"]
        selected = choices["v37"]
        assert all(r.seller in selected.eligible for r in chosen.records)
        if not ch.free_window:
            assert all(x == games["v34"] for x in games.values())
        after = memory["v37"].evidence[before:]
        evidence = [
            dict(
                **asdict(e.review),
                target=e.review.target,
                supported=e.review.supported,
                paid_as_offered=e.review.paid_as_offered,
            )
            for e in after
        ]
        suppliers = {
            aliases[k]: dict(
                kind=types[k],
                alias=k,
                muted=r.muted,
                samples=r.comparable,
                rate=round(r.rate, 5),
                prob=round(r.probability, 5),
            )
            for k, r in selected.ratings.items()
        }
        row = dict(
            seed=seed,
            index=i,
            mode=mode,
            version=selected.version,
            reason=selected.reason,
            fee=ch.charge,
            window=ch.free_window,
            arms={k: measures(v, ch) for k, v in games.items()},
            suppliers=suppliers,
            reviews=evidence,
        )
        if seed == SEEDS.start and mode in ("mixed", "coherent", "standard"):
            row["records"] = [asdict(r) for r in chosen.records]
            row["path"] = describe(case, chosen.result, ISSUES)
        yield row


def batch(job):
    folder, seed, mode = job
    path = folder / f"{mode}-{seed}.jsonl"
    with path.open("w") as file:
        for row in stream(models, seed, mode):
            file.write(json.dumps(row, separators=(",", ":")) + "\n")
    return path.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    folder.mkdir(parents=True, exist_ok=True)
    models = train()
    with get_context("fork").Pool(4) as pool:
        for name in pool.imap_unordered(batch, jobs(folder)):
            print(name, flush=True)
