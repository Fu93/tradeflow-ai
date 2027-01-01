"""Inspect non-binding public comparisons or replay recorded answers offline."""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from pathlib import Path

from src.engine.exchange import Negotiator, Proposal
from src.engine.intel import Observation, Question, available, prepare
from src.engine.market import Move
from src.sim.exchange_demo import DEMO, read, recommend
from src.sim.intel import FEE, MODEL, build


def inspect(plan: dict, answers: dict):
    book = read({**plan, "history": []}).book
    if not isinstance(answers, dict) or answers.keys() - book.contracts.keys():
        raise ValueError("Unknown seller")
    histories = {}
    intel = {}
    for name in book.contracts:
        records = answers.get(name, [])
        if not isinstance(records, list) or any(set(r) != {"question", "answer"} for r in records):
            raise ValueError("Malformed comparison history")
        issues = available(book, name)
        if not issues and not records:
            continue
        h = tuple(Observation(Question(**r["question"]), r["answer"]) for r in records)
        b = MODEL.infer(issues, h)
        histories[name] = h
        intel[name] = dict(
            top_probability=dict(zip(issues, b.top, strict=True)) if len(issues) > 1 else None,
            estimated_bps=dict(zip(issues, b.means, strict=True)),
            next_question=asdict(b.question) if b.question and not plan["history"] else None,
            answered=sum(r.answer != "silent" for r in h),
        )
    return book, histories, intel


def demo(plan: dict, answers: dict, models=None, *, consumes_slots=False):
    if consumes_slots:
        if answers:
            raise ValueError("Cannot reconstruct elapsed slots from pre-bid answers")
        pos = read(plan, slack_only=True)
        base, _ = build() if models is None else models
        return dict(
            offline=True,
            automatic_execution=False,
            assumed_pre_bid_channel=False,
            suppliers={},
            illustrative_query_cost_usd=0,
            slack_reference=recommend(pos, Negotiator(base.responses, plan["exit_cost"]))["best"],
        )
    original = read(plan, slack_only=True) if not plan["history"] else None
    read(plan)  # validate every submitted binding move against the original mandate
    book, histories, intel = inspect(plan, answers)
    base, tables = build() if models is None else models
    base = Negotiator(base.responses, plan["exit_cost"])
    pos, policy = prepare(book, base, MODEL, tables, histories)
    for row in plan["history"]:
        action = Proposal(Move(row["seller"], row["bid"], True), tuple(row["bundle"]))
        pos = pos.advance(action, row["reply"])
    return dict(
        offline=True,
        automatic_execution=False,
        assumed_pre_bid_channel=True,
        illustrative_query_cost_usd=FEE * sum(map(len, histories.values())),
        suppliers=intel,
        slack_reference=recommend(original, base)["best"] if original else None,
        research_if_stop_now=recommend(pos, policy),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=DEMO)
    parser.add_argument("--answers", type=Path)
    parser.add_argument(
        "--consumes-slots", action="store_true", help="Skip elicitation when questions consume bid slots"
    )
    args = parser.parse_args()
    try:
        result = demo(
            json.loads(args.path.read_text()),
            json.loads(args.answers.read_text()) if args.answers else {},
            consumes_slots=args.consumes_slots,
        )
    except (ValueError, TypeError, KeyError, OverflowError, AttributeError, OSError):
        parser.error("Check the mandate, RFQ transcript and binding history")
    print(json.dumps(result, indent=2))
