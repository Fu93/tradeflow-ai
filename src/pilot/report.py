"""Quick and detailed views of the same ranked turn. Never reselect the current bid."""

from __future__ import annotations

from copy import deepcopy

from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.downside import RiskDecision
from src.engine.confidence import ConfidenceMenus
from src.engine.exchange import Position
from src.engine.joint import JointMenus
from src.engine.packages import Order
from src.engine.policy import DEFAULT_STRATEGY, VERSION, RankedTurn, TurnPlanner
from src.engine.reading import profile
from src.engine.trace import audit_turn, bid_forecast


def confidence_for(menu, pos, proposal):
    if not proposal.move.bid:
        return dict(choice="purchase", reason="best_purchase")
    quote = pos.board.check(proposal.move)
    return menu.assess(quote.local, proposal.move.price, proposal.bundle)


def _evidence(turn: RankedTurn, *, quick=False) -> dict:
    data: dict = {}
    if quick or turn.strategy != DEFAULT_STRATEGY:
        data.update(strategy=turn.strategy, profiles={q.seller: profile(q.local) for q in turn.pos.board.quotes})
    if isinstance(turn.menu, ConfidenceMenus):
        data["confidence"] = confidence_for(turn.menu, turn.pos, turn.ranked[0].proposal)
    if isinstance(turn.menu, AcceptanceMenus):
        action = turn.ranked[0].proposal
        if action.move.bid:
            q = turn.pos.board.check(action.move)
            if q is None:
                raise ValueError("Missing bid target")
            model = turn.menu.for_seller(q.seller, q.local, action.bundle)
            data["acceptance"] = model.explanation(q.local, action.move.price, action.bundle)
    if isinstance(turn.ranked[0], RiskDecision):
        data["downside"] = turn.ranked[0].exposure(turn.order.quantity)
    if turn.appetite is not None:
        data["appetite"] = turn.appetite.assess(turn.pos)
        if data["appetite"]["weight_bps"] != data["downside"]["weight_bps"]:
            raise ValueError("Preference does not match ranking")
    if turn.payoff:
        data["payoff"] = deepcopy(turn.payoff.last)
    if isinstance(turn.market, JointMenus):
        data["market"] = turn.market.report(turn.pos)
    elif turn.market is not None:
        data["market"] = turn.market.explain()
    return data


def _action(proposal) -> dict:
    move = proposal.move
    return dict(
        action="bid" if move.bid else "accept" if move.seller else "cover",
        seller=move.seller,
        price=move.price,
        terms=list(proposal.bundle),
    )


def quick_view(turn: RankedTurn, currency: str, demo: bool, excluded: dict) -> dict:
    pos = turn.pos
    if not pos.timing:
        raise ValueError("A live quote requires timing")
    return dict(
        **_evidence(turn, quick=True),
        closed=False,
        review_required=True,
        automatic_execution=False,
        demo=demo,
        currency=currency,
        clock=pos.board.clock,
        as_of=pos.timing.now,
        valid_until_exclusive=pos.timing.valid_until(pos.board.clock),
        excluded=dict(excluded),
        suggestion=_action(turn.ranked[0].proposal),
        expected_cost=round(turn.expected),
        risk_charge=round(turn.ranked[0].exposure(turn.order.quantity)["premium"])
        if isinstance(turn.ranked[0], RiskDecision)
        else round(turn.exits * turn.exit_cost * turn.order.quantity),
    )


def timed_record(turn: RankedTurn, currency: str, demo: bool, excluded: dict) -> dict:
    pos = turn.pos
    if not pos.timing:
        raise ValueError("No active negotiation")
    data = detailed_view(turn, currency)
    if excluded:
        data["excluded"] = dict(excluded)
    data.update(
        demo=demo,
        recorded_at=pos.timing.now,
        valid_until_exclusive=pos.timing.valid_until(pos.board.clock),
    )
    return data


def decision_record(
    pos: Position,
    order: Order,
    exit_cost: int,
    currency: str,
    *,
    strategy=DEFAULT_STRATEGY,
    market=None,
    loss_weight_bps=None,
    appetite=None,
) -> dict:
    """Recalculate a public position from scratch, including for independent replay."""
    turn = TurnPlanner(exit_cost, strategy, market, loss_weight_bps=loss_weight_bps, appetite=appetite).evaluate(
        pos, order
    )
    return detailed_view(turn, currency)


def detailed_view(turn: RankedTurn, currency: str) -> dict:
    pos, order, ranked = turn.pos, turn.order, turn.ranked
    board = pos.board

    def explain(decision):
        proposal = decision.proposal
        move = proposal.move
        contract = pos.check(proposal)
        if contract is None:
            return dict(
                **_action(proposal),
                total=order.quantity * move.price,
                units=order.quantity,
                cash=order.quantity * move.price,
                funding=0,
                delay=0,
                lead=order.target_days,
                pay=order.target_days,
            )
        costs = contract.cost(move.price)
        return dict(
            **_action(proposal),
            total=costs.cash + costs.funding + costs.delay,
            units=costs.units,
            cash=costs.cash,
            funding=costs.funding,
            delay=costs.delay,
            lead=contract.terms.lead_days,
            pay=contract.terms.pay_day,
        )

    best = ranked[0]
    direct = next(r for r in ranked if not r.proposal.move.bid)
    suggestion = explain(best)
    flags = []
    if suggestion["lead"] > order.target_days:
        flags.append("beyond_target")
    if suggestion["pay"] < suggestion["lead"]:
        flags.append("payment_before_receipt")
    if best.proposal.move.seller is None:
        flags.append("verify_cover")
    if currency != "USD" or order.quantity != 100 or any(not 910 <= q.local.opening <= 1090 for q in board.quotes):
        flags.append("outside_benchmark_scale")
    extra = _evidence(turn)
    trace, comparison = audit_turn(turn)
    if comparison is not None:
        extra["payoff_audit"] = comparison
    return dict(
        **extra,
        version=VERSION + "-timed" if pos.timing else VERSION,
        review_required=True,
        automatic_execution=False,
        clock=board.clock,
        currency=currency,
        target_days=order.target_days,
        budget=order.budget,
        allowed=list(pos.book.limits.allowed),
        flags=flags,
        suggestion=suggestion,
        immediate=explain(direct),
        forecast=bid_forecast(turn, direct),
        audit=trace,
        expected_cost=round(turn.expected),
        expected_exits=round(turn.exits, 5),
        quotes={
            q.seller: dict(
                price=q.local.ask,
                locked=list(pos.locked.get(q.seller, ())),
                through=q.through,
                turn=q.local.turn,
                previous=q.local.history[-1][0] + int(q.local.turn - 1 in q.local.declines) if q.local.turn else 1,
            )
            for q in board.quotes
        },
    )
