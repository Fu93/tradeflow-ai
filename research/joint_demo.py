"""Replay the first held-out follow-up stream. Label the simulator only after each read."""

import csv
import gzip
import json
from pathlib import Path

from research.joint_study import NEW_PANELS, SEATS, condition
from src.engine.joint import JointMenus


def replay(suffix="_follow", seed=NEW_PANELS[0]):
    data = {}
    with gzip.open(f"results/joint{suffix}.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            if int(row["seed"]) != seed:
                continue
            mode, i, ids = row["mode"], int(row["index"]), row["ids"]
            if i == 0:
                data[mode] = []
                past = []
            aliases = dict(zip(ids, SEATS, strict=True))
            model = JointMenus([(aliases.get(k), obs) for k, obs in past], consensus=bool(suffix))
            readings = {key: model.assess(seat, None, ()) for key, seat in aliases.items()}
            if any(readings[key]["selected"] != row[seat] for key, seat in aliases.items()):
                raise ValueError("Unexpected seat assignment or model selection")
            # Only the presentation layer can see the simulated supplier's tactic.
            case = condition(mode, seed, i, ids)
            actual = {key: getattr(case.vendors[seat], "tactic", "rc2") for key, seat in aliases.items()}
            if row["event"] == "-":
                obs = None
            else:
                obs = (row["terms"], int(row["gap"]), row["event"])
            data[mode].append(
                dict(
                    actual=actual,
                    market=model.market,
                    old=row["old"],
                    n=model.n,
                    weights=[round(x, 4) for x in model.population],
                    ids=ids,
                    vendors={
                        k: dict(
                            pick=v["selected"],
                            n=v["matched"],
                            personal=round(v["weight"], 4),
                            weights=[round(x, 4) for x in v["combined"]],
                            conflict=v["conflict"],
                            shared=v["corroborated"],
                        )
                        for k, v in readings.items()
                    },
                    contact=row["contact"],
                    obs=obs,
                    cost=[int(row[a + "_cents"]) for a in ("joint", "rc2", "ev", "old")],
                )
            )
            past = (past + [(row["contact"], obs)])[-24:]
    return data


def build():
    payload = json.dumps(replay(), separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text().replace("/*data*/", payload)


if __name__ == "__main__":
    Path("docs/demo/joint.html").write_text(build())
