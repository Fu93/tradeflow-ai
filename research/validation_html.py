"""Generate an offline report from the three aggregate result files."""

import json
from pathlib import Path


def render():
    root = Path(__file__).resolve().parents[1]
    data = {
        key: json.loads((root / f"results/validation_v37_{key}.json").read_text())
        for key in ("field", "priorities", "streams")
    }
    template = (root / "docs/validation_v37_template.html").read_text()
    return template.replace("__DATA__", json.dumps(data, separators=(",", ":")).replace("<", r"\u003c"))


if __name__ == "__main__":
    print(render())
