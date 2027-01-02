"""Separate the immediate acceptance term from cost after a non-deal on the old audit."""

import gzip
import json
from math import isclose
from pathlib import Path
from statistics import fmean

from research.calibration_data import AUDIT
from src.engine.calibration import group

ROOT = Path(__file__).resolve().parents[1] / "results"
PAIRS = ROOT / "calibration_pairs.jsonl.gz"


def explain(rows):
    def average(fn):
        return fmean(map(fn, rows)) / 100

    def error(k):
        return average(lambda r: r["read"][k] - r["safe"][k])

    forecast = average(lambda r: r["expected_saving"])
    actual = average(lambda r: r["saving"])
    rate, after = error("rate_error"), error("continuation_error")
    if not isclose(rate + after, forecast - actual, abs_tol=1e-8):
        raise ValueError("Cost decomposition mismatch")
    return dict(
        n=len(rows),
        forecast=forecast,
        realized=actual,
        overestimate=forecast - actual,
        immediate_error=rate,
        continuation_error=after,
        gain=average(lambda r: max(0, r["saving"])),
        downside=average(lambda r: max(0, -r["saving"])),
        wins=sum(r["saving"] > 0 for r in rows),
        losses=sum(r["saving"] < 0 for r in rows),
    )


def diagnose(rows):
    chosen = [r for r in rows if r["seed"] in AUDIT and r["first"] and r["take"]]
    right = [r for r in chosen if r["hit"]]

    def split(key):
        groups = {}
        for r in right:
            groups.setdefault(key(r), []).append(r)
        return {k: explain(v) for k, v in groups.items()}

    return dict(
        chosen=explain(chosen),
        correct=explain(right),
        mistaken=explain([r for r in chosen if not r["hit"]]),
        correct_by_immediate_purchase=split(lambda r: str(r["safe"]["first"]) + str(r["read"]["first"])),
        correct_by_profile=split(lambda r: r["profile"]),
        correct_by_action=split(
            lambda r: group(r["clock"], r["safe"], r["read"], r["same"], r["profile"]).split("/")[1]
        ),
    )


def archive(rows):
    # Preserve the price and outcome data needed to refit, without duplicating entire model reports.
    with gzip.GzipFile(PAIRS, "wb", mtime=0) as out:
        for r in rows:
            if not r["take"]:
                continue
            data = {
                k: r[k]
                for k in (
                    "mode",
                    "seed",
                    "idx",
                    "clock",
                    "first",
                    "take",
                    "hit",
                    "profile",
                    "direct",
                    "same",
                    "saving",
                    "extra_exits",
                    "expected_saving",
                )
            }
            for k in ("safe", "read"):
                data[k] = {
                    j: r[k][j]
                    for j in (
                        "bid",
                        "price",
                        "invoice",
                        "deal",
                        "first",
                        "actual",
                        "walks",
                        "rate_error",
                        "continuation_error",
                    )
                }
                data[k]["expected"] = r[k + "_cost"]
            out.write((json.dumps(data, separators=(",", ":"), allow_nan=False) + "\n").encode())


def load_pairs():
    with gzip.open(PAIRS, "rt") as f:
        for line in f:
            yield json.loads(line)


def save(rows):
    archive(rows)
    (ROOT / "calibration_diagnosis.json").write_text(json.dumps(diagnose(rows), indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    print(json.dumps(diagnose(load_pairs()), indent=2, allow_nan=False))
