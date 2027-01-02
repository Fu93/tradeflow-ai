"""Chronological paired evaluation of selective use of cross-order history."""

import csv
from dataclasses import replace
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from pathlib import Path
from random import Random
from statistics import fmean

from research.drift_study import delay
from research.joint_study import MODES, SEATS, STATS, SWITCH, assignments, condition, interval, majority
from research.poker_study import EXIT_USD, measure
from research.stress_v38 import Shift
from src.config.heuristics import DRIFT_WINDOW
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.joint import JointMenus, load_joint, observe
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.engine.trust import TrustMenus
from src.sim.exchange import settle

PANELS = (6901, 7001)
CASES = (*MODES, "fixed", "shuffled", "loss")
ARMS = ("rc2", "ev", "joint", "shadow", "trust")


def market(mode, seed, i, ids):
    if mode in MODES:
        return condition(mode, seed, i, ids)
    if mode == "loss":
        return condition("sell" if i < 64 else "iid", seed, i, ids)
    if mode not in ("fixed", "shuffled"):
        raise ValueError(mode)
    case = condition("standard", seed, i, ids)
    if not 24 <= i < 104:
        return case
    roles = Random(f"types/{seed}").sample("xyz", 3)
    if mode == "shuffled":
        Random(f"shuffle/{seed}/{i}").shuffle(roles)
    types = dict(zip(roles, ("hold", "patient", "rounded"), strict=True))
    return replace(
        case, vendors={s: Shift(**vars(case.vendors[s]), tactic=types[k]) for s, k in zip(SEATS, ids, strict=True)}
    )


def stream(job):
    mode, seed = job
    past: dict[str, list] = {"joint": [], "trust": []}
    rows = []
    for i in range(128):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        histories = {arm: [(aliases.get(k), obs) for k, obs in history] for arm, history in past.items()}
        models = {
            "rc2": ClosingMenus(),
            "ev": ReadingMenus(False),
            "joint": JointMenus(histories["joint"]),
            "trust": TrustMenus(histories["trust"]),
        }
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        row = dict(mode=mode, seed=seed, index=i, ids=ids)
        for arm in ARMS:
            if arm == "shadow":
                # Identical past and same deterministic world allow reusing the joint trajectory.
                if histories["joint"] == histories["trust"]:
                    row["shadow_cents"] = row["joint_cents"]
                    continue
                model = JointMenus(histories["trust"])
            else:
                model = models[arm]
            result = settle(case, Negotiator(model, EXIT_USD), pos)
            if arm == "shadow":
                row["shadow_cents"] = measure(result)[0]
                continue
            for k, v in zip(STATS, measure(result), strict=True):
                row[arm + "_" + k] = v
            if arm not in past:
                continue
            for seat in SEATS:
                info = model.assess(seat, None, ())
                row[arm + "_" + seat] = info["selected"]
                if arm == "trust":
                    row["candidate_" + seat] = info["candidate"]
                    row["decision_" + seat] = info["decision"]
            first = result.trace[0]
            action = first.action
            obs = None
            if action.move.bid:
                q = pos.board.check(action.move)
                obs = observe(q.local, action.move.price, action.bundle, first.outcome, first.reply)
            key = ids[SEATS.index(action.move.seller)] if obs else None
            row[arm + "_id"] = key or "-"
            row[arm + "_terms"], row[arm + "_gap"], row[arm + "_event"] = obs or ("-", 0, "-")
            past[arm] = (past[arm] + [(key, obs)])[-DRIFT_WINDOW:]
        rows.append(row)
    return rows


def counts(rows):
    routes = [r["decision_" + s] for r in rows for s in SEATS]
    return dict(
        n=len(routes),
        joint=sum(r["joint_" + s] != "rc2" for r in rows for s in SEATS),
        **{k: routes.count(k) for k in ("base", "market", "supplier", "both", "recent", "counter", "abstain")},
    )


def summarize(groups, mode):
    assert len(groups) == 16 and all(len(g) == 128 for g in groups)
    rows = [r for g in groups for r in g]
    report = {}
    for label, lo, hi in (
        ("whole", 0, 128),
        ("stress", 24, 104),
        ("before", 48, 64),
        ("early", 64, 80),
        ("end", 88, 104),
        ("return", 104, 128),
    ):
        part = [r for g in groups for r in g[lo:hi]]
        report[label] = dict(
            routes=counts(part),
            savings={
                a: interval(
                    [fmean((int(r[a + "_cents"]) - int(r["trust_cents"])) / 100 for r in g[lo:hi]) for g in groups]
                )
                for a in ARMS[:-1]
            },
        )
    report["stats"] = {
        a: dict(
            mean=fmean(int(r[a + "_cents"]) for r in rows) / 100,
            **{k: sum(int(r[a + "_" + k]) for r in rows) for k in STATS[1:]},
        )
        for a in ARMS
        if a != "shadow"
    }
    diff = [int(r["shadow_cents"]) - int(r["trust_cents"]) for r in rows]
    report["shadow"] = dict(
        avoided=sum(max(v, 0) for v in diff) / 100,
        forgone=sum(max(-v, 0) for v in diff) / 100,
        wins=sum(v > 0 for v in diff),
        losses=sum(v < 0 for v in diff),
    )
    if mode in SWITCH:
        report["delay"] = {}
        for arm in ("joint", "trust"):
            waits = [
                delay([majority([r[arm + "_" + s] for s in SEATS]) for r in g[64:104]], SWITCH[mode][1]) for g in groups
            ]
            report["delay"][arm] = dict(misses=waits.count(None), mean=fmean(40 if v is None else v for v in waits))
    return report


def paired_roles(fixed, shuffled):
    def share(g, kinds):
        c = counts(g[24:104])
        return 100 * sum(c[k] for k in kinds) / c["n"]

    return {
        key: interval([share(a, kinds) - share(b, kinds) for a, b in zip(fixed, shuffled, strict=True)])
        for key, kinds in (("individual_pp", ("supplier", "both")), ("any_pp", ("supplier", "both", "market")))
    }


def main():
    load_joint()
    report = {}
    with (
        get_context("fork").Pool(4) as pool,
        gzip.GzipFile("results/trust.csv.gz", "wb", mtime=0) as raw,
        TextIOWrapper(raw, newline="") as f,
    ):
        writer = None
        for start in PANELS:
            for mode in CASES:
                groups = pool.map(stream, [(mode, seed) for seed in range(start, start + 16)], chunksize=1)
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(groups[0][0]))
                    writer.writeheader()
                for g in groups:
                    writer.writerows(g)
                report[f"{start}-{mode}"] = r = summarize(groups, mode)
                if mode == "fixed":
                    fixed = groups
                elif mode == "shuffled":
                    r["fixed_minus_shuffled"] = paired_roles(fixed, groups)
                print(
                    start,
                    mode,
                    *[round(v["mean"], 2) for v in r["whole"]["savings"].values()],
                    r["stress"]["routes"],
                    flush=True,
                )
    Path("results/trust.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
