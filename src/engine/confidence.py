"""Evidence for using the concession model, measured on independent simulated replies."""

from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from math import sqrt

from src.config.heuristics import (
    CONFIDENCE_ACCEPT_TOL,
    CONFIDENCE_EXIT_TOL,
    CONFIDENCE_SUPPORT,
    READING_OPENING,
    V3_PERCENT_SCALE,
)
from src.engine.reading import ReadingMenus, signal
from src.engine.response_table import PATH

ARTIFACT = PATH.with_name("core_confidence.json")


def evidence_key(state, price):
    """Same public information as the two frozen forecasters. No seller IDs or tactics."""
    (first, counter), *rest = state.history
    latest = signal(counter, *rest[0]) if rest else signal(state.opening, first, counter)
    opening = round(READING_OPENING * (state.opening - first) / state.opening)
    gap = round(V3_PERCENT_SCALE * (state.ask - price) / state.ask)
    return (state.turn, latest, opening, gap, price == state.history[-1][0])


@lru_cache(maxsize=1)
def load_confidence():
    raw = ARTIFACT.read_bytes()
    if sha256(raw).hexdigest() != "f75b4b19ad989c2d6d1692e2c61d009b56c40ed12436f0ebcc9579a02dbf75c7":
        raise ValueError("Unrecognized validation data")
    return {mode: {tuple(k): tuple(v) for k, v in rows} for mode, rows in json.loads(raw).items()}


def assess_cell(totals, *, guard=True):
    """Compare paired Brier errors on disjoint validation paths. Bias is predicted minus observed."""
    n = totals[0] if totals else 0
    info = dict(
        choice="ev",
        reason="few_cases",
        n=n,
        minimum=CONFIDENCE_SUPPORT,
        accept_limit=CONFIDENCE_ACCEPT_TOL,
        exit_limit=CONFIDENCE_EXIT_TOL,
    )
    if n < CONFIDENCE_SUPPORT:
        return info
    _, read, pooled, squares, accepts, exits, pred_a, pred_w, ev_a = totals
    gain = (pooled - read) / n
    margin = 2 * sqrt(max(0, squares / n - gain**2) / (n - 1))
    bias, exit_bias, ev_bias = (pred_a - accepts) / n, (pred_w - exits) / n, (ev_a - accepts) / n
    info.update(
        gain=gain,
        margin=margin,
        accept_bias=bias,
        exit_bias=exit_bias,
        ev_accept_bias=ev_bias,
        actual_accept=accepts / n,
        actual_exit=exits / n,
    )
    if guard and min(bias, ev_bias) > CONFIDENCE_ACCEPT_TOL:
        info.update(choice="blocked", reason="both_optimistic")
    elif abs(bias) > CONFIDENCE_ACCEPT_TOL or abs(exit_bias) > CONFIDENCE_EXIT_TOL:
        info.update(reason="bias")
    elif gain <= margin:
        info.update(reason="uncertain")
    else:
        info.update(choice="reader", reason="validated")
    return info


class ConfidenceMenus(ReadingMenus):
    """Re-evaluate each bid at every public and projected node. Never retain seller identities."""

    def __init__(self, *, guard=True):
        super().__init__()
        self.ev = ReadingMenus(False)
        self.evidence = load_confidence()
        self.guard = guard

    def _evaluate(self, state, price, bundle):
        row = super().estimate(state, price, bundle)
        if row is None:
            return None, dict(choice="unsupported", reason="no_model")
        if len(row[1]) == 2:
            reason = "refusal" if state.declines else "no_history" if not state.history else "no_local_cell"
            return self.ev.estimate(state, price, bundle), dict(choice="ev", reason=reason)
        mode = row[0]
        key = evidence_key(state, price)
        info = assess_cell(self.evidence[mode].get(key), guard=self.guard)
        info.update(mode=mode, cell=list(key))
        if info["choice"] == "ev":
            row = self.ev.estimate(state, price, bundle)
        elif info["choice"] == "blocked":
            row = None
        return row, info

    def estimate(self, state, price, bundle):
        return self._evaluate(state, price, bundle)[0]

    def assess(self, state, price, bundle):
        return self._evaluate(state, price, bundle)[1]
