"""Local paired trial ledger. The operator supplies two matched, distinct orders per pair."""

import argparse
import csv
import json
from math import ceil
from pathlib import Path
import re
from secrets import randbelow
from statistics import fmean, stdev

KEYS = ("pair", "order")
FIELDS = ("total_cents", "work_seconds", "late", "backup", "exit", "followed", "incident")
HEADER = (*KEYS, "arm", *FIELDS)


def read(path, expected):
    with path.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if tuple(reader.fieldnames or ()) != expected:
            raise ValueError(f"Expected columns {expected}")
        rows = list(reader)
    if not rows or any(None in r or None in r.values() for r in rows):
        raise ValueError("Empty or malformed file")
    return rows


def match(rows):
    pairs = {}
    seen = set()
    for r in rows:
        if not all(re.fullmatch("[A-Z][0-9]{1,9}", r[k]) for k in KEYS) or r["order"] in seen:
            raise ValueError("Use unique order codes and letter plus digits only")
        seen.add(r["order"])
        pairs.setdefault(r["pair"], []).append(r)
    if any(len(p) != 2 for p in pairs.values()):
        raise ValueError("Exactly two eligible orders per pair required")
    return pairs


def assign(eligible, target):
    pairs = match(read(eligible, KEYS))
    with target.open("x", newline="") as f:
        writer = csv.DictWriter(f, HEADER)
        writer.writeheader()
        for pair in pairs.values():
            aid = randbelow(2)
            for i, r in enumerate(pair):
                writer.writerow(dict(r, arm="aid" if i == aid else "usual"))


def summarize(ledger, outcome):
    planned = read(ledger, HEADER)
    actual = read(outcome, HEADER)
    pairs = match(planned)
    match(actual)

    def key(r):
        return (r["pair"], r["order"], r["arm"])

    if {key(r) for r in planned} != {key(r) for r in actual}:
        raise ValueError("Reconcile every assigned order and arm before analysis")
    records = {key(r): r for r in actual}
    counts = {arm: dict(late=0, backup=0, exit=0, incident=0) for arm in ("usual", "aid")}
    incomplete = followed = 0
    savings = []
    seconds = []
    for p in pairs.values():
        group = {r["arm"]: records[key(r)] for r in p}
        if set(group) != set(counts):
            raise ValueError("One usual and one aided order per pair")
        for arm, r in group.items():
            for k in FIELDS:
                value = r[k]
                if not value:
                    continue
                if k in ("total_cents", "work_seconds"):
                    if not re.fullmatch("[0-9]{1,12}", value) or (k == "total_cents" and int(value) == 0):
                        raise ValueError("Expected positive cents and nonnegative seconds")
                elif value not in ("0", "1") or (arm == "usual" and k == "followed" and value != "0"):
                    raise ValueError("Unexpected indicator or control contamination")
            for k in counts[arm]:
                counts[arm][k] += int(r[k] == "1")
        if any(not r[k] for r in group.values() for k in FIELDS):
            incomplete += 1
            continue
        usual, aid = group["usual"], group["aid"]
        followed += int(aid["followed"])
        savings.append((int(usual["total_cents"]) - int(aid["total_cents"])) / 100)
        seconds.append(int(usual["work_seconds"]) - int(aid["work_seconds"]))
    result = dict(
        pairs=len(pairs),
        pending_pairs=incomplete,
        observed_counts=counts,
        pause=any(c["incident"] for c in counts.values()),
    )
    if incomplete:
        return result
    return dict(
        **result,
        followed=followed,
        mean_saved_usd=fmean(savings),
        sd_paired_usd=stdev(savings) if len(savings) > 1 else None,
        mean_seconds_saved=fmean(seconds),
        worst_five_pct_mean_saving=fmean(sorted(savings)[: ceil(len(savings) / 20)]),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["assign", "report"])
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    if args.mode == "assign":
        assign(args.source, args.target)
    else:
        print(json.dumps(summarize(args.source, args.target), indent=2))
