"""Check both panels without cached settlements. Export the first decisions of each type."""

import csv
import gzip
import json
from pathlib import Path
from statistics import median
from time import perf_counter_ns

from research.payoff_study import PANELS, SEATS, FIELDS, STATS, assignments, market, opening, intervention
from research.poker_study import EXIT_USD, measure
from src.engine.exchange import Book
from src.engine.inquiry import conservative
from src.engine.joint import PROFILES, pricing
from src.engine.payoff import PayoffMenus, PayoffAgent, frequencies
from src.engine.response_table import LIMITS
from src.sim.exchange import settle


def check_order(r, past, times):
    i, seed, mode = int(r["index"]), int(r["seed"]), r["mode"]
    ids = assignments(seed, i)
    aliases = dict(zip(ids, SEATS, strict=True))
    case = market(mode, seed, i, ids)
    pos = conservative(Book(case.board, case.packages, LIMITS)).start()
    start = perf_counter_ns()
    model = PayoffMenus([(aliases.get(k), obs) for k, obs in past])
    agent = PayoffAgent(model, EXIT_USD)
    init = perf_counter_ns() - start
    first = []
    turns = []

    def decide(state):
        t = perf_counter_ns()
        action = agent(state)
        times.append(perf_counter_ns() - t + (init if not turns else 0))
        report = agent.last
        turns.append(report["reason"])
        if report["value"] and not first:
            first.append((state, report))
        return action

    result = settle(case, decide, pos)
    if measure(result) != tuple(int(r["payoff_" + k]) for k in STATS) or "/".join(turns) != r["turns"]:
        raise ValueError("Different trajectory")
    key, obs = opening(pos, ids, result)
    if (key or "-") != r["payoff_id"] or (obs or ("-", 0, "-")) != (
        r["payoff_terms"],
        int(r["payoff_gap"]),
        r["payoff_event"],
    ):
        raise ValueError("Different first response")
    past.append((key, obs))
    del past[:-24]
    if not first:
        if r["clock"] != "-1":
            raise ValueError("Missing intervention")
        return None
    state, report = first[0]
    trial = intervention(case, state, report, agent.baseline)
    if (
        any(trial[k] != int(r[k]) for k in trial)
        or int(r["clock"]) != state.board.clock
        or report["take"] != bool(int(r["take"]))
    ):
        raise ValueError("Different intervention")
    if any(report["value"][k] != (float(r[k]) if r[k] else None) for k in FIELDS):
        raise ValueError("Different ex ante payoff")
    return dict(mode=mode, seed=seed, order=i + 1, turn=state.board.clock + 1, trial=trial, **report)


def replay(seeds):
    times = []
    orders = 0
    samples = {}
    frequencies()
    for name in PROFILES:
        pricing(name)
    with gzip.open("results/payoff.csv.gz", "rt") as f:
        for r in csv.DictReader(f):
            if int(r["seed"]) not in seeds:
                continue
            if int(r["index"]) == 0:
                past = []
            orders += 1
            x = check_order(r, past, times)
            if x and x["seed"] == PANELS[0]:
                diff = x["trial"]["safe_trial"] - x["trial"]["read_trial"]
                if diff:
                    samples.setdefault((x["mode"], x["take"], diff > 0), x)
    times.sort()
    return list(samples.values()), dict(
        orders=orders, decisions=len(times), p50_ms=median(times) / 1e6, p95_ms=times[int(len(times) * 0.95)] / 1e6
    )


def build(samples):
    data = json.dumps(samples, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text().replace("/*data*/", data)


if __name__ == "__main__":
    samples, timing = replay(PANELS)
    Path("docs/demo/payoff.html").write_text(build(samples))
    Path("results/payoff_check.json").write_text(json.dumps(timing, indent=2) + "\n")
    print(timing)
