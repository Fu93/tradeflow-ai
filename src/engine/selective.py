"""v3.8 shadow strategy. At most one non-binding question before the price clock."""

from __future__ import annotations
from dataclasses import dataclass
from src.engine.exchange import Book, Negotiator, Position, Proposal, Decision
from src.engine.inquiry import Channel, conservative
from src.engine.packages import natural
from src.config.heuristics import PILOT_STRONG_REPLY, PILOT_WEAK_REPLY
from src.engine.response_table import Menus, load

VOLUME = ("volume",)
DISCOUNT = 700


@dataclass(frozen=True)
class Opportunity:
    proposal: Proposal
    strong_gain: float
    weak_gain: float
    question_value: float


class Probe(Negotiator):
    """Evaluate volume only as a first action. All later uncommitted menus stay conservative."""

    def options(self, position, quote, *, rival):
        if rival:
            return tuple(b for b in position.options(quote) if b != VOLUME)
        return (VOLUME,) if VOLUME in position.book.contracts[quote.seller] else ()


class Strategy(Negotiator):
    def __init__(self, menu, penalty, opening):
        super().__init__(menu, penalty)
        self.opening = opening

    def __call__(self, position):
        if not position.board.clock:
            position.check(self.opening)
            return self.opening
        return super().__call__(position)


class Review:
    def __init__(self, book: Book, penalty: int, channel: Channel, muted: tuple[str, ...] = ()):
        natural(penalty)
        self.channel = channel
        self.book = book
        self.strong = Menus(load(), "strong")
        self.penalty = penalty
        self.reference = conservative(book)
        self.baseline: Decision = Negotiator(self.strong, penalty).rank(self.reference.start())[0]
        self.opportunity: Opportunity | None = None
        if not channel.free_window:
            self.reason = "timing"
        elif channel.charge > min(50, channel.budget):
            self.reason = "cost"
        else:
            self.opportunity = self.screen(muted)
            self.reason = "ask" if self.opportunity else "insufficient_value"

    def screen(self, muted):
        def rank(menu):
            return {
                d.proposal: d.score
                for d in Probe(menu, self.penalty).rank(self.book.start())
                if d.proposal.move.bid and d.proposal.move.seller not in muted
            }

        high = rank(self.strong)
        reference = self.baseline.score
        if not any(v < reference for v in high.values()):
            return None
        low = rank(Menus(load(), "weak"))
        options = []
        for proposal, score in high.items():
            if score >= reference or proposal not in low:
                continue
            c = self.book.contracts[proposal.move.seller][VOLUME]
            order = c.packages.order
            if c.terms.lead_days > order.target_days or c.terms.pay_day < c.terms.lead_days:
                continue
            # Values are modeled score changes in cents per order. Use joint
            # probabilities for an affirmative response in each value regime.
            n = order.quantity
            up = (reference - score) * n
            down = (reference - low[proposal]) * n
            value = PILOT_STRONG_REPLY * up + PILOT_WEAK_REPLY * down - self.channel.charge
            if value > 0 and down >= -30 * n and up > down:
                options.append(Opportunity(proposal, up, down, value))
        return max(options, key=lambda x: x.question_value, default=None)

    def strategy(self, answer: str | None = None) -> tuple[Position, Strategy]:
        if self.opportunity:
            if answer not in ("left", "right", "silent"):
                raise ValueError("Explicit answer required")
        elif answer is not None:
            raise ValueError("Unrequested response")
        selected = conservative(self.book)
        opening = self.baseline.proposal
        if answer == "left" and self.opportunity:
            opening = self.opportunity.proposal
            name = opening.move.seller
            if name is None:
                raise ValueError("Missing seller")
            selected.contracts[name][VOLUME] = self.book.contracts[name][VOLUME]
        return selected.start(), Strategy(self.strong, self.penalty, opening)
