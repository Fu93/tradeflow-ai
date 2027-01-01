"""Exploratory replication with unseen streams and delayed channel changes."""

import json
import argparse
from dataclasses import replace
from multiprocessing import get_context
from statistics import fmean, median

from src.engine.exchange import Book
from src.engine.inquiry import Session
from src.engine.inquiry_monitor import Monitor
from src.sim.exchange import LIMITS, settle
from src.sim.inquiry import OPEN, RULES, inquiry
from src.sim.intel import build, world
from src.sim.intel_report import ROOT, interval

MONITOR = Monitor(0.40, 0.80, 6)
SCENARIOS = ("standard", "promise", "reverse", "shift", "camouflage", "bluff")
STREAMS = range(3631, 3651)
N = 150
DUAL = replace(MONITOR, check_rates=(0.15, 0.55))
REPLICATION = range(3661, 3681)


def stream(seed):
    dual = seed in REPLICATION
    scenarios = SCENARIOS + ("coherent",) if dual else SCENARIOS
    stats = {k: dict(raw=[], guard=[], alarm=None, skipped=0) for k in scenarios}
    monitors = dict.fromkeys(scenarios, DUAL if dual else MONITOR)
    base, tables = models
    for i in range(N):
        case = world(seed, i, "standard")
        session = Session(Book(case.board, case.packages, LIMITS), base, tables, RULES)
        reference = settle(case, base, session.reference)
        for k in scenarios:
            mode = ("standard" if i < N // 2 else "promise") if k == "shift" else k
            before = monitors[k]
            r, trace = inquiry(session, case, seed, i, mode)
            result = trace[-1]
            net = reference.cost.per_unit - r.cost.per_unit - result.charge / 100
            s = stats[k]
            s["raw"].append(net)
            if before.paused:
                # The unguarded path above is a separate counterfactual. Its signals never update the monitor.
                stopped = session.evaluate(before.screen(OPEN))
                assert not stopped.request and not stopped.chosen and not stopped.charge
                s["guard"].append(0.0)
                s["skipped"] += 1
                continue
            s["guard"].append(net)
            monitors[k] = before.update(result)
            if monitors[k].paused:
                s["alarm"] = i + 1
    return {
        k: dict(raw=fmean(s["raw"]), guard=fmean(s["guard"]), alarm=s["alarm"], skipped=s["skipped"])
        for k, s in stats.items()
    }


def summarize(rows, seeds=STREAMS):
    out = {}
    for k in rows[0]:
        data = [r[k] for r in rows]
        alarms = [d["alarm"] for d in data if d["alarm"] is not None]
        out[k] = dict(
            alarms=len(alarms),
            median_stop_after=median(alarms) if alarms else None,
            pre_shift=sum(a <= N // 2 for a in alarms) if k == "shift" else None,
            skipped=sum(d["skipped"] for d in data),
            raw=interval([d["raw"] for d in data], 2.093024),
            guarded=interval([d["guard"] for d in data], 2.093024),
            improvement=interval([d["guard"] - d["raw"] for d in data], 2.093024),
        )
    return dict(simulation=True, orders_per_stream=N, seeds=list(seeds), results=out, streams=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dual", action="store_true")
    dual_run = parser.parse_args().dual
    seeds = REPLICATION if dual_run else STREAMS
    output = "core_v36_dual.json" if dual_run else "core_v36_streams.json"
    models = build()
    with get_context("fork").Pool(4) as pool:
        data = summarize(pool.map(stream, seeds), seeds)
    (ROOT / output).write_text(json.dumps(data, indent=2) + "\n")
