"""One local, human-confirmed negotiation. No polling, messaging or automatic purchases."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import replace

from src.engine.drift import Observation, Window as MarketWindow, opening
from src.config.heuristics import DRIFT_WINDOW
from src.engine.joint import JointMenus, observe
from src.engine.trust import TrustMenus
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.exchange import Negotiator, Proposal
from src.engine.packages import natural
from src.engine.reading import profile
from src.pilot.review import confidence_for, decision_record, prepare, response_model


class QuoteLoop:
    """Recalculate immediately after a confirmed response to a specific public bid.

    Use a fresh confirmed snapshot when the mandate, supplier set, fees or validity terms change.
    A transition consumes one buyer turn, independent of wall time.
    """

    def __init__(self, snapshot, plan, now, *, demo=False, market: MarketWindow | JointMenus | None = None):
        self.pos, self.order, self.excluded = prepare(snapshot, plan, now, demo=demo)
        self.strategy = plan.get("strategy", "rc2")
        self.market = market
        self.first_seat: str | None = None
        self.first_reply: Observation | None = None
        self.closed_at: int | None = None
        model = response_model(self.strategy, market)
        self.agent = (
            PayoffAgent(model, plan["exit_cost"])
            if isinstance(model, PayoffMenus)
            else Negotiator(model, plan["exit_cost"])
        )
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
        if isinstance(self.market, JointMenus):
            extra["market"] = self.market.report(pos)
        elif self.market is not None:
            extra["market"] = self.market.explain()
        expected, exits = best.expected * self.order.quantity, best.exits
        if isinstance(self.agent, PayoffAgent):
            extra["payoff"] = deepcopy(self.agent.last)
            expected, exits = self.agent.totals(best, self.order.quantity)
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
            expected_cost=round(expected),
            risk_charge=round(exits * self.agent.walk_cost * self.order.quantity),
        )

    def explain(self):
        if self.closed or not self.pos.board.quotes:
            raise ValueError("No active negotiation")
        data = decision_record(
            self.pos, self.order, self.agent.walk_cost, self.currency, strategy=self.strategy, market=self.market
        )
        data.update(
            demo=self.demo,
            recorded_at=self.pos.timing.now,
            valid_until_exclusive=self.pos.timing.valid_until(self.pos.board.clock),
        )
        if self.excluded:
            data["excluded"] = dict(self.excluded)
        return data

    def _opening(self, pos, sent, event, price=None):
        if self.market is None or pos.board.clock != 0 or not sent.move.bid:
            return
        if isinstance(self.market, JointMenus):
            q = pos.board.check(sent.move)
            self.first_reply = observe(q.local, sent.move.price, sent.bundle, event, price)
            self.first_seat = q.seller if self.first_reply else None
        else:
            self.first_reply = opening(pos, sent, event, price)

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
            self._opening(pos, sent, event)
            self.closed_at = at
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
        self._opening(pos, sent, "walk" if event == "exit" else event, price)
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


class MarketSession:
    """Opt-in, in-memory stream for one buyer, product group, volume and currency.

    Start a separate instance for unrelated suppliers or product groups. Only closed
    orders affect later decisions. Order IDs stay here for duplicate protection.
    """

    def __init__(self, *, demo: bool = False) -> None:
        self._window = MarketWindow()
        self._current: QuoteLoop | None = None
        self._completed: set[str] = set()
        self._last_time = 0
        self._scope: tuple[str, int] | None = None
        self._demo = demo

    def evidence(self):
        return self._window.explain()

    def start(self, snapshot, plan, now):
        return self._start(snapshot, plan, now, "stream", self._window)

    def _start(self, snapshot, plan, now, strategy, model):
        if self._current is not None:
            raise ValueError("Finish the current order first")
        if now < self._last_time or plan["deal_id"] in self._completed:
            raise ValueError("Stale or duplicate order")
        if plan.get("strategy", strategy) != strategy:
            raise ValueError(f"Expected {strategy} strategy")
        loop = QuoteLoop(snapshot, dict(plan, strategy=strategy), now, demo=self._demo, market=model)
        scope = (loop.currency, loop.order.quantity)
        if self._scope is not None and scope != self._scope:
            raise ValueError("Use a separate market for this currency or volume")
        self._scope = scope
        self._deal = plan["deal_id"]
        self._current = loop
        return loop

    def _remember(self, loop):
        self._window = self._window.after(loop.first_reply)

    def finish(self):
        loop = self._current
        if loop is None or not loop.closed or loop.closed_at is None:
            raise ValueError("Only a confirmed closed order can enter market history")
        self._remember(loop)
        self._last_time = loop.closed_at
        self._completed.add(self._deal)
        self._current = None
        return self.evidence()


class SupplierSession(MarketSession):
    """Separate session per buyer and comparable segment. Never assume desk IDs persist.

    Supply a stable buyer-controlled pseudonym for each alias. The bounded linkage
    stays here. Public reports use only current seats and anonymized market events.
    """

    model_type: type[JointMenus] = JointMenus

    def __init__(self, *, demo: bool = False) -> None:
        super().__init__(demo=demo)
        self._past: list[tuple[str | None, Observation | None]] = []
        self._keys: dict[str, str] = {}

    def evidence(self):
        return self.model_type([(None, obs) for _, obs in self._past]).explain()

    def start(self, snapshot, plan, now, *, supplier_keys=None):
        if (
            type(supplier_keys) is not dict
            or set(supplier_keys) != set(plan["offers"])
            or any(type(x) is not str or not x.strip() or x != x.strip() for x in supplier_keys.values())
            or len(set(supplier_keys.values())) != len(supplier_keys)
        ):
            raise ValueError("Provide a unique stable supplier key for each seat")
        mapping = {key: seat for seat, key in supplier_keys.items()}
        model = self.model_type([(mapping.get(key), obs) for key, obs in self._past])
        loop = self._start(snapshot, plan, now, model.strategy, model)
        self._keys = dict(supplier_keys)
        return loop

    def _remember(self, loop):
        key = self._keys[loop.first_seat] if loop.first_seat is not None else None
        self._past = (self._past + [(key, loop.first_reply)])[-DRIFT_WINDOW:]
        self._keys = {}


class TrustSession(SupplierSession):
    """Opt in to the forecast check for returning suppliers. RC2 remains the fallback."""

    model_type = TrustMenus


class PayoffSession(SupplierSession):
    """Compare the current read against RC2 in order currency before each bid."""

    model_type = PayoffMenus
