"""Conditional public first-response evidence for the market and each returning supplier."""

from __future__ import annotations

from bisect import bisect_left
from copy import deepcopy
from functools import lru_cache
from hashlib import sha256
import json

from src.engine.drift import opening_signal, tables
from src.engine.closing import ClosingMenus
from src.engine.reading import ReadingMenus
from src.engine.exchange import SellerMenus
from src.engine.position import PUBLIC_SEATS
from src.engine.response_table import LIMITS, PATH
from src.config.heuristics import (
    BASIS_POINTS_PER_UNIT,
    JOINT_CUT_BPS,
    V3_PERCENT_SCALE,
    DRIFT_WINDOW,
    JOINT_PRIOR,
    JOINT_RESET,
    JOINT_LOCAL_RESET,
    JOINT_THRESHOLD,
    JOINT_RATIO,
    JOINT_MIN,
    JOINT_POOL,
    JOINT_RECENT,
    JOINT_SUPPORT,
    JOINT_CONFLICT_AGE,
    JOINT_CONFLICT,
    JOINT_DOMINANT,
    JOINT_LOCAL_CAP,
)

ARTIFACT = PATH.with_name("core_joint.json")
PROFILES = ("rc2", "hold", "clearance", "rounded", "patient")
EVENTS = ("deal", "walk", "split", "stall", *(f"cut{i}" for i in range(len(JOINT_CUT_BPS) + 1)))


def event_bin(ask, bid, event, reply):
    if event in ("deal", "walk"):
        return event
    if event != "counter" or type(reply) is not int or not bid < reply <= ask:
        raise ValueError("Invalid first response")
    if reply == ask:
        return "stall"
    if opening_signal(ask, bid, reply) == "split":
        return "split"
    cut = (ask - reply) * BASIS_POINTS_PER_UNIT / ask
    return f"cut{bisect_left(JOINT_CUT_BPS, cut)}"


@lru_cache(maxsize=1)
def load_joint():
    raw = ARTIFACT.read_bytes()
    if sha256(raw).hexdigest() != "9a2e930a19ceee49c340d177d87d799be0476b345793a46b08e99e275a8a5f3f":
        raise ValueError("Unrecognized joint profile")
    data = json.loads(raw)
    return data["counts"], {mode: {tuple(k): tuple(v) for k, v in rows} for mode, rows in data["pricing"].items()}


def observe(state, price, bundle, event, reply=None):
    """Only a real, eligible first response can be carried to another order."""
    if state.turn or event not in ("deal", "walk", "counter") or bundle not in ((), ("delivery",)):
        return None
    return _observation(state.opening, price, bundle, event, reply)


def _observation(ask, price, bundle, event, reply):
    mode = "slack" if bundle else "price"
    gap = round(V3_PERCENT_SCALE * (ask - price) / ask)
    if not 0 < price < ask or str(gap) not in load_joint()[0]["rc2"][mode]:
        return None
    return mode, gap, event_bin(ask, price, event, reply)


@lru_cache(maxsize=None)
def likelihood(obs):
    mode, gap, event = obs
    counts = load_joint()[0]
    index = EVENTS.index(event)

    def prob(profile):
        row = counts[profile][mode][str(gap)]
        return (row[index] + 1) / (sum(row) + len(EVENTS))

    return tuple(prob(k) for k in PROFILES)


def predict(previous, reset):
    return tuple((1 - reset) * p + reset * q for p, q in zip(previous, JOINT_PRIOR, strict=True))


def update(previous, obs, reset):
    """Prediction with switching, then Bayes' rule with a likelihood floor."""
    predicted = predict(previous, reset)
    if obs is None:
        return predicted
    rates = likelihood(obs)
    floor = max(rates) / JOINT_RATIO
    weights = [p * max(r, floor) for p, r in zip(predicted, rates, strict=True)]
    total = sum(weights)
    return tuple(w / total for w in weights)


def classify(weights, n):
    i = weights.index(max(weights))
    if n < JOINT_MIN:
        return "rc2", "few"
    if not i:
        return "rc2", "ordinary"
    return (PROFILES[i], "supported") if weights[i] >= JOINT_THRESHOLD else ("rc2", "uncertain")


def pricing(name):
    if name == "rc2":
        return ClosingMenus()
    model = ReadingMenus()
    model.table = load_joint()[1] if name == "patient" else tables()[name]
    return model


