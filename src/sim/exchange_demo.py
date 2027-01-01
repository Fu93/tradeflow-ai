"""Read anonymous public quotes and replay binding counters before ranking offers offline."""

from __future__ import annotations

import argparse
import json
from dataclasses import replace
from pathlib import Path

from src.engine.exchange import Book, Decision, Negotiator, Position, Proposal
from src.engine.market import Market, Move, Quote
from src.engine.packages import Order, Packages, Terms, natural
from src.engine.v3 import State
from src.sim.exchange import LIMITS, train

DEMO = Path(__file__).resolve().parents[2] / "data/eval/core_v34_demo.json"


def read(plan: dict, *, slack_only: bool = False) -> Position:
    if set(plan) != {
        "order",
        "ceiling",
        "emergency",
        "exit_cost",
        "allowed",
        "earliest_payment",
        "protect_target",
        "quotes",
        "history",
    }:
        raise ValueError("Unexpected input fields")
    order = Order(**plan["order"])
    ceiling, cover = plan["ceiling"], plan["emergency"]
    natural(plan["exit_cost"])
    if not isinstance(plan["allowed"], list) or not isinstance(plan["history"], list):
        raise ValueError("Expected lists")
    limits = replace(
        LIMITS,
        allowed=tuple(plan["allowed"]),
        earliest_payment=plan["earliest_payment"],
        protect_target=plan["protect_target"],
    )
    if slack_only:
        # Restrict existing authorizations. A delivery option needs explicit permission in the file.
        limits = replace(limits, allowed=("delivery",) if "delivery" in limits.allowed else (), protect_target=True)
    terms = {}
    quotes = []
    if not 1 <= len(plan["quotes"]) <= 5:
        raise ValueError("Expected one to five suppliers")
    for name, spec in sorted(plan["quotes"].items()):
        if name not in ("A", "B", "C", "D", "E") or not isinstance(spec, dict):
            raise ValueError("Expected anonymous supplier aliases")
        terms[name] = Terms(**{k: v for k, v in spec.items() if k not in ("ask", "through")})
        quotes.append(Quote(name, spec["through"], State(spec["ask"], ceiling, (cover,) * 4)))
    board = Market(0, tuple(quotes), ceiling, cover)
    position = Book(board, Packages(order, terms), limits).start()
    for row in plan["history"]:
        if set(row) != {"seller", "bid", "bundle", "reply"} or not isinstance(row["bundle"], list):
            raise ValueError("Unexpected record fields")
        action = Proposal(Move(row["seller"], row["bid"], True), tuple(row["bundle"]))
        position = position.advance(action, row["reply"])
    return position


def explain(pos: Position, d: Decision) -> dict:
    p = d.proposal
    c = pos.check(p)
    action = "cover" if c is None else "bid" if p.move.bid else "buy"
    output = dict(
        action=action,
        seller=p.move.seller,
        price=p.move.price,
        terms=p.bundle,
        expected_cost_per_required_unit=round(d.expected, 4),
        expected_exits=round(d.exits, 4),
        score=round(d.score, 4),
    )
    if c:
        cost = c.cost(p.move.price)
        output.update(
            units=cost.units,
            pay_day=c.terms.pay_day,
            lead_days=c.terms.lead_days,
            cash_if_accepted=cost.cash,
            funding=cost.funding,
            delay=cost.delay,
            total_if_accepted=cost.cash + cost.funding + cost.delay,
        )
    return output


def recommend(pos: Position, policy: Negotiator) -> dict:
    decisions = policy.rank(pos)
    best_by_terms = {}
    for d in decisions:
        if d.proposal.move.bid and d.proposal.bundle not in best_by_terms:
            best_by_terms[d.proposal.bundle] = explain(pos, d)
    return dict(
        offline=True,
        model_source="synthetic",
        clock=pos.board.clock,
        excluded=sorted(set(pos.book.sellers) - set(pos.book.contracts)),
        best=explain(pos, decisions[0]),
        immediate=explain(pos, next(d for d in decisions if not d.proposal.move.bid)),
        best_bid_by_bundle=list(best_by_terms.values()),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=DEMO)
    parser.add_argument(
        "--slack-only", action="store_true", help="Only allow authorized delivery extensions within target"
    )
    args = parser.parse_args()
    try:
        data = json.loads(args.path.read_text(encoding="utf-8"))
        position = read(data, slack_only=args.slack_only)
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError, OSError):
        parser.error("Invalid anonymous plan, mandate or negotiation history")
    print(json.dumps(recommend(position, Negotiator(train(), data["exit_cost"])), indent=2))
