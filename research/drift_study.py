"""Time-ordered synthetic trials, one history per stream. See docs/DRIFT_PROTOCOL.md."""

from collections import Counter
from dataclasses import replace
from random import Random
import argparse
import csv
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import fmean, median, stdev

from research.poker_study import EXIT_USD, measure, scenario
from research.stress_v38 import Shift
from src.engine.closing import ClosingMenus
from src.engine.confidence import ConfidenceMenus
from src.engine.drift import Window, opening, SPECIALISTS, tables
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

PANELS = (6001, 6101)
MODES = (*SPECIALISTS, "standard", "patient", "rapid")
BASES = ("rc2", "ev", "adaptive")
ARMS = (*BASES, "stream")
PHASES = {"before": (0, 32), "stress": (32, 96), "recovery": (96, 128), "whole": (0, 128)}
FOLLOW_PANELS = (6201, 6301)
CONTROLS = ("standard", "clearance", "rounded", "rapid")
FOLLOW_MODES = ("patient", "hold", "mixed")
FOLLOW_BASES = ("rc2", "ev", "original")


def fields(follow):
    return (
        "mode",
        "seed",
        "index",
        "selected",
        "reason",
        "contract",
        "gap",
        "reply",
        *(
            ("original_selected", "original_reason", "original_contract", "original_gap", "original_reply")
            if follow
            else ()
        ),
        *[
            a + "_" + k
            for a in (*(FOLLOW_BASES if follow else BASES), "stream")
            for k in ("cents", "walks", "cover", "late", "bids")
        ],
    )


def regime(mode, i):
    if i < 32 or i >= 96:
        return "standard"
    if mode == "rapid":
        return "hold" if (i // 4) % 2 == 0 else "clearance"
    return mode


def market(mode, seed, i):
    actual = regime(mode, i)
    if actual != "mixed":
        return scenario(actual, seed, i)
    case = scenario("standard", seed, i)
    rng = Random(f"mixed-market/{seed}/{i}")
    return replace(
        case, vendors={k: Shift(**vars(v), tactic=rng.choice(("patient", "hold"))) for k, v in case.vendors.items()}
    )


def stream(job):
    mode, seed, follow = job
    previous = Window()
    window = Window()
    rows = []
    for i in range(128):
        decision = window.explain(guard=follow)
        models = (
            ClosingMenus(),
            ReadingMenus(False),
            previous.model(guard=False) if follow else ConfidenceMenus(),
            window.model(guard=follow),
        )
        case = market(mode, seed, i)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        results = []
        # Equal pricing tables on an identical order yield the same path.
        keys = ("rc2", "ev", previous.explain(guard=False)["selected"] if follow else "adaptive", decision["selected"])
        for key, model in zip(keys, models, strict=True):
            first_index = keys.index(key)
            if first_index < len(results):
                results.append(results[first_index])
            else:
                results.append(settle(case, Negotiator(model, EXIT_USD), pos))
        first = results[-1].trace[0]
        obs = opening(pos, first.action, first.outcome, first.reply)
        window = window.after(obs)
        extra = ()
        if follow:
            old = previous.explain(guard=False)
            step = results[2].trace[0]
            old_obs = opening(pos, step.action, step.outcome, step.reply)
            extra = (old["selected"], old["reason"], *(old_obs or ("-", 0, "-")))
            previous = previous.after(old_obs)
        values = (
            mode,
            seed,
            i,
            decision["selected"],
            decision["reason"],
            *(obs or ("-", 0, "-")),
            *extra,
            *(v for result in results for v in measure(result)),
        )
        rows.append(dict(zip(fields(follow), values, strict=True)))
    return rows


def delay(sequence, target):
    return next((i for i in range(len(sequence) - 2) if sequence[i : i + 3] == [target] * 3), None)


def delays(sequences, target):
    waits = [delay(s, target) for s in sequences]
    found = [x for x in waits if x is not None]
    return dict(n=len(waits), misses=len(waits) - len(found), median=median(found) if found else None, values=waits)


def summarize(groups, mode, follow=False):
    assert len(groups) == 16 and all(len(g) == 128 for g in groups)
    out = {}
    for phase, (lo, hi) in PHASES.items():
        blocks = [g[lo:hi] for g in groups]
        rows = [r for block in blocks for r in block]
        data = dict(n=len(rows), selected=dict(Counter(r["selected"] for r in rows)))
        if follow:
            data["original_selected"] = dict(Counter(r["original_selected"] for r in rows))
            data["vetoes"] = sum(r["reason"] == "patient" for r in rows)
        for base in FOLLOW_BASES if follow else BASES:
            savings = [fmean((int(r[base + "_cents"]) - int(r["stream_cents"])) / 100 for r in g) for g in blocks]
            avg = fmean(savings)
            margin = 2.131449546 * stdev(savings) / 4
            data[base] = dict(mean=avg, ci=[avg - margin, avg + margin], positive=sum(x > 0 for x in savings))
        data["stats"] = {
            a: dict(
                mean=fmean(int(r[a + "_cents"]) for r in rows) / 100,
                **{k: sum(int(r[a + "_" + k]) for r in rows) for k in ("walks", "cover", "late", "bids")},
            )
            for a in ((*FOLLOW_BASES, "stream") if follow else ARMS)
        }
        out[phase] = data
    if mode in SPECIALISTS:
        selections = [[r["selected"] for r in g] for g in groups]
        out["detection"] = delays([s[32:96] for s in selections], mode)
        out["return"] = delays([s[96:] for s in selections if s[95] != "rc2"], "rc2")
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--controls", action="store_true")
    args = parser.parse_args()
    follow = args.follow or args.controls
    stem = "results/drift_follow" if follow else "results/drift"
    modes = FOLLOW_MODES if follow else MODES
    if args.controls:
        stem = "results/drift_controls"
        modes = CONTROLS
    tables()
    ConfidenceMenus()
    ClosingMenus()
    report = {}
    with (
        get_context("fork").Pool(3) as pool,
        gzip.GzipFile(stem + ".csv.gz", "wb", mtime=0) as raw,
        TextIOWrapper(raw, newline="") as f,
    ):
        writer = csv.DictWriter(f, fieldnames=fields(follow))
        writer.writeheader()
        for first in FOLLOW_PANELS if follow else PANELS:
            for mode in modes:
                groups = pool.map(stream, [(mode, s, follow) for s in range(first, first + 16)], chunksize=1)
                for g in groups:
                    writer.writerows(g)
                data = summarize(groups, mode, follow)
                report[f"{first}-{mode}"] = data
                print(first, mode, data["whole"]["rc2"], data["stress"]["selected"], flush=True)
    Path(stem + ".json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
