"""Publish the exact paired tables alongside an offline Traditional Chinese reader."""

import json
from pathlib import Path

from research.downside_report import REPORT

PAGE = Path(__file__).resolve().parents[1] / "docs/demo/downside_results.html"


def build():
    data = json.loads(REPORT.read_text(encoding="utf-8"))
    template = Path(__file__).with_suffix(".html").read_text(encoding="utf-8")
    encoded = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return template.replace("__REPORT__", encoded)


if __name__ == "__main__":
    PAGE.write_text(build(), encoding="utf-8")
