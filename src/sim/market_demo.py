"""Replay the same public market with several buyers, or time uncached opening decisions."""

from __future__ import annotations

import argparse
from math import ceil
from statistics import median
from time import perf_counter_ns

from src.engine.market import Coordinator, Market, Move
from src.sim.market import Buyer, World, fit, play, world
from src.sim.market_followup import strategies


def demo(case: World, name: str, buyer: Buyer) -> None:
    def explain(board: Market) -> Move:
        if isinstance(buyer, Coordinator):
            for quote in board.quotes:
                if quote.local.history and buyer.update:
                    weights = buyer.model.posterior(quote.local, buyer.midpoint_band)
                    print(
                        quote.seller,
                        "belief",
                        {k: round(p, 3) for k, p in zip(buyer.model.types, weights, strict=True)},
                    )
            best = buyer.rank(board)[0]
            print(f"t={board.clock} {best.move}  expected cents {best.cost:.2f}  expected exits {best.walks:.3f}")
            return best.move
        return buyer(board)

    print(f"\n{name}")
    result = play(case, explain)
    for t, (move, outcome, reply) in enumerate(result.trace):
        print(f"t={t} {move.seller or 'emergency'} {move.price} -> {outcome}", reply or "")
    print(f"Paid {result.cost} cents. Exits {result.walks}. Score {result.score:.2f}.")


def latency(policy: Coordinator, cases: int, seed: int) -> None:
    elapsed = []
    for index in range(cases):
        board = world(seed, index).initial
        policy.menu.cache_clear()
        start = perf_counter_ns()
        policy(board)
        elapsed.append((perf_counter_ns() - start) / 1e6)
    p95 = sorted(elapsed)[ceil(0.95 * cases) - 1]
    print(f"{cases} uncached standard openings in ms. Median {median(elapsed):.3f}, p95 {p95:.3f}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=3207)
    parser.add_argument("--index", type=int, default=0)
    parser.add_argument("--regime", choices=("standard", "short", "shared", "midpoint", "rounded"), default="standard")
    parser.add_argument("--latency", type=int)
    args = parser.parse_args()
    if args.latency is not None and args.latency < 1:
        parser.error("Specify a positive number of openings")
    policies = strategies(fit())
    if args.latency is not None:
        policy = policies["conservative"]
        assert isinstance(policy, Coordinator)
        latency(policy, args.latency, args.seed)
        return
    case = world(args.seed, args.index, args.regime)
    print(
        f"Simulation {args.regime} seed {args.seed} index {args.index}. Emergency cover {case.initial.emergency} cents."
    )
    for q in case.initial.quotes:
        print(f"{q.seller} asks {q.local.ask} through t={q.through}")
    for name, buyer in policies.items():
        demo(case, name, buyer)


if __name__ == "__main__":
    main()
