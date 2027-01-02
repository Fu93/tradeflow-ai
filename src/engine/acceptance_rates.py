"""Acceptance calibration from public offers. Every group separates a raise from a repeated price."""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from math import fsum, isclose, isfinite

from src.config.heuristics import (
    ACCEPTANCE_BINS,
    ACCEPTANCE_MIDPOINT,
    ACCEPTANCE_MIN,
    ACCEPTANCE_PRIOR,
    OPT_TOL,
    READING_PROGRESS,
    V3_PERCENT_SCALE,
)
from src.engine.closing import ClosingMenus
from src.engine.joint import JointMenus, PROFILES
from src.engine.response_table import PATH
from src.engine.v3 import State


def concession(ask: int, price: int, reply: int) -> int:
    gap = ask - price
    cut = ask - reply
    if cut == 0:
        return -1
    if reply == price + 1:
        return -2
    if abs(2 * cut - gap) <= ACCEPTANCE_MIDPOINT:
        return ACCEPTANCE_BINS
    return ACCEPTANCE_BINS * cut // gap


def keys(state: State, price: int, base: float):
    """Most specific first. Match RC2 confidence within the current price grid."""
    gap = round(V3_PERCENT_SCALE * (state.ask - price) / state.ask)
    if not state.turn:
        yield (0, gap)
        return
    first, reply = state.history[0]
    last = state.history[-1][0]
    step = READING_PROGRESS * (price - last) // (state.ask - last)
    initial = round(V3_PERCENT_SCALE * (state.opening - first) / state.opening)
    first_cut = concession(state.opening, first, reply)
    prefix = (state.turn, gap, int(price == last))
    cuts = (first_cut,) if state.turn == 1 else (first_cut, concession(reply, last, state.ask))
    band = min(ACCEPTANCE_BINS - 1, int(ACCEPTANCE_BINS * base))
    yield (*prefix, *cuts, initial, step, band)
    yield (*prefix, *cuts, initial, step)
    yield (*prefix, *cuts, initial)
    yield (*prefix, *cuts)
    yield (*prefix, "band", band)


ARTIFACT = PATH.with_name("core_acceptance.json")
DIGEST = "ddefba6dac558cf014836d3c6bc131751a4729a38cff966a459137bf13a30bb2"


@lru_cache(maxsize=1)
def load_counts():
    raw = ARTIFACT.read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unknown acceptance model")
    data = json.loads(raw)
    if tuple(data["profiles"]) != PROFILES:
        raise ValueError("Inconsistent public profiles")
    return {
        mode: {tuple(key): tuple(map(tuple, values)) for key, values in rows} for mode, rows in data["counts"].items()
    }


class AcceptancePrices(ClosingMenus):
    """Revise acceptance only. Preserve the RC2 distribution conditional on non-acceptance."""

    def __init__(self, weights):
        super().__init__()
        self.weights = tuple(weights)
        if (
            len(self.weights) != len(PROFILES)
            or any(not isfinite(x) or x < 0 for x in self.weights)
            or not isclose(fsum(self.weights), 1, abs_tol=OPT_TOL, rel_tol=0)
        ):
            raise ValueError("Invalid profile weights")
        self.relative = tuple(x / max(self.weights) for x in self.weights)
        self.counts = load_counts()

    def calibrate(self, state, price, bundle, row, *, explain=False):
        n, base, walk, cuts = row
        why = "sparse"
        if state.declines:
            why = "refusal"
        elif 1 - base <= OPT_TOL:
            why = "certain"
        else:
            table = self.counts["slack" if bundle else "price"]
            for level, key in enumerate(keys(state, price, base)):
                counts = table.get(key)
                if not counts:
                    continue
                support = fsum(w * c[0] for w, c in zip(self.relative, counts, strict=True))
                if support < ACCEPTANCE_MIN:
                    continue
                deals = fsum(w * c[1] for w, c in zip(self.relative, counts, strict=True))
                p = (deals + ACCEPTANCE_PRIOR * base) / (support + ACCEPTANCE_PRIOR)
                ratio = (1 - p) / (1 - base)
                revised = n, p, walk * ratio, tuple((prob * ratio, cut) for prob, cut in cuts)
                if not explain:
                    return revised
                return dict(
                    reason="matched",
                    key=list(key),
                    level=level,
                    weights=list(self.weights),
                    counts=[list(c) for c in counts],
                    support=support,
                    deals=deals,
                    prior=ACCEPTANCE_PRIOR,
                    raw=base,
                    deal=p,
                    scale=ratio,
                    raw_walk=walk,
                    walk=revised[2],
                )
        if not explain:
            return row
        return dict(reason=why, raw=base, deal=base, raw_walk=walk, walk=walk, scale=1)

    def explanation(self, state, price, bundle):
        raw = super().forecast(state, price, bundle)
        if raw is None:
            raise ValueError("Missing baseline forecast")
        return self.calibrate(state, price, bundle, raw, explain=True)

    def forecast(self, state, price, bundle):
        row = super().forecast(state, price, bundle)
        return self.calibrate(state, price, bundle, row) if row else None


class AcceptanceMenus(JointMenus):
    """Use only completed orders to weight the tables. This order enters the lookup once."""

    strategy = "acceptance"

    def __init__(self, history):
        super().__init__(history)

    def explain(self):
        return dict(
            super().explain(), acceptance_table=DIGEST, minimum_support=ACCEPTANCE_MIN, prior_strength=ACCEPTANCE_PRIOR
        )

    def assess(self, seat, state, bundle):
        # The pricing key already contains this supplier's current counter history.
        return super().assess(seat, None, ())

    def for_seller(self, seller, state, bundle):
        if seller not in self.models:
            prior = self._assessment(seller, None, ())["combined"]
            self.models[seller] = AcceptancePrices(prior)
        return self.models[seller]
