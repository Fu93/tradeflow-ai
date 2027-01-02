"""Compile a portable, branching walkthrough using the frozen RC2 planner and simulator."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, replace
from pathlib import Path

from research.stress_v38 import Shift
from src.engine.closing import ClosingMenus
from src.engine.trace import audit
from src.engine.exchange import Book, Negotiator as Negotiator, Position
from src.engine.position import conservative
from src.engine.policy import VERSION, TurnPlanner
from src.engine.response_table import LIMITS
from src.sim.exchange import Case, market, resolve_step
from src.sim.market import EXIT_COST

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/demo/negotiation.html"
# Deliberately chosen illustrations, including the biggest clearance loss in the holdout.
EXAMPLES = ((3901, 1, "original"), (3901, 8, "original"), (3911, 215, "clearance"))


def scenario(seed: int, index: int, mode: str) -> Case:
    case = market(seed, index)
    if mode != "original":
        case = replace(case, vendors={k: Shift(**vars(v), tactic=mode) for k, v in case.vendors.items()})
    return case


def shortlist(ranking):
    """Always include the planner's pick, best standing purchase, and a bid per live vendor."""
    chosen = {}
    for d in ranking:
        move = d.proposal.move
        chosen.setdefault(move.seller if move.bid else None, d)
    best = ranking[0].proposal.move
    if best.bid:
        same = [d for d in ranking if d.proposal.move.bid and d.proposal.move.seller == best.seller]
        # Show what holding the terms fixed would cost, or a less aggressive price.
        alternatives = [d for d in same if d.proposal.bundle != ranking[0].proposal.bundle]
        if not alternatives:
            alternatives = [d for d in same if d.proposal.move.price > best.price]
        if alternatives:
            chosen["variation"] = alternatives[0]
    return sorted(chosen.values(), key=lambda d: (d.proposal.move.seller or "", -d.proposal.move.price))


def build(seed: int, index: int, mode: str) -> dict:
    case = scenario(seed, index, mode)
    initial = conservative(Book(case.board, case.packages, LIMITS)).start()
    planner = TurnPlanner(EXIT_COST, "rc2")
    order = case.packages.order
    nodes: list[dict] = []

    def visit(pos: Position) -> int:
        turn = planner.evaluate(pos, order)
        menu, ranking = turn.menu, turn.ranked
        if not isinstance(menu, ClosingMenus):
            raise ValueError("The offline lab requires the RC2 policy")
        picks = shortlist(ranking)
        here = len(nodes)
        quotes = []
        for quote in pos.board.quotes:
            standing = pos.book.contracts[quote.seller][pos.locked.get(quote.seller, ())]
            cost = standing.cost(quote.local.ask)
            quotes.append(
                dict(
                    seller=quote.seller,
                    ask=quote.local.ask,
                    through=quote.through,
                    **{k: v for k, v in asdict(standing.terms).items() if k != "duty_bps" or v},
                    total=cost.cash + cost.delay + cost.funding,
                )
            )
        actions: list[dict] = []
        nodes.append(
            dict(
                quotes=quotes,
                clock=pos.board.clock,
                pick=picks.index(ranking[0]),
                actions=actions,
                considered=len(ranking),
                audit=audit(pos, order, menu, EXIT_COST, ranking),
            )
        )
        for d in picks:
            p = d.proposal
            move = p.move
            contract = pos.check(p)
            q = pos.board.check(move)

            step, cost = resolve_step(case, pos, p)
            a = dict(
                **asdict(move),
                rank=ranking.index(d),
                delivery=bool(p.bundle),
                units=cost.units,
                cash=cost.cash,
                funding=cost.funding,
                delay=cost.delay,
                lead=contract.terms.lead_days if contract else order.target_days,
                pay=contract.terms.pay_day if contract else order.target_days,
                total=cost.cash + cost.funding + cost.delay,
                expected=round(d.expected * order.quantity),
                score=round(d.score * order.quantity),
                outcome=step.outcome,
                reply=step.reply,
            )
            if q and move.bid:
                n, deal, walk, _ = menu.forecast(q.local, move.price, p.bundle)
                a.update(samples=n, deal=round(deal, 6), walk=round(walk, 6))
            if step.outcome in ("walk", "counter", "deadline"):
                a["next"] = visit(pos.advance(p, step.reply))
            actions.append(a)
        return here

    visit(initial)
    return dict(
        seed=seed,
        index=index,
        mode=mode,
        order=asdict(order),
        nodes=nodes,
        exit_fee=round(EXIT_COST * order.quantity),
        cover=case.board.emergency * order.quantity,
    )


def render():
    data = dict(version=VERSION, cases=[build(*args) for args in EXAMPLES])
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    template = Path(__file__).with_name("lab.html").read_text(encoding="utf-8")
    return template.replace("/*SCENARIOS*/", payload)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--check", action="store_true", help="Compare the checked-in demo with a fresh build")
    group.add_argument("--output", type=Path, help="Write to a new HTML file")
    args = parser.parse_args()
    page = render()
    if args.check:
        if page != OUTPUT.read_text(encoding="utf-8"):
            parser.error("Stale demo. Rebuild with python -m research.lab")
        print("Offline demo matches the engine and all three scenarios.")
    else:
        target = args.output or OUTPUT
        with target.open("x" if args.output else "w", encoding="utf-8", newline="\n") as f:
            f.write(page)
        print(f"Open {target} in your browser.")


if __name__ == "__main__":
    main()
