"""Generate a data-only offline companion to the appetite experiment."""

import json
from pathlib import Path

from research.appetite_report import REPORT
from research.appetite_control_report import REPORT as EXPLORATORY

PAGE = Path(__file__).resolve().parents[1] / "docs/demo/appetite_results.html"


def build():
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    report["sensitivity"] = json.loads(EXPLORATORY.read_text(encoding="utf-8"))
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    payload = json.dumps(report, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return template.replace("__RESULTS__", payload)


if __name__ == "__main__":
    PAGE.write_bytes(build().encode("utf-8"))
