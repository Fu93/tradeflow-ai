"""One indivisible purchase, concurrent standing quotes and sequential binding bids."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from math import isfinite

from src.config.heuristics import MARKET_CACHE_SIZE, ONE_HALF, V3_DEPTH
from src.engine.adaptive import Forecast, Planner
from src.engine.v3 import State


@dataclass(frozen=True)
class Quote:
    seller: str
    through: int  # inclusive, zero-based global time slot
    local: State


@dataclass(frozen=True)
class Move:
    seller: str | None  # None means emergency cover
    price: int
    bid: bool = False


@dataclass(frozen=True)
class Market:
    clock: int
    quotes: tuple[Quote, ...]
    ceiling: int
    emergency: int

    def __post_init__(self) -> None:
        if type(self.clock) is not int or not 0 <= self.clock <= V3_DEPTH:
            raise ValueError("Invalid market clock")
        if type(self.ceiling) is not int or type(self.emergency) is not int or not 0 < self.emergency <= self.ceiling:
            raise ValueError("Invalid emergency cover")
        if not isinstance(self.quotes, tuple) or len({q.seller for q in self.quotes}) != len(self.quotes):
            raise ValueError("Expected unique suppliers")
        if sum(q.local.turn for q in self.quotes) > self.clock:
            raise ValueError("Impossible public history")
        for q in self.quotes:
            if not isinstance(q.seller, str) or not q.seller or type(q.through) is not int or q.through < self.clock:
                raise ValueError("Invalid or expired supplier")
            if q.local.ceiling != self.ceiling or q.local.remaining + q.local.turn != V3_DEPTH:
                raise ValueError("Inconsistent supplier mandate")

    def buy(self) -> Move:
        return min(
            (Move(q.seller, q.local.ask) for q in self.quotes if q.local.ask <= self.emergency),
            key=lambda m: (m.price, m.seller),
            default=Move(None, self.emergency),
        )

    def check(self, move: Move) -> Quote | None:
        if type(move.price) is not int or type(move.bid) is not bool:
            raise ValueError("Invalid order")
        if move.seller is None:
            if move != Move(None, self.emergency):
                raise ValueError("Invalid emergency action")
            return None
        for q in self.quotes:
            if q.seller == move.seller:
                if not move.bid and move.price == q.local.ask <= self.ceiling:
                    return q
                if (
                    move.bid
                    and self.clock < V3_DEPTH
                    and any(a.kind == "bid" and a.price == move.price for a in q.local.actions())
                ):
                    return q
        raise ValueError("Illegal bid, expired quote or unknown supplier")

    def advance(self, move: Move, reply: int | None) -> Market:
        """Advance after a counter or loss of a thread. Any agreement ends play instead."""
        q = self.check(move)
        if not move.bid or q is None:
            raise ValueError("Cannot continue a completed purchase")
        live = [other for other in self.quotes if other != q and other.through > self.clock]
        if reply is not None:
            updated = q.local.after(move.price, reply)
            if q.through > self.clock:
                live.append(Quote(q.seller, q.through, updated))
        return Market(self.clock + 1, tuple(sorted(live, key=lambda item: item.seller)), self.ceiling, self.emergency)


class RangeModel:
    """Likelihood of a counter in each concession bin, conditional on a public bid."""

    def __init__(self, pooled: Planner, types: dict[str, Planner], bins: int):
        if not types or type(bins) is not int or bins < 1:
            raise ValueError("Missing response models")
        self.pooled = pooled
        self.types = dict(types)
        self.bins = bins

    def bucket(self, cut: float) -> int:
        return min(self.bins - 1, int(cut * self.bins))

    def prior(self) -> tuple[float, ...]:
        return (1 / len(self.types),) * len(self.types)

    def posterior(self, state: State, midpoint_band: float | None = None) -> tuple[float, ...]:
        weights = self.prior()
        before = State(state.opening, state.ceiling, state.cover)
        for bid, reply in state.history:
            gap = before.ask - bid
            distance = abs(2 * reply - before.ask - bid)
            if midpoint_band is not None and distance <= max(1, 2 * midpoint_band * gap):
                # A routine split is ambiguous evidence of type. It still changes the live ask.
                before = before.after(bid, reply)
                continue
            bucket = self.bucket((before.ask - reply) / gap)
            pooled = self.pooled.predict(before, bid)
            if pooled is not None:
                likelihoods = []
                for model in self.types.values():
                    f = model.predict(before, bid) or pooled
                    mass = sum(p for p, cut in f.counters if self.bucket(cut) == bucket)
                    # One count for each counter bin and each terminal result (deal, walk).
                    likelihoods.append((1 + f.count * mass) / (f.count + self.bins + 2))
                raw = [p * likelihood for p, likelihood in zip(weights, likelihoods, strict=True)]
                weights = tuple(p / sum(raw) for p in raw)
            before = before.after(bid, reply)
        return weights

    def mix(self, state: State, bid: int, weights: tuple[float, ...]) -> Forecast | None:
        pooled = self.pooled.predict(state, bid)
        if pooled is None:
            return None
        accept = walk = 0.0
        masses, cuts = [0.0] * self.bins, [0.0] * self.bins
        for weight, model in zip(weights, self.types.values(), strict=True):
            f = model.predict(state, bid) or pooled
            accept += weight * f.accept
            walk += weight * f.walk
            for prob, cut in f.counters:
                b = self.bucket(cut)
                masses[b] += weight * prob
                cuts[b] += weight * prob * cut
        counters = tuple((mass, cuts[i] / mass) for i, mass in enumerate(masses) if mass)
        return Forecast(pooled.count, accept, walk, counters)


@dataclass(frozen=True)
class Choice:
    move: Move
    cost: float
    walks: float  # expected number of exits, including later sellers
    score: float


class Coordinator:
    """Receding-horizon search. Losing one seller leaves all unexpired rivals available."""

    def __init__(
        self,
        model: RangeModel,
        *,
        depth: int = 2,
        walk_cost: float,
        update: bool = True,
        midpoint_band: float | None = None,
        unit_cost: Callable[[str, int], float] | None = None,
    ):
        if type(depth) is not int or not 1 <= depth <= V3_DEPTH or not isfinite(walk_cost) or walk_cost < 0:
            raise ValueError("Invalid horizon or exit cost")
        self.depth, self.walk_cost = depth, walk_cost
        self.unit_cost = unit_cost
        if midpoint_band is not None and not 0 <= midpoint_band <= ONE_HALF:
            raise ValueError("Invalid midpoint tolerance")
        self.midpoint_band = midpoint_band
        self.model, self.update = model, update
        # Cache public bid forecasts only. Market-specific values depend on all live rivals.
        self.menu = lru_cache(maxsize=MARKET_CACHE_SIZE)(self._menu)

    def _menu(self, state: State):
        weights = self.model.posterior(state, self.midpoint_band) if self.update else self.model.prior()
        bids = []
        for action in state.actions():
            if action.kind != "bid":
                continue
            f = self.model.mix(state, action.price, weights)
            if f is None:
                continue
            next_asks = tuple(
                (p, max(action.price + 1, state.ask - round((state.ask - action.price) * cut))) for p, cut in f.counters
            )
            bids.append((action.price, f, next_asks))
        return tuple(bids)

    def rank(self, market: Market) -> list[Choice]:
        return self._rank(market, self.depth)

    def _cost(self, seller: str, price: int) -> float:
        return self.unit_cost(seller, price) if self.unit_cost else price

    def purchase(self, market: Market) -> Choice:
        if self.unit_cost is None:
            move = market.buy()
            return Choice(move, move.price, 0, move.price)
        best = Choice(Move(None, market.emergency), market.emergency, 0, market.emergency)
        for q in market.quotes:
            if q.local.ask <= market.ceiling:
                cost = self._cost(q.seller, q.local.ask)
                if cost < best.cost:
                    best = Choice(Move(q.seller, q.local.ask), cost, 0, cost)
        return best

    def _rank(self, market: Market, depth: int) -> list[Choice]:
        choices = [self.purchase(market)]
        if market.clock == V3_DEPTH:
            return choices
        leaf = depth == 1 or market.clock + 1 == V3_DEPTH
        for q in market.quotes:
            others = tuple(r for r in market.quotes if r.seller != q.seller and r.through > market.clock)
            keep = q.through > market.clock
            outside = min(
                (self._cost(r.seller, r.local.ask) for r in others if r.local.ask <= market.ceiling),
                default=market.emergency,
            )
            outside = min(outside, market.emergency)
            lost_cost, lost_walks = float(outside), 0.0
            if not leaf and others:
                lost = Market(market.clock + 1, others, market.ceiling, market.emergency)
                best = self._rank(lost, depth - 1)[0]
                lost_cost, lost_walks = best.cost, best.walks
            for price, f, counters in self.menu(q.local):
                move = Move(q.seller, price, True)
                cost, walks = f.accept * self._cost(q.seller, price), f.walk
                # Failed bids include expiry and final refusal. Only walks pay an exit penalty.
                failed = 1 - f.accept - (sum(p for p, _ in counters) if keep else 0)
                cost += failed * lost_cost
                walks += failed * lost_walks
                if keep:
                    for prob, ask in counters:
                        if leaf:
                            cost += prob * (
                                min(self._cost(q.seller, ask), outside) if ask <= market.ceiling else outside
                            )
                        else:
                            best = self._rank(market.advance(move, ask), depth - 1)[0]
                            cost += prob * best.cost
                            walks += prob * best.walks
                choices.append(Choice(move, cost, walks, cost + self.walk_cost * walks))
        return sorted(choices, key=lambda c: (c.score, c.walks, c.move.bid, c.move.price, c.move.seller or ""))

    def __call__(self, market: Market) -> Move:
        return self.rank(market)[0].move
