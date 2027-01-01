"""Offline v3.6 decision, exact RFQ replay and optional channel-state handoff."""

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.engine.exchange import Negotiator, Proposal
from src.engine.inquiry import Channel, Record, Session
from src.engine.inquiry_monitor import Monitor
from src.engine.intel import Observation, Question
from src.engine.market import Move
from src.sim.exchange_demo import explain, read
from src.sim.inquiry import RULES
from src.sim.inquiry_streams import DUAL
from src.sim.intel import build

DEMO = Path(__file__).resolve().parents[2] / "data/eval/core_v36_demo.json"


def parse(row):
    if set(row) != {"seller", "observation"} or set(row["observation"]) != {"question", "answer"}:
        raise ValueError("Unexpected record")
    reply = row["observation"]
    q = Question(**reply["question"])
    if type(q.discount_bps) is not int:
        raise ValueError("Expected integer basis points")
    return Record(row["seller"], Observation(q, reply["answer"]))


def demo(data, models=None):
    if set(data) - {"plan", "channel", "records", "monitor"} or not isinstance(data["records"], list):
        raise ValueError("Unexpected inquiry data")
    plan = data["plan"]
    read(plan)
    book = read({**plan, "history": []}).book
    channel = Channel(**data["channel"])
    monitor = Monitor(**data["monitor"]) if "monitor" in data else DUAL
    records = tuple(map(parse, data["records"]))
    base, tables = build() if models is None else models
    session = Session(book, Negotiator(base.responses, plan["exit_cost"]), tables, RULES)
    current = monitor.screen(channel)
    result = session.evaluate(current, records)
    out = dict(
        offline=True,
        automatic_execution=False,
        reason="channel_paused" if monitor.paused else result.reason,
        charge=result.charge,
        contradictions=result.contradictions,
        initial_reference=explain(session.reference, session.baseline),
        next_question=asdict(result.request) if result.request else None,
    )
    if result.plan:
        p = result.plan
        out["model"] = dict(
            strong_probability=p.confidence,
            unreliable_probability=p.suspect,
            expected_gain_if_strong=p.option.upside,
            expected_gain_if_weak=p.option.weak_gain,
            incremental_question_value=p.value,
            posterior_score_gain=p.gain,
        )
    if result.request:
        if plan["history"]:
            raise ValueError("Unresolved comparison before binding offers")
        return out
    pos, policy = session.strategy(current, records)
    for row in plan["history"]:
        action = Proposal(Move(row["seller"], row["bid"], True), tuple(row["bundle"]))
        pos = pos.advance(action, row["reply"])
    next_action = policy(pos)
    c = pos.check(next_action)
    out["proposal"] = asdict(next_action)
    if c:
        out["terms"] = asdict(c.terms)
        out["cost_if_accepted"] = asdict(c.cost(next_action.move.price))
    out["monitor_for_next_order"] = asdict(monitor.update(result))
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=DEMO)
    args = parser.parse_args()
    try:
        print(json.dumps(demo(json.loads(args.path.read_text())), indent=2))
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError, OSError):
        parser.error("Invalid order, channel, monitor or transcript")
