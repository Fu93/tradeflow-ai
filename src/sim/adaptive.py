"""Offline training and independent paired evaluation for the empirical planner."""

from __future__ import annotations

from collections.abc import Iterable
from random import Random

from src.engine.adaptive import Observations, Planner
from src.engine.v3 import State, predict_bid
from src.sim.arena import fixed, scenario

Record = tuple[State, int, str, int | None]
TRAIN_SEED = 3101
TRAIN_CASES = 100_000
MINIMUM = 30
WALK_COST = 0.075


def explore(seed: int, cases: int) -> Iterable[Record]:
    """One randomized trajectory per training seller. Yield only observable responses."""
    rng = Random(f"explore/{seed}")
    for index in range(cases):
        state, seller = scenario(seed, index)
        while True:
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            bid = rng.choice(bids)
            outcome, price = seller.reply(state, bid)
            yield state, bid, outcome, price if outcome == "counter" else None
            if outcome != "counter":
                break
            state = state.after(bid, price)


def train(seed: int = TRAIN_SEED, cases: int = TRAIN_CASES) -> Observations:
    observations = Observations(width=3, bins=4)
    for record in explore(seed, cases):
        observations.add(*record)
    return observations


def tuned_schedules(seed: int, cases: int) -> list[tuple[float, float, tuple[int, ...]]]:
    """Score all 84 schedules, sharing each common prefix and stopping at terminal states."""
    from itertools import combinations_with_replacement

    percentages = (75, 80, 85, 90, 95, 98, 100)
    policies = {p: fixed(p) for p in percentages}
    scores = {s: [0, 0] for s in combinations_with_replacement(percentages, 3)}

    def visit(state, seller, prefix):
        for p in percentages:
            if prefix and p < prefix[-1]:
                continue
            key = prefix + (p,)
            action = policies[p](state)
            outcome, cost = action.kind, action.price
            if outcome == "bid":
                outcome, cost = seller.reply(state, action.price)
            if outcome == "counter":
                visit(state.after(action.price, cost), seller, key)
            else:
                for tail in continuations[key]:
                    record = scores[key + tail]
                    record[0] += cost
                    record[1] += int(outcome == "walk")

    continuations: dict[tuple[int, ...], list[tuple[int, ...]]] = {s[:i]: [] for s in scores for i in (1, 2, 3)}
    for s in scores:
        for i in (1, 2, 3):
            continuations[s[:i]].append(s[i:])
    for i in range(cases):
        visit(*scenario(seed, i), ())
    return sorted((cost / cases, walks / cases, s) for s, (cost, walks) in scores.items())


def adaptive_policy() -> Planner:
    return train().fit(minimum=MINIMUM, walk_cost=WALK_COST)


def profile(seed: int, cases: int) -> dict:
    """Measure current bid predictions on independent, exploratory trajectories."""
    if seed == TRAIN_SEED:
        raise ValueError("Training cases cannot be used for evaluation")
    return calibration(adaptive_policy(), explore(seed, cases))


def calibration(model: Planner, events: Iterable[Record]) -> dict:
    """Paired Brier scores. Explicitly count unsupported bid contexts."""
    from statistics import fmean

    pairs = []
    total = 0
    for state, bid, outcome, _ in events:
        total += 1
        prediction = model.predict(state, bid)
        if prediction is not None:
            pairs.append((outcome, (prediction.accept, prediction.walk), predict_bid(state, bid)))
    result: dict = {"observations": total, "comparable": len(pairs)}
    if not pairs:
        return result
    for index, (attr, label) in enumerate((("accept", "deal"), ("walk", "walk"))):
        scores = {"observed": fmean(y == label for y, _, _ in pairs)}
        for i, key in ((1, "adaptive"), (2, "original")):
            values = [(a if i == 1 else b)[index] for _, a, b in pairs]
            scores[key + "_prediction"] = fmean(values)
            scores[key + "_brier"] = fmean((v - (row[0] == label)) ** 2 for v, row in zip(values, pairs, strict=True))
        result[attr] = {k: round(v, 6) for k, v in scores.items()}
    return result
