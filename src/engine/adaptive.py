"""Experimental three-turn planner fitted only from public negotiation events."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite

from src.config.heuristics import V3_DEPTH, V3_PERCENT_SCALE
from src.engine.v3 import Action, State

# Index observed bids by remaining time, discount, then prior seller and buyer moves.
Key = tuple[int, ...]


def _keys(state: State, price: int, width: int) -> tuple[Key, ...]:
    ask = state.ask
    gap = round(V3_PERCENT_SCALE * (ask - price) / ask)
    base = (state.remaining, gap)
    if not state.history:
        return (base,)
    cut = (state.opening - ask) * V3_PERCENT_SCALE // (width * state.opening)
    previous = round(V3_PERCENT_SCALE * state.history[-1][0] / state.opening / width)
    return (*base, cut, previous), (*base, cut), base


@dataclass(frozen=True)
class Forecast:
    count: int
    accept: float
    walk: float
    # Probability and mean concession as a fraction of the buyer-seller gap.
    counters: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Plan:
    action: Action
    cost: float
    walk: float  # probability of a walk at any point along this policy
    forecast: Forecast | None


class Observations:
    """Sufficient statistics only. No identifiers, transcripts or hidden seller fields."""

    def __init__(self, *, width: int, bins: int):
        if type(width) is not int or type(bins) is not int or min(width, bins) < 1:
            raise ValueError("Bucket dimensions must be positive integers")
        self.width = width
        self.bins = bins
        self.counts: dict[Key, Counter] = defaultdict(Counter)
        self.cuts: dict[Key, dict[int, float]] = defaultdict(lambda: defaultdict(float))

    @staticmethod
    def validate(state: State, bid: int, outcome: str, reply: int | None = None) -> None:
        if state.turn + state.remaining != V3_DEPTH or type(bid) is not int or not 0 < bid < state.ask:
            raise ValueError("Expected a bid below the current ask on a three-round mandate")
        if bid > state.ceiling or (state.history and bid < state.history[-1][0]):
            raise ValueError("Bid conflicts with mandate or history")
        if outcome not in ("deal", "walk", "counter", "deadline"):
            raise ValueError("Unknown outcome")
        if (outcome == "deadline" and state.remaining != 1) or (reply is not None and outcome != "counter"):
            raise ValueError("Inconsistent terminal response")
        if outcome == "counter":
            if state.remaining == 1 or type(reply) is not int or not bid < reply <= state.ask:
                raise ValueError("Invalid counteroffer")

    def add(self, state: State, bid: int, outcome: str, reply: int | None = None) -> None:
        self.validate(state, bid, outcome, reply)
        if reply is not None:
            cut = (state.ask - reply) / (state.ask - bid)
            bucket = min(self.bins - 1, int(cut * self.bins))
        for key in _keys(state, bid, self.width):
            counts = self.counts[key]
            counts["total"] += 1
            counts[outcome] += 1
            if outcome == "counter":
                counts[bucket] += 1
                self.cuts[key][bucket] += cut

    def fit(self, *, minimum: int, walk_cost: float) -> Planner:
        """Freeze a snapshot. Unsupported actions stay unavailable."""
        if type(minimum) is not int or minimum < 1 or not isfinite(walk_cost) or walk_cost < 0:
            raise ValueError("Invalid support or risk setting")
        table = {}
        for key, counts in self.counts.items():
            n = counts["total"]
            if n < minimum:
                continue
            counters = tuple((counts[b] / n, self.cuts[key][b] / counts[b]) for b in range(self.bins) if counts[b])
            table[key] = Forecast(n, counts["deal"] / n, counts["walk"] / n, counters)
        return Planner(table, self.width, walk_cost)


class Planner:
    """Expected purchase cost plus a penalty for losing the negotiating supplier."""

    def __init__(self, table: dict[Key, Forecast], width: int, walk_cost: float):
        self._table = table
        self._width = width
        self._walk_cost = walk_cost  # share of the opening price

    def predict(self, state: State, bid: int) -> Forecast | None:
        for key in _keys(state, bid, self._width):
            if key in self._table:
                return self._table[key]
        return None

    def rank(self, state: State) -> list[Plan]:
        if state.remaining + state.turn != V3_DEPTH:
            raise ValueError("Planner trained for three rounds")
        plans = []
        for action in state.actions():
            if action.kind != "bid":
                plans.append(Plan(action, action.price, 0, None))
                continue
            bid = action.price
            forecast = self.predict(state, bid)
            if forecast is None:
                continue
            walk = forecast.walk
            cost = forecast.accept * bid
            failed = 1 - forecast.accept if state.remaining == 1 else walk
            cost += failed * state.cover[state.turn + 1]
            for mass, cut in forecast.counters:
                reply = max(bid + 1, state.ask - round((state.ask - bid) * cut))
                best = self.rank(state.after(bid, reply))[0]
                cost += mass * best.cost
                walk += mass * best.walk
            plans.append(Plan(action, cost, walk, forecast))
        return sorted(plans, key=lambda p: (p.cost + state.opening * self._walk_cost * p.walk, p.walk))

    def __call__(self, state: State) -> Action:
        return self.rank(state)[0].action
