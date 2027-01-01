"""Inspect a synthetic negotiation round by round, or time opening decisions."""

from __future__ import annotations

import argparse
from statistics import median, quantiles
from time import perf_counter_ns

from src.engine.adaptive import Planner
from src.engine.v3 import Action, State, decide, rank
from src.sim.adaptive import adaptive_policy
from src.sim.arena import BASELINES, Policy, play, scenario


def inspect(seed: int, index: int, max_walk: float, model: Planner | None = None) -> None:
    state, supplier = scenario(seed, index)
    print(f"Synthetic episode {seed}/{index} | cents per item | backup schedule {state.cover}")

    def explain(s: State) -> Action:
        print(f"\nRound {s.turn + 1}: ask {s.ask}, backup {s.cover[s.turn]}, after bid {s.cover[s.turn + 1]}")
        if model is not None:
            plans = model.rank(s)
            print("  action    price    expected cost   P(deal now)   P(walk by end)    sample")
            for plan in plans:
                mark = "*" if plan is plans[0] else " "
                f = plan.forecast
                yes = f.accept if f else float(plan.action.kind == "accept")
                count = str(f.count) if f else "-"
                print(
                    f"{mark} {plan.action.kind:<8} {plan.action.price:>6} {plan.cost:>16.2f} "
                    f"{yes:>13.1%} {plan.walk:>16.1%} {count:>9}"
                )
            return plans[0].action
        estimates = rank(s, max_walk=max_walk)
        print("  action    price    expected cost   P(deal now)   P(walk now)")
        for e in estimates:
            mark = "*" if e is estimates[0] else " "
            print(f"{mark} {e.action.kind:<8} {e.action.price:>6} {e.cost:>16.2f} {e.accept:>13.1%} {e.walk:>13.1%}")
        return estimates[0].action

    result = play(state, supplier, explain)
    print(f"\nSeller revealed after play: {supplier.style}, floor {supplier.floor}")
    print("Policy             cost   saved    outcome")
    rows = [("adaptive", result), ("v3", play(state, supplier, decide))] if model else [("v3", result)]
    for name, row in rows + [(k, play(state, supplier, p)) for k, p in BASELINES.items()]:
        print(f"{name:<17} {row['cost']:>5} {row['saved']:>7}    {row['outcome']}")


def latency(seed: int, cases: int, policy: Policy = decide) -> None:
    samples = []
    for i in range(cases):
        state, _ = scenario(seed, i)
        start = perf_counter_ns()
        policy(state)
        samples.append((perf_counter_ns() - start) / 1_000_000)
    p95 = quantiles(samples, n=100, method="inclusive")[94]
    print(f"{cases} opening decisions | median {median(samples):.3f} ms | p95 {p95:.3f} ms")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--index", type=int, default=3)
    parser.add_argument("--max-walk", type=float, default=1)
    parser.add_argument("--latency", type=int, metavar="CASES")
    parser.add_argument("--adaptive", action="store_true", help="Fit the v3.1 synthetic response model before play")
    args = parser.parse_args()
    if args.adaptive and args.max_walk != 1:
        parser.error("max-walk is for the original one-step risk filter only")
    model = adaptive_policy() if args.adaptive else None
    if args.latency is None:
        if not 0 <= args.max_walk <= 1:
            parser.error("max-walk must be between 0 and 1")
        inspect(args.seed, args.index, args.max_walk, model)
    elif args.latency >= 2 and args.max_walk == 1:
        latency(args.seed, args.latency, model or decide)
    else:
        parser.error("latency mode needs at least two cases and the default risk limit")


if __name__ == "__main__":
    main()
