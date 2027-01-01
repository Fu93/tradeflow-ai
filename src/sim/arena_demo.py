"""Inspect a synthetic negotiation round by round, or time opening decisions."""

from __future__ import annotations

import argparse
from statistics import median, quantiles
from time import perf_counter_ns

from src.engine.v3 import Action, State, decide, rank
from src.sim.arena import BASELINES, play, scenario


def inspect(seed: int, index: int, max_walk: float) -> None:
    state, supplier = scenario(seed, index)
    print(f"Synthetic episode {seed}/{index} | cents per item | backup schedule {state.cover}")

    def explain(s: State) -> Action:
        estimates = rank(s, max_walk=max_walk)
        print(f"\nRound {s.turn + 1}: ask {s.ask}, backup {s.cover[s.turn]}, after bid {s.cover[s.turn + 1]}")
        print("  action    price    expected cost   P(deal now)   P(walk now)")
        for e in estimates:
            mark = "*" if e is estimates[0] else " "
            print(f"{mark} {e.action.kind:<8} {e.action.price:>6} {e.cost:>16.2f} {e.accept:>13.1%} {e.walk:>13.1%}")
        return estimates[0].action

    result = play(state, supplier, explain)
    print(f"\nSeller revealed after play: {supplier.style}, floor {supplier.floor}")
    print("Policy             cost   saved    outcome")
    for name, row in [("v3", result)] + [(k, play(state, supplier, p)) for k, p in BASELINES.items()]:
        print(f"{name:<17} {row['cost']:>5} {row['saved']:>7}    {row['outcome']}")


def latency(seed: int, cases: int) -> None:
    samples = []
    for i in range(cases):
        state, _ = scenario(seed, i)
        start = perf_counter_ns()
        decide(state)
        samples.append((perf_counter_ns() - start) / 1_000_000)
    p95 = quantiles(samples, n=100, method="inclusive")[94]
    print(f"{cases} opening decisions | median {median(samples):.3f} ms | p95 {p95:.3f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--index", type=int, default=3)
    parser.add_argument("--max-walk", type=float, default=1)
    parser.add_argument("--latency", type=int, metavar="CASES")
    args = parser.parse_args()
    if args.latency is None:
        if not 0 <= args.max_walk <= 1:
            parser.error("max-walk must be between 0 and 1")
        inspect(args.seed, args.index, args.max_walk)
    elif args.latency >= 2 and args.max_walk == 1:
        latency(args.seed, args.latency)
    else:
        parser.error("latency mode needs at least two cases and the default risk limit")


if __name__ == "__main__":
    main()
