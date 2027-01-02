"""Build an offline buyer replay from the first held-out seed, including the matched shadow."""

import csv
import gzip
import json
from pathlib import Path
from research.trust_study import PANELS, SEATS, market
from src.engine.trust import TrustMenus


def compact(test):
    if not test:
        return None
    return dict(
        leader=test["leader"],
        reason=test["reason"],
        ratio=test["ratio"],
        ref=test["reference"],
        rows=[[r["index"], r["prediction"], r["reference"]] for r in test["scores"]],
    )


def replay():
    data = {}
    seed = PANELS[0]
    with gzip.open("results/trust.csv.gz", "rt") as f:
        for row in csv.DictReader(f):
            if int(row["seed"]) != seed:
                continue
            mode, i, ids = row["mode"], int(row["index"]), row["ids"]
            if not i:
                data[mode] = []
                past = []
            aliases = dict(zip(ids, SEATS, strict=True))
            model = TrustMenus([(aliases.get(k), obs) for k, obs in past])
            vendors = {}
            for key, seat in aliases.items():
                r = model.assess(seat, None, ())
                if any(
                    row[col + "_" + seat] != r[name]
                    for col, name in (("trust", "selected"), ("decision", "decision"), ("candidate", "candidate"))
                ):
                    raise ValueError("Saved route does not match public history")
                vendors[key] = dict(
                    pick=r["selected"],
                    why=r["decision"],
                    candidate=r["candidate"],
                    test=compact(model.individual_scores.get(seat)),
                )
            case = market(mode, seed, i, ids)
            actual = {k: getattr(case.vendors[s], "tactic", "rc2") for k, s in aliases.items()}
            obs = None if row["trust_id"] == "-" else (row["trust_terms"], int(row["trust_gap"]), row["trust_event"])
            data[mode].append(
                dict(
                    v=vendors,
                    market=compact(model.shared),
                    contact=row["trust_id"],
                    obs=obs,
                    actual=actual,
                    cost=[int(row[a + "_cents"]) for a in ("trust", "shadow", "rc2", "ev", "joint")],
                )
            )
            past = (past + [(row["trust_id"], obs)])[-24:]
    return data


def build():
    payload = json.dumps(replay(), separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    return Path(__file__).with_suffix(".html").read_text().replace("/*data*/", payload)


if __name__ == "__main__":
    Path("docs/demo/trust.html").write_text(build())
