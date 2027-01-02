"""Reconcile all bids with their orders before comparing probability errors and costs."""

from collections import Counter, defaultdict
import json
from math import fsum, isfinite
from random import Random
from statistics import fmean

from research.acceptance_study import (
    ARMS,
    BIDS,
    COSTS,
    EXIT_USD,
    OBSERVED,
    ORDERS,
    PANELS,
    PRIMARY,
    RESULTS,
    STREAMS,
    jobs,
    load,
)
from research.joint_study import interval
from src.config.heuristics import ACCEPTANCE_MIN, V3_DEPTH
from src.engine.acceptance_rates import DIGEST

OUTPUT = RESULTS / "acceptance.json"
CANDIDATES = {"new": ("rc2", "pure", "ev", "previous", "cold"), "new_zero": ("rc2_zero", "pure", "rc2", "new")}


def key(row):
    return row["mode"], row["seed"], row["index"]


def check(rows, bids):
    expected = ((mode, seed, i) for mode, seed in jobs() for i in range(ORDERS))
    observed = {}
    for r, k in zip(rows, expected, strict=True):
        if key(r) != k:
            raise ValueError("Incomplete or reordered scenario")
        for arm in ARMS:
            if not (0 <= r[arm + "_walks"] <= r[arm + "_bids"] <= V3_DEPTH and r[arm + "_cents"] > 0):
                raise ValueError("Invalid purchase metrics")
        for arm in OBSERVED:
            observed[k, arm] = r
    clocks = defaultdict(list)
    for b in bids:
        group = key(b), b["arm"]
        if group not in observed or not all(0 <= b[k] <= 1 for k in ("raw", "calibrated", "ev")):
            raise ValueError("Unknown policy or probability")
        if b["outcome"] not in ("deal", "counter", "walk", "deadline") or b["deal"] != int(b["outcome"] == "deal"):
            raise ValueError("Response label mismatch")
        if b["kind"] not in ("opening", "repeat", "raise") or (b["turn"] == 0) != (b["kind"] == "opening"):
            raise ValueError("Invalid supplier bid group")
        if b["reason"] == "matched":
            if not isfinite(b["support"]) or b["support"] < ACCEPTANCE_MIN:
                raise ValueError("Insufficient simulation support")
        elif b["reason"] not in ("sparse", "certain", "refusal") or b["calibrated"] != b["raw"]:
            raise ValueError("Incorrect fallback")
        clocks[group].append(b)
    for group, r in observed.items():
        arm = group[1]
        events = clocks[group]
        if (
            len(events) != r[arm + "_bids"]
            or any(e["clock"] != i for i, e in enumerate(events))
            or sum(e["outcome"] == "walk" for e in events) != r[arm + "_walks"]
            or any(e["deal"] for e in events[:-1])
        ):
            raise ValueError("Missing, duplicate or inconsistent bid")


def reliability(rows, field):
    """Each forecast bin reports its own denominator. Include probability one in the top bin."""
    cells = defaultdict(list)
    for r in rows:
        cells[min(9, int(10 * r[field]))].append(r)

    def cell(group):
        return dict(n=len(group), forecast=fmean(x[field] for x in group), actual=fmean(x["deal"] for x in group))

    bins = [dict(decile=i, **cell(cells[i])) for i in sorted(cells)]
    avg = fmean(r[field] for r in rows)
    return dict(
        mean=avg,
        bias=avg - fmean(r["deal"] for r in rows),
        brier=fmean((r[field] - r["deal"]) ** 2 for r in rows),
        ece=fsum(c["n"] * abs(c["forecast"] - c["actual"]) for c in bins) / len(rows),
        bins=bins,
    )


