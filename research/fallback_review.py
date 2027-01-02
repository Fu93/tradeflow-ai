"""Independent panels for the one-sided-read grouping question. Research only."""

from __future__ import annotations

from collections import defaultdict
import csv
from functools import lru_cache
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from statistics import fmean

from research.calibration_data import collect
from research.calibration_diagnosis import load_pairs
from research.calibration_study import PRIMARY, RESULTS, ORDERS, STREAMS
from research.joint_study import interval
from research.payoff_study import EXIT_USD, SEATS, STATS, assignments, market, measure, opening
from research.train_calibration import SEEDS, fit_group
from src.config.heuristics import DRIFT_WINDOW
from src.engine.calibration import CalibratedAgent, CalibratedMenus, assess_cell, group, tables
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.position import conservative
from src.engine.reading import ReadingMenus
from src.engine.response_table import LIMITS
from src.sim.exchange import settle

PANELS = (10101, 10201)
CONTROLS = ("calibrated", "rc2", "ev")
STYLES = RESULTS / "review_styles.csv.gz"
TRIALS = RESULTS / "fallback_review.csv.gz"


def write_rows(path, rows):
    with gzip.GzipFile(path, "wb", mtime=0) as raw, TextIOWrapper(raw, newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def key(row):
    return row["mode"], int(row["seed"]), int(row["idx"]), int(row["clock"])


def recover(records):
    """Restore only the two public pricing sources missing from the compact archive."""
    lookup = {key(r): r for r in records if r["take"]}
    styles = []
    for saved in load_pairs():
        r = lookup.pop(key(saved))
        for side in ("safe", "read"):
            if any(r[side][k] != saved[side][k] for k in ("actual", "price", "bid", "invoice", "walks")):
                raise ValueError("Different archived proposal or outcome")
        if r["profile"] != saved["profile"] or r["saving"] != saved["saving"]:
            raise ValueError("Different archived switch")
        styles.append(
            {k: r[k] for k in ("mode", "seed", "idx", "clock")}
            | {side: r[side]["style"] if r[side]["bid"] else "-" for side in ("safe", "read")}
        )
    if lookup:
        raise ValueError("Extra switches")
    write_rows(STYLES, styles)


def regroup():
    original = defaultdict(list)
    separate = defaultdict(list)
    with gzip.open(STYLES, "rt") as f:
        for r, s in zip(load_pairs(), csv.DictReader(f), strict=True):
            if key(r) != key(s):
                raise ValueError("Mismatched public pricing sources")
            styles = {s["safe"], s["read"]}
            if "+".join(sorted(styles - {"-", "rc2"})) != r["profile"]:
                raise ValueError("Inconsistent pricing sources")
            name = group(r["clock"], r["safe"], r["read"], r["same"], r["profile"])
            if "/switch/" in name:
                original[name].append(r)
                separate[(name, "rc2" in styles)].append(r)
    if not all(fit_group(rows) == tables()[name] for name, rows in original.items()):
        raise ValueError("Original estimator does not reconcile")
    return {key: fit_group(rows) for key, rows in separate.items()}


@lru_cache(maxsize=1)
def cells():
    return regroup()


class Separated(CalibratedAgent):
    """Keep the full original decision unless it compares two bids across suppliers."""

    def rank(self, pos):
        ranked = super().rank(pos)
        r = self.last
        c = r.get("calibration")
        if not c or "/switch/" not in c["group"]:
            return ranked
        partial = any(r["estimates"][r[side]["seller"]]["profile"] == "rc2" for side in ("safe", "read"))
        cell = cells().get((c["group"], partial))
        check = assess_cell(cell, c["group"], c["reference"], c["fee"], "research-split")
        take = check["reason"] == "supported"
        r.update(calibration=check, partial=partial, take=take, reason="worth" if take else "stop")
        return self.read_rank if take else self.safe_rank


def block(job):
    mode, seed = job
    policies = {"rc2": Negotiator(ClosingMenus(), EXIT_USD), "ev": Negotiator(ReadingMenus(False), EXIT_USD)}
    history = {"calibrated": [], "split": []}
    rows = []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        row = dict(mode=mode, seed=seed, index=i)
        for name, cls in (("calibrated", CalibratedAgent), ("split", Separated)):
            prior = [(aliases.get(k), obs) for k, obs in history[name]]
            policies[name] = cls(CalibratedMenus(prior), EXIT_USD)
        for name, policy in policies.items():
            outcome = settle(case, policy, pos)
            if name in history:
                history[name].append(opening(pos, ids, outcome))
                del history[name][:-DRIFT_WINDOW]
            row.update({name + "_" + k: v for k, v in zip(STATS, measure(outcome), strict=True)})
        rows.append(row)
    return rows


def compare(rows):
    def pair(arm, fee):
        by = defaultdict(list)
        for r in rows:
            by[r["seed"]].append(
                (r[arm + "_cents"] - r["split_cents"]) / 100 + fee * (r[arm + "_walks"] - r["split_walks"])
            )
        if len(by) != STREAMS or len({len(x) for x in by.values()}) != 1:
            raise ValueError("Incomplete paired market")
        return interval([fmean(x) for x in by.values()])

    deltas = [r["calibrated_cents"] - r["split_cents"] for r in rows]
    return dict(
        n=len(rows),
        wins=sum(x > 0 for x in deltas),
        ties=deltas.count(0),
        losses=sum(x < 0 for x in deltas),
        exits={a: sum(r[a + "_walks"] for r in rows) for a in (*CONTROLS, "split")},
        savings={a: pair(a, 0) for a in CONTROLS},
        adjusted={a: pair(a, EXIT_USD) for a in CONTROLS},
    )


def jobs():
    return [(m, b + i) for b in PANELS for m in PRIMARY for i in range(STREAMS)]


def summarize(rows):
    expected = ((m, s, j) for m, s in jobs() for j in range(ORDERS))
    for r, x in zip(rows, expected, strict=True):
        if (r["mode"], r["seed"], r["index"]) != x:
            raise ValueError("Unexpected scenario key")
    panels = {}
    for b in PANELS:
        panel = [r for r in rows if b <= r["seed"] < b + STREAMS]
        panels[str(b)] = dict(
            primary=compare(panel), markets={m: compare([r for r in panel if r["mode"] == m]) for m in PRIMARY}
        )
    passes = [
        m
        for m in PRIMARY
        if all(p["markets"][m]["savings"][a]["ci"][0] > 0 for a in ("rc2", "ev") for p in panels.values())
    ]
    return dict(
        n=len(rows),
        panels=panels,
        passes=passes,
        stable=len(passes) == len(PRIMARY),
        improved=all(p["primary"]["savings"]["calibrated"]["ci"][0] > 0 for p in panels.values()),
    )


def load():
    with gzip.open(TRIALS, "rt") as f:
        return [{k: v if k == "mode" else int(v) for k, v in r.items()} for r in csv.DictReader(f)]


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--recover", action="store_true", help="Regenerate the public style labels before evaluation")
    if parser.parse_args().recover:
        recover(collect(SEEDS))
    cells()
    with get_context("fork").Pool(4) as pool:
        trials = []
        for batch in pool.imap(block, jobs()):
            trials.extend(batch)
            if len(trials) % 2048 == 0:
                print(len(trials), flush=True)
    report = summarize(trials)
    write_rows(TRIALS, trials)
    (RESULTS / "fallback_review.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")
