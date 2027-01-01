"""Turn a confirmed desk snapshot into a short-lived review, without changing the desk."""

from __future__ import annotations
from dataclasses import replace
from src.config.heuristics import V3_DEPTH
from src.engine.exchange import Book, Negotiator, Position
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS
from src.engine.closing import ClosingMenus
from src.engine.joint import JointMenus
from src.engine.trace import audit, payoff_audit
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.timing import RiskLimit, Timing, Window
from src.engine.confidence import ConfidenceMenus
from src.engine.reading import ReadingMenus, profile
from src.engine.hazard_fit import load_hazard_fit
from src.engine.packages import Order
from src.pilot.confirmed import build

VERSION = "3.8-rc2"
FIELDS = {
    "order",
    "clock",
    "deal_id",
    "slot_seconds",
    "currency",
    "emergency",
    "exit_cost",
    "offers",
    "allowed",
    "terms_confirmed",
    "locked_delivery",
}


def prepare(snap: dict, plan: dict, now: int, *, demo: bool = False):
    if (
        set(plan) - {"strategy", "max_extra"} != FIELDS
        or plan["allowed"] not in ([], ["delivery"])
        or plan["terms_confirmed"] is not True
        or snap["stop"] is not False
        or plan["currency"] not in ("USD", "CNY", "EUR", "GBP", "TWD")
        or not isinstance(plan["deal_id"], str)
        or not plan["deal_id"]
    ):
        raise ValueError("Check order confirmations, allowed terms, currency and desk status")
    if "hazard_assumptions" in snap and "risk_tolerance" not in snap["deal"]:
        raise ValueError("Missing desk risk limit")
    if not isinstance(plan["offers"], dict):
        raise ValueError("Invalid offers")
    for spec in plan["offers"].values():
        if set(spec) - {"reply_seconds", "hold", "late_seconds", "late_bps", "refusal_bps", "declines"} != {
            "id",
            "event_id",
            "received_at",
            "expires_at",
            "opening",
            "terms",
            "confirmed",
            "history",
        }:
            raise ValueError("Unexpected quote fields")
        if not all(isinstance(spec[k], str) and spec[k].strip() for k in ("id", "event_id", "received_at")):
            raise ValueError("Missing quote identity")
        if not isinstance(spec["history"], list) or len(spec["history"]) > 3:
            raise ValueError("Invalid history")
        if any(not isinstance(pair, list) or len(pair) != 2 for pair in spec["history"]):
            raise ValueError("Expected previous price-only bids and counters")
        if type(spec["expires_at"]) is not int:
            raise ValueError("Invalid expiry")
        if not isinstance(spec.get("declines", []), list):
            raise ValueError("Expected refusal indices")
    if any(
        not isinstance(c, dict)
        or c.get("quote_confirmed")
        and c.get("walked_away") is not True
        and c["id"] not in {v["id"] for v in plan["offers"].values()}
        for c in snap["suppliers"]
    ):
        raise ValueError("Missing confirmed supplier")
    board, packages = build(snap, plan, now, demo=demo, skip_inactive=True)
    live = {q.seller for q in board.quotes}
    excluded = {}
    cards = {c["id"]: c for c in snap["suppliers"]}
    for name, spec in plan["offers"].items():
        if name in live:
            continue
        if cards[spec["id"]]["walked_away"]:
            excluded[name] = "exit"
        elif cards[spec["id"]]["blocked"]:
            excluded[name] = "blocked"
        elif spec["expires_at"] <= now:
            excluded[name] = "expired"
        else:
            excluded[name] = "mandate"
    if not live:
        raise ValueError("No active feasible quotes. Verify the fallback separately.")
    # Only a confirmed seven-day extension can be carried over. Restore the
    # original terms so the catalog charges the extension exactly once.
    locked = plan["locked_delivery"]
    if (
        not isinstance(locked, list)
        or sorted(set(locked)) != locked
        or not set(locked).issubset(
            {q.seller for q in board.quotes if q.local.turn > len(q.local.declines)} | set(excluded)
        )
        or locked
        and not plan["allowed"]
    ):
        raise ValueError("Invalid delivery history")
    locked = [name for name in locked if name in live]
    original = dict(packages.terms)
    for name in locked:
        actual = original[name]
        original[name] = replace(actual, lead_days=actual.lead_days - LIMITS.later_days)
    packages = replace(packages, terms=original)
    initial = replace(
        board,
        clock=0,
        quotes=tuple(
            replace(q, local=replace(q.local, opening=q.local.ask, history=(), declines=())) for q in board.quotes
        ),
    )
    limits = replace(LIMITS, allowed=tuple(plan["allowed"]))
    selected = conservative(Book(initial, packages, limits))
    locks: dict[str, tuple[str, ...]] = {
        q.seller: ("delivery",) if q.seller in locked else () for q in board.quotes if q.local.turn
    }
    if any(bundle not in selected.contracts[name] for name, bundle in locks.items()):
        raise ValueError("Unauthorized or overdue extension")
    # Each bid consumes one decision, including a reply within the same second.
    # The historical slot duration is only a fallback estimate for missing reply times.
    risk = None
    if "risk_tolerance" in snap["deal"]:
        params = snap.get("hazard_assumptions", {})
        fit = load_hazard_fit()
        risk = RiskLimit(
            snap["deal"]["risk_tolerance"],
            params.get("intercept", fit.intercept),
            params.get("quote_gap", fit.gap_coef),
        )
    timing = Timing(
        now,
        tuple(
            Window(
                name,
                spec["expires_at"],
                spec.get("reply_seconds", plan["slot_seconds"]),
                spec.get("hold", "unknown"),
                spec.get("late_seconds"),
                spec.get("late_bps", 0),
                spec.get("refusal_bps", 0),
            )
            for name, spec in sorted(plan["offers"].items())
            if name in live
        ),
        risk,
        plan.get("max_extra"),
    )
    return Position(selected, board, locks, timing), packages.order, excluded


