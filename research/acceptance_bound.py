"""Separate follow-up. Bound a cheaper offer by all more expensive offers on the same menu."""

from itertools import pairwise
import json
from multiprocessing import get_context
from statistics import fmean

from research.acceptance_study import (
    EXIT_USD,
    ORDERS,
    PRIMARY,
    RESULTS,
    SEATS,
    STREAMS,
    assignments,
    market,
    measure,
    opening,
    write_rows,
)
from research.joint_study import interval
from src.config.heuristics import DRIFT_WINDOW
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.position import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

PANELS = (11301, 11401)
ORDERS_FILE = RESULTS / "acceptance_bound.csv.gz"
REPORT = RESULTS / "acceptance_bound.json"


def bound(menu):
    """Preserve the conditional distribution of non-deals. Never invent a missing branch."""
    ceiling = 1.0
    rows = []
    for price, p, walk, cuts in reversed(menu):
        if ceiling < p < 1:
            ratio = (1 - ceiling) / (1 - p)
            p, walk = ceiling, walk * ratio
            cuts = tuple((q * ratio, v) for q, v in cuts)
        ceiling = min(ceiling, p)
        rows.append((price, p, walk, cuts))
    return tuple(reversed(rows))


class Bounded(Negotiator):
    def menu(self, seller, state, bundle):
        return bound(super().menu(seller, state, bundle))


def trial(case, pos, policy):
    observed = []

    def decide(node):
        action = policy(node)
        if action.move.bid:
            q = node.board.check(action.move)
            before = Negotiator.menu(policy, q.seller, q.local, action.bundle)
            after = bound(before)

            def inversion(menu):
                return any(a[1] > b[1] + 1e-12 for a, b in pairwise(menu))

            observed.append((inversion(before), inversion(after)))
        return action

    result = settle(case, decide, pos)
    return result, sum(x for x, _ in observed), sum(y for _, y in observed)


def block(job):
    mode, seed = job
    histories = {"new": [], "bound": []}
    rows = []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        row = dict(mode=mode, seed=seed, index=i)
        for name, policy in (
            ("rc2", Negotiator(ClosingMenus(), EXIT_USD)),
            ("pure", Negotiator(ReadingMenus(False), 0)),
        ):
            row[name] = measure(settle(case, policy, pos))[0]
        for name, agent in (("new", Negotiator), ("bound", Bounded)):
            history = histories[name]
            model = AcceptanceMenus([(aliases.get(k), obs) for k, obs in history])
            result, before, after = trial(case, pos, agent(model, EXIT_USD))
            history.append(opening(pos, ids, result))
            del history[:-DRIFT_WINDOW]
            row[name] = measure(result)[0]
            row[name + "_before"] = before
            row[name + "_after"] = after
        rows.append(row)
    return rows


def summarize(rows):
    def group(batch, base):
        return {
            arm: interval(
                [
                    fmean((r[arm] - r["bound"]) / 100 for r in batch if r["seed"] == seed)
                    for seed in range(base, base + STREAMS)
                ]
            )
            for arm in ("new", "rc2", "pure")
        }

    panels = {}
    for base in PANELS:
        subset = [r for r in rows if base <= r["seed"] < base + STREAMS]
        if [(r["mode"], r["seed"], r["index"]) for r in subset] != [
            (mode, s, i) for mode in PRIMARY for s in range(base, base + STREAMS) for i in range(ORDERS)
        ]:
            raise ValueError("Unpaired follow-up")
        panels[str(base)] = dict(
            overall=group(subset, base),
            markets={m: group([r for r in subset if r["mode"] == m], base) for m in PRIMARY},
            different_cost=sum(r["bound"] != r["new"] for r in subset),
            inverted={k: sum(r[k] for r in subset) for k in ("new_before", "new_after", "bound_before", "bound_after")},
        )
    if len(rows) != len(PANELS) * STREAMS * ORDERS * len(PRIMARY):
        raise ValueError("Unexpected order count")
    passed = sum(p["markets"][m][a]["ci"][0] > 0 for p in panels.values() for m in PRIMARY for a in ("rc2", "pure"))
    return dict(panels=panels, passed=passed, stable=passed == len(PANELS) * len(PRIMARY) * 2)


if __name__ == "__main__":
    jobs = [(m, s) for p in PANELS for m in PRIMARY for s in range(p, p + STREAMS)]
    with get_context("fork").Pool(4) as pool:
        data = [r for batch in pool.imap(block, jobs) for r in batch]
    write_rows(ORDERS_FILE, data)
    REPORT.write_text(json.dumps(summarize(data), indent=2, allow_nan=False) + "\n")
