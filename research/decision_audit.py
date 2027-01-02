"""Prospective checks on new simulated streams. Only the first priced disagreement per order counts."""

from __future__ import annotations

import json
from math import fsum, isclose
from multiprocessing import get_context
from statistics import fmean
from random import Random

from research.payoff_study import CASES, EXIT_USD, SEATS, assignments, intervention, market, opening
from src.config.heuristics import DRIFT_WINDOW, OPT_TOL
from src.engine.exchange import Book, purchase
from src.engine.joint import PROFILES, pricing
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.position import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import resolve_step, settle

PANELS = (8101, 8201)
STREAMS = 8
ORDERS = 128


def first_quote(pos, action, report):
    """An independent mixture computed before observing the counterparty's response."""
    seat = action.move.seller
    if not action.move.bid or seat not in report["scenarios"][0]["world"]:
        return None
    state = pos.board.check(action.move).local
    points = {key: pricing(key).forecast(state, action.move.price, action.bundle)[1] for key in PROFILES}
    read = report["estimates"][seat]["profile"]
    point = points[read if report["take"] else "rc2"]
    weighted = fsum(x["mass"] * points[x["world"][seat]] for x in report["scenarios"])
    if not 0 <= weighted <= 1:
        raise ValueError("Invalid acceptance probability")
    return point, weighted


def match_horizon(case, state, report, baseline):
    """Replay the exact horizon priced in the forecast, without rolling it forward."""

    def next_step(pos):
        if pos.board.clock == state.board.clock + 1:
            return baseline.rank(pos, lookahead=False)[0].proposal
        return purchase(pos).proposal

    trial = intervention(case, state, report, next_step)
    return (trial["safe_trial"] - trial["read_trial"]) / 100


def stream(job):
    mode, seed = job
    past, rows = [], []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        model = PayoffMenus([(aliases.get(k), obs) for k, obs in past])
        agent = PayoffAgent(model, EXIT_USD)
        captured = []

        def choose(state, agent=agent, captured=captured):
            action = agent(state)
            report = agent.last
            if not captured and report["value"] is not None:
                captured.append((state, action, report, first_quote(state, action, report)))
            return action

        result = settle(case, choose, pos)
        if captured:
            state, action, report, forecast = captured[0]
            value = report["value"]
            trial = intervention(case, state, report, agent.baseline)
            take = report["take"]
            if take != (value["net"] > OPT_TOL and value["expected_saving"] > OPT_TOL):
                raise ValueError("Inconsistent decision")
            if not isclose(value["expected_saving"], value["opportunity"] - value["downside"], abs_tol=1e-8):
                raise ValueError("Double-counted opportunity")
            actual = (trial["safe_trial"] - trial["read_trial"]) / 100
            row = dict(
                index=i,
                take=take,
                prediction=value["probability"],
                hit=trial["hit"],
                forecast_usd=value["expected_saving"] / 100,
                realized_usd=actual,
                conditional_usd=(value["right_gain"] if trial["hit"] else -value["wrong_loss"]) / 100,
            )
            if take:
                row["matched_usd"] = match_horizon(case, state, report, agent.baseline)
                if state.board.clock > 0 and row["matched_usd"] != actual:
                    raise ValueError("Horizon mismatch with at most two bids remaining")
            if forecast:
                step, _ = resolve_step(case, state, action)
                y = int(step.outcome == "deal")
                point, weighted = forecast
                row.update(point=point, weighted=weighted, accepted=y)
            rows.append(row)
        past = (past + [opening(pos, ids, result)])[-DRIFT_WINDOW:]
    return mode, seed, rows


def summarize(rows):
    picked = [r for r in rows if r["take"]]
    priced = [r for r in rows if "weighted" in r]
    return dict(
        comparisons=len(rows),
        changed=len(picked),
        predicted_hit=fmean(r["prediction"] for r in picked) if picked else None,
        observed_hit=fmean(r["hit"] for r in picked) if picked else None,
        expected_usd=fmean(r["forecast_usd"] for r in picked) if picked else None,
        realized_usd=fmean(r["realized_usd"] for r in picked) if picked else None,
        matched_usd=fmean(r["matched_usd"] for r in picked) if picked else None,
        scored=len(priced),
        point_brier=fmean((r["point"] - r["accepted"]) ** 2 for r in priced) if priced else None,
        weighted_brier=fmean((r["weighted"] - r["accepted"]) ** 2 for r in priced) if priced else None,
    )


def uncertainty(logs):
    """Sample entire seeds with replacement. Each retains all market variants and the order sequence."""
    seeds = sorted({s for _, s in logs})
    totals = []
    for seed in seeds:
        rows = [r for m in CASES for r in logs[m, seed]]
        picked = [r for r in rows if r["take"]]
        scored = [r for r in rows if "weighted" in r]
        totals.append(
            (
                len(picked),
                fsum(r["realized_usd"] for r in picked),
                fsum(r["forecast_usd"] - r["realized_usd"] for r in picked),
                fsum(r["matched_usd"] for r in picked),
                len(scored),
                fsum((r["point"] - r["accepted"]) ** 2 - (r["weighted"] - r["accepted"]) ** 2 for r in scored),
            )
        )
    rng = Random(8502)
    draws = []
    for _ in range(4096):
        n, actual, bias, matched, k, difference = map(fsum, zip(*rng.choices(totals, k=len(totals)), strict=True))
        draws.append((actual / n, bias / n, matched / n, difference / k))
    return {
        key: [ordered[int(len(draws) * p)] for p in (0.025, 0.975)]
        for key, ordered in zip(
            ("realized_usd", "overestimate_usd", "matched_usd", "brier_reduction"),
            map(sorted, zip(*draws, strict=True)),
            strict=True,
        )
    }


def hit_groups(rows):
    result = {}
    for hit in (True, False):
        group = [r for r in rows if r["take"] and r["hit"] == hit]
        result["correct" if hit else "mistaken"] = dict(
            n=len(group),
            conditional_usd=fmean(r["conditional_usd"] for r in group),
            realized_usd=fmean(r["realized_usd"] for r in group),
            losses=sum(r["realized_usd"] < 0 for r in group),
            wins=sum(r["realized_usd"] > 0 for r in group),
        )
    return result


def run():
    jobs = [(m, base + i) for m in CASES for base in PANELS for i in range(STREAMS)]
    with get_context("fork").Pool(4) as pool:
        logs = {(mode, seed): rows for mode, seed, rows in pool.map(stream, jobs, chunksize=1)}
    rows = [r for block in logs.values() for r in block]
    return dict(
        streams=STREAMS,
        orders=ORDERS,
        panels=PANELS,
        order_scenarios=ORDERS * len(jobs),
        distinct_orders=ORDERS * STREAMS * len(PANELS),
        aggregate=summarize(rows),
        interval95=uncertainty(logs),
        changed_by_hit=hit_groups(rows),
        by_panel={
            base: summarize([r for m in CASES for i in range(STREAMS) for r in logs[m, base + i]]) for base in PANELS
        },
        markets={
            m: {base: summarize([r for i in range(STREAMS) for r in logs[m, base + i]]) for base in PANELS}
            for m in CASES
        },
        by_seed={m: {seed: summarize(rows) for (mode, seed), rows in logs.items() if mode == m} for m in CASES},
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
