"""Reproduce the archived arms and audit denominators, prediction error and a zero-fee control."""

import argparse
from collections import defaultdict
import csv
import gzip
import json
from multiprocessing import get_context
from statistics import fmean

from research import calibration_study as study
from research.fallback_review import cells, write_rows
from research.joint_study import interval
from research.payoff_study import EXIT_USD, assignments, market
from src.engine.calibration import assess_cell, estimate
from src.engine.exchange import Book, Negotiator
from src.engine.position import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

ZERO = study.RESULTS / "review_zero_fee.csv.gz"
REPORT = study.RESULTS / "review_checks.json"


def verify_original():
    """Fail on any changed recorded field, including per-turn path and shadow replay."""
    jobs = [(m, b + i, study.ARMS) for b in study.PANELS for m in study.CASES for i in range(study.STREAMS)]
    with get_context("fork").Pool(4) as pool:
        current = (r for block in pool.imap(study.stream, jobs) for r in block)
        for a, b in zip(study.load(), current, strict=True):
            if a != b:
                raise ValueError((a["mode"], a["seed"], a["index"], [k for k in a if a[k] != b[k]]))


def zero_fee(seed):
    buyer = Negotiator(ReadingMenus(False), 0)
    rows = []
    for i in range(study.ORDERS):
        ids = assignments(seed, i)
        for mode in study.PRIMARY:
            case = market(mode, seed, i, ids)
            pos = conservative(Book(case.board, case.packages, LIMITS)).start()
            result = settle(case, buyer, pos)
            cost = result.cost
            rows.append(
                dict(seed=seed, mode=mode, index=i, cents=cost.cash + cost.funding + cost.delay, walks=result.walks)
            )
    return rows


def load_zero():
    with gzip.open(ZERO, "rt") as f:
        return [{k: v if k == "mode" else int(v) for k, v in r.items()} for r in csv.DictReader(f)]


def losses(rows, arm):
    amounts = [max(0, r[arm + "_cents"] - r["rc2_cents"]) / 100 for r in rows]
    positive = [x for x in amounts if x]
    n = (len(amounts) + 19) // 20
    return dict(
        worse=len(positive),
        when_worse=fmean(positive),
        tail_n=n,
        tail_zeros=max(0, n - len(positive)),
        tail_mean=fmean(sorted(amounts)[-n:]),
    )


def errors(rows):
    def series(k):
        x = [r["calibrated_" + k] / 100 for r in rows]
        residual = [v - r["calibrated_observed"] / 100 for v, r in zip(x, rows, strict=True)]
        return dict(mean=fmean(x), mae=fmean(map(abs, residual)), mse=fmean(e * e for e in residual))

    return dict(
        n=len(rows),
        raw=series("raw"),
        calibrated=series("forecast"),
        observed=fmean(r["calibrated_observed"] for r in rows) / 100,
    )


def summarize(rows, extra):
    if study.summary(rows) != json.loads((study.RESULTS / "calibration.json").read_text()):
        raise ValueError("Published four-arm summary differs")

    def key(r):
        return r["seed"], r["mode"], r["index"]

    pairs = {key(r): r for r in rows if r["mode"] in study.PRIMARY}
    if len(extra) != len(pairs) or {key(r) for r in extra} != pairs.keys():
        raise ValueError("Missing or duplicated zero-fee scenario")
    panels = {}
    for start in study.PANELS:

        def subset(data, start=start):
            return [r for r in data if start <= r["seed"] < start + study.STREAMS]

        price = defaultdict(list)
        adjusted = defaultdict(list)
        exits = 0
        for r in subset(extra):
            old = pairs[key(r)]
            difference = (r["cents"] - old["calibrated_cents"]) / 100
            walks = r["walks"] - old["calibrated_walks"]
            exits += walks
            price[r["seed"]].append(difference)
            adjusted[r["seed"]].append(difference + EXIT_USD * walks)
        data = subset(rows)
        panels[str(start)] = dict(
            losses={arm: losses(data, arm) for arm in ("payoff", "calibrated")},
            picked=errors([r for r in data if r["calibrated_take"]]),
            zero_fee=dict(
                savings=interval(list(map(fmean, price.values()))),
                adjusted=interval(list(map(fmean, adjusted.values()))),
                extra_exits=exits,
            ),
        )
    selected = [r for r in rows if r["calibrated_take"]]
    name = "later/switch/hold"
    grouped = cells()

    def value(check):
        return {k: check[k] for k in ("n", "seeds", "saving", "net", "reason")}

    comparison = {"pooled": value(estimate(name, 99000, 7500))}
    for flag in (False, True):
        c = assess_cell(grouped[name, flag], name, 99000, 7500, "research-split")
        comparison["partial" if flag else "both"] = value(c)
    return dict(
        panels=panels,
        all_picked=errors(selected),
        later_buy=errors([r for r in selected if r["calibrated_cell"] == "later/buy/*"]),
        switch_n=sum(v["n"] for v in grouped.values()),
        one_sided=sum(v["n"] for (_, partial), v in grouped.items() if partial),
        example_cents=comparison,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true", help="First check the four original policies order by order")
    args = parser.parse_args()
    if args.replay:
        verify_original()
    with get_context("fork").Pool(3) as pool:
        seeds = [b + i for b in study.PANELS for i in range(study.STREAMS)]
        write_rows(ZERO, [r for block in pool.imap(zero_fee, seeds) for r in block])
    REPORT.write_text(json.dumps(summarize(list(study.load()), load_zero()), indent=2, allow_nan=False) + "\n")
