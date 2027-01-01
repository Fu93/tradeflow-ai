"""Aggregate-only temporal audit on a pinned public NBER Best Offer archive prefix."""

from __future__ import annotations

import argparse
import hashlib
import json
import zlib
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime
from math import sqrt
from pathlib import Path
from statistics import fmean

SIZE = 64 * 1024 * 1024
DIGEST = "c68403e3759c653ce5a1c5598a71b58d0d6cee97de3d0205635a7dd7fff25285"
LABEL = {1: "accept", 9: "accept", 2: "decline", 6: "decline", 7: "counter", 0: "expire", 8: "sold_elsewhere"}
CLASSES = tuple(dict.fromkeys(LABEL.values()))
Event = tuple[datetime, int, int, float]
Sample = tuple[str, int, int, str]


def archive(path: Path) -> Iterable[list[bytes]]:
    with path.open("rb") as f:
        raw = f.read(SIZE)
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Archive prefix does not match study")
    d = zlib.decompressobj(16 + zlib.MAX_WBITS)
    pending = b""
    for offset in range(0, SIZE, 65536):
        lines = (pending + d.decompress(raw[offset : offset + 65536])).split(b"\n")
        pending = lines.pop()
        for line in lines:
            if not line.startswith(b"anon_item_id,"):
                yield line.rstrip(b"\r").split(b",")


def read(path: Path) -> tuple[dict, dict]:
    # Collect thread keys first so unrelated rows never have to be held in memory.
    keys = {r[1] for r in archive(path) if r[7] == b"1"}
    histories: dict[bytes, list[Event]] = defaultdict(list)
    sellers: dict[bytes, bytes] = {}
    bad = set()
    for row in archive(path):
        key = row[1]
        if key not in keys:
            continue
        try:
            stamp = datetime.strptime(row[10].decode(), "%d%b%Y %H:%M:%S")
            if sellers.setdefault(key, row[3]) != row[3] or not row[3]:
                bad.add(key)
            histories[key].append((stamp, int(row[7]), int(row[8]), float(row[9])))
        except ValueError:
            bad.add(key)
    for k in bad:
        histories[k] = []
    return histories, sellers


def extract(events: list[Event], seller: str) -> tuple[str, Sample | None]:
    if len(events) < 3:
        return "incomplete", None
    first, ask, bid = sorted(events)[:3]
    if (first[1:3], ask[1:3], bid[1]) != ((0, 7), (2, 7), 1) or not first[0] < ask[0] < bid[0]:
        return "nonstandard", None
    if not 0 < first[3] <= bid[3] < ask[3] or bid[2] not in LABEL:
        return "incompatible", None
    if bid[0] < datetime(2012, 12, 30):
        split = "fit"
    elif first[0] >= datetime(2013, 1, 1):
        split = "test"
    else:
        return "buffer_or_crossing", None
    gap = int(round(100 * (1 - bid[3] / ask[3]), 8) // 5)
    progress = round(100 * (bid[3] - first[3]) / (ask[3] - first[3]), 8)
    bucket = 5 if progress == 50 else int(progress // 20)
    return split, (seller, gap, bucket, LABEL[bid[2]])


def clustered(rows: list[Sample], gap: list[float], history: list[float]) -> dict | None:
    if len(rows) < 2:
        return None
    diff = [x - y for x, y in zip(gap, history, strict=True)]
    mean = fmean(diff)
    sums: dict[str, float] = defaultdict(float)
    for row, difference in zip(rows, diff, strict=True):
        sums[row[0]] += difference - mean
    groups = len(sums)
    if groups < 2:
        return None
    radius = 1.96 * sqrt(groups / (groups - 1) * sum(v * v for v in sums.values())) / len(rows)
    return dict(mean=mean, seller_cluster_ci95=[mean - radius, mean + radius])


def evaluate(train: list[Sample], test: list[Sample]) -> dict:
    tables: dict[tuple, Counter] = defaultdict(Counter)
    known = {s for s, _, _, _ in train}
    for _, gap, cut, y in train:
        for key in ((), (gap,), (gap, cut)):
            tables[key][y] += 1

    def scores(rows: list[Sample]) -> dict:
        losses: dict[str, list[float]] = defaultdict(list)
        for _, gap, cut, y in rows:
            counts = tables[()]
            for name, key in (("base", ()), ("gap", (gap,)), ("history", (gap, cut))):
                if tables[key].total() >= 30:
                    counts = tables[key]
                n = counts.total() + len(CLASSES)
                losses[name].append(sum(((counts[c] + 1) / n - (y == c)) ** 2 for c in CLASSES))
        return dict(
            cases=len(rows),
            sellers=len({s for s, _, _, _ in rows}),
            outcomes=Counter(r[-1] for r in rows),
            brier={name: fmean(v) for name, v in losses.items()},
            history_gain_over_gap=clustered(rows, losses["gap"], losses["history"]),
        )

    return dict(
        fit=len(train), fit_sellers=len(known), test=scores(test), unseen=scores([r for r in test if r[0] not in known])
    )


def audit(path: Path) -> dict:
    histories, sellers = read(path)
    reasons: Counter = Counter()
    rows: dict[str, list[Sample]] = defaultdict(list)
    for key, events in histories.items():
        split, result = extract(events, sellers.get(key, b"").decode())
        reasons[split] += 1
        if result is not None:
            rows[split].append(result)
    return dict(
        archive_bytes=SIZE,
        sha256=DIGEST,
        threads_with_buyer_counter=len(histories),
        breakdown=reasons,
        **evaluate(rows["fit"], rows["test"]),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    print(json.dumps(audit(parser.parse_args().path), indent=2))
