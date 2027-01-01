"""Fit conditional tactic frequencies on the prior trust experiment only."""

import csv
import gzip
from collections import Counter, defaultdict
from hashlib import sha256
import json
from multiprocessing import get_context
from pathlib import Path

from research.trust_study import SEATS, market
from src.config.heuristics import DRIFT_WINDOW
from src.engine.joint import PROFILES
from src.engine.payoff import cell
from src.engine.trust import TrustMenus


def tally(rows):
    counts = defaultdict(Counter)
    past = []
    for i, row in enumerate(rows):
        ids = row["ids"]
        mapping = dict(zip(ids, SEATS, strict=True))
        model = TrustMenus([(mapping.get(k), obs) for k, obs in past])
        keys = {s: cell(model, s) for s in SEATS}
        if any(keys.values()):
            case = market(row["mode"], int(row["seed"]), i, ids)
            for s, key in keys.items():
                if key:
                    counts[key][getattr(case.vendors[s], "tactic", "rc2")] += 1
        obs = None if row["trust_id"] == "-" else (row["trust_terms"], int(row["trust_gap"]), row["trust_event"])
        past = (past + [(row["trust_id"], obs)])[-DRIFT_WINDOW:]
    return dict(counts)


def fit():
    counts = defaultdict(Counter)
    with gzip.open("results/trust.csv.gz", "rt") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 45056
    with get_context("fork").Pool(4) as pool:
        for group in pool.imap(tally, (rows[i : i + 128] for i in range(0, len(rows), 128))):
            for k, v in group.items():
                counts[k].update(v)
    return {k: [v[name] for name in PROFILES] for k, v in sorted(counts.items())}


if __name__ == "__main__":
    raw = (json.dumps(fit(), indent=2) + "\n").encode()
    Path("models/core_payoff.json").write_bytes(raw)
    print(sha256(raw).hexdigest())
