"""Post-hoc coverage and precision. Hidden tactics are read only after the simulated trials."""

import csv
import gzip
import json
from collections import Counter

from research.trust_study import CASES, SEATS, market


def count():
    report = {mode: Counter() for mode in CASES}
    with gzip.open("results/trust.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            i = int(row["index"])
            if not 24 <= i < 104:
                continue
            mode = row["mode"]
            case = market(mode, int(row["seed"]), i, row["ids"])
            c = report[mode]
            for seat in SEATS:
                actual = getattr(case.vendors[seat], "tactic", "rc2")
                c["seats"] += 1
                for a in ("trust", "joint", "candidate"):
                    name = row[a + "_" + seat]
                    if name != "rc2":
                        c[a] += 1
                        c[a + "_correct"] += int(name == actual)
                if row["decision_" + seat] in ("supplier", "both"):
                    c["picks_" + row["trust_" + seat]] += 1
                    c["individual"] += 1
                    c["individual_correct"] += int(row["trust_" + seat] == actual)
    return report


if __name__ == "__main__":
    print(json.dumps(count(), indent=2))
