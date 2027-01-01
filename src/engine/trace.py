"""Rebuild RC2 decision costs from public terms, before observing any outcome."""

from __future__ import annotations

from dataclasses import asdict
from math import fsum, isclose

from src.config.heuristics import OPT_TOL, V3_BID_PERCENT, V3_DEPTH
from src.engine.closing import ClosingMenus, closing_keys
from src.engine.exchange import Decision, Negotiator, Position, Proposal
from src.engine.market import Move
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
    pos: Position, d: Decision, model: ClosingMenus, agent: Negotiator, units: int, depth: int, cache: dict
) -> dict:
    p = d.proposal
    row = _price(pos, p, units)
    row.update(
        expected=d.expected * units, exits=d.exits, risk=agent.walk_cost * units * d.exits, score=d.score * units
    )
    _same(row["score"], row["expected"] + row["risk"])
    q = pos.board.check(p.move)
    if not p.move.bid:
        _same(row["total"], row["expected"])
        _same(d.exits, 0)
        return row
    if q is None or depth < 1:
        raise ValueError("Invalid bid branch")
    source, mode, key, level, (n, accept, walk, cuts) = _cell(model, q.local, p)
    row.update(
        table=source,
        mode=mode,
        key=key,
        broader_by=level,
        samples=n,
        accepted=round(n * accept),
        walked=round(n * walk),
    )
    branches = []

    # Distinguish refusal from withdrawal, including when the original quote survives.
    # Keep voluntary exits separate because only those carry an exit charge.
    def branch(event: str, prob: float, ask: int | None = None):
        if prob < -OPT_TOL:
            raise ValueError("Negative response probability")
        if prob <= 0:
            return
        b = dict(event=event, probability=prob, counter=ask, cost=row["total"], exits=0)
        if event != "accept":
            after = pos.advance(p, ask, declined=event == "no_deal")
            if pos.timing:
                live = [r.seller for r in after.board.quotes]
                window = pos.timing.get(q.seller)
                b.update(available=live, wait_seconds=window.reply_seconds)
                if event == "no_deal":
                    expired = pos.timing.now + window.reply_seconds >= window.expires_at
                    b["original_offer"] = "expired" if expired else window.hold
                if ask is not None:
                    b["event"] = "counter" if q.seller in live else "expired"
                if event == "no_deal" and q.seller in live:
                    b["event"] = "held"
            # Independently replay the continuation at the same planning horizon.
            key = (after.board, after.timing, tuple(sorted(after.locked.items())), depth)
            if key not in cache:
                next_move = agent.rank(after, lookahead=False)[0] if depth > 1 else _purchase(after)
                cache[key] = _explain(after, next_move, model, agent, units, depth - 1, cache)
            nxt = cache[key]
            b.update(then=nxt, cost=nxt["expected"], exits=nxt["exits"] + int(event == "exit"))
        branches.append(b)

    branch("accept", accept)
    branch("exit", walk)
    for mass, cut in cuts:
        ask = max(p.move.price + 1, q.local.ask - round((q.local.ask - p.move.price) * cut))
        branch("counter" if q.through > pos.board.clock else "expired", mass, ask)
    remainder = 1 - fsum([accept, walk, *(mass for mass, _ in cuts)])
    if abs(remainder) > OPT_TOL:
        branch("no_deal", remainder)
    _same(fsum(b["probability"] for b in branches), 1)
    for field, target in (("cost", "expected"), ("exits", "exits")):
        _same(fsum(b["probability"] * b[field] for b in branches), row[target])
    row["branches"] = branches
    return row


def audit(pos: Position, order: Order, model: ClosingMenus, exit_cost: float, ranked: list[Decision]) -> dict:
    """One reproducible public record per round. All amounts in minor currency units."""
    agent = Negotiator(model, exit_cost)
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
    if pos.timing:
        inputs["timing"] = dict(now=pos.timing.now, windows=[asdict(w) for w in pos.timing.windows])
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
        for action in s.actions():
            if action.kind == "bid" and board.clock < V3_DEPTH:
                for bundle in pos.options(q):
                    if model.forecast(s, action.price, bundle) is None:
                        unavailable.append(dict(seller=q.seller, price=action.price, delivery=bool(bundle)))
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
