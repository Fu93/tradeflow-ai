"""Paired procurement simulations. Hidden supplier behaviour is independent of the planner."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from random import Random
from time import perf_counter_ns

from src.engine.v3 import Action, State

Policy = Callable[[State], Action]


@dataclass(frozen=True)
class Supplier:
    style: str
    floor: int
    patience: float
    holdout: float
    flexibility: float
    draws: tuple[tuple[float, float, float], ...]

    def reply(self, state: State, price: int) -> tuple[str, int]:
        """Common random draws indexed by round, even if policies take different branches."""
        accept, walk, cut = self.draws[state.turn]
        gap = 1 - price / state.ask
        hold = self.holdout * (state.remaining - 1) / state.remaining
        if price >= self.floor and accept >= hold:
            return "deal", price
        if walk < (gap + max(0, self.floor - price) / state.ask) * (1 - self.patience) * 2:
            return "walk", state.cover[state.turn + 1]
        if state.remaining == 1:
            return "deadline", state.cover[-1]
        discount = round((state.ask - self.floor) * self.flexibility * (0.5 + cut))
        return "counter", max(price + 1, self.floor, state.ask - discount)


def scenario(seed: int, index: int) -> tuple[State, Supplier]:
    rng = Random(f"arena-v3/{seed}/{index}")
    # Synthetic inventory, balanced, firm and strategic sellers. Independent of v3 priors.
    style, low, high, patience, holdout, flexibility = rng.choice(
        (
            ("inventory", 0.66, 0.83, 0.90, 0.08, 0.62),
            ("balanced", 0.75, 0.92, 0.70, 0.22, 0.38),
            ("firm", 0.88, 0.99, 0.30, 0.28, 0.16),
            ("strategic", 0.70, 0.91, 0.55, 0.88, 0.24),
        )
    )
    opening = 1000
    rival = rng.randint(890, 1080)
    emergency = rng.randint(max(1050, rival), 1200)
    expiry = rng.randint(1, 4)
    cover = tuple(rival if t < expiry else emergency for t in range(4))
    state = State(opening, 1200, cover)
    draws = tuple((rng.random(), rng.random(), rng.random()) for _ in range(state.remaining))
    seller = Supplier(style, round(opening * rng.uniform(low, high)), patience, holdout, flexibility, draws)
    return state, seller


def fixed(*schedule: int) -> Policy:
    """Percent of latest ask. Choose nearest legal bid, or take a cheaper sure alternative."""
    if not schedule or any(not 0 < p <= 100 for p in schedule):
        raise ValueError("Expected at least one bid percentage in (0, 100]")

    def policy(state: State) -> Action:
        pct = schedule[min(state.turn, len(schedule) - 1)]
        actions = state.actions()
        sure = min((a for a in actions if a.kind != "bid"), key=lambda a: a.price)
        if pct == 100:
            return sure
        bid = min(
            (a for a in actions if a.kind == "bid"), key=lambda a: abs(a.price * 100 - state.ask * pct), default=sure
        )
        return bid if bid.price < sure.price else sure

    return policy


BASELINES = {
    "best_now": fixed(100),
    "fixed_15": fixed(85),
    "fixed_10": fixed(90),
    "fixed_5": fixed(95),
    "ladder": fixed(80, 90, 95),
    "trained_ladder": fixed(80, 95, 100),  # frozen output of train_ladder() on seed 701
}


def play(initial: State, supplier: Supplier, policy: Policy) -> dict:
    state = initial
    trace = []
    while True:
        start = perf_counter_ns()
        action = policy(state)
        elapsed = perf_counter_ns() - start
        if action not in state.actions() or type(action.price) is not int:
            raise ValueError(f"Illegal action {action}")
        outcome, price = supplier.reply(state, action.price) if action.kind == "bid" else (action.kind, action.price)
        trace.append(
            dict(ask=state.ask, action=action.kind, price=action.price, outcome=outcome, result=price, ns=elapsed)
        )
        if outcome != "counter":
            return dict(
                cost=price, outcome=outcome, saved=min(initial.ask, initial.cover[initial.turn]) - price, trace=trace
            )
        state = state.after(action.price, price)


def train_ladder(seed: int = 701, cases: int = 1000) -> tuple[int, ...]:
    """Select a strong fixed comparator on a separate synthetic training split."""
    from itertools import combinations_with_replacement

    training = [scenario(seed, i) for i in range(cases)]

    def score(schedule: tuple[int, ...]) -> int:
        policy = fixed(*schedule)
        return sum(play(state, seller, policy)["cost"] for state, seller in training)

    return min(combinations_with_replacement((75, 80, 85, 90, 95, 98, 100), 3), key=score)
