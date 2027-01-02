"""Fresh paired purchases. The order profile is independent of private seller behaviour."""

from __future__ import annotations

import csv
from dataclasses import replace
import gzip
from itertools import product
from multiprocessing import get_context
from random import Random

from research.downside_study import (
    EXIT_USD,
    FIELDS,
    ORDERS,
    PRIMARY,
    RESULTS,
    SEATS,
    STREAMS,
    assignments,
    market,
    metrics,
    opening,
    prepare,
    timeline,
    write_rows,
)
from src.config.heuristics import DRIFT_WINDOW
from src.engine.appetite import Appetite, AppetiteNegotiator
from src.engine.closing import ClosingMenus
from src.engine.downside import DynamicMenus, DynamicNegotiator
from src.engine.exchange import Negotiator
from src.engine.reading import ReadingMenus
from src.sim.exchange import settle

PANELS = (12101, 12201)
ARMS = ("rc2", "pure", "dynamic", "appetite")
PROFILES = tuple(product((False, True), (14, 28), (5000, 20000)))
OUTPUT = RESULTS / "appetite_orders.csv.gz"
MEASURES = (*FIELDS, "late_days", "first_bid")


def jobs():
    return [(mode, base + i) for base in PANELS for mode in PRIMARY for i in range(STREAMS)]


def profile(seed, i):
    group, slot = divmod(i, len(PROFILES))
    return Random(f"mandate/{seed}/{group}").sample(PROFILES, len(PROFILES))[slot]


def scenario(mode, seed, i):
    ids = assignments(seed, i)
    case = market(mode, seed, i, ids)
    critical, target, tolerance = profile(seed, i)
    order = replace(case.packages.order, target_days=target)
    case = replace(case, packages=replace(case.packages, order=order))
    setting, emergency = timeline(seed, i)
    pos = prepare(case, setting, emergency)
    return ids, case, pos, setting, Appetite(critical, tolerance)


def block(job):
    mode, seed = job
    rows = []
    histories: dict[str, list] = {"dynamic": [], "appetite": []}
    for i in range(ORDERS):
        ids, case, pos, setting, appetite = scenario(mode, seed, i)
        order = case.packages.order
        assessment = appetite.assess(pos)
        aliases = dict(zip(ids, SEATS, strict=True))
        models = {a: DynamicMenus([(aliases.get(k), obs) for k, obs in hist]) for a, hist in histories.items()}
        buyers = {
            "rc2": Negotiator(ClosingMenus(), EXIT_USD),
            "pure": Negotiator(ReadingMenus(False), 0),
            "dynamic": DynamicNegotiator(models["dynamic"], 2500),
            "appetite": AppetiteNegotiator(models["appetite"], appetite),
        }
        row = dict(
            mode=mode,
            seed=seed,
            index=i,
            setting=setting,
            emergency=pos.board.emergency * order.quantity,
            direct=assessment["immediate"],
            eligible=len(pos.board.quotes),
            critical=int(appetite.critical),
            target=order.target_days,
            tolerance=appetite.loss_tolerance,
            seller=assessment["seller"] or "-",
            wait=assessment["wait_seconds"],
            fallback=assessment["fallback"],
            alternatives=len(assessment["alternatives"]),
            tight=int(assessment["tight"]),
            slack=assessment["slack_days"] if assessment["seller"] else 0,
            weight=assessment["weight_bps"],
        )
        for arm, buyer in buyers.items():
            result = settle(case, buyer, pos, timing_seed=seed * ORDERS + i)
            first = result.trace[0].action
            values = (*metrics(pos, result), max(0, result.lead - order.target_days), int(first.move.bid))
            row.update({arm + "_" + k: v for k, v in zip(MEASURES, values, strict=True)})
            if arm in histories:
                hist = histories[arm]
                hist.append(opening(pos, ids, result))
                del hist[:-DRIFT_WINDOW]
        rows.append(row)
    return rows


def load():
    with gzip.open(OUTPUT, "rt") as f:
        return [
            {k: v if k in ("mode", "setting", "seller") else int(v) for k, v in row.items()}
            for row in csv.DictReader(f)
        ]


if __name__ == "__main__":
    rows = []
    with get_context("fork").Pool(4) as pool:
        for data in pool.imap(block, jobs()):
            rows.extend(data)
            if len(rows) % 1024 == 0:
                print(len(rows), flush=True)
    write_rows(OUTPUT, rows)
