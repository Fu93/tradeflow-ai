"""Render a fully offline replay. Only prior replies determine each order's score."""

import csv
import gzip
import json
from pathlib import Path

from research.drift_study import FOLLOW_PANELS
from src.engine.drift import Window


def build():
    data = {}
    for suffix in ("follow", "controls"):
        with gzip.open(f"results/drift_{suffix}.csv.gz", "rt") as f:
            for row in csv.DictReader(f):
                if int(row["seed"]) != FOLLOW_PANELS[0]:
                    continue
                mode = row["mode"]
                if int(row["index"]) == 0:
                    window = Window()
                    data[mode] = []
                info = window.explain()
                if row["selected"] != info["selected"] or row["reason"] != info["reason"]:
                    raise ValueError("Replay mismatch")
                obs = None if row["reply"] == "-" else (row["contract"], int(row["gap"]), row["reply"])
                data[mode].append(
                    dict(
                        choice=info["selected"],
                        why=info["reason"],
                        n=info["usable"],
                        scores=[round(x, 4) for x in (*info["scores"].values(), info["patient"])],
                        before=row["original_selected"],
                        obs=obs,
                        costs=[int(row[a + "_cents"]) for a in ("stream", "original", "rc2", "ev")],
                    )
                )
                window = window.after(obs)
    payload = json.dumps(data, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text().replace("/*data*/", payload)


if __name__ == "__main__":
    Path("docs/demo/drift.html").write_text(build())
