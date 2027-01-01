"""Core v3. Public buyer information only. All prices are integer minor units per item."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Literal

from src.config.heuristics import (
    V3_BID_PERCENT,
    V3_PERCENT_SCALE,
    V3_DEPTH,
    V3_FLOORS,
    V3_HOLDOUT,
    V3_GAP_SCALE,
    V3_WALK,
    V3_NOISE,
    V3_CUTS,
)


@dataclass(frozen=True)
class Action:
    kind: Literal["cover", "accept", "bid"]
    price: int


@dataclass(frozen=True)
class State:
    """cover[t] is the executable alternative now, cover[t+1] after a failed bid."""

    opening: int
    ceiling: int
    cover: tuple[int, ...]
    history: tuple[tuple[int, int], ...] = ()  # our rejected bid, seller's new ask

    declines: tuple[int, ...] = ()  # zero-based positions, held asks are not counters

    def __post_init__(self) -> None:
        if not isinstance(self.cover, tuple) or not isinstance(self.history, tuple):
            raise ValueError("Use immutable tuples for cover and history")
        if len(self.cover) < len(self.history) + 1 or len(self.cover) < 2:
            raise ValueError("Need a current and a terminal fallback")
        if any(type(p) is not int or p <= 0 for p in (self.opening, self.ceiling, *self.cover)):
            raise ValueError("Use positive integer prices")
        if max(self.cover) > self.ceiling:
            raise ValueError("Fallback exceeds mandate")
        if (
            not isinstance(self.declines, tuple)
            or any(type(i) is not int or not 0 <= i < len(self.history) for i in self.declines)
            or tuple(sorted(set(self.declines))) != self.declines
        ):
            raise ValueError("Invalid refusal history")
        previous, ask = 0, self.opening
        for i, pair in enumerate(self.history):
            if not isinstance(pair, tuple) or len(pair) != 2:
                raise ValueError("Expected a bid and reply pair")
            bid, reply = pair
            if (
                type(bid) is not int
                or type(reply) is not int
                or not previous <= bid < reply <= ask
                or (i in self.declines and reply != ask)
                or (i - 1 in self.declines and bid <= previous)
                or bid <= 0
                or bid > self.ceiling
            ):
                raise ValueError("Invalid bid or seller counter")
            previous, ask = bid, reply

    @property
    def ask(self) -> int:
        return self.history[-1][1] if self.history else self.opening

    @property
    def turn(self) -> int:
        return len(self.history)

    @property
    def remaining(self) -> int:
        return len(self.cover) - self.turn - 1

    def after(self, bid: int, reply: int) -> State:
        return replace(self, history=self.history + ((bid, reply),))

    def declined(self, bid: int) -> State:
        return replace(self, history=self.history + ((bid, self.ask),), declines=self.declines + (self.turn,))

    def actions(self) -> tuple[Action, ...]:
        choices = [Action("cover", self.cover[self.turn])]
        if self.ask <= self.ceiling:
            choices.append(Action("accept", self.ask))
        if not self.remaining:
            return tuple(choices)
        minimum = self.history[-1][0] if self.history else 1
        minimum += int(self.turn - 1 in self.declines)
        prices = {self.ask * pct // V3_PERCENT_SCALE for pct in V3_BID_PERCENT}
        prices.add(min(self.ceiling, self.ask))
        if self.history and self.turn - 1 not in self.declines:
            prices.add(minimum)
        choices.extend(Action("bid", p) for p in sorted(prices) if minimum <= p < self.ask and p <= self.ceiling)
        return tuple(choices)


@dataclass(frozen=True)
class Estimate:
    action: Action
    cost: float  # expected final price, including cover after a failed negotiation
    accept: float
    walk: float


@dataclass(frozen=True)
class Hypothesis:
    floor: float
    hold: float
    weight: float


Range = tuple[Hypothesis, ...]


def _cuts(ask: int, bid: int) -> tuple[int, int]:
    small, large = V3_CUTS
    gap = ask - bid
    return max(bid + 1, ask - round(gap * small)), max(bid + 1, ask - round(gap * large))


def _branches(ask: int, bid: int, belief: Range) -> tuple[float, float, Range, Range]:
    """Joint mass for agreement, breakdown and two sizes of seller concession."""
    accept = walk = 0.0
    modest, large = [], []
    pressure = min(1, (ask - bid) / (ask * V3_GAP_SCALE))
    for h in belief:
        # Strategic refusal leaves positive likelihood even above a seller's floor.
        yes = h.weight * (1 - h.hold) if bid >= h.floor else 0
        exit_mass = (h.weight - yes) * V3_WALK * pressure * (1 + h.hold) / 2
        continuing = h.weight - yes - exit_mass
        slack = min(1, max(0, (ask - h.floor) / (ask - bid)))
        p_large = V3_NOISE + (1 - 2 * V3_NOISE) * slack * (1 - h.hold)
        modest.append(Hypothesis(h.floor, h.hold, continuing * (1 - p_large)))
        large.append(Hypothesis(h.floor, h.hold, continuing * p_large))
        accept += yes
        walk += exit_mass
    return accept, walk, tuple(modest), tuple(large)


def _normalise(branch: Range, reply: int) -> Range:
    total = sum(h.weight for h in branch)
    # A lower counter reveals a feasible price, including below the prior grid.
    return tuple(Hypothesis(min(h.floor, reply), h.hold, h.weight / total) for h in branch)


def posterior(state: State) -> Range:
    """Replay observable evidence only. A rejection alone never rules out a low floor."""
    weight = 1 / (len(V3_FLOORS) * len(V3_HOLDOUT))
    belief = tuple(Hypothesis(state.opening * f, h, weight) for f in V3_FLOORS for h in V3_HOLDOUT)
    ask = state.opening
    for bid, reply in state.history:
        _, _, modest, large = _branches(ask, bid, belief)
        high, low = _cuts(ask, bid)
        branch = large if reply - low < high - reply else modest
        if high == low:
            branch = _merge(modest, large)
        belief = _normalise(branch, reply)
        ask = reply
    return belief


def _merge(left: Range, right: Range) -> Range:
    return tuple(Hypothesis(a.floor, a.hold, a.weight + b.weight) for a, b in zip(left, right, strict=True))


def _search(state: State, belief: Range, depth: int, max_walk: float) -> tuple[Estimate, ...]:
    fallback = state.cover[min(state.turn + 1, len(state.cover) - 1)]
    estimates = []
    for action in state.actions():
        if action.kind != "bid":
            estimates.append(Estimate(action, action.price, float(action.kind == "accept"), 0))
            continue
        bid = action.price
        yes, walk, modest, large = _branches(state.ask, bid, belief)
        if walk > max_walk:
            continue
        cost = yes * bid + walk * fallback
        if state.remaining == 1:
            cost += (1 - yes - walk) * fallback
        else:
            high, low = _cuts(state.ask, bid)
            branches = ((high, modest), (low, large)) if high != low else ((high, _merge(modest, large)),)
            for reply, branch in branches:
                # At a truncated horizon take the best immediately executable price.
                future = float(min(fallback, reply))
                if depth > 1:
                    child = state.after(bid, reply)
                    future = _search(child, _normalise(branch, reply), depth - 1, max_walk)[0].cost
                cost += sum(h.weight for h in branch) * future
        estimates.append(Estimate(action, cost, yes, walk))
    return tuple(sorted(estimates, key=lambda e: (e.cost, e.walk)))


def rank(state: State, *, depth: int = V3_DEPTH, max_walk: float = 1) -> tuple[Estimate, ...]:
    """Cheapest expected cost first, subject to a per-bid predicted walk limit."""
    if type(depth) is not int or not 1 <= depth <= V3_DEPTH or not 0 <= max_walk <= 1:
        raise ValueError("Invalid search depth or risk limit")
    return _search(state, posterior(state), min(depth, state.remaining), max_walk)


def decide(state: State) -> Action:
    return rank(state)[0].action


def predict_bid(state: State, bid: int) -> tuple[float, float]:
    """Score a historical bid, even between grid points. Return immediate agreement and exit."""
    if type(bid) is not int or not 0 < bid < state.ask or bid > state.ceiling:
        raise ValueError("Bid outside mandate")
    if state.history and bid < state.history[-1][0]:
        raise ValueError("Decreasing buyer bid")
    yes, walk, _, _ = _branches(state.ask, bid, posterior(state))
    return yes, walk
