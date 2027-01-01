"""Select a response table from past confirmed opening bids in one buyer-defined market."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
from math import log

from src.config.heuristics import (
    DRIFT_SPLIT_TOL,
    DRIFT_CLIP,
    DRIFT_LEAD,
    DRIFT_MINIMUM,
    DRIFT_THRESHOLD,
    DRIFT_WINDOW,
    V3_PERCENT_SCALE,
)
from src.engine.closing import ClosingMenus
from src.engine.reading import BINS, ReadingMenus, signal
from src.engine.response_table import PATH

ARTIFACT = PATH.with_name("core_drift.json")
EVENTS = ("deal", "walk", *BINS)
SPECIALISTS = ("hold", "clearance", "rounded")
Observation = tuple[str, int, str]


@lru_cache(maxsize=1)
def tables():
    raw = ARTIFACT.read_bytes()
    if sha256(raw).hexdigest() != "27b5c8765830b84a81268099a63e943c9c8aa3761d34b0dd1de4747c52ec1c18":
        raise ValueError("Unrecognized market response model")
    patient = PATH.with_name("core_patience.json").read_bytes()
    if sha256(patient).hexdigest() != "035525ee1b22f2fb5b936cb8fc4f609a3798c66939ac7736988a5113ac88f9d1":
        raise ValueError("Unrecognized patient reference")
    return {
        k: {mode: {tuple(key): tuple(v) for key, v in rows} for mode, rows in modes.items()}
        for k, modes in {**json.loads(raw), "patient": json.loads(patient)}.items()
    }


def opening_signal(ask, bid, reply):
    if abs(2 * (ask - reply) - (ask - bid)) <= 2 * DRIFT_SPLIT_TOL * (ask - bid):
        return "split"
    return signal(ask, bid, reply)


def opening(pos, action, event, reply=None) -> Observation | None:
    """At most one signal per order. A refusal, timeout or direct purchase carries no evidence."""
    q = pos.board.check(action.move)
    if pos.board.clock or not action.move.bid or q is None or event not in ("deal", "walk", "counter"):
        return None
    ask, price = q.local.ask, action.move.price
    if event == "counter":
        if type(reply) is not int or not price < reply <= ask:
            raise ValueError("Invalid opening counter")
        event = opening_signal(ask, price, reply)
    elif reply is not None:
        raise ValueError("Unexpected counter")
    mode = "slack" if action.bundle == ("delivery",) else "price"
    gap = round(V3_PERCENT_SCALE * (ask - price) / ask)
    if action.bundle not in ((), ("delivery",)) or (0, gap) not in tables()["original"][mode]:
        return None
    return mode, gap, event


@lru_cache(maxsize=None)
def rates(obs: Observation):
    mode, gap, event = obs
    index = 1 + EVENTS.index(event)

    def rate(name):
        cell = tables()[name][mode][0, gap]
        return (cell[index] + 1) / (cell[0] + len(EVENTS))

    return tuple(rate(k) for k in ("original", *SPECIALISTS, "patient"))


@lru_cache(maxsize=None)
def contribution(obs: Observation):
    base, *alternatives = rates(obs)
    return tuple(max(-DRIFT_CLIP, min(DRIFT_CLIP, log(p / base))) for p in alternatives)


@dataclass(frozen=True)
class Window:
    """Serializable public evidence. No IDs, absolute prices or shared mutable state."""

    history: tuple[Observation | None, ...] = ()

    def __post_init__(self):
        if type(self.history) is not tuple or len(self.history) > DRIFT_WINDOW:
            raise ValueError("Invalid market history")
        for obs in self.history:
            if obs is None:
                continue
            if (
                type(obs) is not tuple
                or len(obs) != len(("mode", "gap", "event"))
                or obs[0] not in ("price", "slack")
                or type(obs[1]) is not int
                or (0, obs[1]) not in tables()["original"][obs[0]]
                or obs[2] not in EVENTS
            ):
                raise ValueError("Invalid market observation")

    def after(self, obs: Observation | None) -> Window:
        return Window((*self.history, obs)[-DRIFT_WINDOW:])

    @classmethod
    def restore(cls, history):
        if type(history) is not list or any(x is not None and type(x) is not list for x in history):
            raise ValueError("Invalid market history")
        return cls(tuple(tuple(x) if x is not None else None for x in history))

    def explain(self, *, guard=True):
        rows = [contribution(x) for x in self.history if x is not None]
        scores = {name: sum(r[i] for r in rows) for i, name in enumerate(SPECIALISTS)}
        first, second, *_ = sorted(scores, key=scores.__getitem__, reverse=True)
        reason = "supported"
        if len(rows) < DRIFT_MINIMUM:
            reason = "few"
        elif scores[first] <= DRIFT_THRESHOLD:
            reason = "weak"
        elif scores[first] - scores[second] < DRIFT_LEAD:
            reason = "mixed"
        patient = sum(r[-1] for r in rows)
        if guard and first == "hold" and reason == "supported" and scores[first] - patient < DRIFT_LEAD:
            reason = "patient"
        return dict(
            guard=guard,
            patient=patient,
            selected=first if reason == "supported" else "rc2",
            reason=reason,
            history=[list(x) if x is not None else None for x in self.history],
            scores=scores,
            steps=[
                dict(probabilities=list(rates(x)), points=list(contribution(x))) if x is not None else None
                for x in self.history
            ],
            usable=len(rows),
            minimum=DRIFT_MINIMUM,
            threshold=DRIFT_THRESHOLD,
            lead=DRIFT_LEAD,
            clip=DRIFT_CLIP,
            window=DRIFT_WINDOW,
        )

    def model(self, *, guard=True):
        selected = self.explain(guard=guard)["selected"]
        if selected == "rc2":
            return ClosingMenus()
        model = ReadingMenus()
        model.table = tables()[selected]
        return model
