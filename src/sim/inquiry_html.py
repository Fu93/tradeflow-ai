"""Self-contained interactive audit of the v3.6 runs."""

import json

from src.sim.intel_report import ROOT


def render():
    payload = [
        json.loads((ROOT / f"core_v36{suffix}.json").read_text()) for suffix in ("", "_streams", "_dual", "_replay")
    ]
    data = json.dumps(payload, separators=(",", ":")).replace("<", r"\u003c")
    return (ROOT.parent / "docs/inquiry_template.html").read_text().replace("__DATA__", data)


if __name__ == "__main__":
    print(render())
