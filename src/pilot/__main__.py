"""Offline procurement pilot. Desk access is strictly read-only, including for retries."""

from __future__ import annotations
import argparse
from decimal import InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from time import time
from src.pilot.confirmed import snapshot
from src.pilot.evidence import compare_history
from src.pilot.journal import packed, resolve, save, summary
from src.pilot.review import review

DEMO = Path(__file__).resolve().parents[2] / "data/eval/core_v38_demo.json"


def unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate field")
    return obj


def integer(value):
    if len(value) > 15:
        raise ValueError("Number out of range")
    return int(value)


def reject(value):
    raise ValueError("Expected integer units")


def read(path, limit=65536):
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Input too large")
    return json.loads(raw, object_pairs_hook=unique, parse_int=integer, parse_float=reject, parse_constant=reject)


def demo():
    sample = json.loads(DEMO.read_text())
    return review(sample["snapshot"], sample["plan"], sample["as_of"], demo=True)


def predict(folder, case, desk, plan, history=None):
    journal = folder / "reviews.sqlite3"
    if desk.resolve() == journal.resolve() or journal.exists() and journal.samefile(desk):
        raise ValueError("Use a separate journal")
    snap = snapshot(desk, plan["deal_id"])
    if ("evidence" in plan) != (history is not None):
        raise ValueError("Expected a paired history and market scope")
    prediction = review(snap, {k: v for k, v in plan.items() if k != "evidence"}, int(time()))
    if history is not None:
        prediction["local_estimate"] = compare_history(plan, prediction, history)
    source = hashlib.sha256(
        packed([plan, prediction["clock"], prediction["valid_until_exclusive"]]).encode()
    ).hexdigest()

    def validate():
        if snap != snapshot(desk, plan["deal_id"]) or int(time()) >= prediction["valid_until_exclusive"]:
            raise ValueError("Changed or expired desk state")

    return save(folder, case, source, prediction, validate=validate)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--folder", type=Path, default=Path("private-pilot/v38"))
    subs = parser.add_subparsers(dest="cmd", required=True)
    for name in ("demo", "review", "resolve", "summary"):
        sub = subs.add_parser(name)
        if name in ("review", "resolve"):
            sub.add_argument("case")
            sub.add_argument("path", type=Path)
        if name == "review":
            sub.add_argument("desk", type=Path)
            sub.add_argument("--history", type=Path, help="Earlier price-only second bids, same market and currency")
        if name in ("demo", "review"):
            sub.add_argument("--html", type=Path, help="Create a new, private review card")
    args = parser.parse_args()
    try:
        if args.cmd == "demo":
            result = demo()
        elif args.cmd == "review":
            result = predict(
                args.folder,
                args.case,
                args.desk,
                read(args.path),
                read(args.history, 16777216) if args.history else None,
            )
        elif args.cmd == "resolve":
            result = resolve(args.folder, args.case, read(args.path), int(time()))
        else:
            result = summary(args.folder)
        # Five sellers with two waits can produce a multi-megabyte branch tree.
        if args.cmd == "review":
            print(json.dumps(result, separators=(",", ":"), allow_nan=False))
        else:
            print(json.dumps(result, indent=2, allow_nan=False))
        if getattr(args, "html", None):
            from src.pilot.card import render

            card = render(result)
            with os.fdopen(
                os.open(args.html, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w", encoding="utf-8"
            ) as out:
                out.write(card)
    except FileExistsError:
        parser.error("Review available on stdout. HTML destination already exists.")
    except sqlite3.IntegrityError:
        parser.error("This snapshot has already been reviewed under another case key.")
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        IndexError,
        RecursionError,
        OverflowError,
        InvalidOperation,
        sqlite3.Error,
        OSError,
    ) as exc:
        parser.error(f"Review blocked ({type(exc).__name__}). Check input, confirmations, expiry and case key.")


if __name__ == "__main__":
    main()
