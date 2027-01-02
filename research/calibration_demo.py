"""Generate the portable buyer example with independently replayed fee scenarios."""

import json
from pathlib import Path

from research.calibration_example import example

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/demo/calibration.html"


def build():
    cases = {}
    for fee in (0, 20, 50, 75, 125, 175):
        d = example(fee)
        r = d["payoff"]
        cases[fee] = dict(
            safe=r["safe"],
            read=r["read"],
            reason=r["reason"],
            selected=d["suggestion"],
            check=r.get("calibration"),
            raw=r["value"]["expected_saving"] if r["value"] else None,
        )
    panels = json.loads((ROOT / "results/calibration.json").read_text())["panels"]
    markets = {}
    for p in panels.values():
        for key, m in (p["markets"] | {"all": p["all"], "primary": p["primary"]}).items():
            markets.setdefault(key, []).append(m["savings"])
    review = json.loads((ROOT / "results/continuation_review.json").read_text())["correct"]
    payload = json.dumps(
        dict(cases=cases, markets=markets, follow=review["following_bids"]["read"]),
        separators=(",", ":"),
        allow_nan=False,
    )
    return Path(__file__).with_suffix(".html").read_text().replace("__PAYLOAD__", payload.replace("<", "\\u003c"))


if __name__ == "__main__":
    PAGE.write_text(build())
