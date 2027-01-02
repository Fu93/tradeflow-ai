"""Compare the cost of taking a read with the cost of missing it."""

from copy import deepcopy
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
from itertools import product
import json
from math import fsum, isfinite, prod

from src.config.heuristics import (
    JOINT_MIN,
    JOINT_THRESHOLD,
    JOINT_DOMINANT,
    TRUST_FRESH,
    PAYOFF_MIN,
    TRUST_VETO,
    OPT_TOL,
)
from src.engine.closing import ClosingMenus
from src.engine.exchange import Decision, Negotiator
from src.engine.joint import PROFILES, pricing, update, likelihood
from src.engine.response_table import PATH
from src.engine.trust import TrustMenus


def cell(model, seat):
    """Pre-bid calibration key. Never use the current reply twice."""
    info = model.assess(seat, None, ())
    weights = info["combined"]
    peak = max(weights)
    name = PROFILES[weights.index(peak)]
    if (
        model.n < JOINT_MIN
        or name == "rc2"
        or info["decision"] == "recent"
        or not any(obs for _, obs in model.history[-TRUST_FRESH:])
    ):
        return None
    band = "low" if peak < JOINT_THRESHOLD else "mid" if peak < JOINT_DOMINANT else "high"
    return "/".join((name, band, info["decision"]))


@lru_cache(maxsize=1)
def frequencies():
    raw = PATH.with_name("core_payoff.json").read_bytes()
    if sha256(raw).hexdigest() != "aed12db99cdf12cea294fb35fad8bbff902d8e7badcc491f41214d9d412acb1a":
        raise ValueError("Unknown payoff calibration")
    return {k: tuple(v) for k, v in json.loads(raw).items()}


class PayoffMenus(TrustMenus):
    """Historical checks become evidence for the price decision rather than an automatic veto."""

    strategy = "payoff"

    def __init__(self, history) -> None:
        super().__init__(history)
        self.groups: dict = {}
        self.estimates: dict = {}

    def estimate(self, seat, state, bundle):
        if seat not in self.groups:
            self.groups[seat] = cell(self, seat)
        group = self.groups[seat]
        counts = frequencies().get(group, ())
        current = self._assessment(seat, state, bundle)["current"]
        refused = bool(state and state.declines)
        key = (seat, tuple(current) if current else None, refused)
        if key in self.estimates:
            return self.estimates[key]
        name = "rc2"
        probabilities = None
        if not group:
            why = "no_read"
        elif refused:
            why = "refusal"
        elif sum(counts) < PAYOFF_MIN:
            why = "sparse"
        else:
            # Add-one smoothing. A current counter updates the historical distribution exactly once.
            prior = tuple((n + 1) / (sum(counts) + len(counts)) for n in counts)
            probabilities = update(prior, tuple(current), 0) if current else prior
            original = group.split("/")[0]
            if (
                current
                and max(likelihood(tuple(current))) >= TRUST_VETO * likelihood(tuple(current))[PROFILES.index(original)]
            ):
                why = "conflict"
            elif probabilities[PROFILES.index(original)] != max(probabilities):
                why = "displaced"
            else:
                name, why = original, "candidate"
        result = dict(
            group=group,
            counts=list(counts),
            profile=name,
            probabilities=list(probabilities) if probabilities else None,
            reason=why,
        )
        self.estimates[key] = result
        return result

    def for_seller(self, seller, state, bundle):
        name = self.estimate(seller, state, bundle)["profile"]
        if name not in self.models:
            self.models[name] = pricing(name)
        return self.models[name]


class ThisTurn(Negotiator):
    """A common continuation prevents either side being told the next supplier's hidden profile."""

    def __init__(self, model, baseline):
        super().__init__(model, baseline.walk_cost)
        self.baseline = baseline

    def continuation(self):
        return self.baseline


class Focus(ThisTurn):
    """Only reprice actions under comparison, holding all future planning fixed."""

    def __init__(self, model, baseline, wanted):
        super().__init__(model, baseline)
        self.wanted = wanted

    def menu(self, seller, state, bundle):
        prices = self.wanted.get((seller, bundle))
        if not prices:
            return ()
        return tuple(row for row in super().menu(seller, state, bundle) if row[0] in prices)


def action(p):
    return dict(seller=p.move.seller, bid=p.move.bid, price=p.move.price, terms=list(p.bundle))


def compare(rows, fee):
    """All money is in order minor units. Positive differences favour the proposed read."""

    def nonnegative(x):
        return type(x) in (int, float) and isfinite(x) and x >= 0

    if not nonnegative(fee):
        raise ValueError("Invalid exit fee")
    for row in rows:
        if (
            type(row["correct"]) is not bool
            or not nonnegative(row["mass"])
            or row["mass"] > 1
            or any(not nonnegative(row[k]) for k in ("safe_cost", "read_cost", "safe_exits", "read_exits"))
        ):
            raise ValueError("Invalid payoff scenario")
    if not rows or abs(fsum(x["mass"] for x in rows) - 1) > OPT_TOL:
        raise ValueError("Missing payoff probability mass")
    for x in rows:
        x["saving"] = x["safe_cost"] - x["read_cost"]
        x["charge"] = fee * (x["read_exits"] - x["safe_exits"])
        x["net"] = x["saving"] - x["charge"]

    def avg(field, subset):
        return fsum(x["mass"] * x[field] for x in subset)

    hit = [x for x in rows if x["correct"]]
    miss = [x for x in rows if not x["correct"]]
    p = fsum(x["mass"] for x in hit)
    q = fsum(x["mass"] for x in miss)
    if not p or not q:
        raise ValueError("Need both correct and mistaken scenarios")
    gain = avg("net", hit) / p
    loss = -avg("net", miss) / q
    opportunity = fsum(x["mass"] * max(x["saving"], 0) for x in rows)
    downside = fsum(x["mass"] * max(-x["saving"], 0) for x in rows)
    return dict(
        probability=p,
        right_gain=avg("saving", hit) / p,
        wrong_loss=-avg("saving", miss) / q,
        wrong_downside=fsum(x["mass"] * max(-x["saving"], 0) for x in miss) / q,
        worst_loss=max(0, max(-x["saving"] for x in rows)),
        opportunity=opportunity,
        downside=downside,
        expected_saving=avg("saving", rows),
        extra_charge=avg("charge", rows),
        net=avg("net", rows),
        right_net=gain,
        wrong_net_loss=loss,
        break_even=loss / (gain + loss) if gain > 0 and loss > 0 else None,
        safe_cost=avg("safe_cost", rows),
        read_cost=avg("read_cost", rows),
        safe_exits=avg("safe_exits", rows),
        read_exits=avg("read_exits", rows),
    )


