"""Set one transparent downside preference at the start of each observed turn."""

from __future__ import annotations

from dataclasses import dataclass

from src.config.heuristics import BASIS_POINTS_PER_UNIT
from src.engine.downside import DynamicMenus, DynamicNegotiator
from src.engine.exchange import Decision, Negotiator, Position, purchase
from src.engine.packages import natural


@dataclass(frozen=True)
class Appetite:
    """Buyer inputs. A soft reference loss in whole-order cents, separate from max_extra."""

    critical: bool
    loss_tolerance: int

    def __post_init__(self) -> None:
        natural(self.loss_tolerance)
        if type(self.critical) is not bool:
            raise ValueError("Specify whether losing supply would disrupt operations")

    @classmethod
    def parse(cls, value: dict) -> Appetite:
        if type(value) is not dict or set(value) != {"critical", "loss_tolerance"}:
            raise ValueError("Expected critical and loss_tolerance")
        return cls(**value)

    def assess(self, pos: Position) -> dict:
        """Stress the current lowest-cost supplier once, using live public terms only."""
        timing = pos.timing
        if timing is None:
            raise ValueError("Appetite requires confirmed quote windows")
        base = purchase(pos)
        order = pos.book.order
        seller = base.proposal.move.seller
        direct = round(base.expected * order.quantity)
        emergency = pos.board.emergency * order.quantity
        fallback, wait = emergency, 0
        slack = None
        alternatives = []
        details = []
        if seller is not None:
            lead = pos.book.contracts[seller][base.proposal.bundle].terms.lead_days
            slack = order.target_days - lead
            wait = max(seconds for seconds, _ in timing.get(seller).waits())
            for q in pos.board.quotes:
                name = q.seller
                if name == seller:
                    continue
                contract = pos.book.contracts[name][pos.locked.get(name, ())]
                cost = contract.cost(q.local.ask)
                total = cost.cash + cost.funding + cost.delay
                active = timing.now + wait < timing.get(name).expires_at
                on_time = contract.terms.lead_days <= order.target_days
                affordable = total <= min(emergency, direct + self.loss_tolerance)
                if active:
                    fallback = min(fallback, total)
                    if on_time and affordable:
                        alternatives.append(name)
                details.append(dict(seller=name, total=total, active=active, on_time=on_time, affordable=affordable))

        # Stress only a delivery promise still worth protecting. A full allowed
        # extension's worth of slack absorbs the modeled delivery concession.
        tight = slack is not None and 0 <= slack < pos.book.limits.later_days
        gap = fallback - direct
        exposure = gap * (2 if self.critical else 1)
        buffer = self.loss_tolerance * (1 + len(alternatives)) * (1 if tight else 2)
        # Integer half-up rounding. No exposure, including the 0/0 case, needs no premium.
        denominator = exposure + buffer
        weight = (BASIS_POINTS_PER_UNIT * exposure + denominator // 2) // denominator if gap else 0
        return dict(
            critical=self.critical,
            loss_tolerance=self.loss_tolerance,
            seller=seller,
            immediate=direct,
            wait_seconds=wait,
            fallback=fallback,
            gap=gap,
            alternatives=alternatives,
            rivals=details,
            slack_days=slack,
            tight=tight,
            extension_days=pos.book.limits.later_days,
            exposure=exposure,
            buffer=buffer,
            weight_bps=weight,
        )


class AppetiteNegotiator(Negotiator):
    """Only observed replies reprice risk. All simulated continuations share the root weight."""

    def __init__(self, responses: DynamicMenus, appetite: Appetite):
        super().__init__(responses, 0)
        self.appetite = appetite

    def rank(self, position: Position, *, lookahead: bool = True) -> list[Decision]:
        evidence = self.appetite.assess(position)
        return DynamicNegotiator(self.responses, evidence["weight_bps"]).rank(position, lookahead=lookahead)
