"""Build the standalone v3.4 comparison from recorded experiments, without network calls."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REPORTS = (
    "standard",
    "ablation",
    "indifferent",
    "half",
    "expensive",
    "tight",
    "follow_standard",
    "follow_half",
    "follow_indifferent",
    "costs",
    "latency",
    "replay",
)


def render() -> str:
    data = {name: json.loads((ROOT / f"results/core_v34_{name}.json").read_text()) for name in REPORTS}
    for report in data.values():
        if report["simulation"] is not True:
            raise ValueError("Only public simulation output may enter this report")
        for policy in report.get("policies", {}).values():
            if sum(policy["wins_ties_losses"]) != report["cases"]:
                raise ValueError("Incomplete study")
    for case in data["replay"]["games"]:
        for row in (case["price"], case["exchange"], case["slack"], *case["alternatives"].values()):
            if round(100 * row["economic"]) != row["cash"] + row["funding"] + row["delay"]:
                raise ValueError("Order totals disagree")
    template = (ROOT / "docs/exchange_template.html").read_text()
    return template.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("<", r"\u003c"))


if __name__ == "__main__":
    sys.stdout.write(render())
