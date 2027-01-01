"""Read confirmed desk quotes, journal a separate recommendation and compare a later human action."""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
from dataclasses import asdict
from decimal import InvalidOperation
from pathlib import Path
from statistics import fmean
from time import time

from src.engine.market import Market
from src.engine.packages import Packages, natural
from src.sim.market import fit
from src.sim.response_selection import Predictor, histories, select


from src.pilot.confirmed import build, cents as cents, snapshot


def advise(board: Market, packages: Packages, model: Predictor, penalty: int) -> dict:
    planner = model.planner(penalty, packages)
    ranked = planner.rank(board)
    best = ranked[0]
    action = best.move
    active = board.check(action)
    data = {}
    for q in board.quotes:
        c = packages.order.cost(packages.terms[q.seller], q.local.ask)
        data[q.seller] = dict(
            ask=q.local.ask,
            through=q.through,
            turn=q.local.turn,
            previous=q.local.history[-1][0] if q.local.history else 1,
            cost=asdict(c),
            economic=c.per_unit,
        )
    forecast = None
    if action.bid:
        assert active is not None
        f = model.forecast(active.local, action.price)
        assert f is not None
        forecast = dict(deal=f.accept, walk=f.walk)
    return dict(
        model=model.name,
        clock=board.clock,
        emergency=board.emergency,
        quotes=data,
        suggestion=asdict(action),
        expected_economic=best.cost,
        expected_exits=best.walks,
        score=best.score,
        forecast=forecast,
        immediate=asdict(planner.purchase(board).move),
    )


def record(folder: Path, key: str, data: dict) -> None:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", key):
        raise ValueError("Use an opaque case identifier")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (folder / (key + ".json")).open("x", encoding="utf-8") as out:
        json.dump(data, out, ensure_ascii=False, allow_nan=False)


def review(prediction: dict, human: dict) -> dict:
    """Compare only observed human choices. Non-grid bids can be valid human actions."""
    if set(human) != {"at", "seller", "bid", "price", "outcome"}:
        raise ValueError("Unexpected resolution fields")
    at, seat, bid, price, outcome = (human[k] for k in ("at", "seller", "bid", "price", "outcome"))
    natural(at, price)
    if at <= prediction["recorded_at"] or type(bid) is not bool or not price:
        raise ValueError("Resolution must follow the prediction")
    if seat is None:
        if bid or price != prediction["emergency"]:
            raise ValueError("Invalid cover")
    else:
        quote = prediction["quotes"][seat]
        if bid and (prediction["clock"] >= 3 or not quote["previous"] <= price < quote["ask"]):
            raise ValueError("Invalid bid")
        if not bid and price != quote["ask"]:
            raise ValueError("Invalid acceptance")
    if outcome not in ({"deal", "counter", "walk", "deadline", None} if bid else {"purchase"}):
        raise ValueError("Unexpected outcome")
    if bid and ((outcome == "deadline" and quote["turn"] != 2) or (outcome == "counter" and quote["turn"] == 2)):
        raise ValueError("Outcome disagrees with negotiation round")
    suggested = prediction["suggestion"]
    same = seat == suggested["seller"]
    exact = same and price == suggested["price"] and bid == suggested["bid"]
    loss = None
    if exact and bid and outcome is not None:
        loss = (prediction["forecast"]["deal"] - int(outcome == "deal")) ** 2
    return dict(same_supplier=same, exact=exact, deal_error=loss, **human)


def summary(folder: Path) -> dict:
    rows = []
    total = 0
    for p in (folder / "predictions").glob("*.json"):
        total += 1
        path = folder / "observations" / p.name
        if path.exists():
            rows.append(json.loads(path.read_text()))
    errors = [r["deal_error"] for r in rows if r["deal_error"] is not None]
    return dict(
        predictions=total,
        pending=total - len(rows),
        resolved=len(rows),
        same_supplier=sum(r["same_supplier"] for r in rows),
        exact=sum(r["exact"] for r in rows),
        scored_bids=len(errors),
        matched_deal_brier=fmean(errors) if errors else None,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path("private-pilot/v33"))
    commands = parser.add_subparsers(dest="cmd", required=True)
    run = commands.add_parser("predict")
    run.add_argument("case")
    run.add_argument("plan", type=Path)
    run.add_argument("desk", type=Path)
    run.add_argument("--history", type=Path)
    run.add_argument("--split", type=int)
    resolve = commands.add_parser("resolve")
    resolve.add_argument("case")
    resolve.add_argument("action", type=Path)
    commands.add_parser("summary")
    commands.add_parser("demo")
    args = parser.parse_args()
    folder = args.folder
    try:
        if args.cmd == "demo":
            fixture = json.loads((Path(__file__).parents[2] / "data/eval/core_v33_demo.json").read_text())
            plan = fixture["plan"]
            board, terms = build(fixture["snapshot"], plan, fixture["as_of"], demo=True)
            result = dict(simulation=True, **advise(board, terms, Predictor("frozen", fit(), False), plan["exit_cost"]))
        elif args.cmd == "predict":
            plan = json.loads(args.plan.read_text())
            if (args.history is None) != (args.split is None):
                raise ValueError
            now = int(time())
            base = fit()
            prior = histories(args.history, args.split, now) if args.history else ([], [])
            model, selection = select(base, *prior)
            snap = snapshot(args.desk, plan["deal_id"])
            now = int(time())
            board, terms = build(snap, plan, now)
            rec = advise(board, terms, model, plan["exit_cost"])
            record(folder / "predictions", args.case, dict(recorded_at=now, selection=selection, **rec))
            result = dict(recorded=True)
        elif args.cmd == "resolve":
            if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", args.case):
                raise ValueError
            prediction = json.loads((folder / "predictions" / (args.case + ".json")).read_text())
            observation = review(prediction, json.loads(args.action.read_text()))
            if observation["at"] > time():
                raise ValueError
            record(folder / "observations", args.case, observation)
            result = dict(resolved=True)
        else:
            result = summary(folder)
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError, InvalidOperation, OSError, sqlite3.Error):
        parser.error("Invalid, stale, unavailable or already recorded input. Check the pilot contract.")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
