"""Value the buyer's downside at the end of each path, relative to buying now."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cache
from math import fsum

from src.config.heuristics import BASIS_POINTS_PER_UNIT, DOWNSIDE_BPS, OPT_TOL, V3_DEPTH
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.exchange import Decision, Negotiator, Position, Proposal, downside_blocked, purchase, risk_blocked
from src.engine.market import Move


class DynamicMenus(AcceptanceMenus):
    """The same forecasts as acceptance. Only the objective changes."""

    strategy = "dynamic"


@dataclass(frozen=True)
class RiskDecision(Decision):
    """Money is in minor units per required unit, including the cost of surplus stock."""

    anchor: float
    loss: float
    probability: float
    worst: float
    weight_bps: int

    def exposure(self, units: int) -> dict:
        return dict(
            anchor=round(self.anchor * units),
            loss=self.loss * units,
            probability=self.probability,
            worst=round(self.worst * units),
            premium=self.loss * units * self.weight_bps / BASIS_POINTS_PER_UNIT,
            weight_bps=self.weight_bps,
        )


class DynamicNegotiator(Negotiator):
    """Re-anchor on an observed turn, never inside that turn's two-step projection."""

    def __init__(self, responses, weight_bps=DOWNSIDE_BPS):
        if type(weight_bps) is not int or not 0 <= weight_bps <= BASIS_POINTS_PER_UNIT:
            raise ValueError("Expected a downside weight between zero and one in basis points")
        super().__init__(responses, 0)
        self.weight_bps = weight_bps
        self.weight = weight_bps / BASIS_POINTS_PER_UNIT

    def immediate(self, pos: Position, anchor: float | None = None) -> RiskDecision:
        direct = purchase(pos)
        if anchor is None:
            anchor = direct.expected
        loss = max(0, direct.expected - anchor)
        return RiskDecision(
            direct.proposal,
            direct.expected,
            0,
            direct.expected + self.weight * loss,
            anchor,
            loss,
            int(loss > 0),
            loss,
            self.weight_bps,
        )

    def rank(self, position: Position, *, lookahead: bool = True, anchor: float | None = None) -> list[Decision]:
        self._check_limits(position)
        first = self.immediate(position, anchor)
        base = first.anchor
        board = position.board
        if board.clock == V3_DEPTH:
            return [first]
        further = lookahead and board.clock + 1 < V3_DEPTH
        timing = position.timing
        decisions: list[Decision] = [first]
        continuations = {}

        @cache
        def cost(name, bundle, price):
            return position.book.contracts[name][bundle].cost(price).per_unit

        def standing(q):
            return cost(q.seller, position.locked.get(q.seller, ()), q.local.ask)

        def alive(q, wait):
            if timing:
                return timing.now + wait < timing.get(q.seller).expires_at
            return q.through > board.clock

        def future(p, ask, declined, wait):
            after = position.advance(p, ask, declined=declined, elapsed=wait)
            key = (after.board, after.timing, tuple(sorted(after.locked.items())))
            if key not in continuations:
                continuations[key] = self.rank(after, lookahead=False, anchor=base)[0]
            return continuations[key]

        for q in board.quotes:
            if downside_blocked(position, q):
                continue
            window = timing.get(q.seller) if timing else None
            refusal = window.refusal_bps / BASIS_POINTS_PER_UNIT if window else 0
            waits = []
            for wait, chance in window.waits() if window else ((None, 1),):
                alternatives = [standing(other) for other in board.quotes if other != q and alive(other, wait)]
                outside = min([board.emergency, *alternatives])
                keep = alive(q, wait)
                held = keep and window and window.hold == "confirmed"
                waits.append((wait, chance, outside, keep, min(outside, standing(q)) if held else outside))

            for bundle in self.options(position, q, rival=False):
                name = q.seller
                for price, accept, walk, counters in self.menu(name, q.local, bundle):
                    if risk_blocked(position, q, price):
                        continue
                    p = Proposal(Move(name, price, True), bundle)
                    if refusal:
                        counters = tuple((m * (1 - refusal), a) for m, a in counters)
                    decline = 1 - fsum([accept, walk, *(m for m, _ in counters)])
                    if decline < -OPT_TOL:
                        raise ValueError("Negative non-deal probability")
                    decline = decline if decline > OPT_TOL else 0
                    paid = cost(name, bundle, price)
                    amount, exits = accept * paid, walk
                    loss = accept * max(0, paid - base)
                    probability = accept if paid > base else 0
                    worst = max(0, paid - base) if accept else 0
                    for wait, chance, outside, keep, refused in waits:
                        paths = [(walk, None, False), (decline, None, True)]
                        paths.extend((m, ask, False) for m, ask in counters)
                        for mass, ask, declined in paths:
                            if not mass:
                                continue
                            weight = chance * mass
                            if further:
                                nxt = future(p, ask, declined, wait)
                                amount += weight * nxt.expected
                                exits += weight * nxt.exits
                                loss += weight * nxt.loss
                                probability += weight * nxt.probability
                                worst = max(worst, nxt.worst)
                            else:
                                total = refused if declined else outside
                                if ask is not None and keep:
                                    total = min(outside, cost(name, bundle, ask))
                                amount += weight * total
                                if total > base:
                                    probability += weight
                                    loss += weight * (total - base)
                                    worst = max(worst, total - base)
                    decisions.append(
                        RiskDecision(
                            p,
                            amount,
                            exits,
                            amount + self.weight * loss,
                            base,
                            loss,
                            min(1, probability),
                            worst,
                            self.weight_bps,
                        )
                    )
        return self._sorted(decisions)
