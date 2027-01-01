"""Paired one-order evaluations, bid-schedule selection and type identification probe."""

from __future__ import annotations

import argparse
import json
from collections import Counter
from itertools import combinations_with_replacement
from random import Random
from statistics import fmean

from src.engine.market import RangeModel
from src.sim.adaptive_report import paired
from src.sim.arena import scenario
from src.sim.market import EXIT_COST, SCHEDULE, Result, buyers, cheapest, fit, ladder, play, world


def select(cases: int = 2000) -> list:
    training = [world(3201, i) for i in range(cases)]
    rows = []
    for schedule in combinations_with_replacement((75, 80, 85, 90, 95, 98, 100), 3):
        policy = ladder(schedule)
        results = [play(w, policy) for w in training]
        rows.append((fmean(r.cost for r in results), fmean(r.walks for r in results), schedule))
    return sorted(rows)


def summarize(rows: list[Result], reference: list[Result], types: list[str], name: str = "joint") -> dict:
    differences = [r.cost - j.cost for r, j in zip(rows, reference, strict=True)]
    exits = [100 * (int(r.walks > 0) - int(j.walks > 0)) for r, j in zip(rows, reference, strict=True)]
    return dict(
        mean_cents=fmean(r.cost for r in rows),
        mean_score=fmean(r.score for r in rows),
        any_walk=sum(r.walks > 0 for r in rows),
        walks=sum(r.walks for r in rows),
        emergency=sum(r.winner is None for r in rows),
        multiple_contacts=sum(len({m.seller for m, _, _ in r.trace if m.bid}) > 1 for r in rows),
        savings_by_cheapest_style={
            s: paired([d for d, t in zip(differences, types, strict=True) if t == s])
            for s, n in sorted(Counter(types).items())
            if n > 1
        },
    ) | {
        f"{name}_saves_cents": paired(differences),
        f"{name}_avoids_exits_pp": paired(exits),
        f"{name}_score_improvement": paired([r.score - j.score for r, j in zip(rows, reference, strict=True)]),
        f"{name}_wins_ties_losses": [
            sum(d > 0 for d in differences),
            differences.count(0),
            sum(d < 0 for d in differences),
        ],
    }


def evaluate(model: RangeModel, schedule: tuple[int, ...], regime: str, cases: int) -> dict:
    seed = 3202 if regime == "standard" else 3203
    strategies = buyers(model, schedule)
    scores: dict[str, list[Result]] = {name: [] for name in strategies}
    types = []
    for index in range(cases):
        case = world(seed, index, regime)
        types.append(case.vendors[cheapest(case.initial).seller].supplier.style)
        for name, policy in strategies.items():
            scores[name].append(play(case, policy))
    return dict(
        seed=seed,
        cases=cases,
        regime=regime,
        schedule=schedule,
        exit_penalty=EXIT_COST,
        policies={k: summarize(rs, scores["joint"], types) for k, rs in scores.items()},
    )


def identify(model: RangeModel, cases: int = 10000) -> dict:
    """First counter only. Report conditional accuracy, base rates and probabilistic error."""
    rng = Random("recognition/3206")
    labels = list(model.types)
    confusion: dict[str, Counter] = {s: Counter() for s in labels}
    brier = []
    for i in range(cases):
        state, seller = scenario(3206, i)
        bid = rng.choice([a.price for a in state.actions() if a.kind == "bid"])
        outcome, reply = seller.reply(state, bid)
        if outcome != "counter":
            continue
        probs = model.posterior(state.after(bid, reply))
        confusion[seller.style][labels[probs.index(max(probs))]] += 1
        brier.append(sum((p - (s == seller.style)) ** 2 for p, s in zip(probs, labels, strict=True)))
    return dict(
        seed=3206,
        cases=cases,
        first_counters=len(brier),
        confusion=confusion,
        accuracy=sum(confusion[s][s] for s in labels) / len(brier),
        majority_share=max(sum(c.values()) for c in confusion.values()) / len(brier),
        brier=fmean(brier),
        uniform_brier=1 - 1 / len(labels),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("select", "identify", "standard", "short", "shared", "midpoint"))
    args = parser.parse_args()
    if args.mode == "select":
        data = dict(seed=3201, cases=2000, cost_walk_schedule=select())
    elif args.mode == "identify":
        data = identify(fit())
    else:
        data = evaluate(fit(), SCHEDULE, args.mode, 4000 if args.mode == "standard" else 1000)
    print(json.dumps({"simulation": True, **data}, indent=2))


if __name__ == "__main__":
    main()
