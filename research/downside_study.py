"""Timed, paired purchases. The buyer receives only the current public position."""

from __future__ import annotations

import csv
from dataclasses import replace
import gzip
from multiprocessing import get_context
from random import Random

from research.acceptance_study import (
    EXIT_USD,
    ORDERS,
    PRIMARY,
    RESULTS,
    SEATS,
    STREAMS,
    assignments,
    market,
    measure,
    opening,
    write_rows,
)
from src.config.heuristics import DRIFT_WINDOW
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.closing import ClosingMenus
from src.engine.downside import DynamicMenus, DynamicNegotiator
from src.engine.exchange import Book, Negotiator, purchase
from src.engine.position import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.engine.timing import Timing, Window
from src.sim.exchange import settle

PANELS = (11501, 11601)
ARMS = ("rc2", "pure", "fixed", "zero", "dynamic")
TIMES = ("held", "unknown", "delayed", "mixed")
OUTPUT = RESULTS / "downside_orders.csv.gz"
FIELDS = (
    "cents",
    "walks",
    "cover",
    "late",
    "bids",
    "refused",
    "retained",
    "expired",
    "rivals_expired",
    "instant",
    "delayed",
)


def jobs():
    return [(mode, base + i) for base in PANELS for mode in PRIMARY for i in range(STREAMS)]


def timeline(seed, i):
    """One of each timing regime in every four orders. Vary emergency prices independently."""
    draw = Random(f"reply/{seed}/{i // 4}")
    setting = draw.sample(TIMES, len(TIMES))[i % 4]
    emergency = Random(f"backup/{seed}/{i}").choice((1100, 1200))
    return setting, emergency


def prepare(case, setting, emergency):
    board = case.board
    quotes = tuple(replace(q, local=replace(q.local, cover=(emergency,) * len(q.local.cover))) for q in board.quotes)
    new_board = replace(board, quotes=quotes, emergency=emergency)
    pos = conservative(Book(new_board, case.packages, LIMITS)).start()
    windows = []
    for q in pos.board.quotes:
        ttl = 300 * q.through
        if setting == "mixed":
            w = Window(q.seller, ttl, 0, "confirmed", 600, 4000, 2000)
        else:
            w = Window(
                q.seller,
                ttl,
                600 if setting == "delayed" else 0,
                "unknown" if setting == "unknown" else "confirmed",
                refusal_bps=2000,
            )
        windows.append(w)
    return replace(pos, timing=Timing(0, tuple(windows)))


def metrics(pos, result):
    refused = retained = expired = rivals_expired = instant = delayed = 0
    for step in result.trace:
        if step.outcome in ("deal", "accept", "cover"):
            break
        name = step.action.move.seller
        decline = step.outcome == "deadline"
        instant += step.elapsed == 0
        delayed += step.elapsed > 0
        after = pos.advance(step.action, step.reply, declined=decline, elapsed=step.elapsed)
        live = {q.seller for q in after.board.quotes}
        refused += decline
        retained += decline and name in live
        expired += after.timing.now >= pos.timing.get(name).expires_at
        rivals_expired += sum(q.seller != name and q.seller not in live for q in pos.board.quotes)
        pos = after
    return (*measure(result), refused, retained, expired, rivals_expired, instant, delayed)


def block(job):
    mode, seed = job
    records = []
    histories = {arm: [] for arm in ("dynamic", "fixed", "zero")}
    for index in range(ORDERS):
        ids = assignments(seed, index)
        case = market(mode, seed, index, ids)
        setting, emergency = timeline(seed, index)
        pos = prepare(case, setting, emergency)
        units = case.packages.order.quantity
        aliases = dict(zip(ids, SEATS, strict=True))
        priors = {a: [(aliases.get(k), obs) for k, obs in hist] for a, hist in histories.items()}
        buyers = {
            "rc2": Negotiator(ClosingMenus(), EXIT_USD),
            "pure": Negotiator(ReadingMenus(False), 0),
            "fixed": Negotiator(AcceptanceMenus(priors["fixed"]), EXIT_USD),
            "zero": Negotiator(AcceptanceMenus(priors["zero"]), 0),
            "dynamic": DynamicNegotiator(DynamicMenus(priors["dynamic"])),
        }
        row = dict(
            mode=mode,
            seed=seed,
            index=index,
            setting=setting,
            emergency=emergency * units,
            direct=round(purchase(pos).expected * units),
            eligible=len(pos.board.quotes),
        )
        for arm, buyer in buyers.items():
            result = settle(case, buyer, pos, timing_seed=seed * ORDERS + index)
            row.update({arm + "_" + k: v for k, v in zip(FIELDS, metrics(pos, result), strict=True)})
            if arm in histories:
                hist = histories[arm]
                hist.append(opening(pos, ids, result))
                del hist[:-DRIFT_WINDOW]
        records.append(row)
    return records


def load():
    with gzip.open(OUTPUT, "rt") as f:
        return [{k: v if k in ("mode", "setting") else int(v) for k, v in row.items()} for row in csv.DictReader(f)]


if __name__ == "__main__":
    rows = []
    with get_context("fork").Pool(4) as pool:
        for data in pool.imap(block, jobs()):
            rows.extend(data)
            if len(rows) % 1024 == 0:
                print(len(rows), flush=True)
    write_rows(OUTPUT, rows)
