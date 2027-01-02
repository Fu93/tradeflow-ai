"""Paired synthetic negotiation arena. Only Position crosses the buyer boundary."""

from __future__ import annotations

from dataclasses import dataclass, replace
from random import Random

from src.config.heuristics import BASIS_POINTS_PER_UNIT
from src.engine.adaptive import Observations
from src.engine.exchange import BUNDLES, ISSUES, Book, Bundle, Limits, Negotiator, Position, Proposal, Responses
from src.engine.market import Market
from src.engine.packages import Cost, Packages
from src.sim.adaptive import MINIMUM, WALK_COST
from src.sim.arena import Supplier, scenario
from src.sim.market import EXIT_COST, fit, world
from src.sim.pilot_report import packages

LIMITS = Limits(5, 14, 7, 0)
REGIMES = ("standard", "indifferent", "half", "expensive", "tight")
TRAIN_SEED = 3401


@dataclass(frozen=True)
class Preferences:
    """Synthetic, private willingness to discount in basis points of opening ask."""

    volume: int
    payment: int
    delivery: int

    def vendor(self, seller: Supplier, opening: int, bundle: Bundle) -> Supplier:
        if not bundle:
            return seller
        credit = min(1000, sum(getattr(self, issue) for issue in bundle))
        return replace(seller, floor=max(1, seller.floor - round(credit * opening / 10000)))


def preferences(seed: int, index: int, regime: str) -> Preferences:
    rng = Random(f"benefit/{seed}/{index}")
    scale = {"indifferent": 0, "half": 0.5}.get(regime, 1)
    values = (
        rng.choice((0, 0, 100, 250, 500, 800)),
        rng.choice((0, 0, 40, 80, 140, 220)),
        rng.choice((0, 0, 120, 300, 550, 750)),
    )
    return Preferences(*(round(x * scale) for x in values))


def train(cases: int = 25000) -> Responses:
    """Train each offer menu on the same synthetic sellers and common random bid paths."""
    groups = {b: Observations(width=3, bins=4) for b in BUNDLES if b}
    for i in range(cases):
        s, seller = scenario(TRAIN_SEED, i)
        value = preferences(TRAIN_SEED, i, "standard")
        rng = Random(f"bids/{i}")
        draws = [rng.random() for _ in range(3)]
        for b, obs in groups.items():
            vendor = value.vendor(seller, s.opening, b)
            state = s
            while True:
                bids = [a.price for a in state.actions() if a.kind == "bid"]
                if not bids:
                    break
                bid = bids[int(draws[state.turn] * len(bids))]
                outcome, reply = vendor.reply(state, bid)
                obs.add(state, bid, outcome, reply if outcome == "counter" else None)
                if outcome != "counter":
                    break
                state = state.after(bid, reply)
    return Responses(fit(), {b: o.fit(minimum=MINIMUM, walk_cost=WALK_COST) for b, o in groups.items()}, LIMITS)


@dataclass(frozen=True)
class Case:
    board: Market
    packages: Packages
    vendors: dict[str, Supplier]
    benefits: dict[str, Preferences]


def market(seed: int, index: int, regime: str = "standard") -> Case:
    if seed == TRAIN_SEED or regime not in REGIMES or index < 0:
        raise ValueError("Use a held-out market")
    original = world(seed, index)
    # Independently index public package draws across splits. Regimes share draws.
    terms = packages(seed * 1000000 + index)
    if regime == "expensive":
        terms = replace(terms, order=replace(terms.order, annual_bps=3600, late_per_day=1200))
    elif regime == "tight":
        terms = replace(terms, order=replace(terms.order, latest_days=23, max_units=100))
    vendors = {k: v.supplier for k, v in original.vendors.items()}
    benefits = {name: preferences(seed, 3 * index + j, regime) for j, name in enumerate(vendors)}
    return Case(original.initial, terms, vendors, benefits)


@dataclass(frozen=True)
class Step:
    action: Proposal
    outcome: str
    reply: int | None
    elapsed: int | None = None


