"""Time the incremental routing stage with realistic archived public ledger sizes."""

import json
from statistics import median
from time import perf_counter_ns

from src.engine.reputation import Evidence, Ledger, Review, route
from src.sim.intel_report import ROOT
from src.sim.reputation import POLICY, environment, fit


def public_review(row):
    return Review(**{k: v for k, v in row.items() if k not in ("target", "supported", "paid_as_offered")})


def measure():
    model = fit()
    rows = json.loads((ROOT / "core_v37_replay.json").read_text())["standard"]
    orders = tuple(str(i) for i in range(len(rows)))
    claims = tuple(
        Evidence(str(i), i + 1, public_review(review)) for i, row in enumerate(rows) for review in row["reviews"]
    )
    snapshots = [Ledger(), Ledger(orders, claims)]
    times = [[], []]
    for i in range(500):
        _, book, ch, aliases, _ = environment(3760, i, "standard")
        for ledger, samples in zip(snapshots, times, strict=True):
            start = perf_counter_ns()
            route(book, aliases, ledger, ch, POLICY, model)
            samples.append((perf_counter_ns() - start) / 1e6)
    return [
        dict(orders=len(m.orders), claims=len(m.evidence), n=len(t), median_ms=median(t), p95_ms=sorted(t)[474])
        for m, t in zip(snapshots, times, strict=True)
    ]


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
