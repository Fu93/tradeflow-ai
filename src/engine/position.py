"""Construct the same authorized contract catalog for planning and public replay."""

from __future__ import annotations

from copy import copy
from dataclasses import replace

from src.engine.exchange import Book, Bundle, Position
from src.engine.market import Market
from src.engine.packages import Packages
from src.engine.response_table import LIMITS
from src.engine.timing import Timing

# Only the seat alias crosses from buyer data into a public decision record.
PUBLIC_SEATS = ("A", "B", "C", "D", "E")


def conservative(book: Book) -> Book:
    scoped = copy(book)
    # Publish the same permissions as the filtered catalog, including on simulator books.
    scoped.limits = replace(book.limits, allowed=tuple(k for k in book.limits.allowed if k == "delivery"))
    scoped.contracts = {
        name: {
            b: c
            for b, c in catalog.items()
            if not b or (b == ("delivery",) and c.terms.lead_days <= c.packages.order.target_days)
        }
        for name, catalog in book.contracts.items()
    }
    return scoped


def restore_position(
    board: Market,
    packages: Packages,
    allowed: Bundle,
    locks: dict[str, Bundle],
    timing: Timing | None,
) -> Position:
    """Price contracts from current asks, retaining the real history for forecasting."""
    if allowed not in ((), ("delivery",)):
        raise ValueError("Only delivery can be exchanged in the buyer pilot")
    initial = replace(
        board,
        clock=0,
        quotes=tuple(
            replace(q, local=replace(q.local, opening=q.local.ask, history=(), declines=())) for q in board.quotes
        ),
    )
    book = conservative(Book(initial, packages, replace(LIMITS, allowed=allowed)))
    if len(book.initial.quotes) != len(board.quotes):
        raise ValueError("Infeasible input")
    if set(locks) != {q.seller for q in board.quotes if q.local.turn}:
        raise ValueError("Missing or unexpected contract lock")
    if any(bundle not in book.contracts[name] for name, bundle in locks.items()):
        raise ValueError("Unauthorized or overdue extension")
    return Position(book, board, locks, timing)
