"""Run v3.6 paired markets and archive each order before aggregation."""

import argparse
import json
from dataclasses import asdict
from multiprocessing import get_context
from pathlib import Path

from src.engine.exchange import ISSUES
from src.sim.exchange import describe
from src.sim.inquiry import run
from src.sim.intel import build
from src.sim.intel_trials import score

SEEDS = range(3611, 3619)
STRESS = ("half", "costs", "indifferent", "bluff", "promise", "reverse", "silent", "timed", "noisy", "rotated")
STRESS_SEED = 3620
SAMPLE = 60


def jobs(folder):
    return [(folder, seed, "standard", 600) for seed in SEEDS] + [(folder, STRESS_SEED, mode, 800) for mode in STRESS]


def trial(models, seed, index, mode, replay=False):
    case, session, trace, results = run(models, seed, index, mode)
    final = trace[-1]
    arms = score(results, case.packages.order.latest_days)
    assert final.charge == 25 * arms["new"]["questions"] <= 100
    if not final.chosen:
        assert results["new"][0] == results["slack"][0]
    if mode == "timed":
        assert results["new"] == results["slack"] == results["active"]
    if mode == "standard":
        for key in ("protected35", "protected36"):
            for step in results[key][0].trace:
                if "delivery" in step.action.bundle:
                    contract = session.book.contracts[step.action.move.seller][step.action.bundle]
                    assert contract.terms.lead_days <= case.packages.order.target_days
    row = dict(
        seed=seed,
        index=index,
        mode=mode,
        arms=arms,
        reason=final.reason,
        contradictions=final.contradictions,
        first_value=round(trace[0].plan.value / 100, 5) if trace[0].plan else 0,
        offered=final.chosen.issue if final.chosen else None,
    )
    if replay:
        row["trace"] = [dict(plan=asdict(t.plan) if t.plan else None, charge=t.charge, reason=t.reason) for t in trace]
        row["answers"] = [asdict(r) for r in final.records]
        row["paths"] = {k: describe(case, results[k][0], ISSUES) for k in ("slack", "active", "new")}
    return row


def batch(job):
    folder, seed, mode, n = job
    path = folder / f"{mode}-{seed}.jsonl"
    with path.open("w") as out:
        for i in range(n):
            row = trial(models, seed, i, mode, seed == SEEDS.start and i < SAMPLE)
            out.write(json.dumps(row, separators=(",", ":")) + "\n")
    return path.name


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    folder = parser.parse_args().directory
    folder.mkdir(parents=True, exist_ok=True)
    models = build()
    with get_context("fork").Pool(4) as pool:
        for name in pool.imap_unordered(batch, jobs(folder)):
            print(name, flush=True)
