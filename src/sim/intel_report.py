"""Aggregate paired per-order costs. No simulator calls or model selection."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from math import ceil, sqrt
from statistics import fmean, median, stdev
from pathlib import Path

from src.engine.exchange import ISSUES
from src.sim.intel import FEE
from src.sim.intel_trials import SEEDS, jobs
from src.sim.market import EXIT_COST

ROOT = Path(__file__).resolve().parents[2] / "results"


def interval(xs, critical=1.96):
    avg = fmean(xs)
    width = critical * stdev(xs) / sqrt(len(xs))
    return [round(x, 5) for x in (avg, avg - width, avg + width)]


def cost(arm, fee=FEE):
    return arm["cents"] + round(100 * fee) * arm["questions"]


def paired(rows, ref="slack", arm="active", *, fee=FEE):
    pairs = [(r["arms"][ref], r["arms"][arm]) for r in rows]
    delta = [(cost(b, fee) - cost(a, fee)) / 100 for b, a in pairs]
    risk = [d + EXIT_COST * (b["walks"] - a["walks"]) for d, (b, a) in zip(delta, pairs, strict=True)]
    queries = fmean(a["questions"] - b["questions"] for b, a in pairs)
    return dict(
        net=interval(delta),
        adjusted=interval(risk),
        gross=interval([(b["cents"] - a["cents"]) / 100 for b, a in pairs]),
        breakeven=round(fee + fmean(delta) / queries, 5) if queries > 0 else None,
        median=median(delta),
        worst5=round(fmean(sorted(delta)[: ceil(len(rows) * 0.05)]), 5),
        wins=sum(d > 0 for d in delta),
        ties=delta.count(0),
        losses=sum(d < 0 for d in delta),
        fee_only_losses=sum(b["cents"] == a["cents"] and a["questions"] > b["questions"] for b, a in pairs),
        gross_losses=sum(b["cents"] < a["cents"] for b, a in pairs),
        walk_pp=interval([100 * ((a["walks"] > 0) - (b["walks"] > 0)) for b, a in pairs]),
        late_pp=interval([100 * (a["late"] - b["late"]) for b, a in pairs]),
        prepaid_pp=interval([100 * (a["prepaid"] - b["prepaid"]) for b, a in pairs]),
    )


def describe_arms(rows):
    out = {}
    for k in rows[0]["arms"]:
        arms = [r["arms"][k] for r in rows]
        out[k] = dict(
            net=fmean(cost(a) for a in arms) / 100,
            questions=fmean(a["questions"] for a in arms),
            walk=fmean(a["walks"] > 0 for a in arms),
            exits=fmean(a["walks"] for a in arms),
            late=fmean(a["late"] for a in arms),
            prepaid=fmean(a["prepaid"] for a in arms),
            cover=fmean(a["cover"] for a in arms),
            awards=dict(Counter("+".join(a["bundle"]) or "original" for a in arms)),
        )
    return out


def classification(records):
    out = []
    if not records:
        return out
    for wave in range(4):
        hits = Counter()
        counts = Counter()
        for r in records:
            k = r["actual"]
            counts[k] += 1
            hits[k] += int(r["estimates"][wave]["guess"] == k)
        out.append(
            dict(
                n=len(records),
                correct=sum(hits.values()),
                accuracy=sum(hits.values()) / len(records),
                brier=fmean(r["estimates"][wave]["brier"] for r in records),
                recall={k: [hits[k], counts[k]] for k in ISSUES},
            )
        )
    return out


def summary(rows):
    all_records = [s for row in rows for s in row["info"]]
    eligible = [s for s in all_records if len(s["issues"]) > 1]
    unique = [s for s in eligible if s["actual"]]
    return dict(
        n=len(rows),
        arms=describe_arms(rows),
        comparisons={k: paired(rows, k) for k in rows[0]["arms"] if k != "active"},
        suppliers=len(all_records),
        single=len(all_records) - len(eligible),
        ties=len(eligible) - len(unique),
        silent_first=sum(s["history"][0]["answer"] == "silent" for s in unique),
        ranking=classification(unique),
        three=classification([s for s in unique if len(s["issues"]) == 3]),
    )


def report(directory):
    groups = defaultdict(list)
    by_seed = {}
    ranking_by_seed = {}
    for seed, mode, n, folder in jobs(directory):
        with (folder / f"{mode}-{seed}.jsonl").open() as f:
            rows = [json.loads(line) for line in f]
        if len(rows) != n or any(row["seed"] != seed or row["index"] != i for i, row in enumerate(rows)):
            raise ValueError("Incomplete or mispaired study")
        groups[mode].extend(rows)
        if mode == "standard":
            by_seed[seed] = paired(rows)["net"]
            records = [s for row in rows for s in row["info"] if s["actual"]]
            ranking_by_seed[seed] = [v["accuracy"] for v in classification(records)]
    data = {k: summary(rows) for k, rows in groups.items()}
    main = data["standard"]
    main["seeds"] = by_seed
    main["ranking_seeds"] = ranking_by_seed
    main["ranking_gain_pp"] = [
        interval([100 * (acc[-1] - acc[j]) for acc in ranking_by_seed.values()], 2.364624) for j in range(3)
    ]
    assert len(SEEDS) == 8
    main["seed_interval"] = interval([x[0] for x in by_seed.values()], 2.364624)
    main["restricted_vs_slack"] = paired(groups["standard"], arm="restricted")
    main["vs_slack"] = {k: paired(groups["standard"], arm=k)["net"] for k in main["comparisons"] if k != "slack"}
    comp = main["comparisons"]
    slack = comp["slack"]
    gates = dict(
        economic=all(comp[k]["net"][1] > 0 for k in ("slack", "blind", "placebo"))
        and sum(x[0] > 0 for x in by_seed.values()) >= 7,
        multiple=comp["one"]["net"][1] > 0,
        adjusted=slack["adjusted"][1] > 0,
        exposure=all(slack[k + "_pp"][0] <= 1 for k in ("walk", "late", "prepaid")),
        stresses=all(g["comparisons"]["slack"]["net"][0] >= -1 for k, g in data.items() if k != "standard"),
    )
    replays = [r for r in groups["standard"] if "paths" in r]
    return dict(simulation=True, fee=FEE, stress_seed=3520, groups=data, gates=gates), replays


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    study, sample = report(parser.parse_args().directory)
    (ROOT / "core_v35.json").write_text(json.dumps(study, indent=2) + "\n")
    (ROOT / "core_v35_replay.json").write_text(json.dumps(sample, separators=(",", ":")) + "\n")
