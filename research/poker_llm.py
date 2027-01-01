"""A direct local buyer. Save every constrained answer and replay without model access."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
from time import perf_counter

from src.config.heuristics import V3_DEPTH
from src.engine.exchange import Book, Proposal
from src.engine.inquiry import conservative
from src.engine.market import Move
from src.engine.response_table import LIMITS
from src.sim.arena_llm import complete
from src.sim.exchange import market, settle
from src.sim.market_llm import MODEL

SEEDS = range(4101, 4117)
SYSTEM = """You buy 100 units. Minimize final order cost plus $75 per supplier exit.
Prices are cents/unit. All-in costs are USD/order including extra units, freight, 12% annual
prepayment and $3.50/day after day 21. A binding bid ends the order if accepted. A low
bid risks exit. Counter or exit uses one turn. Expiry is inclusive. After turn 2 the
cheapest remaining offer or backup is bought. Backup E costs $1200.
Rows: seller, expires, current price, buy-now total, quantity, delivery day, payment day,
delivery extension available (Y/N), past bid>counter pairs, legal bid prices.
Return only seller+price to buy or bid. For a listed bid only, append D to grant
7 more days when available, potentially earning a discount. A counter locks the terms.
Example B800D. The current price buys now. No other fees."""


def cash(pos, p):
    contract = pos.check(p)
    if contract is None:
        return p.move.price * 100
    c = contract.cost(p.move.price)
    return c.cash + c.delay + c.funding


def purchases(pos):
    yield Proposal(Move(None, pos.board.emergency))
    for q in pos.board.quotes:
        yield Proposal(Move(q.seller, q.local.ask), pos.locked.get(q.seller, ()))


def buy(pos):
    return min(purchases(pos), key=lambda p: cash(pos, p))


def prompt(pos):
    lines = [f"Turn {pos.board.clock}"]
    backup, *offers = purchases(pos)
    if cash(pos, backup) != 120000:
        raise ValueError("Prompt does not fit order")
    menu = {"E": backup}
    for q, p in zip(pos.board.quotes, offers, strict=True):
        t = pos.check(p).terms
        name, s = q.seller, q.local
        menu[f"{name}{s.ask}"] = p
        choices = pos.options(q)
        extra = "Y" if len(choices) > 1 else "N"
        history = " ".join(f"{bid}>{ask}" for bid, ask in s.history)
        bids = [a.price for a in s.actions() if a.kind == "bid"]
        for price in bids:
            for b in choices:
                suffix = "D" if extra == "Y" and b else ""
                menu[f"{name}{price}{suffix}"] = Proposal(Move(name, price, True), b)
        lines.append(
            f"{name} {q.through} {s.ask} {cash(pos, p) / 100:.2f} {max(100, t.moq)} "
            f"{t.lead_days} {t.pay_day} {extra} [{history}] {','.join(map(str, bids))}"
        )
    return "\n".join(lines), menu


def session(seed, index, *, port=None, recorded=None):
    case = market(seed, index)
    start = conservative(Book(case.board, case.packages, LIMITS)).start()
    calls = []

    def choose(pos):
        if pos.board.clock == V3_DEPTH or not pos.board.quotes:
            return buy(pos)
        content, menu = prompt(pos)
        grammar = "root ::= " + " | ".join(json.dumps(k) for k in menu)
        digest = sha256(json.dumps([SYSTEM, content, grammar]).encode()).hexdigest()
        if recorded is None:
            t = perf_counter()
            answer = complete(MODEL, port, SYSTEM, content, grammar, 8)
            ms = round(1000 * (perf_counter() - t), 2)
        else:
            item = recorded["calls"][len(calls)]
            answer, ms = item["answer"], item["ms"]
        calls.append(dict(prompt=digest, answer=answer, ms=ms))
        return menu[answer]

    result = settle(case, choose, start)
    row = dict(seed=seed, index=index, model=MODEL, calls=calls, walks=result.walks, cents=cash_from_result(result))
    if recorded is not None and row != recorded:
        raise ValueError("Recorded prompt, action or outcome does not replay")
    return row, result


def cash_from_result(result):
    c = result.cost
    return c.cash + c.delay + c.funding


def sample():
    return [(seed, i) for seed in SEEDS for i in (0, 1)]


def replay(path):
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    return {key: session(*key, recorded=row)[1] for key, row in zip(sample(), rows, strict=True)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--port", type=int)
    args = parser.parse_args()
    if args.port:
        with args.path.open("x") as out:
            for key in sample():
                row, _ = session(*key, port=args.port)
                print(json.dumps(row), file=out, flush=True)
    print("Replayed", len(replay(args.path)), "complete negotiations")
