"""Change actual price and exit responses, not just the non-binding channel."""

from dataclasses import dataclass, replace
import json
from multiprocessing import get_context
from statistics import fmean
from pathlib import Path

from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS, Menus, load
from src.sim.arena import Supplier
from src.sim.exchange import market, settle, train
from src.sim.intel_report import interval
from src.sim.market import Vendor

MODES: tuple[str, ...] = ("original", "hold", "clearance", "patient", "midpoint", "short", "indifferent")
SEEDS = range(3881, 3893)
N = 250


@dataclass(frozen=True)
class Shift(Supplier):
    tactic: str

    def reply(self, state, price):
        ordinary = Supplier(self.style, self.floor, self.patience, self.holdout, self.flexibility, self.draws)
        return Vendor(ordinary, self.tactic).respond(state, price)


def batch(job):
    mode, seed, closing = job
    values = []
    details = []
    for i in range(N):
        case = market(seed, i, mode if mode in ("indifferent", "half") else "standard")
        if mode == "short":
            case = replace(
                case,
                board=replace(case.board, quotes=tuple(replace(q, through=q.through - 1) for q in case.board.quotes)),
            )
        elif mode not in ("original", "indifferent", "half"):
            case = replace(case, vendors={k: Shift(**vars(v), tactic=mode) for k, v in case.vendors.items()})
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        old, new = (
            settle(case, a, pos)
            for a in (reference, Negotiator(ClosingMenus() if closing else Menus(load(), None), 75))
        )
        if closing:
            prev = settle(case, Negotiator(Menus(load(), None), 75), pos)
            details.append(
                dict(
                    index=i,
                    prior=prev.cost.per_unit,
                    net=old.cost.per_unit - new.cost.per_unit,
                    previous_gain=prev.cost.per_unit - new.cost.per_unit,
                    baseline=old.cost.per_unit,
                    current=new.cost.per_unit,
                    cover=new.winner.move.seller is None,
                    original_cover=old.winner.move.seller is None,
                    overrun=new.late,
                    base_overrun=old.late,
                    extension_late=new.late and "delivery" in new.winner.bundle,
                )
            )
        values.append(
            (
                old.cost.per_unit - new.cost.per_unit,
                old.score - new.score,
                100 * (new.late - old.late),
                100 * (bool(new.walks) - bool(old.walks)),
                100 * ((new.pay < new.lead) - (old.pay < old.lead)),
            )
        )
    return mode, seed, details, [fmean(col) for col in zip(*values, strict=True)]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("--closing", action="store_true")
    parser.add_argument("--save", type=Path)
    args = parser.parse_args()
    if args.closing:
        SEEDS = range(3901, 3913)
        MODES = MODES + ("rounded", "half")
    if args.save:
        args.save.mkdir(parents=True, exist_ok=False)
    reference = Negotiator(train(), 75)
    load()
    groups: dict[str, list] = {k: [] for k in MODES}
    extras: dict[str, list] = {m: [] for m in MODES}
    with get_context("fork").Pool(4) as pool:
        for mode, seed, details, means in pool.imap(batch, [(m, s, args.closing) for m in MODES for s in SEEDS]):
            groups[mode].append(means)
            if details:
                extras[mode].append(details)
                if args.save:
                    (args.save / f"{mode}-{seed}.json").write_text(json.dumps(details, separators=(",", ":")))

    fields = ("net", "adjusted", "late_pp", "walk_pp", "early_pp")
    data = {
        k: {label: interval(v, 2.200985) for label, v in zip(fields, zip(*g, strict=True), strict=True)}
        for k, g in groups.items()
    }
    if args.closing:
        for mode, blocks in extras.items():
            merged = [v for chunk in blocks for v in chunk]
            net = sorted(v["net"] for v in merged)
            data[mode].update(
                vs_initial=interval([fmean(r["previous_gain"] for r in b) for b in blocks], 2.200985),
                wins=sum(x > 0 for x in net),
                losses=sum(x < 0 for x in net),
                ties=net.count(0),
                worst5=fmean(net[: len(net) // 20]),
                **{
                    k: fmean(v[k] for v in merged)
                    for k in (
                        "baseline",
                        "current",
                        "cover",
                        "original_cover",
                        "overrun",
                        "base_overrun",
                        "extension_late",
                    )
                },
            )
    print(json.dumps(dict(simulation=True, seeds=list(SEEDS), n=N, groups=data, by_seed=groups), indent=2))
