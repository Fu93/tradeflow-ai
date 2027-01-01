"""Adaptive non-binding RFQ comparisons. Only public terms and observed choices enter the buyer."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, product
from math import exp

from src.config.heuristics import BASIS_POINTS_PER_UNIT
from src.engine.exchange import ISSUES, Book, Bundle, Contract, Negotiator, Position, Responses
from src.engine.v3 import State


@dataclass(frozen=True)
class Question:
    """Left concession at a requested discount vs right concession at ask (None = unchanged)."""

    left: str
    right: str | None
    discount_bps: int


@dataclass(frozen=True)
class Observation:
    question: Question
    answer: str  # left, right, silent


@dataclass(frozen=True)
class Belief:
    means: tuple[float, ...]
    top: tuple[float, ...]
    question: Question | None


@dataclass(frozen=True)
class Model:
    support: tuple[tuple[int, ...], ...]
    thresholds: tuple[int, ...]
    scale: float
    lapse: float
    hurdle: tuple[int, ...]
    fixed_order: tuple[Question, ...] = ()

    def __post_init__(self):
        if (
            len(self.hurdle) != len(ISSUES)
            or len(self.support) != len(ISSUES)
            or not all(self.support)
            or not self.thresholds
        ):
            raise ValueError("Missing preference grid")
        if not 0 < self.lapse < 1 or not 0 < self.scale < float("inf"):
            raise ValueError("Invalid choice noise")
        if len(set(self.thresholds)) < 2 or any(
            type(x) is not int or not 0 < x < BASIS_POINTS_PER_UNIT for x in self.thresholds
        ):
            raise ValueError("Invalid comparison discounts")
        if any(
            type(x) is not int or not 0 <= x <= BASIS_POINTS_PER_UNIT
            for grid in (*self.support, self.hurdle)
            for x in grid
        ):
            raise ValueError("Invalid preference support")

    @lru_cache  # noqa: B019 - bounded cache of frozen parameters and anonymous answers only
    def infer(self, issues: Bundle, history: tuple[Observation, ...] = ()) -> Belief:
        budget = max(2, len(issues))
        if not issues or tuple(i for i in ISSUES if i in issues) != issues or len(history) > budget:
            raise ValueError("Invalid comparison menu or history")
        if history:
            step = history[-1]
            expected = self.infer(issues, history[:-1]).question
            if expected is None or step.question != expected or step.answer not in ("left", "right", "silent"):
                raise ValueError("Unexpected comparison or answer")
            if step.answer == "silent":
                prior = self.infer(issues, history[:-1])
                return Belief(prior.means, prior.top, None)

        grid = list(product(*(self.support[ISSUES.index(i)] for i in issues)))
        choices = [Question(i, j, 0) for i, j in combinations(issues, 2)]
        prices = [Question(i, None, d) for i in issues for d in self.thresholds]
        questions = choices if choices and not history else choices + prices

        def likelihood(q: Question, values: tuple[int, ...]) -> float:
            right = values[issues.index(q.right)] if q.right else 0
            gap = values[issues.index(q.left)] - right - q.discount_bps
            p = 1 / (1 + exp(-abs(gap) / self.scale))
            return self.lapse / 2 + (1 - self.lapse) * (p if gap >= 0 else 1 - p)

        weights = [1.0] * len(grid)
        for row in history:
            questions.remove(row.question)
            for j, values in enumerate(grid):
                p = likelihood(row.question, values)
                weights[j] *= p if row.answer == "left" else 1 - p
        total = sum(weights)
        weights = [w / total for w in weights]
        means = tuple(sum(w * x for w, x in zip(weights, col, strict=True)) for col in zip(*grid, strict=True))
        top = tuple(
            sum(w / v.count(max(v)) for w, v in zip(weights, grid, strict=True) if v[i] == max(v))
            for i in range(len(issues))
        )

        def gain(q: Question) -> float:
            # Trace of the covariance of posterior means, via the law of total variance.
            joint = [w * likelihood(q, v) for w, v in zip(weights, grid, strict=True)]
            prob = sum(joint)
            return sum(
                (sum(w * x for w, x in zip(joint, col, strict=True)) - prob * mean) ** 2
                for col, mean in zip(zip(*grid, strict=True), means, strict=True)
            ) / (prob * (1 - prob))

        if self.fixed_order and history and len(history) < budget:
            # Matched non-adaptive control. Keep the common opener, ignore previous choices when asking.
            ask = next((q for q in self.fixed_order if q in questions), None)
            if ask is None:
                raise ValueError("Incomplete fixed comparison schedule")
            return Belief(means, top, ask)
        if len(issues) == len(ISSUES) and len(history) == 1:
            first = history[0]
            winner = first.question.left if first.answer == "left" else first.question.right
            questions = [q for q in questions if q.right and winner in (q.left, q.right)]
        if history and len(history) == budget - 1:
            # Ask about absolute willingness to discount after the head-to-head round(s).
            questions = [q for q in questions if not q.right]
        ask = max(questions, key=gain, default=None) if len(history) < budget else None
        return Belief(means, top, ask)


def available(book: Book, name: str) -> Bundle:
    return tuple(i for i in ISSUES if (i,) in book.contracts[name])


class Informed(Negotiator):
    """Use credit-specific forecasts without touching the shared response cache."""

    def __init__(self, base: Negotiator, overrides: dict[tuple[str, Bundle], Responses]):
        super().__init__(base.responses, base.walk_cost)
        self.overrides = overrides

    def menu(self, seller: str, state: State, bundle: Bundle):
        return self.overrides.get((seller, bundle), self.responses).menu(state, bundle)


def prepare(
    book: Book,
    base: Negotiator,
    model: Model,
    tables: dict[int, Responses],
    histories: dict[str, tuple[Observation, ...]],
    *,
    blind: bool = False,
) -> tuple[Position, Negotiator]:
    """Provision a per-order subset of authorized contracts, falling back locally on silence."""
    if histories.keys() - book.contracts.keys() or (blind and histories):
        raise ValueError("Unexpected supplier history")
    scoped = copy(book)
    scoped.contracts = {}
    overrides: dict[tuple[str, Bundle], Responses] = {}
    for name, catalog in book.contracts.items():
        options: dict[Bundle, Contract] = {(): catalog[()]}
        issues = available(book, name)
        history = histories.get(name, ())
        if issues and (blind or history):
            belief = model.infer(issues, history)
        elif history:
            raise ValueError("No eligible terms")
        if issues and (blind or any(h.answer != "silent" for h in history)):
            for issue, value in zip(issues, belief.means, strict=True):
                b = (issue,)
                level = min(tables, key=lambda k: abs(k - value))
                contract = catalog[b]
                if not (issue == "delivery" and contract.terms.lead_days <= contract.packages.order.target_days):
                    if value < model.hurdle[ISSUES.index(issue)]:
                        continue
                options[b] = catalog[b]
                overrides[name, b] = tables[level]
        elif ("delivery",) in catalog:
            slack = catalog["delivery",]
            if slack.terms.lead_days <= slack.packages.order.target_days:
                options["delivery",] = slack
        scoped.contracts[name] = options
    return scoped.start(), Informed(base, overrides)