@dataclass(frozen=True)
class Result:
    cost: Cost
    walks: int
    trace: tuple[Step, ...]
    lead: int
    pay: int
    late: bool

    @property
    def winner(self) -> Proposal:
        return self.trace[-1].action

    @property
    def score(self) -> float:
        return self.cost.per_unit + EXIT_COST * self.walks


def play(case: Case, policy: Negotiator, allowed: Bundle = ISSUES, *, protect_target: bool = False) -> Result:
    limits = replace(policy.responses.limits, allowed=allowed, protect_target=protect_target)
    position = Book(case.board, case.packages, limits).start()
    return settle(case, policy, position)


def resolve_step(case: Case, position: Position, action: Proposal, *, timing_seed: int = 0) -> tuple[Step, Cost]:
    """Resolve one authorized proposal. Cost is conditional on purchase at this price."""
    contract = position.check(action)
    move = action.move
    q = position.board.check(move)
    if contract is None or q is None:
        units = case.packages.order.quantity
        return Step(action, "cover", None), Cost(units, units * move.price, 0, 0, units)
    cost = contract.cost(move.price)
    if not move.bid:
        return Step(action, "accept", None), cost
    vendor = case.benefits[q.seller].vendor(case.vendors[q.seller], q.local.opening, action.bundle)
    outcome, value = vendor.reply(q.local, move.price)
    elapsed = None
    if position.timing is not None and outcome != "deal":
        # Match the timed planner. Refusals replace counters only. Sampling by
        # seller and local turn pairs alternative policies without sharing RNG state.
        window = position.timing.get(q.seller)

        def draw(label: str, bps: int) -> bool:
            rng = Random(f"timing/{timing_seed}/{q.seller}/{q.local.turn}/{label}")
            return rng.randrange(BASIS_POINTS_PER_UNIT) < bps

        if outcome == "counter" and window.refusal_bps and draw("refusal", window.refusal_bps):
            outcome = "deadline"
        elapsed = window.reply_seconds
        if window.late_seconds is not None and draw("late", window.late_bps):
            elapsed = window.late_seconds
    return Step(action, outcome, value if outcome == "counter" else None, elapsed), cost


def settle(case: Case, policy: Negotiator, position: Position, *, timing_seed: int = 0) -> Result:
    """Use the same timing seed per paired case and vary it across independent cases."""
    trace = []
    walks = 0
    order = case.packages.order
    while True:
        action = policy(position)
        step, cost = resolve_step(case, position, action, timing_seed=timing_seed)
        trace.append(step)
        outcome, reply = step.outcome, step.reply
        if outcome == "cover":
            return Result(cost, walks, tuple(trace), order.target_days, order.target_days, False)
        if outcome in ("deal", "accept"):
            seller = action.move.seller
            assert seller is not None
            t = position.book.contracts[seller][action.bundle].terms
            return Result(cost, walks, tuple(trace), t.lead_days, t.pay_day, t.lead_days > order.target_days)
        walks += int(outcome == "walk")
        position = position.advance(action, reply, declined=outcome == "deadline", elapsed=step.elapsed)


def describe(case: Case, result: Result, allowed: Bundle, *, initial: Position | None = None) -> dict:
    """Provide the original position to replay a timed or already-started negotiation."""
    position = initial or Book(case.board, case.packages, replace(LIMITS, allowed=allowed)).start()
    rows = []
    for step in result.trace:
        p = step.action
        c = position.check(p)
        rows.append(
            dict(
                time=position.board.clock,
                seller=p.move.seller,
                price=p.move.price,
                bid=p.move.bid,
                bundle=p.bundle,
                units=c.cost(p.move.price).units if c else case.packages.order.quantity,
                pay=c.terms.pay_day if c else None,
                lead=c.terms.lead_days if c else None,
                outcome=step.outcome,
                reply=step.reply,
            )
        )
        if step.outcome in ("counter", "walk", "deadline"):
            if step.elapsed is not None:
                rows[-1]["elapsed"] = step.elapsed
            position = position.advance(p, step.reply, declined=step.outcome == "deadline", elapsed=step.elapsed)
    return dict(
        trace=rows,
        cash=result.cost.cash,
        funding=result.cost.funding,
        delay=result.cost.delay,
        economic=result.cost.per_unit,
        walks=result.walks,
    )
