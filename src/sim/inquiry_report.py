"""Reconstruct every v3.6 cost comparison from per-order data."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import fmean

from src.sim.inquiry_trials import SEEDS, STRESS_SEED, jobs
from src.sim.intel_report import ROOT, cost, describe_arms, interval, paired


def summarize(rows):
    arms = describe_arms(rows)
    for key, arm in arms.items():
        fee = 2 if key == "pricey" else 0.25
        costs = sorted(cost(r["arms"][key], fee) / 100 for r in rows)
        arm.update(
            net=fmean(costs),
            worst_cost5=fmean(costs[-ceil(0.05 * len(costs)) :]),
            skipped=sum(r["arms"][key]["questions"] == 0 for r in rows),
        )
    comparisons = {
        "vs34": paired(rows, arm="new"),
        "vs35": paired(rows, "active", "new"),
        "vs_naive": paired(rows, "naive", "new"),
        "v35_vs34": paired(rows),
        "naive_vs34": paired(rows, arm="naive"),
    }
    if "pricey" in arms:
        comparisons.update(
            protected=paired(rows, "protected35", "protected36"),
            protected_vs34=paired(rows, arm="protected36"),
            high_fee_vs34=paired(rows, arm="pricey", fee=2),
            high_fee_vs35=paired(rows, "active", "pricey", fee=2),
            unchanged_high_fee_vs34=paired(rows, arm="new", fee=2),
        )
    return dict(
        n=len(rows),
        arms=arms,
        comparisons=comparisons,
        reasons=dict(Counter(r["reason"] for r in rows)),
        proposed=dict(Counter(r["offered"] for r in rows if r["offered"])),
        contradictions=sum(r["contradictions"] for r in rows),
        with_contradiction=sum(r["contradictions"] > 0 for r in rows),
        question_delta=interval([r["arms"]["active"]["questions"] - r["arms"]["new"]["questions"] for r in rows]),
    )


def report(directory):
    grouped = defaultdict(list)
    seeds = {}
    for folder, seed, mode, n in jobs(directory):
        with (folder / f"{mode}-{seed}.jsonl").open() as f:
            rows = [json.loads(line) for line in f]
        if len(rows) != n or any((r["seed"], r["index"], r["mode"]) != (seed, i, mode) for i, r in enumerate(rows)):
            raise ValueError("Incomplete or mismatched world")
        if mode == "standard":
            seeds[seed] = {k: paired(rows, k, "new")["net"][0] for k in ("slack", "active")}
        grouped[mode].extend(rows)
    groups = {k: summarize(rows) for k, rows in grouped.items()}
    main = groups["standard"]
    assert len(SEEDS) == 8
    ci = {k: interval([s[k] for s in seeds.values()], 2.364624) for k in ("slack", "active")}
    d = main["comparisons"]["vs34"]
    gates = dict(
        economic=d["net"][1] > 0,
        beats35=main["comparisons"]["vs35"]["net"][1] > 0,
        seed_count=sum(s["slack"] > 0 for s in seeds.values()) >= 7,
        adjusted=d["adjusted"][1] > 0,
        exposure=all(d[k + "_pp"][0] <= 1 for k in ("walk", "late", "prepaid")),
        stress=all(g["comparisons"]["vs34"]["net"][0] >= -1 for k, g in groups.items() if k != "standard"),
        fewer=main["question_delta"][1] > 0,
        tail=d["worst5"] > main["comparisons"]["v35_vs34"]["worst5"],
    )
    return dict(simulation=True, stress_seed=STRESS_SEED, groups=groups, seeds=seeds, seed_ci=ci, gates=gates), [
        r for r in grouped["standard"] if "paths" in r
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    data, sample = report(parser.parse_args().directory)
    (ROOT / "core_v36.json").write_text(json.dumps(data, indent=2) + "\n")
    (ROOT / "core_v36_replay.json").write_text(json.dumps(sample, separators=(",", ":")) + "\n")