def forecast_report(rows, base):
    scores = {k: reliability(rows, k) for k in ("raw", "calibrated", "ev")}
    groups = defaultdict(list)
    for r in rows:
        groups[r["seed"]].append((r["raw"] - r["deal"]) ** 2 - (r["calibrated"] - r["deal"]) ** 2)
    totals = [(len(groups[s]), fsum(groups[s])) for s in range(base, base + STREAMS)]
    rng = Random(8502)
    estimates = []
    for _ in range(4096):
        draw = rng.choices(totals, k=STREAMS)
        count = sum(n for n, _ in draw)
        if count:
            estimates.append(fsum(v for _, v in draw) / count)
    estimates.sort()
    reduction = scores["raw"]["brier"] - scores["calibrated"]["brier"]
    return dict(
        n=len(rows),
        deals=sum(r["deal"] for r in rows),
        actual=fmean(r["deal"] for r in rows),
        reasons=dict(Counter(r["reason"] for r in rows)),
        scores=scores,
        brier_reduction=reduction,
        ci=[estimates[int(len(estimates) * q)] for q in (0.025, 0.975)],
        draws=len(estimates),
    )


def compare(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["seed"]].append(r)
    if len(groups) != STREAMS or len({len(g) for g in groups.values()}) != 1:
        raise ValueError("Unbalanced panel")

    def pair(new, base):
        def savings(r):
            return (r[base + "_cents"] - r[new + "_cents"]) / 100

        def adjusted(r):
            return savings(r) + EXIT_USD * (r[base + "_walks"] - r[new + "_walks"])

        delta = [savings(r) for r in rows]
        return dict(
            cash=interval([fmean(map(savings, g)) for g in groups.values()]),
            adjusted=interval([fmean(map(adjusted, g)) for g in groups.values()]),
            wins=sum(x > 0 for x in delta),
            ties=delta.count(0),
            losses=sum(x < 0 for x in delta),
        )

    def metrics(a):
        extra = [(r[a + "_cents"] - r["rc2_cents"]) / 100 for r in rows if r[a + "_cents"] > r["rc2_cents"]]
        tail = (len(rows) + 19) // 20
        return dict(
            cost=fmean(r[a + "_cents"] for r in rows) / 100,
            **{k: sum(r[a + "_" + k] for r in rows) for k in ("walks", "late", "cover", "bids")},
            worse_vs_rc2=len(extra),
            loss_if_worse=fmean(extra) if extra else None,
            tail_five_vs_rc2=fsum(sorted(extra, reverse=True)[:tail]) / tail,
        )

    return dict(
        n=len(rows),
        stats={a: metrics(a) for a in ARMS},
        pairs={a: {b: pair(a, b) for b in bases} for a, bases in CANDIDATES.items()},
    )


def summary(rows, bids):
    check(rows, bids)
    panels = {}
    for start in PANELS:
        batch = [r for r in rows if start <= r["seed"] < start + STREAMS]
        events = [r for r in bids if start <= r["seed"] < start + STREAMS]
        panels[str(start)] = dict(
            primary=compare(batch),
            markets={m: compare([r for r in batch if r["mode"] == m]) for m in PRIMARY},
            probabilities={
                a: {
                    kind: forecast_report(
                        [b for b in events if b["arm"] == a and (kind == "all" or b["kind"] == kind)], start
                    )
                    for kind in ("all", "opening", "raise", "repeat")
                }
                for a in OBSERVED
            },
        )

    def passes(arm, baselines):
        return [
            m
            for m in PRIMARY
            if all(
                panel["markets"][m]["pairs"][arm][b]["cash"]["ci"][0] > 0
                for panel in panels.values()
                for b in baselines
            )
        ]

    main = passes("new", ("rc2", "pure"))
    return dict(
        model=DIGEST,
        orders=len(rows) // len(PRIMARY),
        scenarios=len(rows),
        bid_rows=len(bids),
        panels=panels,
        passes=main,
        stable=len(main) == len(PRIMARY),
        matched_charge=passes("new", ("rc2", "ev")),
        matched_zero=passes("new_zero", ("rc2_zero", "pure")),
        improved_raises=all(p["probabilities"]["rc2"]["raise"]["ci"][0] > 0 for p in panels.values()),
    )


if __name__ == "__main__":
    result = summary(load(COSTS), load(BIDS))
    OUTPUT.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
