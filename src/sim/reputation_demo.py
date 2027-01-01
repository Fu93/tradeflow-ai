"""Replay a public RFQ and persist only resolved orders, without mutating the input ledger."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.engine.exchange import Negotiator, Proposal
from src.engine.inquiry import Channel, Session
from src.engine.intel import available, prepare
from src.engine.market import Move
from src.engine.reputation import Event, Evidence, Ledger, Review, route, scoped
from src.sim.exchange_demo import read
from src.sim.inquiry import RULES
from src.sim.inquiry_demo import parse
from src.sim.intel import MODEL
from src.sim.reputation import POLICY, train

DEMO = Path(__file__).resolve().parents[2] / "data/eval/core_v37_demo.json"


def load_ledger(data: dict) -> Ledger:
    if set(data) != {"orders", "evidence"} or not all(isinstance(data[k], list) for k in data):
        raise ValueError("Invalid supplier history")
    return Ledger(
        tuple(data["orders"]), tuple(Evidence(**{**e, "review": Review(**e["review"])}) for e in data["evidence"])
    )


def event(data: dict) -> Event:
    a = data["action"]
    if set(data) != {"action", "outcome", "reply"} or set(a) != {"move", "bundle"} or not isinstance(a["bundle"], list):
        raise ValueError("Invalid public outcome")
    return Event(Proposal(Move(**a["move"]), tuple(a["bundle"])), data["outcome"], data["reply"])


def decide(data: dict, ledger: Ledger, models):
    expected = {"order_id", "aliases", "plan", "channel", "records", "events"}
    if (
        set(data) - {"shared_channel"} != expected
        or data["plan"]["history"] != []
        or not all(isinstance(data[k], list) for k in ("records", "events"))
    ):
        raise ValueError("Use events for all binding actions")
    key = data["order_id"]
    if type(key) is not str or not key.strip() or key in ledger.orders:
        raise ValueError("Missing or previously committed order")
    book = read(data["plan"]).book
    aliases = data["aliases"]
    channel = Channel(**data["channel"])
    base, tables, model = models
    base = Negotiator(base.responses, data["plan"]["exit_cost"])
    records = tuple(parse(r) for r in data["records"])
    events = tuple(event(r) for r in data["events"])
    choice = route(book, aliases, ledger, channel, POLICY, model, shared_channel=data.get("shared_channel", False))
    selected = scoped(book, choice)
    out = dict(
        offline=True,
        automatic_execution=False,
        order_id=key,
        route=asdict(choice),
        charge=len(records) * channel.charge,
    )
    if choice.version == "v36":
        session = Session(selected, base, tables, RULES)
        result = session.evaluate(channel, records)
        if result.request:
            if events:
                raise ValueError("Cannot start bidding during RFQ")
            out["next_question"] = asdict(result.request)
            return out, None
        position, policy = session.strategy(channel, records)
    else:
        histories: dict[str, tuple] = {}
        for r in records:
            if r.seller not in choice.eligible:
                raise ValueError("Unrequested supplier response")
            histories[r.seller] = histories.get(r.seller, ()) + (r.observation,)
        pending = {
            name: MODEL.infer(available(selected, name), histories.get(name, ())).question for name in choice.eligible
        }
        for name, question in pending.items():
            if question:
                if events:
                    raise ValueError("Cannot start bidding during RFQ")
                out["next_question"] = dict(seller=name, question=asdict(question))
                return out, None
        position, policy = prepare(selected, base, MODEL, tables, histories)
    for i, step in enumerate(events):
        if step.action != policy(position):
            raise ValueError("Binding event differs from this policy's suggested action")
        if step.outcome in ("deal", "accept", "cover"):
            if i + 1 != len(events):
                raise ValueError("Events after award")
            updated = ledger.close(key, book, aliases, records, events)
            out["reviews"] = [
                dict(
                    **asdict(e.review),
                    target=e.review.target,
                    supported=e.review.supported,
                    paid_as_offered=e.review.paid_as_offered,
                )
                for e in updated.evidence[len(ledger.evidence) :]
            ]
            out["closed"] = True
            return out, updated
        if step.outcome not in ("walk", "deadline", "counter") or (step.outcome == "counter") != (
            step.reply is not None
        ):
            raise ValueError("Invalid unresolved event")
        position = position.advance(step.action, step.reply)
    action = policy(position)
    contract = position.check(action)
    out.update(closed=False, proposal=asdict(action), terms=asdict(contract.terms) if contract else None)
    return out, None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=DEMO)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--save", type=Path, help="New file for the next order, only after award")
    args = parser.parse_args()
    try:
        data = json.loads(args.path.read_text())
        history = load_ledger(json.loads(args.ledger.read_text())) if args.ledger else Ledger()
        result, snapshot = decide(data, history, train())
        if args.save:
            if snapshot is None:
                parser.error("Unfinished order. No history written.")
            with args.save.open("x") as f:
                json.dump(asdict(snapshot), f, indent=2)
                f.write("\n")
        print(json.dumps(result, indent=2))
    except FileExistsError:
        parser.error("Destination already exists. Choose a new snapshot path.")
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError, OSError) as exc:
        parser.error(f"Check the input or ledger ({type(exc).__name__})")
