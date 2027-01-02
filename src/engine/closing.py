"""Specialized terminal bidding after two observed seller counters."""

from functools import lru_cache
import hashlib
import json
from src.engine.response_table import PATH, Menus, load


def closing_keys(state, price):
    (bid, first), (again, last) = state.history
    gap = round(100 * (last - price) / last)
    if state.declines:
        yield (gap,)
        return
    width = state.opening - bid
    split = abs(2 * first - state.opening - bid) <= 1
    cut = 10 * (state.opening - first) // width
    counter = 10 if split else cut
    progress = 5 * (price - again) // (last - again)
    change = first - last
    # A stall, a one-cent nudge, a midpoint split and another real concession
    # convey different information even if the final asking price is identical.
    reaction = -1 if not change else -2 if abs(2 * last - first - again) <= 1 else 6 * change // (first - again)
    moved = 5 * (again - bid) // (first - bid)
    opening = round(20 * width / state.opening)
    yield (gap, counter, reaction, progress, opening, moved)
    yield (gap, counter, reaction, progress, opening)
    yield (gap, counter, reaction, progress)
    yield (gap, counter, reaction)
    yield (gap, counter)
    yield (gap,)


@lru_cache(maxsize=1)
def endings():
    data = PATH.with_name("core_v38_closing.json").read_bytes()
    if hashlib.sha256(data).hexdigest() != "eeb6aeb62b8c21d9a6319740a8b8439eef95bccef135f6b66fd1cc9fb78142ba":
        raise ValueError("Unknown closing artifact")
    payload = json.loads(data)
    return {mode: {tuple(k): (n, a, w, ()) for k, n, a, w in rows} for mode, rows in payload.items()}


class ClosingMenus(Menus):
    def __init__(self):
        super().__init__(load(), None)
        self.endings = endings()

    def forecast(self, state, price, bundle):
        if state.turn != 2:
            return super().forecast(state, price, bundle)
        mode = {(): "price", ("delivery",): "slack"}.get(bundle)
        if mode:
            for key in closing_keys(state, price):
                if entry := self.endings[mode].get(key):
                    return entry
        return None