def response_model(strategy, market=None):
    if isinstance(market, JointMenus) and strategy == market.strategy:
        return market
    if strategy == "stream":
        if market is None:
            raise ValueError("Open stream orders through MarketSession")
        return market.model()
    if market is not None:
        raise ValueError("Market history requires the stream strategy")
    if strategy == "adaptive":
        return ConfidenceMenus()
    if strategy not in ("rc2", "reader", "ev"):
        raise ValueError("Unknown decision strategy")
    return ClosingMenus() if strategy == "rc2" else ReadingMenus(strategy == "reader")


def confidence_for(menu, pos, proposal):
    if not proposal.move.bid:
        return dict(choice="purchase", reason="best_purchase")
    quote = pos.board.check(proposal.move)
    return menu.assess(quote.local, proposal.move.price, proposal.bundle)


def review(snap: dict, plan: dict, now: int, *, demo: bool = False) -> dict:
    pos, order, excluded = prepare(snap, plan, now, demo=demo)
    return dict(
        **decision_record(pos, order, plan["exit_cost"], plan["currency"], strategy=plan.get("strategy", "rc2")),
        **({"excluded": excluded} if excluded else {}),
        demo=demo,
        recorded_at=now,
        valid_until_exclusive=pos.timing.valid_until(pos.board.clock),
    )


def decision_record(pos: Position, order: Order, exit_cost: int, currency: str, *, strategy="rc2", market=None) -> dict:
    """Price the confirmed public position. Replay has no desk or wall clock dependency."""
    menu = response_model(strategy, market)
    payoff = PayoffAgent(menu, exit_cost) if isinstance(menu, PayoffMenus) else None
    if payoff:
        ranked = payoff.rank(pos)
        if not payoff.last["take"]:
            menu = payoff.baseline.responses
    else:
        ranked = Negotiator(menu, exit_cost).rank(pos)
    board = pos.board

    def explain(decision):
        proposal = decision.proposal
        move = proposal.move
        contract = pos.check(proposal)
        if contract is None:
            return dict(
                action="cover",
                seller=None,
                price=move.price,
                terms=[],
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
            action="bid" if move.bid else "accept",
            seller=move.seller,
            price=move.price,
            terms=list(proposal.bundle),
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
    forecast = None
    move = best.proposal.move
    flags = []
    if move.bid:
        quote = board.check(move)
        if quote is None:
            raise ValueError("Missing quote")
        source = (
            menu.for_seller(quote.seller, quote.local, best.proposal.bundle) if isinstance(menu, JointMenus) else menu
        )
        count, deal, walk, _ = source.forecast(quote.local, move.price, best.proposal.bundle)
        forecast = dict(deal=deal, walk=walk, samples=count, source="synthetic")
        if board.clock + 1 == V3_DEPTH:
            # Explicit exit always loses this seller, even with a price hold.
            # Rank again with no bids left, preserving each surviving contract.
            waits = pos.timing.get(quote.seller).waits() if pos.timing else ((None, 1),)
            longest = waits[-1][0]
            after = pos.advance(best.proposal, None, elapsed=longest)
            fallback = Negotiator(menu, exit_cost).rank(after)[0]
            loss = round((fallback.expected - direct.expected) * order.quantity)
            margin = (direct.score - best.score) * order.quantity
            forecast["last_bid"] = {
                "fallback_total": round(fallback.expected * order.quantity),
                "extra_if_lost": loss,
                "score_margin": round(margin),
                "expires_now": (
                    pos.timing.now + (longest or 0) >= pos.timing.get(quote.seller).expires_at
                    if pos.timing
                    else quote.through == board.clock
                ),
            }
            if pos.timing and quote.local.remaining == 1 and deal + walk < 1 - 1e-10:
                refusal = pos.advance(best.proposal, None, declined=True, elapsed=longest)
                next_buy = Negotiator(menu, exit_cost).rank(refusal)[0]
                forecast["if_declined"] = dict(
                    total=round(next_buy.expected * order.quantity),
                    seller=next_buy.proposal.move.seller,
                    held=any(q.seller == quote.seller for q in refusal.board.quotes),
                )
    if suggestion["lead"] > order.target_days:
        flags.append("beyond_target")
    if suggestion["pay"] < suggestion["lead"]:
        flags.append("payment_before_receipt")
    if move.seller is None:
        flags.append("verify_cover")
    if currency != "USD" or order.quantity != 100 or any(not 910 <= q.local.opening <= 1090 for q in board.quotes):
        flags.append("outside_benchmark_scale")
    extra: dict = {}
    if strategy != "rc2":
        extra.update(strategy=strategy, profiles={q.seller: profile(q.local) for q in board.quotes})
    if isinstance(menu, ConfidenceMenus):
        extra["confidence"] = confidence_for(menu, pos, best.proposal)
    expected, exits = best.expected * order.quantity, best.exits
    if payoff:
        trace, details = payoff_audit(pos, order, payoff)
        extra.update(payoff=payoff.last, payoff_audit=details, market=payoff.responses.report(pos))
        expected, exits = payoff.totals(best, order.quantity)
    else:
        trace = audit(pos, order, menu, exit_cost, ranked)
    if not payoff and isinstance(menu, JointMenus):
        extra["market"] = menu.report(pos)
    elif not payoff and market is not None:
        extra["market"] = market.explain()
        trace["inputs"].update(strategy="stream", market_history=market.explain()["history"])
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
        forecast=forecast,
        audit=trace,
        expected_cost=round(expected),
        expected_exits=round(exits, 5),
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