class JointMenus(SellerMenus):
    """History is already remapped to this order's seats. Never cache customer identities globally."""

    strategy = "joint"
    limits = LIMITS

    def __init__(self, history, *, individual=True, consensus=True):
        if len(history) > DRIFT_WINDOW:
            raise ValueError("Too many orders")
        self.history = tuple(history)
        self.individual = individual
        self.consensus = consensus
        self.population = JOINT_PRIOR
        self.local = {}
        self.n = 0
        self.samples = {}
        self.models = {}
        self._routes = {}
        for seat, obs in self.history:
            if seat is not None and seat not in PUBLIC_SEATS:
                raise ValueError("Invalid anonymous seat")
            if obs is not None:
                if (
                    len(obs) != len(("mode", "gap", "event"))
                    or obs[0] not in ("price", "slack")
                    or type(obs[1]) is not int
                    or str(obs[1]) not in load_joint()[0]["rc2"][obs[0]]
                    or obs[2] not in EVENTS
                ):
                    raise ValueError("Invalid opening evidence")
                self.n += 1
                if seat is not None:
                    self.local.setdefault(seat, JOINT_PRIOR)
                    self.samples[seat] = self.samples.get(seat, 0) + 1
            self.population = update(self.population, obs, JOINT_RESET)
            for name, prev in self.local.items():
                self.local[name] = update(prev, obs if name == seat else None, JOINT_LOCAL_RESET)
        self.market = classify(self.population, self.n)[0]

        self.supporters = set()
        self.contrary = set()
        if consensus and self.market != "rc2":
            for age, (seat, obs) in enumerate(reversed(self.history), 1):
                if seat is None or obs is None:
                    continue
                rates = likelihood(obs)
                if age <= JOINT_RECENT and rates[PROFILES.index(self.market)] >= JOINT_SUPPORT * rates[0]:
                    self.supporters.add(seat)
                if age <= JOINT_CONFLICT_AGE and self._contradicts(obs):
                    self.contrary.add(seat)

    def _contradicts(self, obs):
        rates = likelihood(obs)
        return max(rates) >= JOINT_CONFLICT * rates[PROFILES.index(self.market)]

    @classmethod
    def restore(cls, history):
        if type(history) is not list or len(history) > DRIFT_WINDOW:
            raise ValueError("Expected bounded public history")
        rows = []
        for row in history:
            if type(row) is not list or len(row) != 2 or (row[1] is not None and type(row[1]) is not list):
                raise ValueError("Invalid history entry")
            rows.append((row[0], None if row[1] is None else tuple(row[1])))
        return cls(rows)

    def explain(self):
        return dict(
            history=[[seat, list(obs) if obs else None] for seat, obs in self.history],
            likelihoods=[list(likelihood(obs)) if obs else None for _, obs in self.history],
            population=list(self.population),
            selected=self.market,
            n=self.n,
            profiles=list(PROFILES),
            local={s: list(p) for s, p in self.local.items()},
            samples=dict(self.samples),
            prior=list(JOINT_PRIOR),
            reset=JOINT_RESET,
            local_reset=JOINT_LOCAL_RESET,
            ratio=JOINT_RATIO,
            minimum=JOINT_MIN,
            threshold=JOINT_THRESHOLD,
            pool=JOINT_POOL,
            dominant=JOINT_DOMINANT,
            local_cap=JOINT_LOCAL_CAP,
            consensus=self.consensus,
            supporters=sorted(self.supporters),
            contrary=sorted(self.contrary),
            recent=JOINT_RECENT,
            support=JOINT_SUPPORT,
            conflict_age=JOINT_CONFLICT_AGE,
            conflict=JOINT_CONFLICT,
        )

    def report(self, pos):
        data = self.explain()
        data["suppliers"] = {
            q.seller: self.assess(q.seller, q.local, pos.locked.get(q.seller, ())) for q in pos.board.quotes
        }
        return data

    def assess(self, seat, state, bundle):
        return deepcopy(self._assessment(seat, state, bundle))

    def _assessment(self, seat, state, bundle):
        current = None
        if self.individual and state is not None and state.history and not state.declines:
            price, reply = state.history[0]
            current = _observation(state.opening, price, bundle, "counter", reply)
        key = (seat, current)
        if key not in self._routes:
            own = self.local.get(seat, JOINT_PRIOR)
            size = self.samples.get(seat, 0)
            if current is not None:
                own = update(own, current, JOINT_LOCAL_RESET)
                size += 1
            weight = size / (size + JOINT_POOL) if self.individual else 0
            supported = len(self.supporters) >= 2
            conflict = supported and (seat in self.contrary or (current is not None and self._contradicts(current)))
            if supported and not conflict:
                weight = 0
            elif not conflict and max(self.population) >= JOINT_DOMINANT:
                weight = min(weight, JOINT_LOCAL_CAP)
            combined = tuple(weight * p + (1 - weight) * m for p, m in zip(own, self.population, strict=True))
            selected, reason = classify(combined, self.n)
            self._routes[key] = dict(
                selected=selected,
                reason=reason,
                corroborated=supported,
                conflict=conflict,
                matched=size,
                weight=weight,
                local=list(own),
                combined=list(combined),
                current=list(current) if current else None,
                likelihood=list(likelihood(current)) if current else None,
            )
        return self._routes[key]

    def for_seller(self, seller, state, bundle) -> ClosingMenus | ReadingMenus:
        name = self._assessment(seller, state, bundle)["selected"]
        if name not in self.models:
            self.models[name] = pricing(name)
        return self.models[name]
