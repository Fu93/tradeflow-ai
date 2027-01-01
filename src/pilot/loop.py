"""One local, human-confirmed negotiation. No polling, messaging or automatic purchases."""

from __future__ import annotations

from dataclasses import replace

from src.engine.exchange import Negotiator, Proposal
from src.engine.packages import natural
from src.engine.reading import profile
from src.pilot.review import confidence_for, decision_record, prepare, response_model


class QuoteLoop:
    """Recalculate immediately after a confirmed response to a specific public bid.

    Use a fresh confirmed snapshot when the mandate, supplier set, fees or validity terms change.
    A transition consumes one buyer turn, independent of wall time.
    """

    def __init__(self, snapshot, plan, now, *, demo=False):
        self.pos, self.order, self.excluded = prepare(snapshot, plan, now, demo=demo)
        self.strategy = plan.get("strategy", "rc2")
        self.agent = Negotiator(response_model(self.strategy), plan["exit_cost"])
        self.currency = plan["currency"]
        self.demo = demo
        self.closed = False
        self.ranked = self.agent.rank(self.pos)

    def current(self):
        if self.closed:
            return dict(closed=True, automatic_execution=False)
        pos = self.pos
        best = self.ranked[0]
        move = best.proposal.move
        extra = {}
        if self.strategy == "adaptive":
            extra["confidence"] = confidence_for(self.agent.responses, pos, best.proposal)
        return dict(
            **extra,
            closed=False,
            review_required=True,
            automatic_execution=False,
            demo=self.demo,
            strategy=self.strategy,
            currency=self.currency,
            clock=pos.board.clock,
            as_of=pos.timing.now,
            valid_until_exclusive=pos.timing.valid_until(pos.board.clock) if pos.board.quotes else None,
            profiles={q.seller: profile(q.local) for q in pos.board.quotes},
            excluded=dict(self.excluded),
            suggestion=dict(
                action="bid" if move.bid else "accept" if move.seller else "cover",
                seller=move.seller,
                price=move.price,
                terms=list(best.proposal.bundle),
            ),
            expected_cost=round(best.expected * self.order.quantity),
            risk_charge=round(best.exits * self.agent.walk_cost * self.order.quantity),
        )

    def explain(self):
        if self.closed or not self.pos.board.quotes:
            raise ValueError("No active negotiation")
        data = decision_record(self.pos, self.order, self.agent.walk_cost, self.currency, strategy=self.strategy)
        data.update(
            demo=self.demo,
            recorded_at=self.pos.timing.now,
            valid_until_exclusive=self.pos.timing.valid_until(self.pos.board.clock),
        )
        if self.excluded:
            data["excluded"] = dict(self.excluded)
        return data

    def receive(self, sent: Proposal, *, clock: int, at: int, event: str, price=None, hold=None):
        """The caller supplies the actual authorized action and the confirmed response time."""
        natural(clock, at)
        pos = self.pos
        if self.closed or clock != pos.board.clock or at < pos.timing.now:
            raise ValueError("Closed order, stale response or invalid timestamp")
        if not isinstance(sent, Proposal) or sent not in [d.proposal for d in self.ranked]:
            raise ValueError("Unranked action")
        pos.check(sent)
        if event == ("deal" if sent.move.bid else "purchase"):
            if price is not None or hold is not None:
                raise ValueError("Settlement must match the confirmed action")
            if not sent.move.bid and sent.move.seller and at >= pos.timing.get(sent.move.seller).expires_at:
                raise ValueError("Expired purchase")
            self.closed = True
            self.ranked = []
            return self.current()
        if not sent.move.bid or event not in ("counter", "decline", "exit"):
            raise ValueError("Expected a bid response")
        if (event == "counter" and type(price) is not int) or (event != "counter" and price is not None):
            raise ValueError("Only counters carry a new price")
        if hold is not None:
            if event != "decline":
                raise ValueError("Only a plain refusal can confirm the old price")
            windows = tuple(replace(w, hold=hold) if w.seller == sent.move.seller else w for w in pos.timing.windows)
            pos = replace(pos, timing=replace(pos.timing, windows=windows))
        after = pos.advance(sent, price, declined=event == "decline", elapsed=at - pos.timing.now)
        ranked = self.agent.rank(after)
        live = {q.seller for q in after.board.quotes}
        for w in pos.timing.windows:
            if w.seller not in live:
                self.excluded[w.seller] = (
                    "exit"
                    if w.seller == sent.move.seller and event == "exit"
                    else ("expired" if w.expires_at <= at else "unheld")
                )
        self.pos, self.ranked = after, ranked
        return self.current()
