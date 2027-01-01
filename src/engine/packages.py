"""Price confirmed packages without changing the seller's bid grid."""

from __future__ import annotations

from dataclasses import dataclass, replace

from src.config.heuristics import BASIS_POINTS_PER_UNIT, PACKAGE_YEAR_DAYS
from src.engine.market import Market


def natural(*values: int) -> None:
    if any(type(n) is not int or n < 0 for n in values):
        raise ValueError("Expected nonnegative integer terms")


@dataclass(frozen=True)
class Terms:
    moq: int
    freight: int  # fixed per order, including other confirmed fixed fees
    lead_days: int
    pay_day: int  # days from order to full payment

    duty_bps: int = 0

    def __post_init__(self) -> None:
        natural(self.moq, self.freight, self.lead_days, self.pay_day, self.duty_bps)
        if not self.moq:
            raise ValueError("Missing MOQ")


@dataclass(frozen=True)
class Cost:
    units: int
    cash: int
    funding: int
    delay: int
    required: int

    @property
    def per_unit(self) -> float:
        return (self.cash + self.funding + self.delay) / self.required


@dataclass(frozen=True)
class Order:
    quantity: int
    max_units: int
    budget: int
    target_days: int
    latest_days: int
    annual_bps: int
    late_per_day: int  # minor units per whole order

    def __post_init__(self) -> None:
        natural(
            self.quantity,
            self.max_units,
            self.budget,
            self.target_days,
            self.latest_days,
            self.annual_bps,
            self.late_per_day,
        )
        if (
            not self.quantity
            or self.quantity > self.max_units
            or not self.budget
            or self.target_days > self.latest_days
        ):
            raise ValueError("Invalid purchase mandate")

    def cost(self, terms: Terms, price: int, *, credit_day: int = 0) -> Cost:
        natural(price, credit_day)
        units = max(self.quantity, terms.moq)
        goods = units * price
        subtotal = goods + terms.freight
        # Same taxable base as desk.landed_unit_cost. Round once, up to an invoice cent.
        cash = subtotal + (subtotal * terms.duty_bps + BASIS_POINTS_PER_UNIT - 1) // BASIS_POINTS_PER_UNIT
        if not price or cash > self.budget or units > self.max_units or terms.lead_days > self.latest_days:
            raise ValueError("Package exceeds mandate")
        # ACT/365 through receipt or the forfeited credit date, whichever is later.
        denominator = PACKAGE_YEAR_DAYS * BASIS_POINTS_PER_UNIT
        funding = -(
            -(goods * self.annual_bps * max(0, max(terms.lead_days, credit_day) - terms.pay_day)) // denominator
        )
        delay = self.late_per_day * max(0, terms.lead_days - self.target_days)
        return Cost(units, cash, funding, delay, self.quantity)


@dataclass(frozen=True)
class Packages:
    order: Order
    terms: dict[str, Terms]

    def __call__(self, seller: str, price: int) -> float:
        return self.order.cost(self.terms[seller], price).per_unit

    def feasible(self, board: Market) -> Market:
        if board.emergency * self.order.quantity > self.order.budget:
            raise ValueError("Emergency cover exceeds budget")
        live = []
        for q in board.quotes:
            if q.seller not in self.terms:
                raise ValueError("Missing confirmed terms")
            if q.local.ask > board.ceiling:
                continue
            try:
                self(q.seller, q.local.ask)
            except ValueError:
                continue
            live.append(q)
        return replace(board, quotes=tuple(live))
