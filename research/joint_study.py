"""Chronological paired study for docs/JOINT_PROTOCOL.md."""

import argparse
import csv
from dataclasses import replace
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from pathlib import Path
from random import Random
from statistics import fmean, stdev

from research.drift_study import delay
from research.poker_study import EXIT_USD, measure, scenario
from research.stress_v38 import Shift
from src.config.heuristics import DRIFT_WINDOW
from src.engine.closing import ClosingMenus
from src.engine.drift import Window, opening
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.joint import JointMenus, observe, load_joint
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

PANELS = (6501, 6601)
NEW_PANELS = (6701, 6801)
SWITCH = {"sell": ("hold", "clearance"), "tighten": ("clearance", "hold"), "split": ("rounded", "hold")}
MODES = (*SWITCH, "mixed", "single", "iid", "rapid", "standard")
ARMS = ("rc2", "ev", "old", "fast", "unlinked", "joint")
NEW_ARMS = (*ARMS[:-1], "first", "joint")
SEATS = "ABC"
STATS = ("cents", "walks", "cover", "late", "bids")


def assignments(seed, i):
    return "".join(Random(f"seats/{seed}/{i}").sample("xyz", 3))


def condition(mode, seed, i, ids):
    if mode == "standard" or i < 24 or i >= 104:
        return scenario("standard", seed, i)
    if mode in SWITCH:
        return scenario(SWITCH[mode][int(i >= 64)], seed, i)
    if mode == "rapid":
        return scenario("hold" if (i // 4) % 2 == 0 else "clearance", seed, i)
    case = scenario("standard", seed, i)
    rng = Random(f"types/{seed}")
    roles = rng.sample("xyz", 3)
    if mode == "single":
        styles = ("hold" if i < 64 else "clearance", "patient", "rounded")
    elif mode == "mixed":
        styles = ("hold", "patient", rng.choice(("hold", "patient")))
    elif mode == "iid":
        draws = Random(f"iid/{seed}/{i}")
        styles = tuple(draws.choice(("hold", "patient")) for _ in roles)
    else:
        raise ValueError(mode)
    by_id = dict(zip(roles, styles, strict=True))
    return replace(
        case,
        vendors={
            seat: Shift(**vars(case.vendors[seat]), tactic=by_id[key]) for seat, key in zip(SEATS, ids, strict=True)
        },
    )


def majority(names):
    return next((x for x in names if names.count(x) >= 2), "divided")


def stream(job):
    mode, seed = job
    follow = seed >= NEW_PANELS[0]
    arms = NEW_ARMS if follow else ARMS
    histories = {a: [] for a in arms[3:]}
    old = Window()
    rows = []
    for i in range(128):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        models = {"rc2": ClosingMenus(), "ev": ReadingMenus(False), "old": old.model()}
        for a, h in histories.items():
            models[a] = JointMenus(
                [(aliases.get(key) if a in ("joint", "first") else None, obs) for key, obs in h],
                individual=a != "fast",
                consensus=follow and a == "joint",
            )
        case = condition(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        row = dict(mode=mode, seed=seed, index=i, ids=ids, old=old.explain()["selected"])
        cache = {}
        for a in arms:
            model = models[a]
            key = a
            if a == "old":
                key = row["old"]
            if a in histories:
                row[a] = model.market
                if a == "fast" or model.n < 4:
                    key = model.market
            if key not in cache:
                cache[key] = settle(case, Negotiator(model, EXIT_USD), pos)
            result = cache[key]
            for field, value in zip(STATS, measure(result), strict=True):
                row[a + "_" + field] = value
            first = result.trace[0]
            if a == "old":
                old = old.after(opening(pos, first.action, first.outcome, first.reply))
            if a not in histories:
                continue
            obs = None
            identity = None
            if first.action.move.bid:
                move = first.action.move
                q = pos.board.check(move)
                obs = observe(q.local, move.price, first.action.bundle, first.outcome, first.reply)
                if obs is not None:
                    identity = ids[SEATS.index(q.seller)]
            if a == "first":
                row["first_majority"] = majority([model.assess(s, None, ())["selected"] for s in SEATS])
            if a == "joint":
                names = [model.assess(s, None, ())["selected"] for s in SEATS]
                row["majority"] = majority(names)
                row.update(zip(SEATS, names, strict=True))
                row["contact"] = identity or "-"
                row["terms"], row["gap"], row["event"] = obs or ("-", 0, "-")
            histories[a] = (histories[a] + [(identity, obs)])[-DRIFT_WINDOW:]
        rows.append(row)
    return rows


def interval(values):
    avg = fmean(values)
    margin = 2.131449546 * stdev(values) / 4
    return dict(mean=avg, ci=[avg - margin, avg + margin], positive=sum(x > 0 for x in values))


def summarize(groups, mode):
    assert len(groups) == 16 and all(len(g) == 128 for g in groups)
    rows = [r for g in groups for r in g]
    follow = "first" in rows[0]
    arms = NEW_ARMS if follow else ARMS
    report = dict(n=len(rows))
    for label, lo, hi in (("whole", 0, 128), ("stress", 24, 104), ("first8", 64, 72), ("return", 104, 128)):
        report[label] = {
            a: interval([fmean((int(r[a + "_cents"]) - int(r["joint_cents"])) / 100 for r in g[lo:hi]) for g in groups])
            for a in arms[:-1]
        }
    report["stats"] = {
        a: dict(
            mean=fmean(int(r[a + "_cents"]) for r in rows) / 100,
            **{k: sum(int(r[a + "_" + k]) for r in rows) for k in STATS[1:]},
        )
        for a in arms
    }
    report["non_rc2"] = sum(r[s] != "rc2" for s in SEATS for r in rows)
    report["local_overrides"] = sum(r[s] != r["joint"] for s in SEATS for r in rows)
    report["distinct"] = sum(len({r[s] for s in SEATS}) > 1 for r in rows)
    if mode in SWITCH:
        before, after = SWITCH[mode]
        report["delays"] = {}
        all_delays = {}
        for a in ("old", "fast", "joint", "majority", *(("first_majority",) if follow else ())):
            seq = [[r[a] for r in g] for g in groups]
            waits = [delay(s[64:104], after) for s in seq]
            values = [40 if w is None else w for w in waits]
            all_delays[a] = values
            report["delays"][a] = dict(
                mean=fmean(values),
                misses=waits.count(None),
                prior=sum(s[63] == before for s in seq),
                correct=sum(s[64:104].count(after) for s in seq),
                values=values,
            )
        report["delay_saved"] = {
            a: interval([u - v for u, v in zip(all_delays["old"], all_delays[a], strict=True)])
            for a in ("joint", "majority")
        }
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--follow", action="store_true")
    follow = parser.parse_args().follow
    stem = "results/joint_follow" if follow else "results/joint"
    load_joint()
    report = {}
    with (
        get_context("fork").Pool(4) as pool,
        gzip.GzipFile(stem + ".csv.gz", "wb", mtime=0) as raw,
        TextIOWrapper(raw, newline="") as f,
    ):
        writer = None
        for start in NEW_PANELS if follow else PANELS:
            for mode in MODES:
                groups = pool.map(stream, [(mode, seed) for seed in range(start, start + 16)], chunksize=1)
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(groups[0][0]))
                    writer.writeheader()
                for g in groups:
                    writer.writerows(g)
                report[f"{start}-{mode}"] = r = summarize(groups, mode)
                print(
                    start,
                    mode,
                    round(r["whole"]["rc2"]["mean"], 2),
                    round(r["whole"]["ev"]["mean"], 2),
                    r["distinct"],
                    flush=True,
                )
    Path(stem + ".json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
