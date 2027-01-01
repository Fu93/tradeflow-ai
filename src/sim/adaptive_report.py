"""Reproduce paired tests of the empirical three-turn planner. No live calls."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import replace
from functools import lru_cache
from pathlib import Path
from statistics import fmean, stdev
from collections.abc import Sequence

from src.engine.adaptive import Planner
from src.engine.v3 import decide
from src.sim.adaptive import MINIMUM, TRAIN_CASES, TRAIN_SEED, adaptive_policy, profile, train, tuned_schedules
from src.sim.arena import BASELINES, Policy, play, scenario
from src.sim.arena_report import replay


def paired(sample: Sequence[float]) -> dict:
    mean = fmean(sample)
    radius = 1.96 * stdev(sample) / len(sample) ** 0.5
    return {"mean": round(mean, 5), "ci95": [round(mean - radius, 5), round(mean + radius, 5)]}


def summarize(rows: list[tuple[int, str]], reference: list[tuple[int, str]], styles: list[str]) -> dict:
    differences = [x - y for (x, _), (y, _) in zip(rows, reference, strict=True)]
    walks = [int(x == "walk") - int(y == "walk") for (_, x), (_, y) in zip(rows, reference, strict=True)]
    counts = Counter(outcome for _, outcome in rows)
    return {
        "mean_cents": round(fmean(cost for cost, _ in rows), 5),
        "deals": counts["deal"] + counts["accept"],
        "walks": counts["walk"],
        "deadline": counts["deadline"],
        "backup": counts["cover"],
        "adaptive_saves_cents": paired(differences),
        "adaptive_walks_avoided_pp": paired([w * 100 for w in walks]),
        "adaptive_wins_ties_losses": [
            sum(d > 0 for d in differences),
            differences.count(0),
            sum(d < 0 for d in differences),
        ],
        "adaptive_saves_by_style": {
            s: paired([d for d, label in zip(differences, styles, strict=True) if label == s])
            for s, n in sorted(Counter(styles).items())
            if n >= 2
        },
    }


def evaluate(model: Planner, seed: int, cases: int, *, regime: str = "standard", traces: tuple[Path, ...] = ()) -> dict:
    if cases < 2 or seed in {TRAIN_SEED, 3102}:
        raise ValueError("Use an independent evaluation split of at least two cases")
    if regime not in {"standard", "impatient", "patient"} or (traces and regime != "standard"):
        raise ValueError("Unsupported regime or incompatible log")
    policies: dict[str, Policy] = {
        "adaptive": lru_cache(maxsize=4096)(model),
        "v3": lru_cache(maxsize=4096)(decide),
        **BASELINES,
    }
    logs = {}
    for path in traces:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        if len(rows) < cases:
            raise ValueError("Truncated log")
        name = rows[0]["model"]
        if name in logs or any(
            (r["index"], r["seed"], r["model"], r["mode"]) != (i, seed, name, "price")
            for i, r in enumerate(rows[:cases])
        ):
            raise ValueError("Mismatched model, prompt or seed")
        logs[name] = rows
    scores: dict[str, list[tuple[int, str]]] = {k: [] for k in (*policies, *logs)}
    styles = []
    for i in range(cases):
        state, seller = scenario(seed, i)
        if regime == "impatient":
            seller = replace(seller, patience=seller.patience / 2, flexibility=seller.flexibility / 2)
        elif regime == "patient":
            seller = replace(seller, patience=(1 + seller.patience) / 2, holdout=seller.holdout / 2)
        styles.append(seller.style)
        for key, policy in policies.items():
            result = play(state, seller, policy)
            scores[key].append((result["cost"], result["outcome"]))
        for name, records in logs.items():
            result = replay(state, seller, records[i])
            scores[name].append((result["cost"], result["outcome"]))
    return dict(
        seed=seed,
        cases=cases,
        regime=regime,
        styles=dict(Counter(styles)),
        policies={key: summarize(values, scores["adaptive"], styles) for key, values in scores.items()},
    )


def validation() -> dict:
    """All settings tried on development cases, including zero risk penalty."""
    model = train()
    examples = [scenario(3102, i) for i in range(1000)]
    rows = []
    for weight in (0, 0.025, 0.05, 0.075, 0.10, 0.15):
        policy = model.fit(minimum=MINIMUM, walk_cost=weight)
        runs = [play(state, supplier, policy) for state, supplier in examples]
        rows.append(
            dict(
                weight=weight,
                mean_cents=fmean(x["cost"] for x in runs),
                walks=sum(x["outcome"] == "walk" for x in runs),
            )
        )
    return dict(seed=3102, cases=len(examples), settings=rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["holdout", "stress", "calibration", "ladder", "llm", "validation"])
    args = parser.parse_args()
    result: dict
    if args.mode == "validation":
        result = validation()
    elif args.mode == "calibration":
        result = profile(3103, 10000)
    elif args.mode == "ladder":
        result = {
            "seed": TRAIN_SEED,
            "cases": TRAIN_CASES,
            "cost_walk_schedule": tuned_schedules(TRAIN_SEED, TRAIN_CASES),
        }
    elif args.mode == "stress":
        policy = adaptive_policy()
        result = {k: evaluate(policy, 3105, 2000, regime=k) for k in ("impatient", "patient")}
    elif args.mode == "llm":
        results = Path(__file__).resolve().parents[2] / "results"
        result = evaluate(
            adaptive_policy(), 2027, 40, traces=(results / "core_v3_price.jsonl", results / "core_v31_7b.jsonl")
        )
    else:
        result = evaluate(adaptive_policy(), 3104, 10000)
    print(json.dumps({"simulation": True, **result}, indent=2))


if __name__ == "__main__":
    main()
