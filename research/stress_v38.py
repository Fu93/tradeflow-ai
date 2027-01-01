"""Change actual price and exit responses, not just the non-binding channel."""

from dataclasses import dataclass, replace
import json
from multiprocessing import get_context
from statistics import fmean

from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS, Menus, load
from src.sim.arena import Supplier
from src.sim.exchange import market, settle, train
from src.sim.intel_report import interval
from src.sim.market import Vendor

MODES = ("original", "hold", "clearance", "patient", "midpoint", "short", "indifferent")
SEEDS = range(3881, 3893)
N = 250


@dataclass(frozen=True)
class Shift(Supplier):
    tactic: str

    def reply(self, state, price):
        ordinary = Supplier(self.style, self.floor, self.patience, self.holdout, self.flexibility, self.draws)
        return Vendor(ordinary, self.tactic).respond(state, price)


def batch(job):
    mode, seed = job
    values = []
    for i in range(N):
        case = market(seed, i, "indifferent" if mode == "indifferent" else "standard")
        if mode == "short":
            case = replace(
                case,
                board=replace(case.board, quotes=tuple(replace(q, through=q.through - 1) for q in case.board.quotes)),
            )
        elif mode not in ("original", "indifferent"):
            case = replace(case, vendors={k: Shift(**vars(v), tactic=mode) for k, v in case.vendors.items()})
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        old, new = (settle(case, a, pos) for a in (reference, Negotiator(Menus(load(), None), 75)))
        values.append(
            (
                old.cost.per_unit - new.cost.per_unit,
                old.score - new.score,
                100 * (new.late - old.late),
                100 * (bool(new.walks) - bool(old.walks)),
                100 * ((new.pay < new.lead) - (old.pay < old.lead)),
            )
        )
    return mode, [fmean(col) for col in zip(*values, strict=True)]


if __name__ == "__main__":
    reference = Negotiator(train(), 75)
    load()
    groups: dict[str, list] = {k: [] for k in MODES}
    with get_context("fork").Pool(4) as pool:
        for mode, means in pool.imap(batch, [(m, s) for m in MODES for s in SEEDS]):
            groups[mode].append(means)
    fields = ("net", "adjusted", "late_pp", "walk_pp", "early_pp")
    data = {
        k: {label: interval(v, 2.200985) for label, v in zip(fields, zip(*g, strict=True), strict=True)}
        for k, g in groups.items()
    }
    print(json.dumps(dict(simulation=True, seeds=list(SEEDS), n=N, groups=data, by_seed=groups), indent=2))
