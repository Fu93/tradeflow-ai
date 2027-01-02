"""Exploratory replay after the primary experiment. Remove only the one-SE buffer."""

import csv
import gzip
from io import TextIOWrapper
import json
from multiprocessing import get_context
from statistics import fmean

from research.calibration_study import CASES, PANELS, STREAMS, ORDERS, RESULTS, load
from research.joint_study import interval
from research.payoff_study import EXIT_USD, SEATS, STATS, market, assignments, opening, measure
from src.config.heuristics import DRIFT_WINDOW
from src.engine.calibration import CalibratedAgent, CalibratedMenus
from src.engine.exchange import Book
from src.engine.position import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import settle


class PositiveOnly(CalibratedAgent):
    """Research control only. Take supported positive means even if within one SE of zero."""

    def rank(self, pos):
        decisions = super().rank(pos)
        if self.last.get("calibration", {}).get("reason") == "uncertain":
            self.last.update(take=True, reason="without_buffer")
            return self.read_rank
        return decisions


def block(job):
    mode, seed = job
    history, rows = [], []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        model = CalibratedMenus([(aliases.get(k), obs) for k, obs in history])
        result = settle(case, PositiveOnly(model, EXIT_USD), pos)
        history = (history + [opening(pos, ids, result)])[-DRIFT_WINDOW:]
        rows.append(dict(seed=seed, mode=mode, index=i, **dict(zip(STATS, measure(result), strict=True))))
    return rows


def compare(rows, original):
    grouped = {p: {m: [[] for i in range(STREAMS)] for m in CASES} for p in PANELS}
    for new, old in zip(rows, original, strict=True):
        if any(new[k] != old[k] for k in ("seed", "mode", "index")):
            raise ValueError("Mismatched paired replay")
        p = next(p for p in PANELS if p <= old["seed"] < p + STREAMS)
        grouped[p][old["mode"]][old["seed"] - p].append(
            (
                (new["cents"] - old["calibrated_cents"]) / 100,
                new["walks"] - old["calibrated_walks"],
                new["cover"] - old["calibrated_cover"],
                new["late"] - old["calibrated_late"],
            )
        )

    def pair(blocks):
        if min(len(g) for g in blocks) == 0:
            raise ValueError("Empty paired block")
        return dict(
            saving_with_buffer=interval([fmean(x[0] for x in g) for g in blocks]),
            adjusted=interval([fmean(x[0] + EXIT_USD * x[1] for x in g) for g in blocks]),
            fewer_exits=sum(x[1] for g in blocks for x in g),
            fewer_cover=sum(x[2] for g in blocks for x in g),
            fewer_late=sum(x[3] for g in blocks for x in g),
        )

    return {
        str(p): dict(
            all=pair([[r for m in CASES for r in groups[m][i]] for i in range(STREAMS)]),
            markets={m: pair(g) for m, g in groups.items()},
        )
        for p, groups in grouped.items()
    }


if __name__ == "__main__":
    jobs = [(m, p + i) for p in PANELS for m in CASES for i in range(STREAMS)]
    with get_context("fork").Pool(4) as pool:
        rows = [r for g in pool.imap(block, jobs) for r in g]
    stats = compare(rows, load())
    with (
        gzip.GzipFile(RESULTS / "calibration_ablation.csv.gz", "wb", mtime=0) as raw,
        TextIOWrapper(raw, newline="") as f,
    ):
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (RESULTS / "calibration_ablation.json").write_text(json.dumps(stats, indent=2, allow_nan=False) + "\n")
    print([v["all"] for v in stats.values()])
