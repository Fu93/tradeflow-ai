"""Post-hoc sensitivity only. Do not change offers or add actual exit charges to procurement spend."""

import csv
import gzip
import json
from statistics import fmean

from research.payoff_study import PANELS, CASES, interval, EXIT_USD


def sensitivity():
    results = {}
    with gzip.open("results/payoff.csv.gz", "rt") as f:
        reader = csv.DictReader(f)
        for start in PANELS:
            for mode in CASES:
                groups = [[next(reader) for _ in range(128)] for _ in range(16)]
                if any((r["mode"], int(r["seed"])) != (mode, start + j) for j, g in enumerate(groups) for r in g):
                    raise ValueError("Unpaired risk results")
                report = {}
                for a in ("rc2", "ev", "joint", "trust"):

                    def diff(r, k, arm=a):
                        return int(r[arm + "_" + k]) - int(r["payoff_" + k])

                    cash = [fmean(diff(r, "cents") / 100 for r in g) for g in groups]
                    exits = [fmean(diff(r, "walks") for r in g) for g in groups]
                    report[a] = dict(
                        penalty=EXIT_USD,
                        adjusted=interval([x + EXIT_USD * y for x, y in zip(cash, exits, strict=True)]),
                        extra_exits_per_order=-fmean(exits),
                        extra_cover_rate=-fmean(diff(r, "cover") for g in groups for r in g),
                        extra_late_rate=-fmean(diff(r, "late") for g in groups for r in g),
                    )
                results[f"{start}-{mode}"] = report
        if next(reader, None) is not None:
            raise ValueError("Unexpected rows")
    return results


if __name__ == "__main__":
    print(json.dumps(sensitivity(), indent=2))
