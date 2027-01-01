"""Replay the actual submitted bid, never score a hypothetical counterfactual deal."""

import argparse
import hashlib
import json
import zlib
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from statistics import fmean, stdev
from math import sqrt

from src.engine.v3 import State
from src.sim import field_audit as audit
from src.sim.market import fit

SECOND = "01f508341c5be0d6db15902ae323dd29961d5a4626129310b4f6c3d4fa8a30be"


def segment(first, second):
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    seen = set()
    tail = b""
    for i, (path, digest) in enumerate(((first, audit.DIGEST), (second, SECOND))):
        block = path.read_bytes()
        if len(block) != audit.SIZE or hashlib.sha256(block).hexdigest() != digest:
            raise ValueError("Unexpected NBER block")
        for start in range(0, len(block), 65536):
            chunk = (tail + dec.decompress(block[start : start + 65536])).split(b"\n")
            tail = chunk.pop()
            for line in chunk:
                row = line.rstrip(b"\r").split(b",")
                if not i:
                    seen.add(row[1])
                elif row[1] not in seen:
                    yield row
        if not i and tail:
            # Drop the crossing line and its entire thread.
            if len(tail.split(b",")) < 3:
                raise ValueError("Unidentified crossing record")
            seen.add(tail.split(b",")[1])


def fresh(first, second):
    keys = {r[1] for r in segment(first, second) if r[7] == b"1"}
    histories = defaultdict(list)
    sellers = {}
    items = {}
    buyers = {}
    collisions = set()
    bad = set()
    for row in segment(first, second):
        key = row[1]
        if key not in keys:
            continue
        if (
            items.setdefault(key, row[0]) != row[0]
            or buyers.setdefault(key, row[2]) != row[2]
            or not row[0]
            or not row[2]
        ):
            collisions.add(key)
        if not row[3] or sellers.setdefault(key, row[3]) != row[3]:
            bad.add(key)
        try:
            stamp = datetime.strptime(row[10].decode(), "%d%b%Y %H:%M:%S")
            histories[key].append((stamp, int(row[7]), int(row[8]), float(row[9])))
        except ValueError:
            bad.add(key)
    counts = Counter()
    collisions_by_split = Counter()
    tests = []
    earlier = []
    old_items = set()
    for key in sorted(keys):
        if key in bad:
            counts["invalid"] += 1
            continue
        events = histories[key]
        group, item = audit.extract(events, sellers[key].decode())
        counts[group] += 1
        if key in collisions:
            collisions_by_split[group] += 1
            continue
        if group == "fit":
            earlier.append(item)
            old_items.add(items[key])
        if group == "test":
            _, ask, bid = sorted(events)[:3]
            tests.append((item, ask[3], bid[3], items[key]))
    return counts, collisions_by_split, [r[:3] for r in tests], earlier, [r[0] for r in tests if r[3] not in old_items]


def supported(model, ask, bid):
    if any(abs(100 * x - round(100 * x)) > 1e-6 for x in (ask, bid)):
        return None
    a, b = round(ask * 100), round(bid * 100)
    if not 0 < b < a:
        return None
    # These fields do not enter mix(). They permit all sub-ask bids for the grid check.
    state = State(a, a, (a,) * 4)
    exact = any(x.kind == "bid" and x.price == b for x in state.actions())
    forecast = model.mix(state, b, model.prior())
    if forecast is None:
        return None
    return exact, forecast.accept


def reference(train):
    # Same smoothing, support and backoff as src.sim.field_audit.evaluate.
    table = defaultdict(Counter)
    for _, gap, progress, label in train:
        for key in ((), (gap,), (gap, progress)):
            table[key][label] += 1

    def accept(row, history=True):
        _, gap, progress, _ = row
        counts = table[()]
        for key in ((gap,), (gap, progress)) if history else ((gap,),):
            if table[key].total() >= 30:
                counts = table[key]
        return (counts["accept"] + 1) / (counts.total() + len(audit.CLASSES))

    return accept


def persistence(train, early, later):
    """Exploratory seller-level check of price acceptance residuals, no discount labels."""
    predict = reference(train)

    def residuals(rows):
        groups = defaultdict(list)
        for r in rows:
            groups[r[0]].append(int(r[3] == "accept") - predict(r))
        return groups

    before, after = residuals(early), residuals(later)
    result = {}
    for cutoff in (1, 8):
        groups = {"above": [], "other": []}
        supported = 0
        for seller, values in after.items():
            if len(before[seller]) >= cutoff:
                supported += len(values)
                groups["above" if fmean(before[seller]) > 0 else "other"].append(fmean(values))
        a, b = groups["above"], groups["other"]
        delta = fmean(a) - fmean(b)
        radius = 1.96 * sqrt(stdev(a) ** 2 / len(a) + stdev(b) ** 2 / len(b))
        result[str(cutoff)] = dict(
            covered=supported,
            sellers=len(a) + len(b),
            above=len(a),
            other=len(b),
            later_above=fmean(a),
            later_other=fmean(b),
            difference=[delta, delta - radius, delta + radius],
        )
    return dict(new_listing_cases=len(later), earlier_cases=len(early), sellers=len(after), thresholds=result)


def forecast_report(train, tests, model):
    predict = reference(train)
    groups = defaultdict(list)
    by_gap = defaultdict(list)
    for row, ask, bid in tests:
        _, gap, _, label = row
        prediction = supported(model, ask, bid)
        if prediction is None:
            continue
        exact, p = prediction
        baseline = predict(row, False)
        entry = (row, p, baseline, int(label == "accept"))
        groups["bucket"].append(entry)
        if exact:
            groups["legal"].append(entry)
            by_gap[round(100 * (1 - bid / ask))].append(entry)
        if label in ("accept", "decline", "counter"):
            groups["bucket_explicit"].append(entry)
            if exact:
                groups["legal_explicit"].append(entry)

    def summary(data):
        rows, probs, refs, truth = zip(*data, strict=True)

        def losses(pred):
            return [(p - y) ** 2 for p, y in zip(pred, truth, strict=True)]

        base, actual = losses(refs), losses(probs)
        history = losses([predict(r) for r in rows])
        return dict(
            n=len(rows),
            sellers=len({r[0] for r in rows}),
            observed=fmean(truth),
            predicted=fmean(probs),
            gap_prediction=fmean(refs),
            brier_model=fmean(actual),
            brier_gap=fmean(base),
            brier_history=fmean(history),
            model_gain_over_history=audit.clustered(rows, history, actual),
            model_gain_over_gap=audit.clustered(rows, base, actual),
            outcomes=Counter(r[3] for r in rows),
        )

    return dict(
        groups={k: summary(v) for k, v in groups.items()},
        legal_discount_pct={k: summary(v) for k, v in sorted(by_gap.items())},
    )


def report(first, second):
    histories, sellers = audit.read(first)
    train = []
    for k in sorted(histories):
        split, row = audit.extract(histories[k], sellers.get(k, b"").decode())
        if split == "fit":
            train.append(row)
    del histories, sellers
    breakdown, collisions, tests, early, later = fresh(first, second)
    return dict(
        sha256=[audit.DIGEST, SECOND],
        new_counter_threads=breakdown.total(),
        breakdown=breakdown,
        extra_excluded=collisions,
        empirical=audit.evaluate(train, [r[0] for r in tests]),
        frozen_price=forecast_report(train, tests, fit()),
        exploratory_persistence=persistence(train, early, later),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("first", type=Path)
    p.add_argument("second", type=Path)
    args = p.parse_args()
    print(json.dumps(report(args.first, args.second), indent=2))
