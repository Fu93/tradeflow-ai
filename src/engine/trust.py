"""Test predictive value on observed replies before using cross-order memory."""

from copy import deepcopy
from itertools import combinations
from math import prod

from src.config.heuristics import (
    JOINT_LOCAL_RESET,
    JOINT_PRIOR,
    JOINT_RESET,
    TRUST_FRESH,
    TRUST_MARKET_MIN,
    TRUST_MARKET_WARMUP,
    TRUST_MARKET_WINDOW,
    TRUST_SELLER_MIN,
    TRUST_SELLER_WARMUP,
    TRUST_SELLER_WINDOW,
    TRUST_VETO,
)
from src.engine.joint import JointMenus, PROFILES, likelihood, predict, update

PAIRS = tuple(combinations(range(len(PROFILES)), 2))
REFERENCES = ("rc2", *("+".join((PROFILES[i], PROFILES[j])) for i, j in PAIRS))


def score(history, seat=None):
    """Replay forecasts chronologically. The response being scored cannot influence its forecast."""
    if seat is None:
        reset, warm, window, minimum = JOINT_RESET, TRUST_MARKET_WARMUP, TRUST_MARKET_WINDOW, TRUST_MARKET_MIN
    else:
        reset, warm, window, minimum = JOINT_LOCAL_RESET, TRUST_SELLER_WARMUP, TRUST_SELLER_WINDOW, TRUST_SELLER_MIN
    weights = JOINT_PRIOR
    rows = []
    n = 0
    for i, (who, obs) in enumerate(history):
        if seat is not None and who != seat:
            obs = None
        if obs:
            if n >= warm:
                rates = likelihood(obs)
                prediction = sum(p * r for p, r in zip(predict(weights, reset), rates, strict=True))
                rows.append((i, prediction, (rates[0], *((rates[a] + rates[b]) / 2 for a, b in PAIRS))))
            n += 1
        weights = update(weights, obs, reset)
    rows = rows[-window:]
    totals = {key: prod(values[j] for _, _, values in rows) for j, key in enumerate(REFERENCES)}
    best = max(totals, key=totals.__getitem__)
    ratio = prod(p for _, p, _ in rows) / totals[best]
    leader = PROFILES[weights.index(max(weights))]
    age = len(history) - rows[-1][0] if rows else None
    if len(rows) < minimum:
        reason = "short"
    elif age is None or age > TRUST_FRESH:
        reason = "stale"
    elif ratio <= 1:
        reason = "unproven"
    else:
        reason = "ahead"
    j = REFERENCES.index(best)
    return dict(
        leader=leader,
        n=n,
        warm=warm,
        window=window,
        minimum=minimum,
        age=age,
        reason=reason,
        ratio=ratio,
        reference=best,
        totals=totals,
        scores=[dict(index=i, prediction=p, reference=values[j]) for i, p, values in rows],
    )


class TrustMenus(JointMenus):
    """Only veto candidates from the joint model. Continue testing during abstention."""

    strategy = "trust"

    def __init__(self, history) -> None:
        super().__init__(history)
        self.shared = score(self.history)
        self.individual_scores = {s: score(self.history, s) for s in self.samples}
        self.latest = {s: obs for s, obs in self.history[-TRUST_FRESH:] if s and obs}
        self._checked: dict = {}

    def explain(self):
        info = super().explain()
        info["test"] = deepcopy(
            dict(market=self.shared, suppliers=self.individual_scores, fresh=TRUST_FRESH, veto=TRUST_VETO)
        )
        return info

    def _assessment(self, seat, state, bundle):
        proposal = super()._assessment(seat, state, bundle)
        current = proposal["current"]
        refused = bool(state is not None and state.declines)
        key = (seat, tuple(current) if current else None, refused)
        if key not in self._checked:
            candidate = proposal["selected"]
            own = self.individual_scores.get(seat)

            def supports(test):
                return test is not None and test["reason"] == "ahead" and test["leader"] == candidate

            def warning(obs):
                if not obs:
                    return None
                rates = likelihood(tuple(obs))
                return max(rates) / rates[PROFILES.index(candidate)]

            recent = warning(self.latest.get(seat))
            live = warning(current)
            local_ok, market_ok = supports(own), supports(self.shared)
            if candidate == "rc2":
                decision = "base"
            elif refused:
                decision = "refusal"
            elif (live or 0) >= TRUST_VETO:
                decision = "counter"
            elif (recent or 0) >= TRUST_VETO:
                decision = "recent"
            elif local_ok:
                decision = "both" if market_ok else "supplier"
            elif market_ok:
                decision = "market"
            else:
                decision = "abstain"
            self._checked[key] = dict(
                proposal,
                candidate=candidate,
                decision=decision,
                recent_ratio=recent,
                counter_ratio=live,
                selected=candidate if decision in ("supplier", "market", "both") else "rc2",
            )
        return self._checked[key]
