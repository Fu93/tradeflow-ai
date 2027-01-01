"""Public buyer CPU latency on an empty per-order cache, excluding fit and I/O."""

import json
from statistics import median
from time import perf_counter_ns

from src.engine.exchange import Book
from src.engine.inquiry import Session
from src.sim.exchange import LIMITS
from src.sim.inquiry import OPEN, RULES
from src.sim.intel import build, world


def measure(seed=3690, n=500):
    base, tables = build()
    samples = []
    for i in range(n):
        c = world(seed, i, "standard")
        start = perf_counter_ns()
        session = Session(Book(c.board, c.packages, LIMITS), base, tables, RULES)
        session.evaluate(OPEN)
        samples.append((perf_counter_ns() - start) / 1e6)
    return dict(seed=seed, n=n, median_ms=median(samples), p95_ms=sorted(samples)[(95 * n + 99) // 100 - 1])


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
