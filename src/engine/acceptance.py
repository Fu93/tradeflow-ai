"""Domain-local probability of immediate acceptance of a buyer's second bid.

Only the buyer's first bid, seller counter and current bid enter a cell.  Identity
is an optional residual adjustment. Never use one market's rates in another.
"""

from __future__ import annotations
from collections import Counter, defaultdict
from dataclasses import dataclass
from math import isfinite
from src.engine.packages import natural
from src.config.heuristics import ONE_HALF, PILOT_FIELD_SUPPORT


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
        rates: dict[tuple, float] = {}
        for k in sorted(total, key=len):
            prior = rates[k[:-1]] if k else ONE_HALF
            mass = 30 if k else 2
            rates[k] = (wins[k] + mass * prior) / (total[k] + mass)
        self.rates = rates
        self.total = total
        residual: dict[str, float] = defaultdict(float)
        counts: Counter[str] = Counter()
        for bid, accepted in events.values():
            residual[bid.seller] += accepted - rates[bid.keys()[-1]]
            counts[bid.seller] += 1
        self.offset = {s: (counts[s], r / (counts[s] + 12)) for s, r in residual.items()}

    def predict(self, market: str, at: int, bid: Bid) -> Estimate | None:
        natural(at)
        if market != self.market or at < self.cutoff:
            raise ValueError("Wrong calibration market or date")
        group, full = bid.keys()
        if self.total[group] < PILOT_FIELD_SUPPORT:
            return None
        key = full if self.total[full] >= PILOT_FIELD_SUPPORT else group
        rate = self.rates[key]
        n, shift = self.offset.get(bid.seller, (0, 0.0))
        p = max(0.0, min(1.0, rate + shift))
        if not isfinite(p):
            raise ValueError("Non-finite estimate")
        return Estimate(p, rate, self.total[key], n)


class SellerCalibration(Calibration):
    """Seller random intercept integrated on a fixed grid, centered at each public cell rate."""

    def __init__(self, market: str, cutoff: int, observations):
        from math import exp, log

        rows = list(observations)
        super().__init__(market, cutoff, rows)
        effects = tuple(i / 4 for i in range(-16, 17))
        prior = tuple(-x * x / 2 for x in effects)

        def normalize(log_weights):
            peak = max(log_weights)
            weights = [exp(x - peak) for x in log_weights]
            total = sum(weights)
            return tuple(x / total for x in weights)

        self.prior = normalize(prior)
        self.cells = {}
        for k, mean in self.rates.items():
            lo, hi = float(-32), float(32)
            for _ in range(48):
                mid = (lo + hi) / 2
                curve = tuple(1 / (1 + exp(-mid - v)) for v in effects)
                if sum(w * p for w, p in zip(self.prior, curve, strict=True)) < mean:
                    lo = mid
                else:
                    hi = mid
            self.cells[k] = curve
        logs: dict[str, list[float]] = {}
        for _, _, b, y in rows:
            group, full = b.keys()
            key = full if self.total[full] >= PILOT_FIELD_SUPPORT else group
            weights = logs.setdefault(b.seller, list(prior))
            for i, p in enumerate(self.cells[key]):
                weights[i] += log(p if y else 1 - p)
        self.personal = {s: normalize(w) for s, w in logs.items()}

    def predict(self, market: str, at: int, bid: Bid) -> Estimate | None:
        base = super().predict(market, at, bid)
        if base is None:
            return None
        group, full = bid.keys()
        key = full if self.total[full] >= PILOT_FIELD_SUPPORT else group
        weights = self.personal.get(bid.seller, self.prior)
        p = sum(w * q for w, q in zip(weights, self.cells[key], strict=True))
        return Estimate(p, base.population, base.support, base.seller_samples)