@dataclass(frozen=True)
class PayoffEvidence:
    """Keep the two nominations and scenario costs together after the agent moves on."""

    responses: PayoffMenus
    baseline: Negotiator
    walk_cost: float
    last: dict
    safe_rank: tuple[Decision, ...]
    read_rank: tuple[Decision, ...]
    repriced: dict[str, tuple[Decision, ...]]


class PayoffAgent:
    def __init__(self, model: PayoffMenus, walk_cost: float):
        self.responses = model
        self.walk_cost = walk_cost
        self.baseline = Negotiator(ClosingMenus(), walk_cost)
        self.point = ThisTurn(model, self.baseline)
        self.last: dict = {}
        self.safe_rank: list = []
        self.read_rank: list = []
        self.repriced: dict = {}

    def rank(self, pos):
        self.safe_rank = safe = self.baseline.rank(pos)
        self.read_rank = []
        self.repriced = {}
        estimates = {
            q.seller: self.responses.estimate(q.seller, q.local, pos.locked.get(q.seller, ())) for q in pos.board.quotes
        }
        a = safe[0].proposal
        self.last = report = dict(
            profiles=list(PROFILES),
            estimates=deepcopy(estimates),
            minimum=PAYOFF_MIN,
            safe=action(a),
            read=None,
            take=False,
            reason="no_read",
            scenarios=[],
            value=None,
        )
        if not any(v["profile"] != "rc2" for v in estimates.values()):
            return safe
        self.read_rank = point = self.point.rank(pos)
        b = point[0].proposal
        report["read"] = action(b)
        if a == b:
            report["reason"] = "same"
            return safe
        decisions = {d.proposal: d for d in safe}
        point_map = {d.proposal: d for d in point}
        if a not in point_map or b not in decisions:
            report["reason"] = "unsupported"
            return safe
        choices = (a, b)
        wanted = {}
        for p in choices:
            if p.move.bid and estimates[p.move.seller]["profile"] != "rc2":
                wanted.setdefault((p.move.seller, p.bundle), set()).add(p.move.price)
        seats = sorted({s for s, _ in wanted})
        if not seats:
            report["reason"] = "no_read"
            return safe
        by_profile = {"rc2": decisions}
        for name in PROFILES[1:]:
            if all(estimates[s]["profile"] == name for s in seats):
                by_profile[name] = point_map
                continue
            if name not in self.responses.models:
                self.responses.models[name] = pricing(name)
            focus = Focus(self.responses.models[name], self.baseline, wanted)
            by_profile[name] = {d.proposal: d for d in focus.rank(pos)}
        units = pos.book.contracts[seats[0]][()].packages.order.quantity
        rows = []
        for indices in product(range(len(PROFILES)), repeat=len(seats)):
            world = {s: PROFILES[i] for s, i in zip(seats, indices, strict=True)}
            mass = prod(estimates[s]["probabilities"][i] for s, i in zip(seats, indices, strict=True))
            row = dict(world=world, mass=mass, correct=all(estimates[s]["profile"] == v for s, v in world.items()))
            for label, p in zip(("safe", "read"), choices, strict=True):
                profile = world.get(p.move.seller, "rc2") if p.move.bid else "rc2"
                d = by_profile[profile].get(p)
                if d is None:
                    report["reason"] = "unsupported"
                    return safe
                row[label + "_cost"] = d.expected * units
                row[label + "_exits"] = d.exits
            rows.append(row)
        self.repriced = {
            name: [table[p] for p in choices if p.move.bid and p.move.seller in seats]
            for name, table in by_profile.items()
        }
        value = compare(rows, units * self.walk_cost)
        take = value["net"] > OPT_TOL and value["expected_saving"] > OPT_TOL
        report.update(scenarios=rows, value=value, take=take, reason="worth" if take else "protect")
        return point if take else safe

    def __call__(self, pos):
        return self.rank(pos)[0].proposal

    def evidence(self) -> PayoffEvidence:
        if not self.safe_rank:
            raise ValueError("Rank the position before collecting evidence")
        return PayoffEvidence(
            self.responses,
            self.baseline,
            self.walk_cost,
            deepcopy(self.last),
            tuple(self.safe_rank),
            tuple(self.read_rank),
            {name: tuple(rows) for name, rows in self.repriced.items()},
        )

    def totals(self, best, units):
        """Expected order cost and exits averaged over the scenarios used for this choice."""
        report = self.last
        if report["value"] is None:
            return best.expected * units, best.exits
        side = "read" if report["take"] else "safe"
        return report["value"][side + "_cost"], report["value"][side + "_exits"]
