"""Build an offline interactive audit of the frozen v3.5 simulation."""

import json

from src.sim.intel_report import ROOT


def render():
    data = [json.loads((ROOT / f"core_v35{suffix}.json").read_text()) for suffix in ("", "_followup", "_replay")]
    payload = json.dumps(data, separators=(",", ":")).replace("<", r"\u003c")
    return (ROOT.parent / "docs/intel_template.html").read_text().replace("__STUDY__", payload)


if __name__ == "__main__":
    print(render())
