"""Report the added control separately from the primary market comparisons."""

import csv
import gzip
import json

from research.appetite_control import OUTPUT, WEIGHT
from research.appetite_report import check, compare, diagnostics
from research.appetite_study import MEASURES, PANELS, STREAMS, jobs, load
from research.downside_report import check as check_timing

REPORT = OUTPUT.with_name("appetite_fixed33.json")


def read_extra():
    with gzip.open(OUTPUT, "rt", newline="") as f:
        records = csv.DictReader(f)
        if records.fieldnames != ["mode", "seed", "index", *MEASURES]:
            raise ValueError("Mismatched control fields")
        for r in records:
            yield {k: v if k == "mode" else int(v) for k, v in r.items()}


def summarize(rows, extra):
    check(rows)
    merged = []
    for r, other in zip(rows, extra, strict=True):
        if any(other[k] != r[k] for k in ("mode", "seed", "index")):
            raise ValueError("Misaligned fixed-weight control")
        merged.append(dict(r, **{"fixed33_" + k: other[k] for k in MEASURES}))
    check_timing(merged, streams=jobs(), arms=("fixed33",))
    panels = {}
    for base in PANELS:
        batch = [r for r in merged if base <= r["seed"] < base + STREAMS]
        panels[str(base)] = dict(
            overall=compare(batch, arms=("fixed33", "appetite")),
            fewer_per_100_vs_fixed=diagnostics(batch, control="fixed33"),
        )
    return dict(exploratory=True, weight_bps=WEIGHT, panels=panels)


if __name__ == "__main__":
    REPORT.write_text(json.dumps(summarize(load(), read_extra()), indent=2, allow_nan=False) + "\n", encoding="utf-8")
