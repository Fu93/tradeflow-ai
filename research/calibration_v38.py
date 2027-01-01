"""New chronological eBay market sample. Emit aggregate scores only."""

from __future__ import annotations
import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
from statistics import fmean
import zlib
from src.engine.acceptance import Bid, Calibration, SellerCalibration
from src.sim import field_audit as audit
from src.sim.market import fit
from research.validate_field import SECOND, reference, supported

THIRD = "780f376053caea22d6fea2d018548cd7034d0441665031cb788feec83a82faf3"
DOMAIN = "ebay-best-offer"


FOURTH = "43c8f7714d8965a88da8db4ca251a5c491aa6364a6e3f9bfdb64ae95f2693d18"


def blocks(paths):
    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
    tail = b""
    seen = set()
    for i, (path, digest) in enumerate(zip(paths, (audit.DIGEST, SECOND, THIRD, FOURTH)[: len(paths)], strict=True)):
        raw = path.read_bytes()
        if len(raw) != audit.SIZE or hashlib.sha256(raw).hexdigest() != digest:
            raise ValueError("NBER data mismatch")
        for start in range(0, len(raw), 65536):
            lines = (tail + dec.decompress(raw[start : start + 65536])).split(b"\n")
            tail = lines.pop()
            for line in lines:
                row = line.split(b",")
                if i < len(paths) - 1:
                    seen.add(row[1])
                elif row[1] not in seen:
                    yield row
        if i == len(paths) - 2 and tail:
            seen.add(tail.split(b",")[1])


def collect(paths):
    keys = {r[1] for r in blocks(paths) if r[7] == b"1"}
    events = defaultdict(list)
    ids = {}
    bad = set()
    for r in blocks(paths):
        k = r[1]
        if k not in keys:
            continue
        signature = (r[0], r[2], r[3])
        if not all(signature) or ids.setdefault(k, signature) != signature:
            bad.add(k)
        try:
            stamp = datetime.strptime(r[10].decode(), "%d%b%Y %H:%M:%S")
            events[k].append((stamp, int(r[7]), int(r[8]), float(r[9])))
        except ValueError:
            bad.add(k)
    counts = Counter()
    groups = defaultdict(list)
    for k in sorted(keys):
        if k in bad:
            counts["inconsistent"] += 1
            continue
        split, row = audit.extract(events[k], ids[k][2].decode())
        if row is not None:
            first, counter, price = (x[3] for x in sorted(events[k])[:3])
            if any(abs(x * 100 - round(x * 100)) > 1e-6 for x in (first, counter, price)):
                counts["not_cents"] += 1
                continue
            entry = Bid(row[0], round(first * 100), round(counter * 100), round(price * 100))
            groups[split].append((k.decode(), ids[k][0], entry, row))
        counts[split] += 1
    return counts, groups["fit"], groups["test"]


def report(paths):
    counts, training, holdout = collect(paths)
    training_items = {r[1] for r in training}
    # Split 0 contains only known pre-cutoff outcomes, 1 denotes the holdout.
    if len(paths) not in (3, 4):
        raise ValueError("Expected three or four blocks")
    model = (Calibration if len(paths) == 3 else SellerCalibration)(
        DOMAIN, 1, ((k, 0, bid, row[3] == "accept") for k, _, bid, row in training)
    )
    naive = reference([r[3] for r in training])
    original = fit()
    groups = defaultdict(list)
    for _, item, bid, row in holdout:
        if item in training_items:
            counts["test_old_item"] += 1
            continue
        pred = model.predict(DOMAIN, 1, bid)
        if pred is None:
            counts["test_unsupported"] += 1
            continue
        scores = dict(gap=naive(row, False), history=naive(row), population=pred.population, personal=pred.probability)
        groups["all"].append((row, scores))
        groups["repeat" if pred.seller_samples else "new"].append((row, scores))
        if pred.seller_samples >= 8:
            groups["eight"].append((row, scores))
        grid = supported(original, bid.counter / 100, bid.price / 100)
        if grid and grid[0]:
            groups["legal"].append((row, {**scores, "frozen": grid[1]}))

    def summarize(group):
        rows, values = zip(*group, strict=True)
        y = [int(r[3] == "accept") for r in rows]
        losses = {k: [(a[k] - t) ** 2 for a, t in zip(values, y, strict=True)] for k in values[0]}

        def calibration(key):
            bins = defaultdict(list)
            for v, t in zip(values, y, strict=True):
                bins[min(9, int(v[key] * 10))].append(v[key] - t)
            return sum(abs(sum(v)) for v in bins.values()) / len(y)

        return dict(
            n=len(rows),
            sellers=len({r[0] for r in rows}),
            observed=fmean(y),
            forecast={k: fmean(v[k] for v in values) for k in losses},
            brier={k: fmean(v) for k, v in losses.items()},
            ece10={k: calibration(k) for k in losses},
            gain={k: audit.clustered(rows, v, losses["personal"]) for k, v in losses.items() if k != "personal"},
        )

    return dict(
        domain=DOMAIN,
        sha256=THIRD if len(paths) == 3 else FOURTH,
        breakdown=counts,
        groups={k: summarize(g) for k, g in groups.items()},
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    print(json.dumps(report(parser.parse_args().paths), indent=2))
