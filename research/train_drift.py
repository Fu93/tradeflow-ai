"""Generate four conditional response tables. No production histories or evaluation seeds."""

from hashlib import sha256
import json
from multiprocessing import get_context

from research.train_reading import fit
from src.engine.drift import ARTIFACT, opening_signal

MODES = ("price", "slack")
TACTICS = ("original", "hold", "clearance", "rounded")


def train(job):
    tactic, mode = job
    rows = fit(mode, seed=5900, size=60_000, tactic=tactic, opening_signal=opening_signal)
    # Only opening distributions are needed to compare with ordinary conditions.
    if tactic == "original":
        rows = [(k, v) for k, v in rows if k[0] == 0]
    return tactic, mode, rows


if __name__ == "__main__":
    data = {k: {} for k in TACTICS}
    with get_context("spawn").Pool(4) as pool:
        for k, m, rows in pool.map(train, [(k, m) for k in TACTICS for m in MODES]):
            data[k][m] = rows
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    ARTIFACT.write_bytes(raw)
    print(sha256(raw).hexdigest())
