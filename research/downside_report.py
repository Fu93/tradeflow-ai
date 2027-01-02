"""Compare invoice savings and downside separately, resampling neither actions nor markets."""

from collections import defaultdict
import json
from math import fsum
from statistics import fmean

from research.downside_study import ARMS, FIELDS, ORDERS, PANELS, PRIMARY, RESULTS, STREAMS, TIMES, jobs, load, timeline
from research.joint_study import interval

REPORT = RESULTS / "downside.json"
COVERS = (110000, 120000)


def check(rows, *, streams=None, arms=ARMS):
    slots = ((mode, seed, i) for mode, seed in (jobs() if streams is None else streams) for i in range(ORDERS))
    for row, key in zip(rows, slots, strict=True):
        if (row["mode"], row["seed"], row["index"]) != key:
            raise ValueError("Missing or out-of-order scenario")
        setting, price = timeline(*key[1:])
        if (row["setting"], row["emergency"]) != (setting, price * 100):
            raise ValueError("Different public timing or replacement price")
        if not (0 <= row["eligible"] <= 3 and 0 < row["direct"] <= row["emergency"]):
            raise ValueError("Invalid immediate purchase")
        for arm in arms:
            r = {k: row[f"{arm}_{k}"] for k in FIELDS}
            replies = r["instant"] + r["delayed"]
            if (
                any(v < 0 for v in r.values())
                or r["cents"] == 0
                or r["cover"] > 1
                or r["late"] > 1
                or r["cover"]
                and (r["cents"] != row["emergency"] or r["late"])
                or not replies <= r["bids"] <= min(replies + 1, 3)
                or r["walks"] + r["refused"] > replies
                or r["expired"] > replies
                or r["retained"] > r["refused"]
                or r["rivals_expired"] > row["eligible"]
                or (not r["bids"] and r["cents"] != row["direct"])
                or (not row["eligible"] and r["bids"])
            ):
                raise ValueError("Inconsistent order or bid counts")
            if (
                setting in ("held", "unknown")
                and (r["delayed"] or r["expired"] or r["rivals_expired"])
                # The first counter replaces the old quote and cancels its hold.
                or setting == "held"
                and r["refused"] - r["retained"] > replies - r["walks"] - r["refused"]
                or setting == "unknown"
                and r["retained"]
                or setting == "delayed"
                and r["instant"]
            ):
                raise ValueError("Impossible timing or retention")


def tail_mean(losses):
    """Exactly the worst 5% of the empirical mass, including fractional boundary weight."""
    ordered = sorted(losses, reverse=True)
    full, fraction = divmod(len(losses), 20)
    return (20 * fsum(ordered[:full]) + fraction * ordered[full]) / len(ordered)


def compare(rows, *, arms=ARMS, subject="dynamic"):
    groups = defaultdict(list)
    for row in rows:
        groups[row["seed"]].append(row)
    if len(groups) != STREAMS:
        raise ValueError("Missing paired stream")

    def excess(r, arm):
        return max(0, r[arm + "_cents"] - r["direct"])

    def metrics(arm):
        losses = [excess(r, arm) for r in rows]
        return dict(
            cost=fmean(r[arm + "_cents"] for r in rows) / 100,
            probability=fmean(v > 0 for v in losses),
            loss=fmean(losses) / 100,
            tail=tail_mean(losses) / 100,
            **{k: sum(r[arm + "_" + k] for r in rows) for k in FIELDS if k != "cents"},
        )

    def pairs(outcome):
        return {
            arm: interval(
                [fmean(outcome(r, arm) - outcome(r, subject) for r in group) / 100 for group in groups.values()]
            )
            for arm in arms
            if arm != subject
        }

    return dict(
        n=len(rows),
        direct=fmean(r["direct"] for r in rows) / 100,
        metrics={a: metrics(a) for a in arms},
        savings=pairs(lambda r, a: r[a + "_cents"]),
        less_loss=pairs(excess),
    )


def summarize(rows):
    check(rows)
    panels = {}
    for base in PANELS:
        batch = [r for r in rows if base <= r["seed"] < base + STREAMS]
        panels[str(base)] = dict(
            overall=compare(batch),
            markets={m: compare([r for r in batch if r["mode"] == m]) for m in PRIMARY},
            settings={s: compare([r for r in batch if r["setting"] == s]) for s in TIMES},
            covers={str(c): compare([r for r in batch if r["emergency"] == c]) for c in COVERS},
        )

    def clears(p, m, arm):
        return p["markets"][m]["savings"][arm]["ci"][0] > 0

    checks = {a: sum(clears(p, m, a) for p in panels.values() for m in PRIMARY) for a in ("rc2", "pure")}
    stable_markets = [m for m in PRIMARY if all(clears(p, m, a) for p in panels.values() for a in checks)]
    return dict(
        panels=panels,
        orders=len(rows) // len(PRIMARY),
        scenarios=len(rows),
        actions=sum(r["dynamic_bids"] for r in rows),
        passes=checks,
        stable_markets=stable_markets,
        stable=len(stable_markets) == len(PRIMARY),
        lower_downside_vs_zero=all(p["overall"]["less_loss"]["zero"]["ci"][0] > 0 for p in panels.values()),
    )


if __name__ == "__main__":
    REPORT.write_text(json.dumps(summarize(load()), indent=2, allow_nan=False) + "\n")
