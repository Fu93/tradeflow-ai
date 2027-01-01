"""Build a standalone Traditional Chinese replay from verified public simulation results."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

from src.engine.market import Coordinator
from src.sim.market import Buyer, Result, World, fit, play, world
from src.sim.market_followup import strategies
from src.sim.market_llm import CASES, SEED, cheapest_terminal, replay

ROOT = Path(__file__).resolve().parents[2]


def trace(case: World, result: Result, policy: Buyer | None) -> list:
    steps = []
    board = case.initial
    for move, outcome, value in result.trace:
        q = board.check(move)
        belief = {}
        if q and q.local.history and isinstance(policy, Coordinator) and policy.update and board.clock < 3:
            weights = policy.model.posterior(q.local, policy.midpoint_band)
            belief = {k: round(p * 100, 1) for k, p in zip(policy.model.types, weights, strict=True)}
        steps.append(
            dict(
                **asdict(move),
                outcome=outcome,
                reply=value,
                belief=belief,
                live={item.seller: item.local.ask for item in board.quotes},
            )
        )
        if move.bid and outcome != "deal":
            board = board.advance(move, value)
    return [result.cost, result.walks, steps]


def build() -> str:
    folder = ROOT / "results"
    log = (folder / "core_v32_7b.jsonl").read_text().splitlines()
    if len(log) != CASES:
        raise ValueError("Incomplete pilot")
    reports = {
        key: json.loads((folder / f"core_v32_{key}.json").read_text())
        for key in (
            "standard",
            "short",
            "shared",
            "midpoint",
            "follow_standard",
            "follow_midpoint",
            "follow_rounded",
            "llm",
            "league",
            "tail",
        )
    }
    policies = strategies(fit())
    games: list[dict] = []
    for index, line in enumerate(log):
        case = world(SEED, index)
        model = replay(json.loads(line), index)
        runs = {
            "llm": trace(case, model, None),
            "llm_cheapest_terminal": trace(case, cheapest_terminal(model, index), None),
        }
        for name, policy in policies.items():
            runs[name] = trace(case, play(case, policy), policy)
        games.append(dict(expiry={q.seller: q.through for q in case.initial.quotes}, runs=runs))
    for name, row in reports["llm"]["policies"].items():
        if row["mean_cents"] != sum(game["runs"][name][0] for game in games) / CASES:
            raise ValueError("Pilot results disagree with replay")
    template = (ROOT / "docs" / "market_template.html").read_text()
    payload = json.dumps([reports, games], separators=(",", ":")).replace("<", r"\u003c")
    return template.replace("__ARENA_DATA__", payload)


if __name__ == "__main__":
    sys.stdout.write(build())
