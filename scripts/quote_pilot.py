"""Aggregate an offline, de-identified quote review. No desk, mailbox, model or output file."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from statistics import median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.eval_quote_reader import bounds, in_band, outcome, rule_value, tally  # noqa: E402
from src.desk.parse import parse_quote  # noqa: E402

GROUPS = ("plain", "history", "fees", "history_and_fees", "other")
REQUIRED = {"id", "text", "currency", "target", "ceiling", "own_offer", "group"}
TIMING = {"manual_seconds", "assisted_seconds"}


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def unique_fields(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("Repeated field")
    return dict(pairs)


def validate(row):
    if not isinstance(row, dict) or set(row) not in (REQUIRED, REQUIRED | TIMING):
        raise ValueError("Use the documented fields and supply both times or neither")
    if any(not isinstance(row[k], str) or not row[k].strip() for k in ("id", "text")):
        raise ValueError("Missing ID or text")
    if row["currency"] not in ("CNY", "USD", "EUR") or row["group"] not in GROUPS:
        raise ValueError("Unsupported currency or group")
    if not positive(row["target"]) or not positive(row["ceiling"]) or row["target"] > row["ceiling"]:
        raise ValueError("Invalid price band")
    if row["own_offer"] is not None and not positive(row["own_offer"]):
        raise ValueError("Label must be a positive amount or null")
    if TIMING <= row.keys() and not all(positive(row[k]) for k in TIMING):
        raise ValueError("Timings must be positive and finite")


def summarize(lines):
    buckets = {key: [] for key in GROUPS}
    ids, texts, deltas = set(), set(), []
    for line_no, line in enumerate(lines, 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, object_pairs_hook=unique_fields)
            validate(row)
            key = row["id"].strip()
            text = " ".join(row["text"].split())
            if key in ids or text in texts:
                raise ValueError("Duplicate ID or message")
            ids.add(key)
            texts.add(text)
            low, high = bounds(row["target"], row["ceiling"])
            reading = parse_quote(row["text"], deal_currency=row["currency"])
            price = in_band(rule_value(reading), low, high)
            buckets[row["group"]].append(outcome(price, row["own_offer"]))
            if "manual_seconds" in row:
                deltas.append(row["manual_seconds"] - row["assisted_seconds"])
        except (KeyError, ValueError, TypeError, OverflowError):
            # JSON decoder and parser errors can contain supplier text.
            raise ValueError(f"Invalid or duplicate input on line {line_no}. Check the pilot schema.") from None
    if not ids:
        raise ValueError("No pilot records")
    counts = tally([item for group in buckets.values() for item in group])
    reads = counts["correct"] + counts["wrong"]
    return {
        "reader": "offline rules",
        "messages": len(ids),
        "outcomes": counts,
        "wrong_share_of_reads": counts["wrong"] / reads if reads else None,
        "by_group": {key: tally(items) for key, items in buckets.items() if items},
        "timed_pairs": len(deltas),
        "median_manual_minus_assisted_seconds": median(deltas) if deltas else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Locally labelled JSONL, one message per line")
    args = parser.parse_args()
    try:
        with args.input.open(encoding="utf-8-sig") as source:
            report = summarize(source)
    except (OSError, UnicodeError):
        parser.error("Cannot read pilot file as UTF-8")
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
