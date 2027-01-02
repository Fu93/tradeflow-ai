"""Freeze paired reference rates from previous Payoff and decision audit streams."""

from collections import defaultdict
from hashlib import sha256
import json
from math import ceil, fsum
from statistics import fmean

from research.calibration_data import AUDIT, collect
from research.payoff_study import PANELS
from research.calibration_diagnosis import save
from src.engine.calibration import ARTIFACT, group

SEEDS = tuple(p + i for p in PANELS for i in range(16)) + AUDIT


def fit_group(rows):
    values = [r["saving"] / r["direct"] for r in rows]
    exits = [r["extra_exits"] for r in rows]
    cash, walk = fmean(values), fmean(exits)
    blocks = defaultdict(lambda: [0.0, 0.0])
    for row, x, y in zip(rows, values, exits, strict=True):
        pair = blocks[row["seed"]]
        pair[0] += x - cash
        pair[1] += y - walk
    n, k = len(rows), len(blocks)
    scale = k / (k - 1) / n**2 if k > 1 else 0.0
    losses = [max(0.0, -d) for d in values]
    return dict(
        n=n,
        seeds=k,
        gain=fmean(max(0.0, v) for v in values),
        loss=fmean(losses),
        loss_probability=fmean(x > 0 for x in losses),
        worst_five=fmean(sorted(losses, reverse=True)[: ceil(n / 20)]),
        extra_exits=walk,
        var_saving=scale * fsum(x * x for x, y in blocks.values()),
        var_exits=scale * fsum(y * y for x, y in blocks.values()),
        covariance=scale * fsum(x * y for x, y in blocks.values()),
    )


def fit(rows):
    buckets = defaultdict(list)
    for r in rows:
        if r["seed"] not in SEEDS:
            raise ValueError("Not a training stream")
        if r["take"]:
            key = group(r["clock"], r["safe"], r["read"], r["same"], r["profile"])
            buckets[key].append(r)
    return dict(seeds=list(SEEDS), groups={k: fit_group(v) for k, v in buckets.items()})


def encode(data):
    return (json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


if __name__ == "__main__":
    rows = collect(SEEDS)
    raw = encode(fit(rows))
    save(rows)
    ARTIFACT.write_bytes(raw)
    print(sha256(raw).hexdigest())
