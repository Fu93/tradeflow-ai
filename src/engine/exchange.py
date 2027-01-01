"""Single-award negotiation with supplier-specific, binding bundles. No simulator or I/O."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
from itertools import combinations
from math import isfinite
from typing import Protocol

from src.config.heuristics import MARKET_CACHE_SIZE, V3_DEPTH
from src.engine.adaptive import Planner
from src.engine.market import Market, Move, Quote, RangeModel
from src.engine.packages import Cost, Packages, Terms, natural
from src.engine.v3 import State

Bundle = tuple[str, ...]
ISSUES = ("volume", "payment", "delivery")
BUNDLES = tuple(b for size in range(len(ISSUES) + 1) for b in combinations(ISSUES, size))


@dataclass(frozen=True)
class Limits:
    extra_units: int
    earlier_days: int
    later_days: int
    earliest_payment: int
    allowed: Bundle = ISSUES
    protect_target: bool = False

    def __post_init__(self) -> None:
        natural(self.extra_units, self.earlier_days, self.later_days, self.earliest_payment)
        if type(self.protect_target) is not bool or self.allowed not in BUNDLES:
            raise ValueError("Unknown or duplicated concession")

    def apply(self, required: int, original: Terms, bundle: Bundle) -> Terms:
        if bundle not in BUNDLES or not set(bundle).issubset(self.allowed):
            raise ValueError("Unauthorized bundle")
        units = original.moq
        pay = original.pay_day
        lead = original.lead_days
        if "volume" in bundle:
            if not self.extra_units:
                raise ValueError("Extra units disabled")
            units = max(required, units) + self.extra_units
        if "payment" in bundle:
            pay -= self.earlier_days
            if not self.earlier_days or pay < self.earliest_payment:
                raise ValueError("Payment too early")
        if "delivery" in bundle:
            if not self.later_days:
                raise ValueError("Delivery extension disabled")
            lead += self.later_days
        return Terms(units, original.freight, lead, pay)


@dataclass(frozen=True)
class Proposal:
    move: Move
    bundle: Bundle = ()


@dataclass(frozen=True)
class Contract:
    """The original package and one authorized variation, valued in minor units."""

    packages: Packages
    seller: str
    bundle: Bundle
    terms: Terms

    def cost(self, price: int) -> Cost:
        original = self.packages.terms[self.seller]
        return self.packages.order.cost(self.terms, price, credit_day=original.pay_day)


class Book:
    """A per-order catalog of public terms. A supplier counter locks its bundle."""

    def __init__(self, market: Market, packages: Packages, limits: Limits):
        if market.clock or any(q.local.history for q in market.quotes):
            raise ValueError("Start with an unopened market")
        self.limits = limits
        self.sellers = tuple(q.seller for q in market.quotes)
        self.initial = packages.feasible(market)
        self.contracts: dict[str, dict[Bundle, Contract]] = {}
        for q in self.initial.quotes:
            catalog = {}
            for bundle in BUNDLES:
                try:
                    terms = limits.apply(packages.order.quantity, packages.terms[q.seller], bundle)
                    if limits.protect_target and "delivery" in bundle and terms.lead_days > packages.order.target_days:
                        continue
                    contract = Contract(packages, q.seller, bundle, terms)
                    # Require every possible counter up to the original ask to be affordable.
                    contract.cost(q.local.ask)
                except ValueError:
                    continue
                catalog[bundle] = contract
            self.contracts[q.seller] = catalog

    def start(self) -> Position:
        return Position(self, self.initial, {})


@dataclass(frozen=True)
class Position:
    book: Book
    board: Market
    locked: dict[str, Bundle]

    def options(self, q: Quote) -> tuple[Bundle, ...]:
        if q.local.turn:
            return (self.locked[q.seller],)
        return tuple(self.book.contracts[q.seller])

    def check(self, p: Proposal) -> Contract | None:
        q = self.board.check(p.move)
        if q is None:
            if p.bundle != ():
                raise ValueError("Cover cannot have seller concessions")
            return None
        if p.bundle not in self.options(q) or (not p.move.bid and p.bundle != self.locked.get(q.seller, ())):
            raise ValueError("Cannot change a confirmed package on purchase or after a counter")
        contract = self.book.contracts[q.seller][p.bundle]
        contract.cost(p.move.price)
        return contract

    def advance(self, p: Proposal, reply: int | None) -> Position:
        contract = self.check(p)
        if contract is None or not p.move.bid:
            raise ValueError("Cannot continue a finished purchase")
        board = self.board.advance(p.move, reply)
        locked = {
            q.seller: p.bundle if q.seller == p.move.seller else self.locked[q.seller]
            for q in board.quotes
            if q.local.turn
        }
        return Position(self.book, board, locked)


@dataclass(frozen=True)
class Decision:
    proposal: Proposal
    expected: float
    exits: float
    score: float


class Responses:
    """Bounded, reusable public forecasts keyed only by price history and bundle."""

    def __init__(self, plain: RangeModel, tables: dict[Bundle, Planner], limits: Limits):
        self.plain = plain
        self.tables = tables
        self.limits = limits
        self.menu = lru_cache(maxsize=MARKET_CACHE_SIZE)(self._menu)

    def _menu(self, state: State, bundle: Bundle):
        rows = []
        for a in state.actions():
            if a.kind != "bid":
                continue
            if not bundle:
                f = self.plain.mix(state, a.price, self.plain.prior())
            elif bundle in self.tables:
                f = self.tables[bundle].predict(state, a.price)
            else:
                continue
            if f is None:
                continue
            counters = tuple(
                (prob, max(a.price + 1, state.ask - round((state.ask - a.price) * cut))) for prob, cut in f.counters
            )
            rows.append((a.price, f.accept, f.walk, counters))
        return tuple(rows)


class MenuProvider(Protocol):
    limits: Limits

    def menu(self, state: State, bundle: Bundle): ...


class Negotiator:
    """Two-step lookahead with priced counter branches and a shared deadline."""

    def __init__(self, responses: MenuProvider, walk_cost: float):
        if not isfinite(walk_cost) or walk_cost < 0:
            raise ValueError("Invalid exit penalty")
        self.responses = responses
        self.walk_cost = walk_cost

    def menu(self, seller: str, state: State, bundle: Bundle):
        return self.responses.menu(state, bundle)

    def options(self, position: Position, quote: Quote, *, rival: bool) -> tuple[Bundle, ...]:
        return position.options(quote)

    def rank(self, position: Position, *, lookahead: bool = True) -> list[Decision]:
        """With lookahead disabled, price each reply at the next available purchase."""
        book, board = position.book, position.board
        trained = self.responses.limits
        if (book.limits.extra_units, book.limits.earlier_days, book.limits.later_days) != (
            trained.extra_units,
            trained.earlier_days,
            trained.later_days,
        ) or not set(book.limits.allowed).issubset(trained.allowed):
            raise ValueError("Concession menu does not match the fitted response tables")
        penalty = self.walk_cost
        emergency = board.emergency
        # Memoization is scoped to this public position. An unchanged rival can
        # appear on many branches with a different outside option.

        @cache
        def cost(name: str, b: Bundle, price: int) -> float:
            return book.contracts[name][b].cost(price).per_unit

        def standing(q: Quote) -> float:
            return cost(q.seller, position.locked.get(q.seller, ()), q.local.ask)

        direct = Decision(Proposal(Move(None, emergency)), emergency, 0, emergency)
        for q in board.quotes:
            amount = standing(q)
            if amount < direct.score:
                p = Proposal(Move(q.seller, q.local.ask), position.locked.get(q.seller, ()))
                direct = Decision(p, amount, 0, amount)
        ranked = [direct]
        if board.clock == V3_DEPTH:
            return ranked
        leaf = not lookahead or board.clock + 1 == V3_DEPTH
        next_time = board.clock + 1

        @cache
        def final_bid(
            name: str, state: State, options: tuple[Bundle, ...], keep: bool, outside: float
        ) -> tuple[float, float, float]:
            best = (float("inf"), 0.0, 0.0)
            for b in options:
                for price, accept, walk, counters in self.menu(name, state, b):
                    amount = accept * cost(name, b, price)
                    failed = 1 - accept - (sum(prob for prob, _ in counters) if keep else 0)
                    amount += failed * outside
                    if keep:
                        for prob, ask in counters:
                            amount += prob * min(outside, cost(name, b, ask))
                    best = min(best, (amount + penalty * walk, walk, amount))
            return best

        for q in board.quotes:
            name = q.seller
            others = [r for r in board.quotes if r.seller != name and r.through >= next_time]
            keep = q.through >= next_time
            outside = min([emergency] + [standing(r) for r in others])
            rivals = [
                (r, min([emergency] + [standing(z) for z in others if z != r and z.through > next_time]))
                for r in others
            ]

            def continuation(
                bundle: Bundle,
                ask: int | None,
                bid: int,
                *,
                active: Quote = q,
                backup: float = outside,
                remaining=rivals,
            ) -> tuple[float, float]:
                current = backup if ask is None else min(backup, cost(active.seller, bundle, ask))
                if leaf:
                    return current, 0.0
                best = (current, 0.0, current)
                for rival, alternate in remaining:
                    if ask is not None and active.through > next_time:
                        alternate = min(alternate, cost(active.seller, bundle, ask))
                    best = min(
                        best,
                        final_bid(
                            rival.seller,
                            rival.local,
                            self.options(position, rival, rival=True),
                            rival.through > next_time,
                            alternate,
                        ),
                    )
                if ask is not None:
                    fallback = min([emergency] + [standing(r) for r, _ in remaining if r.through > next_time])
                    best = min(
                        best,
                        final_bid(
                            active.seller, active.local.after(bid, ask), (bundle,), active.through > next_time, fallback
                        ),
                    )
                return best[2], best[1]

            lost, lost_exits = continuation((), None, 0)
            for b in self.options(position, q, rival=False):
                for price, accept, walk, counters in self.menu(name, q.local, b):
                    amount = accept * cost(name, b, price)
                    failed = 1 - accept - (sum(prob for prob, _ in counters) if keep else 0)
                    amount += failed * lost
                    exits = walk + failed * lost_exits
                    if keep:
                        for prob, ask in counters:
                            later, w = continuation(b, ask, price)
                            amount += prob * later
                            exits += prob * w
                    action = Proposal(Move(name, price, True), b)
                    ranked.append(Decision(action, amount, exits, amount + penalty * exits))
        return sorted(
            ranked,
            key=lambda d: (
                d.score,
                d.exits,
                d.proposal.move.bid,
                len(d.proposal.bundle),
                d.proposal.move.price,
                d.proposal.move.seller or "",
            ),
        )

    def __call__(self, position: Position) -> Proposal:
        return self.rank(position)[0].proposal
