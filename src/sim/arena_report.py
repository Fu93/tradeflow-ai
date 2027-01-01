"""Compare policies on identical synthetic suppliers. Validate every logged LLM turn on replay."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from statistics import fmean, stdev

from src.engine.v3 import Action, State, decide, rank
from src.sim.arena import BASELINES, Policy, Supplier, play, scenario


def replay(state: State, seller: Supplier, row: dict) -> dict:
    if tuple(row["cover"]) != state.cover:
        raise ValueError("Backup schedule changed")
    trace = row["trace"]

    def logged(s: State) -> Action:
        if s.turn >= len(trace):
            raise ValueError("Logged episode ended early")
        turn = trace[s.turn]
        return Action(turn["action"], turn["price"])

    result = play(state, seller, logged)
    for step, original in zip(result["trace"], trace, strict=True):
        step["ns"] = original["ns"]
        if step != original:
            raise ValueError("Logged transition does not match simulation")
    if any(result[key] != row[key] for key in ("cost", "outcome", "saved")):
        raise ValueError("Logged score does not match simulation")
    return result


def _summary(rows: list[dict], v3: list[dict], styles: list[str]) -> dict:
    diff = [other["cost"] - ours["cost"] for other, ours in zip(rows, v3, strict=True)]
    delta = fmean(diff)
    margin = 1.96 * stdev(diff) / len(diff) ** 0.5
    outcomes = Counter(r["outcome"] for r in rows)
    return dict(
        mean_cost=round(fmean(r["cost"] for r in rows), 3),
        mean_savings=round(fmean(r["saved"] for r in rows), 3),
        deals=outcomes["deal"] + outcomes["accept"],
        walks=outcomes["walk"],
        expired=outcomes["deadline"],
        covers=outcomes["cover"],
        rounds=round(fmean(len(r["trace"]) for r in rows), 3),
        first_moves=dict(
            sorted(
                Counter(
                    f"{r['trace'][0]['action']} {r['trace'][0]['price']}"
                    if r["trace"][0]["action"] == "bid"
                    else r["trace"][0]["action"]
                    for r in rows
                ).items()
            )
        ),
        v3_advantage=round(delta, 3),
        ci95=[round(delta - margin, 3), round(delta + margin, 3)],
        v3_wins_ties_losses=[sum(d > 0 for d in diff), diff.count(0), sum(d < 0 for d in diff)],
        v3_advantage_by_style={
            style: round(fmean(d for d, label in zip(diff, styles, strict=True) if label == style), 3)
            for style in sorted(set(styles))
        },
    )


def benchmark(seed: int, cases: int, logs: tuple[Path, ...] = ()) -> dict:
    if cases < 2:
        raise ValueError("At least two cases are required for a paired interval")
    policies: dict[str, Policy] = {
        **BASELINES,
        "depth_1": lambda s: rank(s, depth=1)[0].action,
        "walk_cap_15": lambda s: rank(s, max_walk=0.15)[0].action,
        "v3": decide,
    }
    recordings = {}
    for path in logs:
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        if len(rows) != cases:
            raise ValueError(f"Expected exactly {cases} episodes in {path}")
        model, mode = rows[0]["model"], rows[0]["mode"]
        label = f"{model}/{mode}"
        if label in recordings or any(
            (r["index"], r["seed"], r["model"], r["mode"]) != (i, seed, model, mode) for i, r in enumerate(rows)
        ):
            raise ValueError("Duplicate log or mismatched episode metadata")
        recordings[label] = rows
    scores: dict[str, list[dict]] = {name: [] for name in (*policies, *recordings)}
    styles = []
    for i in range(cases):
        state, seller = scenario(seed, i)
        styles.append(seller.style)
        for name, policy in policies.items():
            scores[name].append(play(state, seller, policy))
        for name, rows in recordings.items():
            scores[name].append(replay(state, seller, rows[i]))
    return dict(
        simulation=True,
        seed=seed,
        cases=cases,
        unit="cents/item",
        styles=dict(Counter(styles)),
        policies={name: _summary(rows, scores["v3"], styles) for name, rows in scores.items()},
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--cases", type=int, default=100)
    parser.add_argument("--replay", type=Path, action="append", default=[])
    args = parser.parse_args()
    print(json.dumps(benchmark(args.seed, args.cases, tuple(args.replay)), indent=2))


if __name__ == "__main__":
    main()
