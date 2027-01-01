"""Synthetic single-award markets. Private seller draws never enter a buyer's input."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, replace
from random import Random

from src.engine.adaptive import Observations, Planner
from src.engine.market import Coordinator, Market, Move, Quote, RangeModel
from src.engine.v3 import State
from src.sim.adaptive import MINIMUM, TRAIN_CASES, TRAIN_SEED, WALK_COST
from src.sim.arena import Supplier, fixed, scenario

Buyer = Callable[[Market], Move]
EXIT_COST = 1000 * WALK_COST
SCHEDULE = (80, 95, 100)  # lowest mean cash cost on the 3201 development split
TACTICS = ("original", "patient", "clearance", "hold", "midpoint")


def fit(cases: int = TRAIN_CASES) -> RangeModel:
    """Same randomized public trajectories as v3.1, with training-only simulator labels."""
    rng = Random(f"explore/{TRAIN_SEED}")
    pooled = Observations(width=3, bins=4)
    groups: dict[str, Observations] = defaultdict(lambda: Observations(width=3, bins=4))
    for i in range(cases):
        state, seller = scenario(TRAIN_SEED, i)
        while True:
            bids = [a.price for a in state.actions() if a.kind == "bid"]
            if not bids:
                break
            bid = rng.choice(bids)
            outcome, price = seller.reply(state, bid)
            for table in (pooled, groups[seller.style]):
                table.add(state, bid, outcome, price if outcome == "counter" else None)
            if outcome != "counter":
                break
            state = state.after(bid, price)
    return RangeModel(
        pooled.fit(minimum=MINIMUM, walk_cost=WALK_COST),
        {name: data.fit(minimum=MINIMUM, walk_cost=WALK_COST) for name, data in sorted(groups.items())},
        bins=pooled.bins,
    )


@dataclass(frozen=True)
class Vendor:
    supplier: Supplier
    tactic: str = "original"

    def respond(self, state: State, price: int) -> tuple[str, int]:
        s = self.supplier
        if self.tactic == "patient":
            s = replace(s, patience=0.95, flexibility=0.18)
        elif self.tactic == "clearance":
            s = replace(s, holdout=0, flexibility=0.8)
        elif self.tactic == "hold":
            s = replace(s, holdout=0.92, flexibility=0.1)
        elif self.tactic not in TACTICS and self.tactic != "rounded":
            raise ValueError("Unknown seller tactic")
        outcome, value = s.reply(state, price)
        if self.tactic == "midpoint" and outcome == "counter":
            value = max(s.floor, (state.ask + price + 1) // 2)
        if self.tactic == "rounded" and outcome == "counter":
            offset = round(4 * s.draws[state.turn][2]) - 2
            value = min(state.ask, max(s.floor, price + 1, (state.ask + price + 1) // 2 + offset))
        return outcome, value


@dataclass(frozen=True)
class World:
    initial: Market
    vendors: dict[str, Vendor]

    def opponent(self, seat: str, tactic: str) -> World:
        return World(self.initial, {**self.vendors, seat: replace(self.vendors[seat], tactic=tactic)})


def world(seed: int, index: int, regime: str = "standard") -> World:
    if regime not in ("standard", "short", "shared", "midpoint", "rounded"):
        raise ValueError("Unknown market regime")
    rng = Random(f"market/{seed}/{index}")
    vendors = {}
    quotes = []
    for j, name in enumerate("ABC"):
        opening = rng.randrange(910, 1100, 10)
        expiry = rng.randint(1, 3)
        if regime == "short":
            expiry -= 1
        _, seller = scenario(seed, 3 * index + j)
        if regime == "shared" and j:
            _, shared = scenario(seed, 3 * index)
            seller = replace(shared, draws=seller.draws)
        seller = replace(seller, floor=round(opening * seller.floor / 1000))
        vendors[name] = Vendor(seller, regime if regime in ("midpoint", "rounded") else "original")
        quotes.append(Quote(name, expiry, State(opening, 1200, (1200,) * 4)))
    return World(Market(0, tuple(quotes), 1200, 1200), vendors)


@dataclass(frozen=True)
class Result:
    cost: int
    winner: str | None
    walks: int
    trace: tuple[tuple[Move, str, int | None], ...]

    @property
    def score(self) -> float:
        return self.cost + EXIT_COST * self.walks


def play(case: World, buyer: Buyer, *, terminal: Buyer = Market.buy) -> Result:
    board = case.initial
    trace: list[tuple[Move, str, int | None]] = []
    walks = 0
    while True:
        move = terminal(board) if board.clock == 3 else buyer(board)
        q = board.check(move)
        if q is None or not move.bid:
            trace.append((move, "cover" if q is None else "accept", None))
            return Result(move.price, move.seller, walks, tuple(trace))
        outcome, value = case.vendors[q.seller].respond(q.local, move.price)
        reply = value if outcome == "counter" else None
        trace.append((move, outcome, reply))
        if outcome == "deal":
            return Result(move.price, q.seller, walks, tuple(trace))
        walks += int(outcome == "walk")
        board = board.advance(move, reply)


def cheapest(board: Market) -> Quote:
    return min(board.quotes, key=lambda q: (q.local.ask, q.seller))


def ladder(schedule: tuple[int, ...]) -> Buyer:
    """Apply the global concession schedule to the cheapest live seller."""
    steps = [fixed(p) for p in schedule]

    def policy(board: Market) -> Move:
        if not board.quotes or board.clock >= len(steps):
            return board.buy()
        q = cheapest(board)
        action = steps[board.clock](q.local)
        return Move(q.seller, action.price, True) if action.kind == "bid" else board.buy()

    return policy


def local_policy(planner: Planner) -> Buyer:
    """V3.1 on the cheapest live quote. Rivals remain static until their stated expiry."""

    def policy(board: Market) -> Move:
        if not board.quotes:
            return board.buy()
        q = cheapest(board)
        prices = []
        for t in range(4):
            clock = board.clock + t - q.local.turn
            prices.append(min([board.emergency] + [r.local.ask for r in board.quotes if r != q and r.through >= clock]))
        action = planner(replace(q.local, cover=tuple(prices)))
        return Move(q.seller, action.price, True) if action.kind == "bid" else board.buy()

    return policy


def buyers(model: RangeModel, schedule: tuple[int, ...]) -> dict[str, Buyer]:
    return {
        "buy_now": Market.buy,
        "trained_ladder": ladder(schedule),
        "local_v31": local_policy(model.pooled),
        "one_step": Coordinator(model, depth=1, walk_cost=EXIT_COST),
        "prior_only": Coordinator(model, update=False, walk_cost=EXIT_COST),
        "joint": Coordinator(model, walk_cost=EXIT_COST),
    }
