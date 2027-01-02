"""A public read of the current negotiation. No simulator state or cross-order identity."""

from __future__ import annotations

from functools import lru_cache
import hashlib
import json

from src.config.heuristics import (
    READING_PRIOR as PRIOR,
    READING_SMALL_DENOM,
    READING_PROGRESS,
    READING_OPENING,
    V3_PERCENT_SCALE,
)
from src.engine.response_table import Menus, PATH
from src.engine.v3 import State

ARTIFACT = PATH.with_name("core_reading.json")
BINS = ("stall", "small", "partial", "split", "large")
OFFSET = len(("total", "accepted", "walked"))


def signal(ask: int, bid: int, reply: int) -> str:
    """A conventional split is ambiguous. Keep it in its own group."""
    gap, cut = ask - bid, ask - reply
    if cut == 0:
        return "stall"
    if abs(2 * cut - gap) <= 1:
        return "split"
    if READING_SMALL_DENOM * cut < gap:
        return "small"
    return "partial" if 2 * cut < gap else "large"


def profile(state: State) -> dict:
    ask = state.opening
    evidence = []
    for i, (bid, reply) in enumerate(state.history):
        kind = "decline" if i in state.declines else signal(ask, bid, reply)
        evidence.append(dict(ask=ask, bid=bid, reply=reply, closed=(ask - reply) / (ask - bid), signal=kind))
        ask = reply
    return dict(observations=len(evidence), evidence=evidence)


def keys(state: State, price: int, read: bool = True):
    prefix = (state.turn, round(V3_PERCENT_SCALE * (state.ask - price) / state.ask))
    if read and state.history and not state.declines:
        bid, reply = state.history[-1]
        first, counter = state.history[0]
        kind = signal(counter if state.turn == 2 else state.opening, bid, reply)
        progress = READING_PROGRESS * (price - bid) // (reply - bid)
        key = (*prefix, kind, progress)
        if state.turn == 2:
            key += (signal(state.opening, first, counter),)
        yield (*key, round(READING_OPENING * (state.opening - first) / state.opening))
        if state.turn == 2:
            yield key
        yield (*prefix, kind, progress)
        yield (*prefix, kind)
    yield prefix


@lru_cache(maxsize=1)
def load_reading():
    raw = ARTIFACT.read_bytes()
    if hashlib.sha256(raw).hexdigest() != "a42011c6d05510ff6c2107ec7104f750f53ad48a4f807a21c4f75cc06a352ac4":
        raise ValueError("Unrecognized opponent model")
    return {k: {tuple(key): tuple(v) for key, v in rows} for k, rows in json.loads(raw).items()}


class ReadingMenus(Menus):
    """Both policies share data and project the same price grid. Only history matching varies."""

    def __init__(self, read=True):
        super().__init__(load_reading(), None)
        self.read = read

    def estimate(self, state, price, bundle):
        mode = {(): "price", ("delivery",): "slack"}.get(bundle)
        if not mode:
            return None
        table = self.table[mode]
        for level, key in enumerate(keys(state, price, self.read)):
            if key not in table:
                continue
            local = table[key]
            pooled = table[key[:2]]
            weight = local[0] / (local[0] + PRIOR) if len(key) > 2 else 0.0

            def rate(i, weight=weight, local=local, pooled=pooled):
                return weight * local[i] / local[0] + (1 - weight) * pooled[i] / pooled[0]

            cuts = tuple((rate(i), rate(i + len(BINS)) / rate(i)) for i in range(OFFSET, OFFSET + len(BINS)) if rate(i))
            return mode, key, level, local, pooled, weight, (local[0], rate(1), rate(2), cuts)
        return None

    def forecast(self, state, price, bundle):
        row = self.estimate(state, price, bundle)
        return row[-1] if row else None
