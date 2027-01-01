"""Auditable supplier-specific RFQ memory, using only completed public negotiation events."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from math import exp, isfinite

from src.config.heuristics import BASIS_POINTS_PER_UNIT
from src.engine.exchange import ISSUES, Book, Proposal
from src.engine.inquiry import Channel, Record, conservative
from src.engine.packages import natural


@dataclass(frozen=True)
class Event:
    action: Proposal
    outcome: str
    reply: int | None = None


@dataclass(frozen=True)
class Review:
    supplier: str
    issue: str
    discount: int
    opening: int
    bid: int | None
    first: int | None
    counter: int | None
    settled: int | None
    units: int
    payment: int
    lead: int

    def __post_init__(self):
        natural(self.opening, self.discount, self.units, self.payment, self.lead)
        if not isinstance(self.supplier, str) or not self.supplier.strip() or self.issue not in ISSUES:
            raise ValueError("Missing supplier or issue")
        if not self.units or not self.opening or not 0 < self.discount < BASIS_POINTS_PER_UNIT:
            raise ValueError("Invalid condition")
        for p in (self.bid, self.first, self.counter, self.settled):
            if p is not None and (type(p) is not int or p <= 0 or p > self.opening):
                raise ValueError("Invalid price")
        if self.first is None:
            if self.counter is not None or self.settled is not None:
                raise ValueError("Missing first observation")
        elif self.bid is None or self.first < self.bid:
            raise ValueError("Missing or invalid bid")
        elif self.counter is None:
            if self.first != self.settled or self.bid != self.first:
                raise ValueError("Immediate agreement must match bid")
        elif not self.bid < self.counter <= self.first or (
            self.settled is not None and not self.bid <= self.settled <= self.counter
        ):
            raise ValueError("Inconsistent formal prices")

    @property
    def target(self) -> int:
        return self.opening * (BASIS_POINTS_PER_UNIT - self.discount) // BASIS_POINTS_PER_UNIT

    @property
    def supported(self) -> bool | None:
        # Only score a matched, sufficiently deep bid with a public seller price.
        if self.bid is None or self.bid > self.target or self.first is None:
            return None
        return any(p is not None and p <= self.target for p in (self.counter, self.settled))

    @property
    def paid_as_offered(self) -> bool | None:
        return None if self.settled is None else self.settled <= self.target


def identities(book: Book, aliases: dict[str, str]) -> None:
    if set(aliases) != set(book.sellers) or any(
        type(k) is not str or not k or k != k.strip() for k in aliases.values()
    ):
        raise ValueError("Supply a stable ID for every seller")
    if len(set(aliases.values())) != len(aliases):
        raise ValueError("Duplicate supplier identity")


def reconcile(
    book: Book, aliases: dict[str, str], records: tuple[Record, ...], events: tuple[Event, ...]
) -> tuple[Review, ...]:
    """Highest affirmative explicit rebate per seller and issue, never a relative preference."""
    identities(book, aliases)
    claims: dict[tuple[str, str], int] = {}
    for r in records:
        q = r.observation.question
        catalog = book.contracts.get(r.seller, {})
        if (q.left,) not in catalog or r.observation.answer not in ("left", "right", "silent"):
            raise ValueError("Unknown or unauthorized comparison")
        natural(q.discount_bps)
        if q.right is not None:
            if q.right == q.left or (q.right,) not in catalog or q.discount_bps:
                raise ValueError("Invalid comparison")
            continue
        if not 0 < q.discount_bps < BASIS_POINTS_PER_UNIT:
            raise ValueError("Invalid discount")
        if r.observation.answer == "left":
            key = (r.seller, q.left)
            claims[key] = max(q.discount_bps, claims.get(key, 0))
    position = book.start()
    ended = False
    for step in events:
        if ended:
            raise ValueError("Action after award")
        action = step.action
        c = position.check(action)
        if (step.outcome == "counter") != (step.reply is not None):
            raise ValueError("Unexpected counter price")
        if action.move.bid and step.outcome in ("walk", "deadline", "counter"):
            position = position.advance(action, step.reply)
        else:
            expected = "cover" if c is None else "deal" if action.move.bid else "accept"
            if step.outcome != expected:
                raise ValueError("Invalid award")
            ended = True
    if not ended:
        raise ValueError("Only resolved orders can be recorded")
    result = []
    for (name, issue), discount in sorted(claims.items()):
        contract = book.contracts[name][(issue,)]
        terms = contract.terms
        opening = next(q.local.opening for q in book.initial.quotes if q.seller == name)
        matched = [s for s in events if s.action.move.seller == name and s.action.bundle == (issue,)]
        prices = [s.reply for s in matched if s.reply is not None]
        paid = next((s.action.move.price for s in matched if s.outcome in ("deal", "accept")), None)
        first = matched[0] if matched else None
        result.append(
            Review(
                aliases[name],
                issue,
                discount,
                opening,
                first.action.move.price if first else None,
                (first.reply if first.outcome == "counter" else paid) if first else None,
                min(prices, default=None),
                paid,
                max(terms.moq, contract.packages.order.quantity),
                terms.pay_day,
                terms.lead_days,
            )
        )
    return tuple(result)


@dataclass(frozen=True)
class Evidence:
    order: str
    sequence: int
    review: Review


@dataclass(frozen=True)
class Ledger:
    """Append-only complete order IDs, including orders with no claims."""

    orders: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()

    def __post_init__(self):
        if any(type(k) is not str or not k.strip() for k in self.orders) or len(set(self.orders)) != len(self.orders):
            raise ValueError("Missing or repeated order ID")
        seen = set()
        for e in self.evidence:
            natural(e.sequence)
            key = (e.order, e.review.supplier, e.review.issue)
            if not 1 <= e.sequence <= len(self.orders) or self.orders[e.sequence - 1] != e.order or key in seen:
                raise ValueError("Misordered or duplicate evidence")
            seen.add(key)

    def close(
        self, order: str, book: Book, aliases: dict[str, str], records: tuple[Record, ...], events: tuple[Event, ...]
    ) -> Ledger:
        reviews = reconcile(book, aliases, records, events)
        return Ledger(
            self.orders + (order,), self.evidence + tuple(Evidence(order, len(self.orders) + 1, r) for r in reviews)
        )


@dataclass(frozen=True)
class Policy:
    decay: float
    success: float
    failure: float
    min_samples: int
    min_rate: float
    prior_log_odds: float
    max_log_change: float
    low_fee: int
    max_delay_bps: int

    def __post_init__(self):
        natural(self.min_samples, self.low_fee, self.max_delay_bps)
        if not 0 < self.decay <= 1 or not 0 < self.min_rate < 1 or not self.min_samples:
            raise ValueError("Invalid rating settings")
        if any(
            not isfinite(x) or x <= 0 for x in (self.success, self.failure, self.prior_log_odds, self.max_log_change)
        ):
            raise ValueError("Invalid evidence prior")


@dataclass(frozen=True)
class Rating:
    claims: int
    comparable: int
    supported: int
    awards: int
    paid_as_offered: int
    rate: float
    probability: float
    muted: bool


@dataclass(frozen=True)
class Likelihood:
    """Smoothed first-reply log likelihood ratios conditional on the public bid."""

    width: int
    ratios: dict[tuple[str, int, int], float]

    def __post_init__(self):
        natural(self.width)
        if not self.width or any(not isfinite(x) for x in self.ratios.values()):
            raise ValueError("Invalid signal model")

    def signal(self, r: Review) -> float:
        if r.bid is None or r.first is None:
            return 0.0
        gap = round((r.opening - r.bid) * BASIS_POINTS_PER_UNIT / r.opening / self.width)
        cut = -1 if r.first == r.bid else (r.opening - r.first) * BASIS_POINTS_PER_UNIT // (r.opening * self.width)
        return self.ratios.get((r.issue, gap, cut), 0.0)


def rating(ledger: Ledger, supplier: str | None, policy: Policy, model: Likelihood) -> Rating:
    hits = misses = signal = 0.0
    n = ok = claims = awards = paid = 0
    for e in ledger.evidence:
        r = e.review
        if supplier is not None and r.supplier != supplier:
            continue
        claims += 1
        awards += int(r.settled is not None)
        paid += int(r.paid_as_offered is True)
        if r.supported is None:
            continue
        weight = policy.decay ** (len(ledger.orders) - e.sequence)
        n += 1
        ok += int(r.supported)
        hits += weight * int(r.supported)
        misses += weight * int(not r.supported)
        cap = policy.max_log_change
        signal += weight * max(-cap, min(cap, model.signal(r)))
    rate = (policy.success + hits) / (policy.success + policy.failure + hits + misses)
    odds = policy.prior_log_odds + signal
    p = 1 / (1 + exp(-abs(odds)))
    return Rating(
        claims,
        n,
        ok,
        awards,
        paid,
        rate,
        p if odds >= 0 else 1 - p,
        n >= policy.min_samples and (rate < policy.min_rate or odds < 0),
    )


@dataclass(frozen=True)
class Route:
    version: str
    reason: str
    eligible: tuple[str, ...]
    ratings: dict[str, Rating]


def route(
    book: Book,
    aliases: dict[str, str],
    ledger: Ledger,
    channel: Channel,
    policy: Policy,
    model: Likelihood,
    *,
    shared_channel: bool = False,
) -> Route:
    identities(book, aliases)
    scores = {name: rating(ledger, aliases[name], policy, model) for name in book.contracts}
    eligible = tuple(name for name in scores if not scores[name].muted and len(book.contracts[name]) > 1)
    if not channel.free_window or channel.budget < channel.charge:
        return Route("v34", "timing_or_budget", (), scores)
    if type(shared_channel) is not bool:
        raise ValueError("Require explicit shared channel flag")
    if shared_channel:
        contributors = {e.review.supplier for e in ledger.evidence if e.review.supported is not None}
        if len(contributors) >= 2 and rating(ledger, None, policy, model).muted:
            return Route("v34", "channel_risk", (), scores)
    if not eligible:
        return Route("v34", "no_supported_seller", (), scores)
    maximum = 0
    for name in eligible:
        cat = book.contracts[name]
        maximum += max(2, sum((i,) in cat for i in ISSUES))
        if ("delivery",) in cat:
            c = cat[("delivery",)]
            order = c.packages.order
            days = max(0, c.terms.lead_days - max(cat[()].terms.lead_days, order.target_days))
            if days * order.late_per_day * BASIS_POINTS_PER_UNIT > policy.max_delay_bps * order.budget:
                return Route("v34", "delay_exposure", (), scores)
    if channel.charge > policy.low_fee or channel.charge * maximum > channel.budget:
        return Route("v36", "question_cost", eligible, scores)
    return Route("v35", "low_cost", eligible, scores)


def scoped(book: Book, choice: Route) -> Book:
    """Mute RFQ intelligence, never delete original standing bids."""
    safe = conservative(book)
    selected = copy(book)
    selected.contracts = {
        name: (cat if name in choice.eligible else safe.contracts[name]) for name, cat in book.contracts.items()
    }
    return selected
