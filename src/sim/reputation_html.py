"""Offline v3.7 interactive history and performance audit."""

import json

from src.sim.intel_report import ROOT


def render():
    data = [json.loads((ROOT / f"core_v37{part}.json").read_text()) for part in ("", "_channel", "_replay")]
    payload = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    return (ROOT.parent / "docs/reputation_template.html").read_text().replace("__DATA__", payload)


if __name__ == "__main__":
    print(render())
