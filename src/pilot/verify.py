"""Replay price rankings from a local buyer review or an exported lab session."""

import argparse
from dataclasses import replace
import json
from pathlib import Path

from src.config.heuristics import V3_DEPTH
from src.engine.closing import ClosingMenus
from src.engine.drift import Window as MarketWindow
from src.engine.joint import JointMenus
from src.engine.trust import TrustMenus
from src.engine.payoff import PayoffMenus
from src.engine.exchange import Book, Negotiator, Position
from src.engine.inquiry import conservative
from src.engine.market import Market, Quote
from src.engine.packages import Order, Packages, Terms
from src.engine.response_table import LIMITS
from src.engine.trace import audit
from src.engine.timing import RiskLimit, Timing, Window
from src.engine.v3 import State
from src.pilot.review import decision_record


def public_position(inputs: dict) -> Position:
    order = Order(**inputs["order"])
    ceiling, cover = inputs["ceiling"], inputs["emergency"]
    quotes, terms = [], {}
    locks: dict[str, tuple[str, ...]] = {}
    if len(inputs["quotes"]) > 5:
        raise ValueError("Too many suppliers")
    for entry in inputs["quotes"]:
        name = entry["seller"]
        if name not in ("A", "B", "C", "D", "E"):
            raise ValueError("Expected a supplier alias")
        history = tuple(tuple(pair) for pair in entry["history"])
        state = State(entry["opening"], ceiling, (cover,) * (V3_DEPTH + 1), history, tuple(entry.get("declines", [])))
        quotes.append(Quote(name, entry["through"], state))
        terms[name] = Terms(**entry["base_terms"])
        if history:
            locks[name] = ("delivery",) if entry["extended"] else ()
    board = Market(inputs["clock"], tuple(quotes), ceiling, cover)
    initial = tuple(replace(q, local=replace(q.local, opening=q.local.ask, history=(), declines=())) for q in quotes)
    limits = replace(LIMITS, allowed=("delivery",) if inputs["allow_delivery"] else ())
    book = conservative(Book(replace(board, clock=0, quotes=initial), Packages(order, terms), limits))
    if len(book.initial.quotes) != len(quotes):
        raise ValueError("Infeasible input")
    timing = None
    if "timing" in inputs:
        spec = inputs["timing"]
        timing = Timing(
            spec["now"],
            tuple(Window(**w) for w in spec["windows"]),
            RiskLimit(**spec["risk"]) if "risk" in spec else None,
            spec.get("max_extra"),
        )
    return Position(book, board, locks, timing)


def same(left, right):
    # Browser JSON may serialize an integral float as an integer. Never equate a flag to a number.
    if isinstance(left, dict):
        return (
            isinstance(right, dict) and left.keys() == right.keys() and all(same(v, right[k]) for k, v in left.items())
        )
    if isinstance(left, list):
        return (
            isinstance(right, list)
            and len(left) == len(right)
            and all(same(a, b) for a, b in zip(left, right, strict=True))
        )
    if type(left) is bool or type(right) is bool:
        return left is right
    return left == right


def verify(record: dict) -> int:
    lab = "rounds" in record
    rounds = record["rounds"] if lab else [record]
    if not 1 <= len(rounds) <= V3_DEPTH + 1:
        raise ValueError("Invalid round count")
    model = ClosingMenus()
    pos = None
    for step, item in enumerate(rounds):
        saved = item["audit"]
        inputs = saved["inputs"]
        if pos is None:
            pos = public_position(inputs)
            order = Order(**inputs["order"])
            penalty = inputs["exit_per_unit"]
            agent = Negotiator(model, penalty)
        if not lab:
            if pos.timing and (
                pos.timing.now != record["recorded_at"]
                or pos.timing.valid_until(pos.board.clock) != record["valid_until_exclusive"]
            ):
                raise ValueError("Quote timing mismatch")
            strategy = inputs.get("strategy", "rc2")
            if (strategy in ("stream", "joint", "trust", "payoff")) != ("market" in record):
                raise ValueError("Missing or unexpected market evidence")
            market: JointMenus | MarketWindow | None = None
            if (strategy == "payoff") != ("payoff" in record) or (strategy == "payoff") != ("payoff_audit" in record):
                raise ValueError("Missing or unexpected payoff comparison")
            if strategy == "payoff":
                market = PayoffMenus.restore(inputs.get("market_history"))
            elif strategy == "stream":
                market = MarketWindow.restore(inputs.get("market_history"))
            elif strategy == "trust":
                market = TrustMenus.restore(inputs.get("market_history"))
            elif strategy == "joint":
                market = JointMenus.restore(inputs.get("market_history"))
            reference = decision_record(pos, order, penalty, record["currency"], strategy=strategy, market=market)
            if not same({k: record[k] for k in reference}, reference):
                raise ValueError("Decision mismatch")
            return 1
        ranked = agent.rank(pos)
        rebuilt = audit(pos, order, model, penalty, ranked)
        if not same(saved, rebuilt):
            raise ValueError("Calculation mismatch")
        selected = item["chosen"]
        if type(selected) is not int or not 0 <= selected < len(ranked):
            raise ValueError("Missing choice")
        p = ranked[selected].proposal
        observed = item["observed"]
        if observed is None:
            if step != len(rounds) - 1:
                raise ValueError("Missing response")
            continue
        outcome, reply = observed["outcome"], observed["reply"]
        if (outcome == "counter") != (type(reply) is int) or (outcome != "counter" and reply is not None):
            raise ValueError("Invalid counter")
        if p.move.bid and outcome in ("counter", "deadline", "walk"):
            if step == len(rounds) - 1:
                raise ValueError("Missing next position")
            pos = pos.advance(p, reply, declined=outcome == "deadline")
        else:
            expected = "deal" if p.move.bid else "accept" if p.move.seller else "cover"
            if outcome != expected or step != len(rounds) - 1:
                raise ValueError("Inconsistent final action")
    return len(rounds)


def unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate key")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    try:
        with args.path.open("rb") as f:
            raw = f.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError("Oversized record")
        count = verify(json.loads(raw, object_pairs_hook=unique))
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        ArithmeticError,
        RecursionError,
        OSError,
    ) as exc:
        parser.error(f"Could not reproduce the decisions ({type(exc).__name__}). Check the record and model version.")
    print(f"Reproduced {count} round(s) from supplied inputs. This checks decision math, not source authenticity.")
