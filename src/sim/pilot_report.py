"""Paired v3.3 model selection and package valuation experiments."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from random import Random
from statistics import fmean, median
from time import perf_counter_ns

from src.engine.market import RangeModel
from src.engine.packages import Order, Packages, Terms
from src.sim.adaptive_report import paired
from src.sim.market import EXIT_COST, SCHEDULE, Buyer, Result, fit, ladder, play, world
from src.sim.response_selection import Episodes, Predictor, select

REGIMES = ("standard", "midpoint", "rounded", "shared")


def observations(regime: str, seed: int, n: int) -> Episodes:
    rng = Random(f"pilot/{seed}")
    rows: Episodes = []
    for index in range(n):
        case = world(seed, index, regime)
        q = case.initial.quotes[0]
        s = q.local
        records = []
        while True:
            bid = rng.choice([a.price for a in s.actions() if a.kind == "bid"])
            outcome, value = case.vendors[q.seller].respond(s, bid)
            records.append((s, bid, outcome, value if outcome == "counter" else None))
            if outcome != "counter":
                break
            s = s.after(bid, value)
        rows.append(records)
    return rows


def metrics(data: dict[str, list[Result]], against: str) -> dict:
    baseline = data[against]
    return {
        k: dict(
            mean=fmean(x.cost for x in series),
            any_walk=sum(x.walks > 0 for x in series),
            emergency=sum(x.winner is None for x in series),
            savings_vs_selected=paired([a.cost - b.cost for a, b in zip(series, baseline, strict=True)]),
            score_gain_vs_selected=paired([a.score - b.score for a, b in zip(series, baseline, strict=True)]),
        )
        for k, series in data.items()
    }


def experiment(base: RangeModel, regime: str, n: int = 1000) -> dict:
    selected, report = select(base, observations(regime, 3301, 18000), observations(regime, 3302, 4000))
    pool: dict[str, Buyer] = {
        "fixed": ladder(SCHEDULE),
        "frozen": Predictor("frozen", base, False).planner(EXIT_COST),
        "updated": Predictor("updated", base, True).planner(EXIT_COST),
    }
    if selected.name not in pool:
        pool[selected.name] = selected.planner(EXIT_COST)
    if regime == "midpoint":
        drift, drift_report = select(base, observations("standard", 3301, 18000), observations("standard", 3302, 4000))
        report["standard_before_shift"] = drift_report["selected"]
        if drift.name not in pool:
            pool[drift.name] = drift.planner(EXIT_COST)
    cases = [world(3303, i, regime) for i in range(n)]
    data = {key: [play(case, buyer) for case in cases] for key, buyer in pool.items()}
    return dict(
        simulation=True, regime=regime, seed=3303, cases=n, selection=report, policies=metrics(data, selected.name)
    )


def packages(index: int) -> Packages:
    rng = Random(f"packages/{index}")
    order = Order(100, 120, 132000, 21, 35, 1200, 350)
    terms = {
        k: Terms(
            rng.choice((80, 100, 100, 110, 130)), rng.randint(0, 6500), rng.randint(10, 38), rng.choice((0, 15, 30, 60))
        )
        for k in "ABC"
    }
    return Packages(order, terms)


def terms_report(base: RangeModel, n: int = 1000) -> dict:
    pred = Predictor("frozen", base, False)
    plain = pred.planner(EXIT_COST)
    data: dict[str, list[float]] = {"price": [], "package": []}
    cash: dict[str, list[float]] = {"price": [], "package": []}
    walks = {"price": 0, "package": 0}
    changed = excluded = empty = 0
    for i in range(n):
        case = world(3304, i)
        terms = packages(i)
        case = replace(case, initial=terms.feasible(case.initial))
        excluded += 3 - len(case.initial.quotes)
        empty += int(not case.initial.quotes)
        policy = pred.planner(EXIT_COST, terms)
        results = {"price": play(case, plain), "package": play(case, policy, terminal=policy)}
        changed += int(results["price"].trace[0][0] != results["package"].trace[0][0])
        for key, r in results.items():
            walks[key] += int(r.walks > 0)
            if r.winner is None:
                cash[key].append(r.cost)
                data[key].append(r.cost)
            else:
                cost = terms.order.cost(terms.terms[r.winner], r.cost)
                cash[key].append(cost.cash / cost.required)
                data[key].append(cost.per_unit)

    def summarize(values: dict[str, list[float]]) -> dict:
        return dict(
            price=fmean(values["price"]),
            package=fmean(values["package"]),
            package_saves=paired([x - y for x, y in zip(values["price"], values["package"], strict=True)]),
        )

    return dict(
        simulation=True,
        seed=3304,
        cases=n,
        excluded=excluded,
        no_supplier=empty,
        changed_opening=changed,
        any_walk=walks,
        cash=summarize(cash),
        economic=summarize(data),
    )


def latency(base: RangeModel) -> dict:
    """First decision per order, with model in memory and empty menu caches."""
    pred = Predictor("frozen", base, False)
    timings = []
    for i in range(1000):
        case = world(3304, i)
        terms = packages(i)
        start = perf_counter_ns()
        pred.planner(EXIT_COST, terms)(terms.feasible(case.initial))
        timings.append((perf_counter_ns() - start) / 1e6)
    return dict(simulation=True, seed=3304, cases=len(timings), median_ms=median(timings), p95_ms=sorted(timings)[949])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("regime", choices=(*REGIMES, "terms", "latency"))
    regime = parser.parse_args().regime
    model = fit()
    if regime == "latency":
        print(json.dumps(latency(model), indent=2))
    else:
        print(json.dumps(terms_report(model) if regime == "terms" else experiment(model, regime), indent=2))
