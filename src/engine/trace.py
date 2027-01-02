"""Rebuild negotiation costs from public terms, before observing any outcome."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import asdict
from math import fsum, isclose

from src.config.heuristics import BASIS_POINTS_PER_UNIT, OPT_TOL, REFUSAL_MASS_TOL, V3_BID_PERCENT, V3_DEPTH
from src.engine.acceptance_rates import AcceptancePrices
from src.engine.downside import DynamicMenus, DynamicNegotiator, RiskDecision
from src.engine.closing import ClosingMenus, closing_keys
from src.engine.exchange import Decision, Negotiator, Position, Proposal, downside_blocked, risk_blocked
from src.engine.confidence import ConfidenceMenus
from src.engine.reading import ReadingMenus
from src.engine.joint import JointMenus
from src.engine.payoff import PayoffMenus, PayoffAgent, PayoffEvidence
from src.engine.market import Move
from src.engine.policy import RankedTurn
from src.engine.drift import Window
from src.engine.packages import Order
from src.engine.response_table import features


def _same(a: float, b: float) -> None:
    if not isclose(a, b, rel_tol=OPT_TOL, abs_tol=OPT_TOL):
        raise ValueError("Decision and reconstructed branches disagree")


def _price(pos: Position, p: Proposal, units: int) -> dict:
    contract = pos.check(p)
    move = p.move
    row = dict(seller=move.seller, price=move.price, bid=move.bid, delivery=bool(p.bundle))
    if contract is None:
        return dict(**row, units=units, total=move.price * units, freight=0, funding=0, delay=0)
    cost = contract.cost(move.price)
    if contract.terms.duty_bps:
        row["duty"] = cost.cash - move.price * cost.units - contract.terms.freight
    return dict(
        **row,
        units=cost.units,
        total=cost.cash + cost.funding + cost.delay,
        freight=contract.terms.freight,
        funding=cost.funding,
        delay=cost.delay,
    )


def _cell(model: ClosingMenus, state, p: Proposal):
    """Record the first supported cell, including any fallback to broader features."""
    final = state.turn == V3_DEPTH - 1
    mode = "slack" if p.bundle else "price"
    table = (model.endings if final else model.table)[mode]
    keys = (closing_keys if final else features)(state, p.move.price)
    for level, key in enumerate(keys):
        if key in table:
            return ("closing" if final else "base"), mode, list(key), level, table[key]
    raise ValueError("No matching simulation cell")


def _purchase(pos: Position) -> Decision:
    """Only purchase is allowed at the forecast horizon. Keep backup on exact ties."""
    emergency = pos.board.emergency
    best = Decision(Proposal(Move(None, emergency)), emergency, 0, emergency)
    for q in pos.board.quotes:
        bundle = pos.locked.get(q.seller, ())
        value = pos.book.contracts[q.seller][bundle].cost(q.local.ask).per_unit
        if value < best.score:
            best = Decision(Proposal(Move(q.seller, q.local.ask), bundle), value, 0, value)
    return best


def _explain(
    pos: Position,
    d: Decision,
    model: ClosingMenus | ReadingMenus | JointMenus,
    agent: Negotiator,
    units: int,
    depth: int,
    cache: dict,
) -> dict:
    p = d.proposal
    row = _price(pos, p, units)
    row.update(
        expected=d.expected * units, exits=d.exits, risk=agent.walk_cost * units * d.exits, score=d.score * units
    )
    if isinstance(d, RiskDecision):
        row["downside"] = d.exposure(units)
        row["risk"] = row["downside"]["premium"]
        if not p.move.bid:
            _same(row["downside"]["loss"], max(0, row["total"] - round(d.anchor * units)))
    _same(row["score"], row["expected"] + row["risk"])
    q = pos.board.check(p.move)
    if not p.move.bid:
        _same(row["total"], row["expected"])
        _same(d.exits, 0)
        return row
    if q is None or depth < 1:
        raise ValueError("Invalid bid branch")
    if isinstance(model, JointMenus):
        if isinstance(model, PayoffMenus):
            row["profile"] = model.estimate(q.seller, q.local, p.bundle)["profile"]
        else:
            row["supplier_read"] = model.assess(q.seller, q.local, p.bundle)
        source_model = model.for_seller(q.seller, q.local, p.bundle)
    else:
        source_model = model
    if isinstance(source_model, ReadingMenus):
        mode, key, level, local, pooled, weight, result = source_model.estimate(q.local, p.move.price, p.bundle)
        n, accept, walk, cuts = result
        key = list(key)
        source = "reading"
        if isinstance(model, ConfidenceMenus):
            row["confidence"] = model.assess(q.local, p.move.price, p.bundle)
        row.update(local=list(local), pooled=list(pooled), weight=weight, accept_rate=accept, walk_rate=walk)
    else:
        source, mode, key, level, (n, accept, walk, cuts) = _cell(source_model, q.local, p)
    if pos.timing and pos.timing.risk:
        row["desk_risk"] = pos.timing.risk.risk(q.local.ask, p.move.price)
    row.update(
        table=source,
        mode=mode,
        key=key,
        broader_by=level,
        samples=n,
        accepted=local[1] if source == "reading" else round(n * accept),
        walked=local[2] if source == "reading" else round(n * walk),
    )
    if isinstance(source_model, AcceptancePrices):
        # Keep the archived RC2 counts above as raw evidence. Use the corrected
        # rates for every branch, including the one-step continuations.
        correction = source_model.calibrate(q.local, p.move.price, p.bundle, (n, accept, walk, cuts), explain=True)
        row["acceptance"] = correction
        accept, walk = correction["deal"], correction["walk"]
        cuts = tuple((prob * correction["scale"], cut) for prob, cut in cuts)
    branches = []

    # Distinguish refusal from withdrawal, including when the original quote survives.
    # Keep voluntary exits separate because only those carry an exit charge.
    def branch(event: str, prob: float, ask: int | None = None, wait=None):
        if prob < -OPT_TOL:
            raise ValueError("Negative response probability")
        if prob <= 0:
            return
        b = dict(event=event, probability=prob, counter=ask, cost=row["total"], exits=0)
        if event != "accept":
            after = pos.advance(p, ask, declined=event == "no_deal", elapsed=wait)
            if pos.timing:
                live = [r.seller for r in after.board.quotes]
                window = pos.timing.get(q.seller)
                b.update(available=live, wait_seconds=wait)
                if event == "no_deal":
                    expired = pos.timing.now + wait >= window.expires_at
                    b["original_offer"] = "expired" if expired else window.hold
                if ask is not None:
                    b["event"] = "counter" if q.seller in live else "expired"
                if event == "no_deal" and q.seller in live:
                    b["event"] = "held"
            # Independently replay the continuation at the same planning horizon.
            key = (after.board, after.timing, tuple(sorted(after.locked.items())), depth)
            if key not in cache:
                if isinstance(agent, DynamicNegotiator) and isinstance(d, RiskDecision):
                    next_move = (
                        agent.rank(after, lookahead=False, anchor=d.anchor)[0]
                        if depth > 1
                        else agent.immediate(after, d.anchor)
                    )
                else:
                    next_move = agent.rank(after, lookahead=False)[0] if depth > 1 else _purchase(after)
                future = agent.responses if isinstance(agent.responses, ClosingMenus) else model
                cache[key] = _explain(after, next_move, future, agent, units, depth - 1, cache)
            nxt = cache[key]
            b.update(then=nxt, cost=nxt["expected"], exits=nxt["exits"] + int(event == "exit"))
        if isinstance(d, RiskDecision):
            if event == "accept":
                loss = max(0, row["total"] - round(d.anchor * units))
                b.update(loss=loss, loss_probability=int(loss > 0), worst_loss=loss)
            else:
                exposure = b["then"]["downside"]
                b.update(loss=exposure["loss"], loss_probability=exposure["probability"], worst_loss=exposure["worst"])
        branches.append(b)

    branch("accept", accept)
    window = pos.timing.get(q.seller) if pos.timing else None
    if window and window.refusal_bps:
        cuts = [(mass * (1 - window.refusal_bps / BASIS_POINTS_PER_UNIT), cut) for mass, cut in cuts]
    remainder = 1 - fsum([accept, walk, *(mass for mass, _ in cuts)])
    for wait, weight in window.waits() if window else ((None, 1),):
        branch("exit", walk * weight, wait=wait)
        for mass, cut in cuts:
            ask = max(p.move.price + 1, q.local.ask - round((q.local.ask - p.move.price) * cut))
            branch("counter" if q.through > pos.board.clock else "expired", mass * weight, ask, wait)
        if abs(remainder) > OPT_TOL:
            branch("no_deal", remainder * weight, wait=wait)
    _same(fsum(b["probability"] for b in branches), 1)
    for field, target in (("cost", "expected"), ("exits", "exits")):
        _same(fsum(b["probability"] * b[field] for b in branches), row[target])
    if isinstance(d, RiskDecision):
        _same(fsum(b["probability"] * b["loss"] for b in branches), d.loss * units)
        _same(fsum(b["probability"] * b["loss_probability"] for b in branches), d.probability)
        _same(max(b["worst_loss"] for b in branches), d.worst * units)
    row["branches"] = branches
    return row


def audit(
    pos: Position,
    order: Order,
    model: ClosingMenus | ReadingMenus | JointMenus,
    exit_cost: float,
    ranked: Sequence[Decision],
) -> dict:
    """One reproducible public record per round. All amounts in minor currency units."""
    agent = Negotiator(ClosingMenus() if isinstance(model, PayoffMenus) else model, exit_cost)
    board = pos.board
    units = order.quantity
    inputs: dict = dict(
        order=asdict(order),
        clock=board.clock,
        ceiling=board.ceiling,
        emergency=board.emergency,
        exit_per_unit=exit_cost,
        allow_delivery="delivery" in pos.book.limits.allowed,
        quotes=[],
    )
    if isinstance(model, DynamicMenus):
        if not isinstance(ranked[0], RiskDecision) or exit_cost != 0:
            raise ValueError("Dynamic risk requires a downside ranking without a fixed exit fee")
        inputs["loss_weight_bps"] = ranked[0].weight_bps
        agent = DynamicNegotiator(model, ranked[0].weight_bps)
    if pos.timing:
        inputs["timing"] = pos.timing.public()
    if isinstance(model, JointMenus):
        inputs.update(strategy=model.strategy, market_history=model.explain()["history"])
    elif isinstance(model, ConfidenceMenus):
        inputs["strategy"] = "adaptive"
    elif isinstance(model, ReadingMenus):
        inputs["strategy"] = "reader" if model.read else "ev"
    unavailable = []
    purchases = []
    for q in board.quotes:
        s = q.local
        locked = pos.locked.get(q.seller, ())
        terms = pos.book.contracts[q.seller][()].terms
        current = Proposal(Move(q.seller, s.ask), locked)
        purchases.append(_price(pos, current, units))
        if board.clock == V3_DEPTH:
            extension = "closed"
        elif s.turn:
            extension = "locked_extended" if locked else "locked_original"
        elif not inputs["allow_delivery"]:
            extension = "disabled"
        elif ("delivery",) in pos.options(q):
            extension = "available"
        elif terms.lead_days + pos.book.limits.later_days > order.target_days:
            extension = "past_target"
        else:
            extension = "limits"
        inputs["quotes"].append(
            dict(
                seller=q.seller,
                opening=s.opening,
                through=q.through,
                history=[list(x) for x in s.history],
                base_terms=asdict(terms),
                extended=bool(locked),
            )
        )
        if s.declines:
            inputs["quotes"][-1]["declines"] = list(s.declines)
        if not terms.duty_bps:
            del inputs["quotes"][-1]["base_terms"]["duty_bps"]
        for action in s.actions():
            if action.kind == "bid" and board.clock < V3_DEPTH:
                for bundle in pos.options(q):
                    source_model = model.for_seller(q.seller, s, bundle) if isinstance(model, JointMenus) else model
                    if downside_blocked(pos, q):
                        unavailable.append(
                            dict(seller=q.seller, price=action.price, delivery=bool(bundle), reason="loss")
                        )
                    elif risk_blocked(pos, q, action.price):
                        unavailable.append(
                            dict(seller=q.seller, price=action.price, delivery=bool(bundle), reason="risk")
                        )
                    elif source_model.forecast(s, action.price, bundle) is None:
                        omitted = dict(seller=q.seller, price=action.price, delivery=bool(bundle))
                        if isinstance(model, ConfidenceMenus):
                            info = model.assess(s, action.price, bundle)
                            omitted.update(reason=info["reason"], confidence=info)
                        unavailable.append(omitted)
        purchases[-1]["extension"] = extension
    purchases.append(_price(pos, Proposal(Move(None, board.emergency)), units))
    # Equivalent paths can share a continuation only within this one public position.
    cache: dict = {}
    rows = [_explain(pos, d, model, agent, units, 2, cache) for d in ranked]
    _same(min(p["total"] for p in purchases), next(r["total"] for r in rows if not r["bid"]))
    return dict(
        schema="timed-round-1" if pos.timing else "rc2-round-1",
        inputs=inputs,
        grid=list(V3_BID_PERCENT),
        exit_fee=exit_cost * units,
        purchases=purchases,
        unsupported=unavailable,
        ranking=rows,
    )


def payoff_audit(pos, order, agent: PayoffAgent | PayoffEvidence):
    """Verify both nominations and every conditional action cost used by the gate."""
    base = agent.baseline.responses
    if not isinstance(base, ClosingMenus):
        raise ValueError("Expected an RC2 continuation")
    safe = audit(pos, order, base, agent.walk_cost, agent.safe_rank)
    read = audit(pos, order, agent.responses, agent.walk_cost, agent.read_rank) if agent.read_rank else None
    picked, other = (read, safe) if agent.last["take"] else (safe, read)
    if picked is None:
        raise ValueError("Missing selected ranking")
    picked["inputs"].update(strategy=agent.responses.strategy, market_history=agent.responses.explain()["history"])
    cache: dict = {}
    checks = {}
    for name, decisions in agent.repriced.items():
        model = base if name == "rc2" else agent.responses.models[name]
        checks[name] = [_explain(pos, d, model, agent.baseline, order.quantity, 2, cache) for d in decisions]
    return picked, dict(alternative=other, checks=checks)


def bid_forecast(turn: RankedTurn, direct: Decision) -> dict | None:
    """Explain the selected bid, including outside options after a last-round refusal or exit."""
    pos, order, best = turn.pos, turn.order, turn.ranked[0]
    menu, exit_cost = turn.menu, turn.exit_cost
    board, move = pos.board, best.proposal.move
    if not move.bid:
        return None
    quote = board.check(move)
    if quote is None:
        raise ValueError("Missing quote")
    source = menu.for_seller(quote.seller, quote.local, best.proposal.bundle) if isinstance(menu, JointMenus) else menu
    count, deal, walk, cuts = source.forecast(quote.local, move.price, best.proposal.bundle)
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
        # The buyer can be out of turns even on a supplier's first quote.
        # The explicit refusal assumption converts a share of counters into refusals.
        if pos.timing:
            window = pos.timing.get(quote.seller)
            counter_mass = fsum(mass for mass, _ in cuts) * (1 - window.refusal_bps / BASIS_POINTS_PER_UNIT)
            if 1 - fsum([deal, walk, counter_mass]) <= REFUSAL_MASS_TOL:
                return forecast
            refusal = pos.advance(best.proposal, None, declined=True, elapsed=longest)
            next_buy = Negotiator(menu, exit_cost).rank(refusal)[0]
            forecast["if_declined"] = dict(
                total=round(next_buy.expected * order.quantity),
                seller=next_buy.proposal.move.seller,
                held=any(q.seller == quote.seller for q in refusal.board.quotes),
            )
    return forecast


def audit_turn(turn: RankedTurn) -> tuple[dict, dict | None]:
    """Reconstruct branch costs for the stored ranking and preserve the policy's public inputs."""
    if turn.payoff:
        return payoff_audit(turn.pos, turn.order, turn.payoff)
    trace = audit(turn.pos, turn.order, turn.menu, turn.exit_cost, turn.ranked)
    if turn.appetite is not None:
        # Replay must derive the weight from the order and public quotes.
        del trace["inputs"]["loss_weight_bps"]
        trace["inputs"]["appetite"] = asdict(turn.appetite)
    if isinstance(turn.market, Window):
        # A stream can select RC2 or a reader. Replay also needs the window that selected it.
        trace["inputs"].update(strategy=turn.strategy, market_history=turn.market.explain()["history"])
    return trace, None


