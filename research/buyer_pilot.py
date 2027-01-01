"""Build an offline buyer study. No personal details, server or supplier connections."""

import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import fmean, median

from research.poker_llm import buy, cash
from research.poker_study import EXIT_USD, scenario
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import resolve_step

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/demo/buyer-pilot.html"
STUDY = ROOT / "results/poker_study.json"


def example(index):
    """An expiring last-round offer. No reply to the candidate bid is consulted."""
    case = scenario("standard", 4301, index)
    pos = conservative(Book(case.board, case.packages, LIMITS)).start()
    model = ClosingMenus()
    policy = Negotiator(model, EXIT_USD)
    for _ in range(2):
        action = policy(pos)
        if not action.move.bid:
            return None
        step, _ = resolve_step(case, pos, action)
        if step.outcome != "counter":
            return None
        pos = pos.advance(action, step.reply)
    direct = buy(pos)
    now = cash(pos, direct)
    for decision in policy.rank(pos):
        a = decision.proposal
        if not a.move.bid or a.move.seller != direct.move.seller:
            continue
        q = pos.board.check(a.move)
        if q.through != pos.board.clock or q.local.turn != 2:
            continue
        later = pos.advance(a, None)
        fallback = cash(later, buy(later))
        won = cash(pos, a)
        if not won < now < fallback:
            continue
        n, yes, walk, _ = model.forecast(q.local, a.move.price, a.bundle)
        if walk != 0 or not 0 < yes < 1:
            continue
        deals = round(n * yes)
        expected = (deals * won + (n - deals) * fallback) / n
        if abs(expected - decision.expected * 100) > 0.01:
            raise ValueError("Wrong branch pricing")
        if abs(expected - now) < 1:
            continue
        return dict(index=index, now=now, won=won, fallback=fallback, n=n, deals=deals)
    return None


def average(case):
    return (case["deals"] * case["won"] + (case["n"] - case["deals"]) * case["fallback"]) / case["n"]


def cases():
    # Select on estimated decision only. Balance the two answer types for usability.
    groups = {True: [], False: []}
    for i in range(10000):
        c = example(i)
        if c:
            group = groups[average(c) < c["now"]]
            if len(group) < 4:
                group.append(c)
        if all(len(g) == 4 for g in groups.values()):
            sequence = (True, False, False, True, False, True, True, False)
            return [groups[k].pop(0) for k in sequence]
    raise ValueError("Insufficient eligible examples")


def evidence(data):
    return {
        mode: [
            group["effects"]["history"]["mean_ci"],
            group["effects"]["planning"]["mean_ci"],
            data["replication"]["markets"][mode]["effects"]["history"]["mean_ci"],
            data["replication"]["markets"][mode]["effects"]["planning"]["mean_ci"],
        ]
        for mode, group in data["markets"].items()
    }


def render():
    template = Path(__file__).with_suffix(".html").read_text()
    data = json.loads(STUDY.read_text())
    highlights = {
        "risk": data["markets"]["clearance"]["effects"]["history"],
        "standard": data["markets"]["standard"]["arms"],
        "qwen": data["qwen_pilot"],
    }
    return (
        template.replace("/*CASES*/", json.dumps(cases()))
        .replace("/*STUDY*/", json.dumps(evidence(data)))
        .replace("/*COMPARE*/", json.dumps(highlights))
    )


def schedule(code, tasks):
    if type(code) is not int or not 1 <= code <= 8:
        raise ValueError("Assign each participant one slot from 1 to 8")
    return [(tasks[(i + 2 * (code - 1)) % 8], (i < 4) == (code <= 4)) for i in range(8)]


def score(session, tasks):
    if (
        not isinstance(session, dict)
        or set(session) != {"version", "slot", "choices"}
        or session["version"] != "buyer-1"
        or not isinstance(session["choices"], list)
    ):
        raise ValueError("Unknown study format")
    rows = []
    for (case, assisted), row in zip(schedule(session["slot"], tasks), session["choices"], strict=True):
        if (
            not isinstance(row, dict)
            or set(row) != {"index", "assisted", "bid", "ms", "reason"}
            or type(row["index"]) is not int
            or row["index"] != case["index"]
            or row["assisted"] is not assisted
            or type(row["bid"]) is not bool
            or type(row["ms"]) is not int
            or not 0 <= row["ms"] <= 86400000
            or row["reason"] not in ("cost", "expiry", "trust", "other")
        ):
            raise ValueError("Invalid answer, time or assignment")
        bid = average(case)
        direct = case["now"]
        regret = ((bid if row["bid"] else direct) - min(bid, direct)) / 100
        rows.append(
            dict(
                assisted=assisted,
                seconds=row["ms"] / 1000,
                gap=regret,
                override=row["bid"] != (bid < direct),
                reason=row["reason"],
            )
        )
    return rows


def aggregate(sessions):
    tasks = cases()
    ids, differences, reasons = set(), [], Counter()
    for session in sessions:
        rows = score(session, tasks)
        slot = session["slot"]
        if slot in ids:
            raise ValueError("Repeated participant slot")
        ids.add(slot)
        reasons.update(r["reason"] for r in rows if r["assisted"] and r["override"])
        diff = {}
        for metric in ("seconds", "gap"):
            manual, aided = (fmean(r[metric] for r in rows if r["assisted"] == t) for t in (False, True))
            diff[metric] = manual - aided
        differences.append(diff)
    if not differences:
        raise ValueError("Empty cohort")
    return dict(
        participants=len(ids),
        balanced=len(ids) == 8,
        median_seconds_saved=median(d["seconds"] for d in differences),
        median_model_gap_reduction_usd=median(d["gap"] for d in differences),
        reasons_for_disagreement=dict(reasons),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    run = parser.add_mutually_exclusive_group()
    run.add_argument("--check", action="store_true")
    run.add_argument("--summarize", nargs="+", type=Path)
    args = parser.parse_args()
    if args.summarize:
        print(json.dumps(aggregate([json.loads(p.read_text()) for p in args.summarize]), indent=2))
    elif args.check:
        if OUTPUT.read_text() != render():
            raise SystemExit("Rebuild buyer pilot")
    else:
        OUTPUT.write_text(render())
