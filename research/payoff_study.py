"""Two new paired panels. Timing and profile labels never enter the buyer."""

import csv
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import fmean

from research.trust_study import CASES, SEATS, STATS, market, assignments, interval
from research.poker_study import EXIT_USD, measure
from src.config.heuristics import DRIFT_WINDOW
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator, Proposal
from src.engine.inquiry import conservative
from src.engine.joint import JointMenus, observe, load_joint
from src.engine.market import Move
from src.engine.payoff import PayoffAgent, PayoffMenus, frequencies
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.engine.trust import TrustMenus
from src.sim.exchange import settle

PANELS = (7101, 7201)
LEARN = {"payoff": PayoffMenus, "joint": JointMenus, "trust": TrustMenus}
ARMS = ("rc2", "ev", *LEARN)
FIELDS = (
    "probability",
    "right_gain",
    "wrong_loss",
    "wrong_downside",
    "opportunity",
    "downside",
    "expected_saving",
    "extra_charge",
    "net",
    "break_even",
    "worst_loss",
)


def intervention(case, pos, report, baseline):
    def forced(label):
        data = report[label]
        action = Proposal(Move(data["seller"], data["price"], data["bid"]), tuple(data["terms"]))

        def choose(state):
            return action if state is pos else baseline(state)

        return measure(settle(case, choose, pos))[0]

    called = {s: report["estimates"][s]["profile"] for s in report["scenarios"][0]["world"]}
    right = all(getattr(case.vendors[s], "tactic", "rc2") == name for s, name in called.items())
    return dict(hit=int(right), safe_trial=forced("safe"), read_trial=forced("read"))


def play(case, pos, agent, row):
    turns = []
    first = []

    def decide(state):
        action = agent(state)
        report = agent.last
        turns.append(report["reason"])
        if not first and report["value"]:
            first.append((state, report))
        return action

    result = settle(case, decide, pos)
    row.update(turns="/".join(turns), clock=-1, take=0, hit=-1, safe_trial=0, read_trial=0)
    row.update({k: None for k in FIELDS})
    if first:
        state, report = first[0]
        row.update(clock=state.board.clock, take=int(report["take"]))
        row.update({k: report["value"][k] for k in FIELDS})
        row.update(intervention(case, state, report, agent.baseline))
    return result


def opening(pos, ids, result):
    first = result.trace[0]
    p = first.action
    if p.move.bid:
        q = pos.board.check(p.move)
        obs = observe(q.local, p.move.price, p.bundle, first.outcome, first.reply)
        if obs:
            return ids[SEATS.index(q.seller)], obs
    return None, None


def stream(job):
    mode, seed = job
    past: dict[str, list] = {a: [] for a in LEARN}
    rows = []
    for i in range(128):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        row = dict(mode=mode, seed=seed, index=i, ids=ids)
        for arm in ARMS:
            if arm in LEARN:
                model = LEARN[arm]([(aliases.get(k), obs) for k, obs in past[arm]])
            else:
                model = ClosingMenus() if arm == "rc2" else ReadingMenus(False)
            if arm == "payoff":
                result = play(case, pos, PayoffAgent(model, EXIT_USD), row)
            else:
                result = settle(case, Negotiator(model, EXIT_USD), pos)
            for k, v in zip(STATS, measure(result), strict=True):
                row[arm + "_" + k] = v
            if arm in LEARN:
                key, obs = opening(pos, ids, result)
                row[arm + "_id"] = key or "-"
                row[arm + "_terms"], row[arm + "_gap"], row[arm + "_event"] = obs or ("-", 0, "-")
                past[arm] = (past[arm] + [(key, obs)])[-DRIFT_WINDOW:]
        rows.append(row)
    return rows


def trials(rows):
    if not rows:
        return {"n": 0}
    diff = [(int(r["safe_trial"]) - int(r["read_trial"])) / 100 for r in rows]
    return dict(
        n=len(rows),
        p=fmean(float(r["probability"]) for r in rows),
        hit=fmean(int(r["hit"]) for r in rows),
        pred=fmean(float(r["expected_saving"]) for r in rows) / 100,
        actual=fmean(diff),
        wins=sum(x > 0 for x in diff),
        losses=sum(x < 0 for x in diff),
        upside=sum(max(x, 0) for x in diff),
        downside=sum(max(-x, 0) for x in diff),
    )


def summarize(groups):
    assert len(groups) == 16 and all(len(g) == 128 for g in groups)
    rows = [r for g in groups for r in g]
    paired = [r for r in rows if int(r["clock"]) >= 0]

    def effect(g, always):
        return sum((int(r["safe_trial"]) - int(r["read_trial"])) * (int(r["take"]) - always) for r in g) / 100 / len(g)

    return dict(
        savings={
            a: interval([fmean((int(r[a + "_cents"]) - int(r["payoff_cents"])) / 100 for r in g) for g in groups])
            for a in ARMS
            if a != "payoff"
        },
        stats={
            a: dict(
                mean=fmean(int(r[a + "_cents"]) for r in rows) / 100,
                **{k: sum(int(r[a + "_" + k]) for r in rows) for k in STATS[1:]},
            )
            for a in ARMS
        },
        unsupported=sum("unsupported" in r["turns"] for r in rows),
        changed=sum("worth" in r["turns"] for r in rows),
        all=trials(paired),
        take=trials([r for r in paired if int(r["take"])]),
        skip=trials([r for r in paired if not int(r["take"])]),
        bins=[trials([r for r in paired if i <= float(r["probability"]) * 5 < i + 1]) for i in range(5)],
        versus_always=interval([effect(g, 1) for g in groups]),
        versus_never=interval([effect(g, 0) for g in groups]),
    )


def main():
    load_joint()
    frequencies()
    report = {}
    with (
        get_context("fork").Pool(4) as pool,
        gzip.GzipFile("results/payoff.csv.gz", "wb", mtime=0) as raw,
        TextIOWrapper(raw, newline="") as f,
    ):
        writer = None
        for start in PANELS:
            for mode in CASES:
                groups = pool.map(stream, [(mode, seed) for seed in range(start, start + 16)], chunksize=1)
                if writer is None:
                    writer = csv.DictWriter(f, fieldnames=list(groups[0][0]))
                    writer.writeheader()
                for g in groups:
                    writer.writerows(g)
                report[f"{start}-{mode}"] = r = summarize(groups)
                print(
                    start,
                    mode,
                    *[round(v["mean"], 2) for v in r["savings"].values()],
                    r["take"]["n"],
                    r["skip"]["n"],
                    r["unsupported"],
                    flush=True,
                )
    Path("results/payoff.json").write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
