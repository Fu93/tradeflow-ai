"""Paired procurement and fixed-bid calibration experiments with private chronological histories."""

from __future__ import annotations

import csv
import gzip
from multiprocessing import get_context

from research.calibration_study import ORDERS, PRIMARY, RESULTS, STREAMS
from research.fallback_review import write_rows
from research.payoff_study import EXIT_USD, SEATS, STATS, assignments, market, measure, opening
from src.config.heuristics import DRIFT_WINDOW
from src.engine.acceptance_rates import AcceptanceMenus
from src.engine.calibration import CalibratedAgent, CalibratedMenus
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.position import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

PANELS = (11101, 11201)
ARMS = ("rc2", "ev", "pure", "rc2_zero", "previous", "cold", "new", "new_zero")
OBSERVED = ("rc2", "new", "new_zero")
COSTS = RESULTS / "acceptance_orders.csv.gz"
BIDS = RESULTS / "acceptance_bids.csv.gz"


def jobs():
    return [(mode, base + i) for base in PANELS for mode in PRIMARY for i in range(STREAMS)]


def observation(pos, action, model, rc2, pooled):
    """Freeze the three forecasts before seeing the reply, including fallback cases."""
    q = pos.board.check(action.move)
    state = q.local
    price = action.move.price
    kind = "opening" if not state.turn else "repeat" if price == state.history[-1][0] else "raise"
    raw = rc2.forecast(state, price, action.bundle)
    source = model.for_seller(q.seller, state, action.bundle)
    check = source.calibrate(state, price, action.bundle, raw, explain=True)
    actual = source.forecast(state, price, action.bundle)
    if (actual[1], actual[2]) != (check["deal"], check["walk"]):
        raise ValueError("Ranked and explained forecasts differ")
    return dict(
        clock=pos.board.clock,
        seller=q.seller,
        turn=state.turn,
        kind=kind,
        ask=state.ask,
        price=price,
        delivery=int(bool(action.bundle)),
        raw=raw[1],
        ev=pooled.forecast(state, price, action.bundle)[1],
        calibrated=check["deal"],
        reason=check["reason"],
        support=check.get("support", 0),
    )


def monitored(case, pos, buyer, model, rc2, pooled):
    events = []

    def choose(state):
        proposal = buyer(state)
        if proposal.move.bid:
            events.append(observation(state, proposal, model, rc2, pooled))
        return proposal

    result = settle(case, choose, pos)
    for event, step in zip(events, (s for s in result.trace if s.action.move.bid), strict=True):
        event.update(outcome=step.outcome, deal=int(step.outcome == "deal"))
    return result, events


def block(job):
    mode, seed = job
    histories = {arm: [] for arm in (*OBSERVED, "previous")}
    rows, events = [], []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        priors = {arm: [(aliases.get(k), obs) for k, obs in history] for arm, history in histories.items()}
        models = {a: AcceptanceMenus(priors[a]) for a in OBSERVED}
        rc2, ev = ClosingMenus(), ReadingMenus(False)
        buyers = {
            "rc2": Negotiator(rc2, EXIT_USD),
            "ev": Negotiator(ev, EXIT_USD),
            "pure": Negotiator(ev, 0),
            "rc2_zero": Negotiator(rc2, 0),
            "previous": CalibratedAgent(CalibratedMenus(priors["previous"]), EXIT_USD),
            "cold": Negotiator(AcceptanceMenus([]), EXIT_USD),
            "new": Negotiator(models["new"], EXIT_USD),
            "new_zero": Negotiator(models["new_zero"], 0),
        }
        key = dict(mode=mode, seed=seed, index=i)
        row = key.copy()
        for arm in ARMS:
            if arm in OBSERVED:
                result, bids = monitored(case, pos, buyers[arm], models[arm], rc2, ev)
                events.extend(dict(**key, arm=arm, **bid) for bid in bids)
            else:
                result = settle(case, buyers[arm], pos)
            if arm in histories:
                history = histories[arm]
                history.append(opening(pos, ids, result))
                del history[:-DRIFT_WINDOW]
            row.update({arm + "_" + k: v for k, v in zip(STATS, measure(result), strict=True)})
        rows.append(row)
    return rows, events


def load(path):
    text_fields = {"mode", "kind", "seller", "arm", "reason", "outcome"}
    floats = {"raw", "ev", "calibrated", "support"}
    with gzip.open(path, "rt") as f:
        return [
            {k: v if k in text_fields else float(v) if k in floats else int(v) for k, v in r.items()}
            for r in csv.DictReader(f)
        ]


def run():
    rows, events = [], []
    with get_context("fork").Pool(4) as pool:
        for batch, bids in pool.imap(block, jobs()):
            rows.extend(batch)
            events.extend(bids)
            if len(rows) % 2048 == 0:
                print(len(rows), flush=True)
    write_rows(COSTS, rows)
    write_rows(BIDS, events)


if __name__ == "__main__":
    run()
