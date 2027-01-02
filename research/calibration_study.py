"""Run paired, strictly chronological markets with independent histories per buyer."""

from __future__ import annotations

import csv
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import fmean

from research.joint_study import interval
from research.payoff_study import CASES, EXIT_USD, SEATS, STATS, assignments, market, measure, opening
from research.calibration_data import ORDERS
from src.config.heuristics import DRIFT_WINDOW
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.position import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

PANELS = (9101, 9201)
STREAMS = 16
PRIMARY = ("sell", "tighten", "split", "mixed", "single")
CONTROLS = ("rc2", "ev", "payoff")
ARMS = (*CONTROLS, "calibrated")
RESULTS = Path(__file__).resolve().parents[1] / "results"


def simulate(arm, case, pos, history, ids):
    if arm in ("rc2", "ev"):
        buyer = Negotiator(ClosingMenus() if arm == "rc2" else ReadingMenus(False), EXIT_USD)
        return settle(case, buyer, pos), {}
    aliases = dict(zip(ids, SEATS, strict=True))
    prior = [(aliases.get(k), obs) for k, obs in history]
    if arm == "payoff":
        agent = PayoffAgent(PayoffMenus(prior), EXIT_USD)
    elif arm == "calibrated":
        from src.engine.calibration import CalibratedAgent, CalibratedMenus

        agent = CalibratedAgent(CalibratedMenus(prior), EXIT_USD)
    else:
        raise ValueError(arm)
    path = []
    first = []

    def choose(state):
        proposal = agent(state)
        d = agent.last
        path.append(d["reason"])
        if arm == "calibrated" and d.get("calibration") and not first:
            first.append((state, d))
        return proposal

    result = settle(case, choose, pos)
    history.append(opening(pos, ids, result))
    del history[:-DRIFT_WINDOW]
    fields = dict(path="/".join(path))
    if arm == "calibrated":
        fields.update(diagnostic(case, first, agent.baseline))
    return result, fields


def stream(job):
    mode, seed, arms = job
    past = {a: [] for a in arms}
    rows = []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        row = dict(mode=mode, seed=seed, index=i)
        for arm in arms:
            outcome, extra = simulate(arm, case, pos, past[arm], ids)
            metrics = dict(zip(STATS, measure(outcome), strict=True))
            row.update({arm + "_" + k: v for k, v in (metrics | extra).items()})
        rows.append(row)
    return rows


def generate(arms):
    jobs = [(m, b + i, arms) for b in PANELS for m in CASES for i in range(STREAMS)]
    with get_context("fork").Pool(4) as pool:
        return [row for block in pool.imap(stream, jobs) for row in block]


def diagnostic(case, first, baseline):
    """A shadow replay at the first point where uncalibrated Payoff would switch."""
    from research.calibration_data import inspect
    from src.engine.exchange import Proposal
    from src.engine.market import Move

    values = dict(
        reason="-",
        cell="-",
        turn=-1,
        take=0,
        raw=None,
        forecast=None,
        loss=None,
        loss_probability=None,
        net=None,
        observed=None,
        exits=None,
        hit=None,
    )
    if first:
        state, r = first[0]

        def action(x):
            return Proposal(Move(x["seller"], x["price"], x["bid"]), tuple(x["terms"]))

        y = inspect(case, state, r, [action(r["safe"]), action(r["read"])], baseline)
        c = r["calibration"]
        values.update(
            reason=c["reason"],
            cell=c["group"],
            turn=state.board.clock,
            take=int(r["take"]),
            raw=r["value"]["expected_saving"],
            forecast=c.get("saving"),
            loss=c.get("loss"),
            loss_probability=c.get("loss_probability"),
            net=c.get("net"),
            observed=y["saving"],
            exits=y["extra_exits"],
            hit=int(y["hit"]),
        )
    return values
