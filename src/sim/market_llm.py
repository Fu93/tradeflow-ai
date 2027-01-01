"""Local direct-action model pilot. Record raw decisions and verify by deterministic replay."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.engine.market import Market, Move
from src.sim.arena_llm import complete
from src.sim.market import Result, cheapest, fit, play, world
from src.sim.market_followup import strategies
from src.sim.market_report import summarize

SYSTEM = """Buy one item. Minimize expected cents paid plus 75 per seller walk.
You can buy immediately, or bid to one seller. A deal ends the game. Low bids risk a walk.
Sellers differ in hidden floor, patience and strategic rejection.
A counter replaces that ask. A walk removes only that seller. Either consumes one time slot.
Expiry is inclusive. At time 3 you automatically buy the cheapest remaining offer or emergency.
History gives your bid and new ask. Return only a seller letter followed by a listed price, or E for emergency."""
MODEL = "Qwen2.5-7B-Instruct-Q4_K_M"
SEED = 3210
CASES = 40


def prompt(board: Market) -> tuple[str, dict[str, Move]]:
    lines = [f"Time {board.clock}. Ceiling {board.ceiling}. E costs {board.emergency}."]
    menu = {"E": Move(None, board.emergency)}
    for q in board.quotes:
        bids = []
        for a in q.local.actions():
            if a.kind == "cover":
                continue
            menu[f"{q.seller}{a.price}"] = Move(q.seller, a.price, a.kind == "bid")
            if a.kind == "bid":
                bids.append(a.price)
        lines.append(
            f"{q.seller} expires {q.through}. Opening {q.local.opening}. History {list(q.local.history)}. "
            f"Buy {q.local.ask} or bid {bids}."
        )
    return "\n".join(lines), menu


def run_case(index: int, port: int) -> dict:
    decisions = []

    def choose(board: Market) -> Move:
        content, menu = prompt(board)
        grammar = "root ::= " + " | ".join(json.dumps(k) for k in menu)
        answer = complete(MODEL, port, SYSTEM, content, grammar, 8)
        decisions.append(answer)
        return menu[answer]

    result = play(world(SEED, index), choose)
    return dict(model=MODEL, seed=SEED, index=index, decisions=decisions, cost=result.cost, walks=result.walks)


def record(path: Path, port: int) -> None:
    with path.open("x") as out:
        for index in range(CASES):
            print(json.dumps(run_case(index, port)), file=out, flush=True)


def replay(row: dict, index: int) -> Result:
    if (row["model"], row["seed"], row["index"]) != (MODEL, SEED, index):
        raise ValueError("Unexpected model or market")
    answers = iter(row["decisions"])

    def choose(board: Market) -> Move:
        _, menu = prompt(board)
        answer = next(answers, None)
        if answer not in menu:
            raise ValueError("Missing or illegal decision")
        return menu[answer]

    result = play(world(SEED, index), choose)
    if list(answers) or (result.cost, result.walks) != (row["cost"], row["walks"]):
        raise ValueError("Trace disagrees with recorded outcome")
    return result


def cheapest_terminal(result: Result, index: int) -> Result:
    """Post-hoc diagnostic. Keep every actual bid. Only optimize the final outright purchase."""
    board = world(SEED, index).initial
    for move, outcome, reply in result.trace:
        if not move.bid:
            best = board.buy()
            return Result(
                best.price,
                best.seller,
                result.walks,
                (*result.trace[:-1], (best, "cover" if best.seller is None else "accept", None)),
            )
        if outcome == "deal":
            return result
        board = board.advance(move, reply)
    raise ValueError("Missing terminal move")


def compare(path: Path) -> dict:
    log = [json.loads(line) for line in path.read_text().splitlines()]
    if len(log) != CASES:
        raise ValueError("Incomplete pilot")
    outcomes = {"llm": [replay(r, i) for i, r in enumerate(log)]}
    outcomes["llm_cheapest_terminal"] = [cheapest_terminal(r, i) for i, r in enumerate(outcomes["llm"])]
    cases = [world(SEED, i) for i in range(CASES)]
    types = [c.vendors[cheapest(c.initial).seller].supplier.style for c in cases]
    for name, buyer in strategies(fit()).items():
        outcomes[name] = [play(c, buyer) for c in cases]
    return dict(
        simulation=True,
        seed=SEED,
        cases=CASES,
        model=MODEL,
        calls=sum(len(row["decisions"]) for row in log),
        reference="conservative",
        policies={
            name: summarize(rows, outcomes["conservative"], types, name="conservative")
            for name, rows in outcomes.items()
        },
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--replay", action="store_true")
    args = parser.parse_args()
    if args.replay:
        print(json.dumps(compare(args.path), indent=2))
    else:
        record(args.path, args.port)
