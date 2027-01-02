"""Replay price rankings from a local buyer review or an exported lab session."""

import argparse
import json
from pathlib import Path

from src.config.heuristics import V3_DEPTH
from src.engine.closing import ClosingMenus
from src.engine.exchange import Negotiator, Position
from src.engine.policy import DEFAULT_STRATEGY, policy_for
from src.engine.position import PUBLIC_SEATS, restore_position
from src.engine.market import Market, Quote
from src.engine.packages import Order, Packages, Terms
from src.engine.trace import audit, decision_rates
from src.engine.timing import RiskLimit, Timing, Window
from src.engine.v3 import State
from src.pilot.report import decision_record


# Also accept previously exported indented five-seller, two-wait decision trees.
MAX_RECORD_BYTES = 32 * 1024 * 1024


def public_position(inputs: dict) -> Position:
    order = Order(**inputs["order"])
    ceiling, cover = inputs["ceiling"], inputs["emergency"]
    quotes, terms = [], {}
    locks: dict[str, tuple[str, ...]] = {}
    if len(inputs["quotes"]) > len(PUBLIC_SEATS):
        raise ValueError("Too many suppliers")
    for entry in inputs["quotes"]:
        name = entry["seller"]
        if name not in PUBLIC_SEATS:
            raise ValueError("Expected a supplier alias")
        history = tuple(tuple(pair) for pair in entry["history"])
        state = State(entry["opening"], ceiling, (cover,) * (V3_DEPTH + 1), history, tuple(entry.get("declines", [])))
        quotes.append(Quote(name, entry["through"], state))
        terms[name] = Terms(**entry["base_terms"])
        if history:
            locks[name] = ("delivery",) if entry["extended"] else ()
    board = Market(inputs["clock"], tuple(quotes), ceiling, cover)
    allowed = ("delivery",) if inputs["allow_delivery"] else ()
    timing = None
    if "timing" in inputs:
        spec = inputs["timing"]
        timing = Timing(
            spec["now"],
            tuple(Window(**w) for w in spec["windows"]),
            RiskLimit(**spec["risk"]) if "risk" in spec else None,
            spec.get("max_extra"),
        )
    return restore_position(board, Packages(order, terms), allowed, locks, timing)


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
    if "rounds" in record:
        if "audit" in record:
            raise ValueError("Ambiguous lab and buyer record")
        return _verify_lab(record["rounds"])
    inputs = record["audit"]["inputs"]
    pos = public_position(inputs)
    if pos.timing and (
        pos.timing.now != record["recorded_at"]
        or pos.timing.valid_until(pos.board.clock) != record["valid_until_exclusive"]
    ):
        raise ValueError("Quote timing mismatch")
    strategy = inputs.get("strategy", DEFAULT_STRATEGY)
    market = policy_for(strategy).restore(inputs)
    reference = decision_record(
        pos,
        Order(**inputs["order"]),
        inputs["exit_per_unit"],
        record["currency"],
        strategy=strategy,
        market=market,
        loss_weight_bps=inputs.get("loss_weight_bps"),
        appetite=inputs.get("appetite"),
    )
    # Extra desk/journal metadata is allowed. Policy evidence must match in both directions.
    evidence = {
        "strategy",
        "profiles",
        "market",
        "confidence",
        "payoff",
        "payoff_audit",
        "acceptance",
        "downside",
        "appetite",
    }
    if evidence.intersection(record) != evidence.intersection(reference):
        raise ValueError("Decision evidence mismatch")
    if not reference.keys() <= record.keys() or not same({k: record[k] for k in reference}, reference):
        raise ValueError("Decision mismatch")
    if market and "payoff" in record:
        decision_rates(record)
    return 1


def _verify_lab(rounds: list) -> int:
    """Follow the exported choices from the first board using the lab's fixed RC2 model."""
    if not 1 <= len(rounds) <= V3_DEPTH + 1:
        raise ValueError("Invalid round count")
    inputs = rounds[0]["audit"]["inputs"]
    pos = public_position(inputs)
    order = Order(**inputs["order"])
    penalty = inputs["exit_per_unit"]
    model = ClosingMenus()
    agent = Negotiator(model, penalty)
    for step, item in enumerate(rounds):
        saved = item["audit"]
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
            raw = f.read(MAX_RECORD_BYTES + 1)
        if len(raw) > MAX_RECORD_BYTES:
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
