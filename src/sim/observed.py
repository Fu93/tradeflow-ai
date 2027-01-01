"""Evaluate response predictions on local, de-identified, chronological bid traces."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from src.engine.adaptive import Observations
from src.engine.v3 import State
from src.sim.adaptive import MINIMUM, WALK_COST, Record, calibration


def parse(line: str) -> list[Record]:
    """A record ends at the last observed reply. No missing reply becomes a walk."""
    row = json.loads(line)
    if not isinstance(row, dict) or set(row) != {"opening", "turns"}:
        raise ValueError("Expected opening and turns")
    turns = row["turns"]
    if not isinstance(turns, list) or not 1 <= len(turns) <= 3:
        raise ValueError("Expected one to three observed bids")
    # Prediction only uses ask history and turn. These placeholders never enter cost scoring.
    opening = row["opening"]
    state = State(opening, opening, (opening,) * 4)
    records: list[Record] = []
    for index, turn in enumerate(turns):
        if not isinstance(turn, list) or len(turn) != 3:
            raise ValueError("Expected [bid, outcome, seller_counter_or_null]")
        bid, outcome, reply = turn
        if not isinstance(outcome, str):
            raise ValueError("Invalid outcome")
        record = (state, bid, outcome, reply)
        Observations.validate(*record)
        records.append(record)
        if index < len(turns) - 1:
            if outcome != "counter":
                raise ValueError("A terminal outcome cannot be followed by another bid")
            state = state.after(bid, reply)
    return records


def audit(path: Path, fit_cases: int) -> dict:
    if fit_cases < 1:
        raise ValueError("Need at least one historical training episode")
    observations = Observations(width=3, bins=4)
    test = []
    episodes = 0
    with path.open(encoding="utf-8") as source:
        for episodes, line in enumerate(source, 1):
            try:
                records = parse(line)
            except (ValueError, TypeError, OverflowError):
                raise ValueError(f"Invalid anonymous episode at line {episodes}") from None
            if episodes <= fit_cases:
                for record in records:
                    observations.add(*record)
            else:
                test.extend(records)
    if not test:
        raise ValueError("Need evaluation episodes after the chronological split")
    model = observations.fit(minimum=MINIMUM, walk_cost=WALK_COST)
    return {
        "scope": "observed bid response prediction only",
        "training_episodes": fit_cases,
        "evaluation_episodes": episodes - fit_cases,
        **calibration(model, test),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--fit-cases", type=int, required=True)
    args = parser.parse_args()
    try:
        result = audit(args.path, args.fit_cases)
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
