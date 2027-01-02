"""Single-award negotiation with supplier-specific, binding bundles. No simulator or I/O."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache, lru_cache
from itertools import combinations
from math import isclose, isfinite
from sys import float_info
from typing import Protocol

from src.config.heuristics import BASIS_POINTS_PER_UNIT, MARKET_CACHE_SIZE, OPT_TOL, V3_DEPTH
from src.engine.adaptive import Planner
from src.engine.market import Market, Move, Quote, RangeModel
from src.engine.packages import Cost, Packages, Terms, natural
from src.engine.timing import Timing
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
        return Terms(units, original.freight, lead, pay, original.duty_bps)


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
        self.order = packages.order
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
    timing: Timing | None = None

    def __post_init__(self):
        if self.timing and {w.seller for w in self.timing.windows} != {q.seller for q in self.board.quotes}:
            raise ValueError("Each live seller needs exactly one timing assumption")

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
        if p.move.bid and (risk_blocked(self, q, p.move.price) or downside_blocked(self, q)):
            raise ValueError("Bid exceeds desk risk cap or fallback loss limit")
        if p.bundle not in self.options(q) or (not p.move.bid and p.bundle != self.locked.get(q.seller, ())):
            raise ValueError("Cannot change a confirmed package on purchase or after a counter")
        contract = self.book.contracts[q.seller][p.bundle]
        contract.cost(p.move.price)
        return contract

    def advance(
        self, p: Proposal, reply: int | None, *, declined: bool = False, elapsed: int | None = None
    ) -> Position:
        contract = self.check(p)
        if contract is None or not p.move.bid:
            raise ValueError("Cannot continue a finished purchase")
        timing = self.timing
        if timing is not None:
            board, timing = timing.advance(self.board, p.move, reply, declined, elapsed)
        else:
            if elapsed is not None:
                raise ValueError("Elapsed seconds require quote windows")
            board = self.board.advance(p.move, reply)
        locked = {
            q.seller: p.bundle if q.seller == p.move.seller and reply is not None else self.locked.get(q.seller, ())
            for q in board.quotes
            if q.local.turn
        }
        return Position(self.book, board, locked, timing)


@dataclass(frozen=True)
class Decision:
    proposal: Proposal
    expected: float
    exits: float
    score: float


def purchase(pos: Position) -> Decision:
    """Cheapest feasible immediate purchase, keeping emergency cover on ties."""
    emergency = pos.board.emergency
    best = Decision(Proposal(Move(None, emergency)), emergency, 0, emergency)
    for q in pos.board.quotes:
        bundle = pos.locked.get(q.seller, ())
        value = pos.book.contracts[q.seller][bundle].cost(q.local.ask).per_unit
        if value < best.score:
            best = Decision(Proposal(Move(q.seller, q.local.ask), bundle), value, 0, value)
    return best


def risk_blocked(pos, q, price):
    risk = pos.timing.risk if pos.timing else None
    return risk is not None and risk.risk(q.local.ask, price) > risk.cap + OPT_TOL


def downside_blocked(pos, q):
    timing = pos.timing
    if timing is None or timing.max_extra is None:
        return False
    # At the longest modeled wait a subset of the earlier alternatives remains.
    at = timing.now + max(t for t, _ in timing.get(q.seller).waits())
    units = pos.book.contracts[q.seller][()].packages.order.quantity
    outside = pos.board.emergency * units
    for other in pos.board.quotes:
        if other != q and at < timing.get(other.seller).expires_at:
            cost = pos.book.contracts[other.seller][pos.locked.get(other.seller, ())].cost(other.local.ask)
            outside = min(outside, cost.cash + cost.funding + cost.delay)
    return outside - round(purchase(pos).expected * units) > timing.max_extra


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


class SellerMenus:
    """Resolve a public quote to a price table at every real or projected node."""

    limits: Limits

    def for_seller(self, seller: str, state: State, bundle: Bundle) -> MenuProvider:
        raise NotImplementedError


# A weighted sum of equal costs can drift a few machine steps below a purchase.
# Keep the original amounts for auditing, and use the same tie rule at both depths.
def _tied(a: float, b: float) -> bool:
    return isclose(a, b, rel_tol=8 * float_info.epsilon, abs_tol=OPT_TOL)


def _cheaper(best, candidate):
    if _tied(best[0], candidate[0]):
        return candidate if candidate[1] < best[1] else best
    return candidate if candidate[0] < best[0] else best


class Negotiator:
    """Two-step lookahead with priced counter branches and a shared deadline."""

    def __init__(self, responses: MenuProvider | SellerMenus, walk_cost: float):
        if not isfinite(walk_cost) or walk_cost < 0:
            raise ValueError("Invalid exit penalty")
        self.responses = responses
        self.walk_cost = walk_cost

    def continuation(self) -> Negotiator:
        return self

    def menu(self, seller: str, state: State, bundle: Bundle):
        model = self.responses
        if isinstance(model, SellerMenus):
            model = model.for_seller(seller, state, bundle)
        return model.menu(state, bundle)

    def options(self, position: Position, quote: Quote, *, rival: bool) -> tuple[Bundle, ...]:
        return position.options(quote)

    def _check_limits(self, position: Position) -> None:
        book = position.book
        trained = self.responses.limits
        if (book.limits.extra_units, book.limits.earlier_days, book.limits.later_days) != (
            trained.extra_units,
            trained.earlier_days,
            trained.later_days,
        ) or not set(book.limits.allowed).issubset(trained.allowed):
            raise ValueError("Concession menu does not match the fitted response tables")

    def rank(self, position: Position, *, lookahead: bool = True) -> list[Decision]:
        """With lookahead disabled, price each reply at the next available purchase."""
        book, board = position.book, position.board
        self._check_limits(position)
        penalty = self.walk_cost
        emergency = board.emergency
        # Memoization is scoped to this public position. An unchanged rival can
        # appear on many branches with a different outside option.

        @cache
        def cost(name: str, b: Bundle, price: int) -> float:
            return book.contracts[name][b].cost(price).per_unit

        def standing(q: Quote) -> float:
            return cost(q.seller, position.locked.get(q.seller, ()), q.local.ask)

        direct = purchase(position)
        ranked = [direct]
        if board.clock == V3_DEPTH:
            return ranked
        if position.timing is not None:
            # Fixed-slot shortcuts below cannot price supplier-specific waits.
            ranked.extend(self._timed_bids(position, lookahead))
            return self._sorted(ranked)
        leaf = not lookahead or board.clock + 1 == V3_DEPTH
        next_time = board.clock + 1

        @cache
        def final_bid(
            name: str, state: State, options: tuple[Bundle, ...], keep: bool, outside: float
        ) -> tuple[float, float, float]:
            best = (float("inf"), 0.0, 0.0)
            for b in options:
                for price, accept, walk, counters in self.continuation().menu(name, state, b):
                    amount = accept * cost(name, b, price)
                    failed = 1 - accept - (sum(prob for prob, _ in counters) if keep else 0)
                    amount += failed * outside
                    if keep:
                        for prob, ask in counters:
                            amount += prob * min(outside, cost(name, b, ask))
                    best = _cheaper(best, (amount + penalty * walk, walk, amount))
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
                    best = _cheaper(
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
                    best = _cheaper(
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
                    # Keep the signed rounding residual in the weighted sum so all weights
                    # add to one. Only the final exit count can underflow its lower bound.
                    if exits < -OPT_TOL:
                        raise ValueError("Negative expected exits")
                    if exits < 0:
                        exits = 0.0
                    action = Proposal(Move(name, price, True), b)
                    ranked.append(Decision(action, amount, exits, amount + penalty * exits))
        return self._sorted(ranked)

    def _timed_bids(self, pos: Position, lookahead: bool):
        # The response tables predict price behaviour, never latency or quote holds.
        # Reprice the public board for each response using the same transitions as settlement.
        timing = pos.timing
        assert timing is not None
        further_bid = lookahead and pos.board.clock + 1 < V3_DEPTH
        continuations: dict = {}

        @cache
        def standing(q: Quote) -> float:
            contract = pos.book.contracts[q.seller][pos.locked.get(q.seller, ())]
            return contract.cost(q.local.ask).per_unit

        def later(p: Proposal, reply: int | None, declined: bool, wait: int):
            after = pos.advance(p, reply, declined=declined, elapsed=wait)
            key = (after.board, after.timing, tuple(sorted(after.locked.items())))
            if key not in continuations:
                continuations[key] = self.continuation().rank(after, lookahead=False)[0]
            return continuations[key]

        for q in pos.board.quotes:
            window = timing.get(q.seller)
            waits = []
            for wait, weight in window.waits():
                at = timing.now + wait
                rivals = (standing(r) for r in pos.board.quotes if r != q and at < timing.get(r.seller).expires_at)
                outside = min(pos.board.emergency, min(rivals, default=pos.board.emergency))
                valid = at < window.expires_at
                refused_cost = min(outside, standing(q)) if valid and window.hold == "confirmed" else outside
                waits.append((wait, weight, outside, valid, refused_cost))
            if downside_blocked(pos, q):
                continue
            for bundle in self.options(pos, q, rival=False):
                contract = pos.book.contracts[q.seller][bundle]
                for price, accept, walk, counters in self.menu(q.seller, q.local, bundle):
                    if risk_blocked(pos, q, price):
                        continue
                    p = Proposal(Move(q.seller, price, True), bundle)
                    amount, exits = accept * contract.cost(price).per_unit, walk
                    if window.refusal_bps:
                        counters = tuple((m * (1 - window.refusal_bps / BASIS_POINTS_PER_UNIT), a) for m, a in counters)
                    decline = max(0.0, 1 - accept - walk - sum(m for m, _ in counters))
                    for wait, weight, outside, valid, refused_cost in waits:
                        if further_bid:
                            paths = [(walk, None, False), (decline, None, True)]
                            paths.extend((m, ask, False) for m, ask in counters)
                            for mass, reply, refused in paths:
                                if mass > OPT_TOL:
                                    nxt = later(p, reply, refused, wait)
                                    amount += weight * mass * nxt.expected
                                    exits += weight * mass * nxt.exits
                        else:
                            amount += weight * walk * outside
                            amount += weight * decline * refused_cost
                            for mass, ask in counters:
                                amount += (
                                    weight * mass * (min(outside, contract.cost(ask).per_unit) if valid else outside)
                                )
                    yield Decision(p, amount, exits, amount + self.walk_cost * exits)

    @staticmethod
    def _sorted(ranked: list[Decision]) -> list[Decision]:
        def tie_break(d):
            return (
                d.exits,
                d.proposal.move.bid,
                len(d.proposal.bundle),
                d.proposal.move.price,
                d.proposal.move.seller or "",
            )

        # Group against the minimum in each band. Pairwise "nearly equal"
        # comparisons alone are not transitive and can depend on input order.
        rows = sorted(ranked, key=lambda d: d.score)
        start = 0
        while start < len(rows):
            end = start + 1
            while end < len(rows) and _tied(rows[start].score, rows[end].score):
                end += 1
            if end > start + 1:
                rows[start:end] = sorted(rows[start:end], key=tie_break)
            start = end
        return rows

    def __call__(self, position: Position) -> Proposal:
        return self.rank(position)[0].proposal
