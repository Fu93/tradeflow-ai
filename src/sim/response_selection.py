"""Select one response forecaster from earlier, de-identified complete bid histories."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

from src.engine.adaptive import Forecast, Observations
from src.engine.market import Coordinator, RangeModel
from src.engine.packages import Packages
from src.engine.v3 import State
from src.sim.adaptive import MINIMUM, WALK_COST, Record
from src.sim.adaptive_report import paired
from src.sim.observed import parse

Episodes = list[list[Record]]


@dataclass(frozen=True)
class Predictor:
    name: str
    model: RangeModel
    update: bool

    def planner(self, penalty: float, packages: Packages | None = None) -> Coordinator:
        return Coordinator(self.model, walk_cost=penalty, update=self.update, unit_cost=packages)

    def forecast(self, s: State, price: int) -> Forecast | None:
        weights = self.model.posterior(s) if self.update else self.model.prior()
        return self.model.mix(s, price, weights)

    def loss(self, record: Record) -> float | None:
        state, bid, outcome, reply = record
        f = self.forecast(state, bid)
        if f is None:
            return None
        p = [f.accept, f.walk, 0.0] + [0.0] * self.model.bins
        for prob, cut in f.counters:
            p[3 + self.model.bucket(cut)] += prob
        p[2] = max(0, 1 - sum(p))
        if reply is not None:
            actual = 3 + self.model.bucket((state.ask - reply) / (state.ask - bid))
        else:
            actual = ("deal", "walk", "deadline").index(outcome)
        return sum((v - (i == actual)) ** 2 for i, v in enumerate(p))


def select(base: RangeModel, train: Episodes, valid: Episodes) -> tuple[Predictor, dict]:
    frozen = Predictor("frozen", base, False)
    candidates = [Predictor("updated", base, True)]
    if train:
        observations = Observations(width=3, bins=base.bins)
        for episode in train:
            for record in episode:
                observations.add(*record)
        table = observations.fit(minimum=MINIMUM, walk_cost=WALK_COST)
        candidates.append(Predictor("local", RangeModel(table, {"local": table}, base.bins), False))
    selected = frozen
    best = 0.0
    report = {}
    baseline = [[frozen.loss(r) for r in e] for e in valid]
    for candidate in candidates:
        gains = []
        for episode, scores in zip(valid, baseline, strict=True):
            diffs = []
            for record, score in zip(episode, scores, strict=True):
                other = candidate.loss(record)
                if score is None or other is None:
                    break
                diffs.append(score - other)
            else:
                if diffs:
                    gains.append(fmean(diffs))
        interval = paired(gains) if len(gains) > 1 else None
        report[candidate.name] = dict(supported=len(gains), gain=interval)
        # Require a positive lower bound and predictions for at least 90% of entire episodes.
        if interval and len(gains) >= max(MINIMUM, 0.9 * len(valid)) and interval["ci95"][0] > best:
            selected = candidate
            best = interval["ci95"][0]
    return selected, dict(selected=selected.name, training=len(train), validation=len(valid), challengers=report)


def histories(path: Path, split: int, as_of: int) -> tuple[Episodes, Episodes]:
    """UTC Unix seconds. Train strictly before split, validate entirely after it and before decision."""
    seen = set()
    train: Episodes = []
    valid: Episodes = []
    with path.open(encoding="utf-8") as handle:
        for n, line in enumerate(handle, 1):
            try:
                row = json.loads(line)
                key = row.pop("episode")
                start = row.pop("start")
                end = row.pop("end")
                if not isinstance(key, str) or not key or key in seen:
                    raise ValueError
                if type(start) is not int or type(end) is not int or not 0 <= start <= end < as_of:
                    raise ValueError
                if start < split <= end:
                    raise ValueError
                seen.add(key)
                (train if end < split else valid).append(parse(json.dumps(row)))
            except (AttributeError, KeyError, TypeError, ValueError, OverflowError):
                raise ValueError(f"Invalid or overlapping history at line {n}") from None
    if not train or not valid:
        raise ValueError("Both chronological samples are required")
    return train, valid
