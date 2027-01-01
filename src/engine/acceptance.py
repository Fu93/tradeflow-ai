"""Domain-local probability of immediate acceptance of a buyer's second bid.

Only the buyer's first bid, seller counter and current bid enter a cell.  Identity
is an optional residual adjustment. Never use one market's rates in another.
"""

from __future__ import annotations
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from src.engine.packages import natural


@dataclass(frozen=True)
class Bid:
    seller: str
    first: int
    counter: int
    price: int

    def __post_init__(self):
        natural(self.first, self.counter, self.price)
        if (
            not isinstance(self.seller, str)
            or not self.seller.strip()
            or not 0 < self.first <= self.price < self.counter
        ):
            raise ValueError("Invalid second bid")

    def keys(self):
        gap = 100 * (self.counter - self.price) // (5 * self.counter)
        advance = self.price - self.first
        span = self.counter - self.first
        progress = 5 if advance * 2 == span else 5 * advance // span
        return ((gap,), (gap, progress))


@dataclass(frozen=True)
class Estimate:
    probability: float
    population: float
    support: int
    seller_samples: int


class Calibration:
    """Empirical Bayes shrinkage to the price/history cell with an explicit as-of date."""

    def __init__(self, market: str, cutoff: int, observations):
        natural(cutoff)
        if not isinstance(market, str) or not market.strip():
            raise ValueError("Market required")
        self.market = market
        self.cutoff = cutoff
        events = {}
        total: Counter = Counter()
        wins: Counter = Counter()
        for key, closed, bid, accepted in observations:
            natural(closed)
            if (
                not isinstance(key, str)
                or not key.strip()
                or key in events
                or closed >= cutoff
                or type(accepted) is not bool
                or not isinstance(bid, Bid)
            ):
                raise ValueError("Duplicate, future or invalid outcome")
            events[key] = (bid, accepted)
            for cell in ((), *bid.keys()):
                total[cell] += 1
                wins[cell] += accepted
        rates = {}
        for k in sorted(total, key=len):
            prior = rates[k[:-1]] if k else 0.5
            mass = 30 if k else 2
            rates[k] = (wins[k] + mass * prior) / (total[k] + mass)
        self.rates = rates
        self.total = total
        residual = defaultdict(float)
        counts = Counter()
        for bid, accepted in events.values():
            residual[bid.seller] += accepted - rates[bid.keys()[-1]]
            counts[bid.seller] += 1
        self.offset = {s: (counts[s], r / (counts[s] + 12)) for s, r in residual.items()}

    def predict(self, market: str, at: int, bid: Bid) -> Estimate | None:
        natural(at)
        if market != self.market or at < self.cutoff:
            raise ValueError("Wrong calibration market or date")
        group, full = bid.keys()
        if self.total[group] < 30:
            return None
        key = full if self.total[full] >= 30 else group
        rate = self.rates[key]
        n, shift = self.offset.get(bid.seller, (0, 0.0))
        p = max(0.0, min(1.0, rate + shift))
        if not isfinite(p):
            raise ValueError("Non-finite estimate")
        return Estimate(p, rate, self.total[key], n)
