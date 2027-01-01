"""Recompute trial costs and diagnostics from the bundled synthetic order logs."""

from math import isclose
from pathlib import Path
from statistics import fmean, stdev
import argparse
import json

from research.procurement_v38 import report
from research.release_v38 import load, evaluate


def check(condition, label):
    if not condition:
        raise ValueError(f"Trial mismatch in {label}")


def verify(folder):
    first = report(folder / "initial")
    check(first == load("procurement"), "initial")
    final = load("closing")
    check(evaluate(final, load("replication"), first) == load("release"), "release")
    summary = {}
    for market, expected in final["groups"].items():
        rows = []
        means = []
        for seed, block in zip(final["seeds"], final["by_seed"][market], strict=True):
            key = f"{market}-{seed}"
            data = json.loads((folder / "closing" / f"{key}.json").read_text())
            check([r["index"] for r in data] == list(range(final["n"])), key)
            for r in data:
                check(isclose(r["baseline"] - r["current"], r["net"], abs_tol=1e-9), key)
                check(isclose(r["prior"] - r["current"], r["previous_gain"], abs_tol=1e-9), key)
            means.append(fmean(r["net"] for r in data))
            check(isclose(means[-1], block[0], abs_tol=1e-9), key)
            check(isclose(100 * fmean(r["overrun"] - r["base_overrun"] for r in data), block[2], abs_tol=1e-9), key)
            rows.extend(data)
        mu = fmean(means)
        width = 2.200985 * stdev(means) / len(means) ** 0.5
        check([round(x, 5) for x in (mu, mu - width, mu + width)] == expected["net"], market)
        for field in ("baseline", "current", "cover", "original_cover", "overrun", "base_overrun", "extension_late"):
            check(isclose(fmean(r[field] for r in rows), expected[field], abs_tol=1e-9), market)
        check(sum(r["net"] > 0 for r in rows) == expected["wins"], market)
        check(sum(r["net"] < 0 for r in rows) == expected["losses"], market)
        tail = sorted(rows, key=lambda r: r["net"])[: len(rows) // 20]
        check(isclose(fmean(r["net"] for r in tail), expected["worst5"], abs_tol=1e-9), market)
        summary[market] = dict(
            pairs=len(rows),
            worst_five_percent=len(tail),
            cover_in_tail=sum(r["cover"] for r in tail),
            new_cover_in_tail=sum(r["cover"] and not r["original_cover"] for r in tail),
            max_extra_cost=round(-tail[0]["net"], 2),
        )
    return dict(initial_pairs=sum(g["n"] for g in first["groups"].values()), closing=summary)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("trials", type=Path)
    print(json.dumps(verify(parser.parse_args().trials), indent=2))
