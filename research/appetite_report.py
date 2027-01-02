"""Compare real costs separately from buyer scores, paired within each stream."""

import json
from statistics import fmean

from research.appetite_study import ARMS, PANELS, PRIMARY, RESULTS, STREAMS, jobs, load, profile
from research.downside_report import TIMES, check as check_timing, compare as compare_costs
from research.joint_study import interval


REPORT = RESULTS / "appetite.json"
CUTS = {
    "critical": lambda r: r["critical"],
    "routine": lambda r: not r["critical"],
    "14": lambda r: r["target"] == 14,
    "28": lambda r: r["target"] == 28,
    "5000": lambda r: r["tolerance"] == 5000,
    "20000": lambda r: r["tolerance"] == 20000,
    "tight": lambda r: r["tight"],
    "late": lambda r: r["slack"] < 0,
    "slack": lambda r: r["slack"] >= 7,
    "none": lambda r: r["alternatives"] == 0,
    "some": lambda r: r["alternatives"] > 0,
}


def check(rows):
    check_timing(rows, streams=jobs(), arms=ARMS)
    for r in rows:
        critical, target, tolerance = profile(r["seed"], r["index"])
        if (r["critical"], r["target"], r["tolerance"]) != (critical, target, tolerance):
            raise ValueError("Buyer mandate differs from the independent shuffle")
        seller = r["seller"]
        gap = r["fallback"] - r["direct"]
        count = r["alternatives"]
        tight = int(seller != "-" and 0 <= r["slack"] < 7)
        if (
            seller not in ("A", "B", "C", "-")
            or (seller == "-") != (r["direct"] == r["emergency"])
            or not r["direct"] <= r["fallback"] <= r["emergency"]
            or not 0 <= count <= max(0, r["eligible"] - 1)
            or (count > 0 and gap > tolerance)
            or (seller == "-" and (count or r["slack"] or r["wait"]))
            or (seller != "-" and not r["eligible"])
            or r["tight"] != tight
            or (seller != "-" and r["wait"] != 600 * int(r["setting"] in ("mixed", "delayed")))
        ):
            raise ValueError("Impossible public stress case")
        x = gap * (1 + critical)
        denominator = x + tolerance * (1 + count) * (2 - tight)
        if r["weight"] != (20000 * x + denominator) // (2 * denominator):
            raise ValueError("Weight differs from public rule")
        for arm in ARMS:
            days = r[arm + "_late_days"]
            if (
                r[arm + "_first_bid"] != int(r[arm + "_bids"] > 0)
                or r[arm + "_late"] != int(days > 0)
                or not 0 <= days <= 35 - target
            ):
                raise ValueError("Invalid delivery or first decision")


def compare(rows, *, arms=ARMS):
    out = compare_costs(rows, arms=arms, subject="appetite")
    out["mean_bps"] = fmean(r["weight"] for r in rows)
    for a in arms:
        out["metrics"][a].update(
            above=sum(r[a + "_cents"] - r["direct"] > r["tolerance"] for r in rows),
            disrupted=sum(r[a + "_late"] or r[a + "_cover"] for r in rows),
            late_days=sum(r[a + "_late_days"] for r in rows),
            first_bid=sum(r[a + "_first_bid"] for r in rows),
        )
    return out


def diagnostics(batch, *, control="dynamic"):
    """Paired percentage point differences vs 25%, plus the first action changes."""

    def count(r, arm, metric):
        if metric == "above":
            return int(r[arm + "_cents"] - r["direct"] > r["tolerance"])
        if metric == "disrupted":
            return r[arm + "_late"] or r[arm + "_cover"]
        return r[arm + "_" + metric]

    groups = {}
    for r in batch:
        groups.setdefault(r["seed"], []).append(r)
    return {
        m: interval(
            [100 * fmean(count(r, control, m) - count(r, "appetite", m) for r in group) for group in groups.values()]
        )
        for m in ("late", "cover", "disrupted", "above", "first_bid")
    }


def summarize(rows):
    check(rows)
    panels = {}
    for base in PANELS:
        batch = [r for r in rows if base <= r["seed"] < base + STREAMS]
        panels[str(base)] = dict(
            overall=compare(batch),
            markets={m: compare([r for r in batch if r["mode"] == m]) for m in PRIMARY},
            settings={s: compare([r for r in batch if r["setting"] == s]) for s in TIMES},
            profiles={k: compare([r for r in batch if test(r)]) for k, test in CUTS.items()},
            fewer_per_100_vs_fixed=diagnostics(batch),
        )

    def wins(panel, m, a):
        return panel["markets"][m]["savings"][a]["ci"][0] > 0

    passes = {a: sum(wins(p, m, a) for p in panels.values() for m in PRIMARY) for a in ("rc2", "pure")}
    markets = [m for m in PRIMARY if all(wins(p, m, a) for p in panels.values() for a in passes)]
    return dict(
        panels=panels,
        orders=len(rows) // len(PRIMARY),
        scenarios=len(rows),
        actions=sum(r["appetite_bids"] for r in rows),
        passes=passes,
        stable_markets=markets,
        stable=len(markets) == len(PRIMARY),
    )


if __name__ == "__main__":
    REPORT.write_text(json.dumps(summarize(load()), indent=2, allow_nan=False) + "\n", encoding="utf-8")
