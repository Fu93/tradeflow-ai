"""A public, opt-in second check on Payoff proposals. No access to supplier outcomes."""

from functools import lru_cache
from hashlib import sha256
import json
from math import sqrt

from src.config.heuristics import CALIBRATION_MIN, CALIBRATION_SEEDS, OPT_TOL
from src.engine.exchange import purchase
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.response_table import PATH

ARTIFACT = PATH.with_name("core_calibration.json")
DIGEST = "88f8f6eef3905140d595d4b6df196b50ff651497199a92a86e64cc91ecab96f0"


def group(clock, safe, read, same, profiles):
    """Match observable decisions, never the hidden profile or the future outcome."""
    if not read["bid"]:
        move = "buy"
    elif not safe["bid"]:
        move = "open"
    elif not same:
        move = "switch"
    elif read["price"] == safe["price"]:
        move = "terms"
    else:
        move = "lower" if read["price"] < safe["price"] else "raise"
    style = "*" if move in ("buy", "open") else profiles
    return "/".join(("later" if clock else "first", move, style))


@lru_cache(maxsize=1)
def tables():
    raw = ARTIFACT.read_bytes()
    if sha256(raw).hexdigest() != DIGEST:
        raise ValueError("Unknown paired calibration artifact")
    return json.loads(raw)["groups"]


def estimate(key, reference, fee):
    """Scale paired rates to this order. Fee is the buyer's charge per exit, in order cents."""
    return assess_cell(tables().get(key), key, reference, fee, DIGEST)


def assess_cell(cell, key, reference, fee, version):
    """Apply the unchanged support and uncertainty checks to one historical group."""
    base = dict(group=key, reference=reference, fee=fee, version=version, n=0, seeds=0)
    if cell:
        base.update(n=cell["n"], seeds=cell["seeds"])
    if not cell or cell["n"] < CALIBRATION_MIN or cell["seeds"] < CALIBRATION_SEEDS:
        return dict(**base, reason="sparse")
    gain = reference * cell["gain"]
    loss = reference * cell["loss"]
    cash = gain - loss
    charge = fee * cell["extra_exits"]
    # The two uncertainties share the same order draws. Keep the covariance term.
    cash_se = reference * sqrt(cell["var_saving"])
    net_se = sqrt(max(0.0, cash_se**2 + fee**2 * cell["var_exits"] - 2 * reference * fee * cell["covariance"]))
    net = cash - charge
    if min(cash, net) <= OPT_TOL:
        reason = "cost"
    elif min(cash - cash_se, net - net_se) <= OPT_TOL:
        reason = "uncertain"
    else:
        reason = "supported"
    return dict(
        **base,
        reason=reason,
        gain=gain,
        loss=loss,
        loss_probability=cell["loss_probability"],
        loss_when_worse=loss / cell["loss_probability"] if cell["loss_probability"] else None,
        worst_five=reference * cell["worst_five"],
        saving=cash,
        extra_exits=cell["extra_exits"],
        charge=charge,
        net=net,
        cash_se=cash_se,
        net_se=net_se,
    )


class CalibratedMenus(PayoffMenus):
    strategy = "calibrated"


class CalibratedAgent(PayoffAgent):
    """Re-evaluate after every reply. An unsupported change returns the current RC2 action."""

    def rank(self, pos):
        ranked = super().rank(pos)
        report = self.last
        if not report["take"]:
            return ranked
        safe, read = report["safe"], report["read"]
        seats = report["scenarios"][0]["world"]
        profiles = "+".join(sorted({report["estimates"][s]["profile"] for s in seats}))
        key = group(pos.board.clock, safe, read, safe["seller"] == read["seller"], profiles)
        units = pos.book.contracts[next(iter(seats))][()].packages.order.quantity
        reference = round(purchase(pos).expected * units)
        check = estimate(key, reference, self.walk_cost * units)
        report["calibration"] = check
        if check["reason"] != "supported":
            report.update(take=False, reason="stop")
            return self.safe_rank
        return ranked
