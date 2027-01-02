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


def paired(rows):
    """Group complete seed histories including all reused market variants in a pooled comparison."""
    blocks = {}
    for r in rows:
        blocks.setdefault(r["seed"], []).append(r)
    if len(blocks) != STREAMS or len({len(v) for v in blocks.values()}) != 1:
        raise ValueError("Incomplete paired panel")

    def diff(r, arm, fee):
        return (r[arm + "_cents"] - r["calibrated_cents"]) / 100 + fee * (r[arm + "_walks"] - r["calibrated_walks"])

    def comparison(arm, fee):
        ds = [fmean(diff(r, arm, fee) for r in block) for block in blocks.values()]
        return interval(ds)

    def exposure(arm):
        losses = sorted(max(0, r[arm + "_cents"] - r["rc2_cents"]) / 100 for r in rows)
        return dict(mean_loss_vs_rc2=fmean(losses), worst_five_vs_rc2=fmean(losses[-((len(rows) + 19) // 20) :]))

    return dict(
        n=len(rows),
        savings={a: comparison(a, 0) for a in CONTROLS},
        adjusted={a: comparison(a, EXIT_USD) for a in CONTROLS},
        stats={
            a: dict(
                mean=fmean(r[a + "_cents"] for r in rows) / 100,
                **exposure(a),
                **{k: sum(r[a + "_" + k] for r in rows) for k in STATS[1:]},
            )
            for a in ARMS
        },
        changed=sum("worth" in r["calibrated_path"].split("/") for r in rows),
        stopped=sum("stop" in r["calibrated_path"].split("/") for r in rows),
    )


def checks(rows):
    from collections import Counter

    decisions = [
        {k.removeprefix("calibrated_"): v for k, v in r.items() if k.startswith("calibrated_")}
        for r in rows
        if r["calibrated_turn"] >= 0
    ]
    modeled = [d for d in decisions if d["forecast"] is not None]
    picked = [d for d in decisions if d["take"]]
    declined = [d for d in decisions if not d["take"]]

    def errors(group):
        def mean(k):
            return fmean(d[k] for d in group) / 100

        def mae(k):
            return fmean(abs(d[k] - d["observed"]) for d in group) / 100

        return dict(
            n=len(group),
            raw=mean("raw"),
            calibrated=mean("forecast"),
            realized=mean("observed"),
            raw_mae=mae("raw"),
            calibrated_mae=mae("forecast"),
            loss=mean("loss"),
            observed_loss=fmean(max(0, -d["observed"]) for d in group) / 100,
            loss_probability=fmean(d["loss_probability"] for d in group),
            lost=fmean(d["observed"] < 0 for d in group),
            wins=sum(d["observed"] > 0 for d in group),
            losses=sum(d["observed"] < 0 for d in group),
        )

    def benefit(d):
        return d["observed"] / 100

    def policy(rule):
        return fmean(benefit(d) if rule(d) else 0 for d in decisions)

    return dict(
        eligible=len(decisions),
        reasons=dict(Counter(d["reason"] for d in decisions)),
        supported=errors(modeled),
        taken=errors(picked),
        missed=sum(max(0, d["observed"]) for d in declined) / 100,
        avoided=sum(max(0, -d["observed"]) for d in declined) / 100,
        alternative_means=dict(
            always=policy(lambda d: True),
            positive=policy(lambda d: d["reason"] in ("supported", "uncertain")),
            calibrated=policy(lambda d: d["take"]),
            never=0,
        ),
    )


def summary(rows):
    from src.engine.calibration import DIGEST

    expected = ((base + i, m, j) for base in PANELS for m in CASES for i in range(STREAMS) for j in range(ORDERS))
    for r, key in zip(rows, expected, strict=True):
        if (r["seed"], r["mode"], r["index"]) != key:
            raise ValueError("Unexpected key or chronology")
    report = {}
    for base in PANELS:
        batch = [r for r in rows if base <= r["seed"] < base + STREAMS]
        report[str(base)] = dict(
            markets={m: paired([r for r in batch if r["mode"] == m]) for m in CASES},
            all=paired(batch),
            primary=paired([r for r in batch if r["mode"] in PRIMARY]),
            diagnostic=checks(batch),
        )

    def winners(field):
        return [
            m
            for m in CASES
            if all(x["markets"][m][field][a]["ci"][0] > 0 for x in report.values() for a in ("rc2", "ev"))
        ]

    return dict(
        digest=DIGEST,
        scenarios=len(rows),
        distinct=len(rows) // len(CASES),
        panels=report,
        passes=winners("savings"),
        adjusted_passes=winners("adjusted"),
        stable=set(PRIMARY) <= set(winners("savings")),
        diagnostic=checks(rows),
    )


def save(rows):
    report = summary(rows)
    with gzip.GzipFile(RESULTS / "calibration.csv.gz", "wb", mtime=0) as raw, TextIOWrapper(raw, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (RESULTS / "calibration.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


def load():
    with gzip.open(RESULTS / "calibration.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            yield {
                k: (v if k.endswith(("_reason", "_path", "_cell")) or k == "mode" else json.loads(v) if v else None)
                for k, v in row.items()
            }


if __name__ == "__main__":
    save(generate(ARMS))