def decision_rates(record: dict) -> dict | None:
    """Reconcile the selected bid's immediate event rates with the cost calculation.

    The existing record stores the nominated model in forecast. Use marginal weights
    on the chosen seller for a cross-priced Payoff bid, including a rejected read.
    """
    model = record.get("forecast")
    if model is None:
        return None
    point = dict(deal=model["deal"], walk=model["walk"], components=[])
    report = record.get("payoff")
    if not report or not report["value"]:
        return point
    move = record["suggestion"]
    seller = move["seller"]
    worlds = report["scenarios"]
    if not worlds or any(type(w["mass"]) not in (int, float) or not 0 <= w["mass"] <= 1 for w in worlds):
        raise ValueError("Invalid payoff probability")
    _same(fsum(w["mass"] for w in worlds), 1)
    if seller not in worlds[0]["world"]:
        return point
    parts = []
    for name, checks in record["payoff_audit"]["checks"].items():
        mass = fsum(w["mass"] for w in worlds if w["world"][seller] == name)
        matches = [
            d
            for d in checks
            if d["seller"] == seller and d["price"] == move["price"] and d["delivery"] == bool(move["terms"])
        ]
        if len(matches) != 1 or not 0 <= mass <= 1:
            raise ValueError("Missing or ambiguous action in payoff audit")
        row = matches[0]
        probabilities = [b["probability"] for b in row["branches"]]
        if any(type(p) not in (int, float) or not 0 <= p <= 1 for p in probabilities):
            raise ValueError("Invalid branch probability")
        _same(fsum(probabilities), 1)
        parts.append(
            dict(
                profile=name,
                weight=mass,
                deal=fsum(b["probability"] for b in row["branches"] if b["event"] == "accept"),
                walk=fsum(b["probability"] for b in row["branches"] if b["event"] == "exit"),
                expected=row["expected"],
                exits=row["exits"],
            )
        )
    _same(fsum(p["weight"] for p in parts), 1)
    side = "read" if report["take"] else "safe"

    def weighted(key):
        return fsum(p["weight"] * p[key] for p in parts)

    _same(weighted("expected"), report["value"][side + "_cost"])
    _same(weighted("exits"), report["value"][side + "_exits"])
    return dict(deal=weighted("deal"), walk=weighted("walk"), components=parts)
