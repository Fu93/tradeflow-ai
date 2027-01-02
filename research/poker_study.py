"""Paired mechanism tests. Run from the repository root, see docs/POKER_PROTOCOL.md."""

import argparse
import csv
from dataclasses import replace
from multiprocessing import get_context
from pathlib import Path
from time import perf_counter_ns

from research.poker_llm import SEEDS, buy, cash, cash_from_result
from research.stress_v38 import Shift
from src.config.heuristics import V3_DEPTH
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator, Proposal
from src.engine.inquiry import conservative
from src.engine.market import Move
from src.engine.response_table import LIMITS
from src.sim.exchange import market, settle

MODES = ("standard", "clearance", "short", "indifferent")
REPEAT = range(4201, 4217)
STYLES = ("hold", "patient", "midpoint", "rounded")
STYLE_SEEDS = range(4401, 4417)
N = 125
EXIT_USD = 75
ARMS = ("buy", "fixed", "pooled_now", "history_now", "pooled", "full", "no_exit", "guard")
FIELDS = ("market", "seed", "index", "arm", "cents", "walks", "cover", "late", "bids", "intervened")


class Pooled(ClosingMenus):
    """The same training sample, contract, turn and action grid without concession signals."""

    def forecast(self, state, price, bundle):
        mode = {(): "price", ("delivery",): "slack"}[bundle]
        gap = round((state.ask - price) * 100 / state.ask)
        if state.turn == 2:
            return self.endings[mode].get((gap,))
        return self.table[mode].get((state.turn, gap))


def check_support(model):
    for mode in ("price", "slack"):
        for table, width in ((model.table[mode], 2), (model.endings[mode], 1)):
            if any(k[:width] not in table for k in table):
                raise ValueError("Missing pooled cell for a history-conditioned action")


def fixed(pos):
    best = buy(pos)
    if best.move.seller is None or pos.board.clock == V3_DEPTH:
        return best
    q = pos.board.check(best.move)
    bids = [a.price for a in q.local.actions() if a.kind == "bid"]
    if not bids:
        return best
    price = min(bids, key=lambda b: (abs(10 * b - 9 * q.local.ask), b))
    return Proposal(Move(q.seller, price, True), best.bundle)


def guarded(pos, ranked):
    first = ranked[0]
    if not first.proposal.move.bid or pos.board.clock + 1 != V3_DEPTH:
        return first.proposal
    direct = next(d for d in ranked if not d.proposal.move.bid)
    other = pos.advance(first.proposal, None)
    downside = cash(other, buy(other)) - cash(pos, direct.proposal)
    # For this fixed panel one cent/unit equals one dollar per 100-unit order.
    if direct.score - first.score < 1 or downside > 10000:
        return direct.proposal
    return first.proposal


def scenario(mode, seed, index):
    case = market(seed, index, "indifferent" if mode == "indifferent" else "standard")
    if mode == "clearance" or mode in STYLES:
        return replace(case, vendors={k: Shift(**vars(v), tactic=mode) for k, v in case.vendors.items()})
    if mode == "short":
        quotes = tuple(replace(q, through=q.through - 1) for q in case.board.quotes)
        return replace(case, board=replace(case.board, quotes=quotes))
    if mode not in MODES:
        raise ValueError(mode)
    return case


def measure(result):
    return (
        cash_from_result(result),
        result.walks,
        int(result.winner.move.seller is None),
        int(result.late),
        sum(s.action.move.bid for s in result.trace),
    )


def batch(job):
    mode, seed, size = job
    check_support(ClosingMenus())
    rows, times = [], []
    for index in range(size):
        case = scenario(mode, seed, index)
        if case.packages.order.quantity != 100:
            raise ValueError("This experiment assumes orders of 100")
        start = conservative(Book(case.board, case.packages, LIMITS)).start()
        for arm in ARMS:
            planner = Negotiator(
                Pooled() if arm.startswith("pooled") else ClosingMenus(), 0 if arm == "no_exit" else EXIT_USD
            )
            changed = False

            def decide(pos, arm=arm, planner=planner):
                nonlocal changed
                tick = perf_counter_ns()
                if arm == "buy":
                    action = buy(pos)
                elif arm == "fixed":
                    action = fixed(pos)
                else:
                    ranked = planner.rank(pos, lookahead=not arm.endswith("_now"))
                    action = guarded(pos, ranked) if arm == "guard" else ranked[0].proposal
                    changed |= action != ranked[0].proposal
                times.append((arm, perf_counter_ns() - tick))
                return action

            outcome = settle(case, decide, start)
            rows.append((mode, seed, index, arm, *measure(outcome), int(changed)))
    return rows, times


def run(path, workers, seeds=SEEDS, modes=MODES):
    jobs = [(mode, seed, N) for mode in modes for seed in seeds]
    with path.open("x") as out, path.with_suffix(".timings").open("x") as timing:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(FIELDS)
        timer = csv.writer(timing, lineterminator="\n")
        with get_context("spawn").Pool(workers) as pool:
            for rows, times in pool.imap(batch, jobs):
                writer.writerows(rows)
                timer.writerows(times)
                out.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--workers", type=int, default=3)
    panel = parser.add_mutually_exclusive_group()
    panel.add_argument("--styles", action="store_true")
    panel.add_argument("--repeat", action="store_true")
    args = parser.parse_args()
    if args.styles:
        run(args.output, args.workers, STYLE_SEEDS, STYLES)
    else:
        run(args.output, args.workers, REPEAT if args.repeat else SEEDS)
