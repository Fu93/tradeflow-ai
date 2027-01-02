"""Immutable synthetic price-response tables for the review-only procurement pilot."""

from __future__ import annotations
from functools import lru_cache
import json
from math import fsum, isfinite
from pathlib import Path
from src.config.heuristics import OPT_TOL, V3_DEPTH
from src.engine.exchange import Limits
from src.engine.v3 import State

LIMITS = Limits(5, 14, 7, 0, ("volume", "delivery"), True)
PATH = Path(__file__).resolve().parents[2] / "models/core_v38.json"


def features(s: State, price: int):
    gap = round((s.ask - price) * 100 / s.ask)
    prefix = (s.turn, gap)
    if s.history and not s.declines:
        last = s.history[-1][0]
        cut = round(50 * (s.opening - s.ask) / s.opening)
        initial = round(100 * (s.opening - s.history[0][0]) / s.opening)
        progress = 5 * (price - last) // (s.ask - last)
        yield (*prefix, cut, initial, progress)
        yield (*prefix, cut, initial)
        yield (*prefix, cut)
    yield prefix


def check_forecast(row, *, terminal: bool) -> None:
    """Only a seller's final turn can leave mass for a refusal in the original tables."""
    n, accept, walk, cuts = row
    if (
        type(n) is not int
        or n <= 0
        or any(
            type(p) not in (float, int) or not isfinite(p) or not 0 <= p <= 1
            for p in (accept, walk, *(value for pair in cuts for value in pair))
        )
    ):
        raise ValueError("Invalid forecast")
    total = fsum([accept, walk, *(mass for mass, _ in cuts)])
    if total > 1 + OPT_TOL or (not terminal and total < 1 - OPT_TOL):
        raise ValueError("Invalid forecast probability mass")


class Menus:
    """Only store aggregate forecasts. No process-wide cache of customer prices."""

    def __init__(self, table, volume):
        self.limits = LIMITS
        self.table = table
        self.volume = volume
        self._cache = {}

    def forecast(self, state, price, bundle):
        mode = {(): "price", ("delivery",): "slack", ("volume",): self.volume}.get(bundle)
        if not mode:
            return None
        for key in features(state, price):
            if (entry := self.table[mode].get(key)) is not None:
                return entry
        return None

    def menu(self, state, bundle):
        if (state, bundle) in self._cache:
            return self._cache[state, bundle]
        rows = []
        for action in state.actions():
            if action.kind != "bid":
                continue
            price = action.price
            row = self.forecast(state, price, bundle)
            if row is not None:
                check_forecast(row, terminal=state.remaining == 1)
                _, accept, walk, cuts = row
                counters = tuple(
                    (mass, max(price + 1, state.ask - round((state.ask - price) * cut))) for mass, cut in cuts
                )
                rows.append((price, accept, walk, counters))
        self._cache[state, bundle] = tuple(rows)
        return tuple(rows)


def decode(raw):
    payload = json.loads(raw)
    if payload["format"] != 1 or set(payload["modes"]) != {"price", "slack", "strong", "weak"}:
        raise ValueError("Unexpected model")
    table = {}
    for name, rows in payload["modes"].items():
        group = {}
        for key, n, accept, walk, cuts in rows:
            check_forecast((n, accept, walk, cuts), terminal=key[0] == V3_DEPTH - 1)
            if n < 60 or tuple(key) in group:
                raise ValueError("Invalid forecast")
            group[tuple(key)] = (n, accept, walk, tuple(map(tuple, cuts)))
        table[name] = group
    return table


@lru_cache(maxsize=1)
def load():
    import hashlib

    data = PATH.read_bytes()
    if hashlib.sha256(data).hexdigest() != "e736b5da865e78dc953e5c0a8e4d237ac028013c69024e8f28de09aa217825ee":
        raise ValueError("Unrecognized model artifact")
    return decode(data)
