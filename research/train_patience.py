"""Opening-only competing explanation for the follow-up. No extra pricing model."""

from hashlib import sha256
import json
from research.train_drift import MODES, train
from src.engine.response_table import PATH


if __name__ == "__main__":
    data = {}
    for mode in MODES:
        _, _, rows = train(("patient", mode))
        data[mode] = [(k, v) for k, v in rows if k[0] == 0]
    raw = json.dumps(data, separators=(",", ":"), allow_nan=False).encode()
    PATH.with_name("core_patience.json").write_bytes(raw)
    print(sha256(raw).hexdigest())
