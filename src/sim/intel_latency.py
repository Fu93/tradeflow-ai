"""CPU time in the buyer for a complete transcript and the first decision, without supplier I/O."""

import json
from statistics import median
from time import perf_counter_ns

from src.engine.exchange import Book
from src.engine.intel import prepare
from src.sim.intel import LIMITS, MODEL, build, probe, world


def measure(seed=3540, n=500):
    base, tables = build()
    samples = []
    for i in range(n):
        case = world(seed, i, "standard")
        book = Book(case.board, case.packages, LIMITS)
        histories = probe(case, book, seed, i, "standard")
        MODEL.infer.cache_clear()
        start = perf_counter_ns()
        public = Book(case.board, case.packages, LIMITS)
        pos, policy = prepare(public, base, MODEL, tables, histories)
        policy(pos)
        samples.append((perf_counter_ns() - start) / 1e6)
    return dict(seed=seed, n=n, median_ms=median(samples), p95_ms=sorted(samples)[(95 * n + 99) // 100 - 1])


if __name__ == "__main__":
    print(json.dumps(measure(), indent=2))
