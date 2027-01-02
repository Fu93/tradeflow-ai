"""Offline cross-check, Python 3.12. Run python -S research/appetite_verify.py from the repository root.

No imports from TradeFlow or its fitted models. First reproduce public order details
and the opening risk assessment. Separately reconstruct supplier draws and check
that at least one legal path could have generated each recorded payment and its
event counts. A matching path cannot prove which of several possible bids was
chosen, verify a private decision trace, or establish real procurement outcomes.
"""

import csv
import gzip
import hashlib
import itertools
import json
import math
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from random import Random
from statistics import mean, stdev
from typing import NamedTuple

DATA = Path.cwd() / "results"
CSV = DATA / "appetite_orders.csv.gz"
REPORT = DATA / "appetite.json"
ARMS = ("rc2", "pure", "dynamic", "appetite")
PANELS = (12101, 12201)
MARKETS = ("sell", "tighten", "split", "mixed", "single")
TIMES = ("held", "unknown", "delayed", "mixed")
BASE_FIELDS = (
    "mode",
    "seed",
    "index",
    "setting",
    "emergency",
    "direct",
    "eligible",
    "critical",
    "target",
    "tolerance",
    "seller",
    "wait",
    "fallback",
    "alternatives",
    "tight",
    "slack",
    "weight",
)
METRICS = (
    "cents",
    "walks",
    "cover",
    "late",
    "bids",
    "refused",
    "retained",
    "expired",
    "rivals_expired",
    "instant",
    "delayed",
    "late_days",
    "first_bid",
)
FIELDS = set(BASE_FIELDS) | {f"{arm}_{m}" for arm in ARMS for m in METRICS}
SEEDS = tuple(i for p in PANELS for i in range(p, p + 16))
T95_DF15 = 2.131449545559323


def require(ok, *context):
    if not ok:
        raise ValueError(context)


class Offer(NamedTuple):
    units: int
    freight: int
    lead: int
    payment: int
    opening: int
    ttl: int

    def invoice(self, price, extension, target):
        goods = self.units * price
        lead = self.lead + extension
        funding = math.ceil(goods * 12 * max(0, lead - self.payment) / 36500)
        days = max(0, lead - target)
        return goods + self.freight + 350 * days + funding, days


@lru_cache(maxsize=4096)
def public(seed, index):
    """Draw mandate, timing, prices, terms and eligibility, independent of supplier behavior."""
    profiles = list(itertools.product((0, 1), (14, 28), (5000, 20000)))
    critical, target, tolerance = Random(f"mandate/{seed}/{index // 8}").sample(profiles, 8)[index % 8]
    setting = Random(f"reply/{seed}/{index // 4}").sample(TIMES, 4)[index % 4]
    emergency = Random(f"backup/{seed}/{index}").choice((110000, 120000))
    terms = Random(f"packages/{seed * 1000000 + index}")
    offers = Random(f"market/{seed}/{index}")
    eligible = {}
    totals = {"-": emergency}
    for seller in "ABC":
        q = Offer(
            max(100, terms.choice((80, 100, 100, 110, 130))),
            terms.randint(0, 6500),
            terms.randint(10, 38),
            terms.choice((0, 15, 30, 60)),
            offers.randrange(910, 1100, 10),
            offers.randint(1, 3) * 300,
        )
        if q.units <= 120 and q.lead <= 35 and q.units * q.opening + q.freight <= 132000:
            eligible[seller] = q
            totals[seller] = q.invoice(q.opening, 0, target)[0]
    # Backup wins a tie, then the first listed supplier.
    seller = min(totals, key=totals.get)
    direct = totals[seller]
    slack = target - eligible[seller].lead if seller != "-" else 0
    tight = int(seller != "-" and 0 <= slack < 7)
    wait = 600 if seller != "-" and setting in ("delayed", "mixed") else 0
    backups = [s for s in eligible if seller != "-" and s != seller and eligible[s].ttl > wait]
    fallback = min([emergency, *(totals[s] for s in backups)])
    alternatives = sum(
        eligible[s].lead <= target and totals[s] <= emergency and totals[s] - direct <= tolerance for s in backups
    )
    # Exact odds then decimal half-up to cross-check the integer implementation.
    odds = Fraction(fallback - direct, tolerance) * (1 + critical) / (1 + alternatives) / (2 - tight)
    ratio = 10000 * odds / (1 + odds)
    weight = int((Decimal(ratio.numerator) / ratio.denominator).to_integral_value(rounding=ROUND_HALF_UP))
    return {
        "setting": setting,
        "emergency": emergency,
        "direct": direct,
        "eligible": len(eligible),
        "critical": critical,
        "target": target,
        "tolerance": tolerance,
        "seller": seller,
        "wait": wait,
        "fallback": fallback,
        "alternatives": alternatives,
        "tight": tight,
        "slack": slack,
        "weight": weight,
    }, eligible


def check_public(row):
    expected, _ = public(row["seed"], row["index"])
    for key, value in expected.items():
        require(row[key] == value, "public fact", row["seed"], row["index"], key, value, row[key])


@lru_cache(maxsize=4096)
def draws(seed, index):
    """Regenerate private supplier parameters for outcome checks only."""
    facts, offers = public(seed, index)
    values = {}
    for j, seller in enumerate("ABC"):
        if seller not in offers:
            continue
        q = offers[seller]
        rng = Random(f"arena-v3/{seed}/{3 * index + j}")
        lo, hi, patience, hold, flex = rng.choice(
            (
                (0.66, 0.83, 0.9, 0.08, 0.62),
                (0.75, 0.92, 0.7, 0.22, 0.38),
                (0.88, 0.99, 0.3, 0.28, 0.16),
                (0.7, 0.91, 0.55, 0.88, 0.24),
            )
        )
        # Advance through three independent terms that the simulated quote replaces.
        rival = rng.randint(890, 1080)
        rng.randint(max(1050, rival), 1200)
        rng.randint(1, 4)
        state = []
        for turn in range(3):
            prefix = f"timing/{128 * seed + index}/{seller}/{turn}/"
            slow = facts["setting"] == "delayed" or (
                facts["setting"] == "mixed" and Random(prefix + "late").randrange(10000) < 4000
            )
            reject = turn == 2 or Random(prefix + "refusal").randrange(10000) < 2000
            state.append((rng.random(), rng.random(), rng.random(), 600 * slow, reject))
        floor = round(q.opening * round(1000 * rng.uniform(lo, hi)) / 1000)
        benefit = Random(f"benefit/{seed}/{3 * index + j}")
        benefit.randrange(6)
        benefit.randrange(6)
        credit = round(benefit.choice((0, 0, 120, 300, 550, 750)) * q.opening / 10000)
        values[seller] = (floor, patience, hold, flex, credit, state)
    return values


@lru_cache(maxsize=16384)
def tactics(mode, seed, index):
    if not 24 <= index < 104:
        return ("ordinary",) * 3
    if mode in ("sell", "split", "tighten"):
        early, late = {
            "sell": ("hold", "clearance"),
            "split": ("rounded", "hold"),
            "tighten": ("clearance", "hold"),
        }[mode]
        return (early if index < 64 else late,) * 3
    pool = Random(f"types/{seed}")
    labels = pool.sample("xyz", 3)
    if mode == "mixed":
        styles = ("hold", "patient", pool.choice(("hold", "patient")))
    else:
        styles = ("hold" if index < 64 else "clearance", "patient", "rounded")
    return tuple(styles[labels.index(s)] for s in Random(f"seats/{seed}/{index}").sample("xyz", 3))


class Quote(NamedTuple):
    name: str
    price: int
    turn: int = 0
    prior: int = 0
    declined: bool = False
    extension: int = 0
    protected: bool = False


def outcomes(q, offer, spec, tactic, target):
    """Generate feasible bid outcomes, ignoring how a buyer ranks those bids."""
    floor, patience, hold, flex, credit, state = spec
    yes, out, cut, wait, refuse = state[q.turn]
    if tactic == "hold":
        hold, flex = 0.92, 0.10
    elif tactic == "clearance":
        hold, flex = 0, 0.80
    elif tactic == "patient":
        patience, flex = 0.95, 0.18
    threshold = hold * (2 - q.turn) / (3 - q.turn)
    prices = {q.price * p // 100 for p in (75, 80, 85, 90, 95, 98)}
    if q.prior and not q.declined:
        prices.add(q.prior)
    extensions = (0, 7) if not q.turn and offer.lead + 7 <= target else (q.extension,)
    for days in extensions:
        minimum = floor - (credit if days else 0)
        for price in prices:
            if price < q.prior + q.declined or price >= q.price:
                continue
            if price >= minimum and yes >= threshold:
                yield "deal", 0, offer.invoice(price, days, target)
            elif out < (1 - price / q.price + max(0, minimum - price) / q.price) * (1 - patience) * 2:
                yield "walk", wait, None
            elif refuse:
                kept = Quote(q.name, q.price, q.turn + 1, price, True, q.extension, True) if q.protected else None
                yield "refused", wait, kept
            else:
                ask = max(price + 1, minimum, q.price - round((q.price - minimum) * flex * (0.5 + cut)))
                if tactic == "rounded":
                    ask = min(q.price, max(minimum, price + 1, (q.price + price + 1) // 2 + round(4 * cut) - 2))
                yield "counter", wait, Quote(q.name, ask, q.turn + 1, price, False, days, False)


@lru_cache(maxsize=65000)
def compatible(seed, index, styles, values):
    facts, offers = public(seed, index)
    (
        cash,
        walks,
        cover,
        late,
        bids,
        refused,
        retained,
        expired,
        rivals_expired,
        instant,
        delayed,
        days,
        first_bid,
    ) = values
    deal = bids - instant - delayed
    if (
        min(values) < 0
        or not cash
        or bids > 3
        or walks > len(offers)
        or deal not in (0, 1)
        or cover not in (0, 1)
        or late != int(days > 0)
        or first_bid != int(bids > 0)
        or walks + refused > instant + delayed
        or retained > refused
        or (cover and (deal or late or cash != facts["emergency"]))
        or (not bids and (cash != facts["direct"] or cover != (facts["seller"] == "-")))
    ):
        return False
    target = facts["target"]
    original = tuple(Quote(k, q.opening, protected=facts["setting"] != "unknown") for k, q in offers.items())
    options = {}

    def witness(active, now, w, f, held, gone, others, fast, slow):
        if min(w, f, held, gone, others, fast, slow) < 0 or w + f > fast + slow or held > f:
            return False
        last = fast + slow == 0
        if last:
            if any((w, f, held, gone, others)):
                return False
            if not deal:
                # On the final non-bid purchase, break ties in favor of emergency cover.
                choices = [(facts["emergency"], 0, 1)]
                choices.extend((*offers[q.name].invoice(q.price, q.extension, target), 0) for q in active)
                return (cash, days, cover) == min(choices, key=lambda entry: entry[0])

        for q in active:
            if q not in options:
                options[q] = tuple(
                    dict.fromkeys(
                        outcomes(
                            q,
                            offers[q.name],
                            draws(seed, index)[q.name],
                            styles["ABC".index(q.name)],
                            target,
                        )
                    )
                )
            seen = set()
            for event, lag, follow in options[q]:
                if last:
                    if event == "deal" and follow == (cash, days):
                        return True
                    continue
                if event == "deal" or (lag and not slow) or (not lag and not fast):
                    continue
                if (event == "walk" and not w) or (event == "refused" and not f):
                    continue
                at = now + lag
                lapsed = at >= offers[q.name].ttl
                kept = not lapsed and event == "refused" and follow is not None
                if lapsed:
                    follow = None
                key = (event, follow)
                if key in seen:
                    continue
                seen.add(key)
                live = tuple(
                    follow if r == q else r
                    for r in active
                    if at < offers[r.name].ttl and (r != q or follow is not None)
                )
                rival_count = len(active) - 1 + int(follow is not None) - len(live)
                if witness(
                    live,
                    at,
                    w - (event == "walk"),
                    f - (event == "refused"),
                    held - kept,
                    gone - lapsed,
                    others - rival_count,
                    fast - (lag == 0),
                    slow - (lag > 0),
                ):
                    return True
        return False

    return witness(original, 0, walks, refused, retained, expired, rivals_expired, instant, delayed)


def check_arm(row, arm):
    m, s, i = row["mode"], row["seed"], row["index"]
    values = tuple(row[arm + "_" + k] for k in METRICS)
    require(compatible(s, i, tactics(m, s, i), values), "incompatible purchase", m, s, i, arm, values)


def read():
    entries = {}
    with gzip.open(CSV, "rt", newline="") as h:
        records = csv.DictReader(h)
        require(set(records.fieldnames) == FIELDS and len(records.fieldnames) == len(FIELDS), "field mismatch")
        keys = ((m, s, i) for base in PANELS for m in MARKETS for s in range(base, base + 16) for i in range(128))
        for expected, line in zip(keys, records, strict=True):
            require(set(line) == FIELDS and all(line.values()), "incomplete record")
            r = {k: (v if k in ("mode", "setting", "seller") else int(v)) for k, v in line.items()}
            m, s, i = r["mode"], r["seed"], r["index"]
            key = (m, s, i)
            require(key == expected, "unexpected row", key, expected)
            require(all(str(r[k]) == v for k, v in line.items()), "unexpected input format", key)
            check_public(r)
            for a in ARMS:
                check_arm(r, a)
            entries[key] = r
    require(set(entries) == set(itertools.product(MARKETS, SEEDS, range(128))), "missing scenario")
    for s, i in itertools.product(SEEDS, range(128)):
        if 24 <= i < 104:
            continue
        for a in ARMS if i < 24 else ARMS[:2]:
            values = {tuple(entries[m, s, i][a + "_" + k] for k in METRICS) for m in MARKETS}
            require(len(values) == 1, "duplicate base case disagreement", s, i, a)
    return entries


def interval(differences, grouped, scale=0.01):
    """Paired mean per independent seed. Keep repeated variants of each order together."""
    means = [scale * sum(differences[i] for i in indices) / len(indices) for indices in grouped.values()]
    require(len(means) == 16, "missing independent stream")
    center = mean(means)
    margin = T95_DF15 * stdev(means) / 4
    return {"mean": center, "ci": [center - margin, center + margin], "positive": sum(v > 0 for v in means)}


def worst_5(losses):
    """Each order carries 20 units of probability mass. Take exactly len(losses) units."""
    n = len(losses)
    ranked = sorted(losses, reverse=True)
    full, rest = divmod(n, 20)
    return (20 * sum(ranked[:full]) + rest * ranked[full]) / (n * 100)


def evaluate(rows, arms=ARMS):
    n = len(rows)
    grouped = {}
    for j, r in enumerate(rows):
        grouped.setdefault(r["seed"], []).append(j)
    metrics = {}
    costs = {}
    extras = {}
    for arm in arms:
        c = costs[arm] = [r[arm + "_cents"] for r in rows]
        e = extras[arm] = [max(0, x - r["direct"]) for x, r in zip(c, rows, strict=True)]
        metrics[arm] = dict(
            cost=sum(c) / (100 * n),
            probability=sum(x > 0 for x in e) / n,
            loss=sum(e) / (100 * n),
            tail=worst_5(e),
            above=sum(x > r["tolerance"] for x, r in zip(e, rows, strict=True)),
            disrupted=sum(r[arm + "_late"] or r[arm + "_cover"] for r in rows),
            **{k: sum(r[arm + "_" + k] for r in rows) for k in METRICS[1:]},
        )

    def comparisons(values):
        return {
            arm: interval([x - y for x, y in zip(values[arm], values["appetite"], strict=True)], grouped)
            for arm in arms[:-1]
        }

    return {
        "n": n,
        "direct": sum(r["direct"] for r in rows) / (100 * n),
        "mean_bps": mean(r["weight"] for r in rows),
        "metrics": metrics,
        "savings": comparisons(costs),
        "less_loss": comparisons(extras),
    }


def fixed_diagnostics(rows, control="dynamic"):
    by_seed = {}
    for n, r in enumerate(rows):
        by_seed.setdefault(r["seed"], []).append(n)

    def events(arm):
        return {
            "late": [r[arm + "_late"] for r in rows],
            "cover": [r[arm + "_cover"] for r in rows],
            "disrupted": [int(bool(r[arm + "_late"] + r[arm + "_cover"])) for r in rows],
            "above": [int(r[arm + "_cents"] > r["direct"] + r["tolerance"]) for r in rows],
            "first_bid": [r[arm + "_first_bid"] for r in rows],
        }

    fixed, new = events(control), events("appetite")
    return {k: interval([x - y for x, y in zip(fixed[k], new[k], strict=True)], by_seed, scale=100) for k in fixed}


def present(iv):
    return f"{iv['mean']:+.5f} [{iv['ci'][0]:+.5f}, {iv['ci'][1]:+.5f}]"


def summarize(entries):
    panels = {}
    status = {m: [] for m in MARKETS}
    for base in PANELS:
        rows = [r for (m, s, i), r in entries.items() if base <= s < base + 16]
        overall = evaluate(rows)
        profiles = {
            "critical": [r for r in rows if r["critical"]],
            "routine": [r for r in rows if not r["critical"]],
            "14": [r for r in rows if r["target"] == 14],
            "28": [r for r in rows if r["target"] == 28],
            "5000": [r for r in rows if r["tolerance"] == 5000],
            "20000": [r for r in rows if r["tolerance"] == 20000],
            "tight": [r for r in rows if r["tight"]],
            "late": [r for r in rows if r["slack"] < 0],
            "slack": [r for r in rows if r["slack"] >= 7],
            "none": [r for r in rows if not r["alternatives"]],
            "some": [r for r in rows if r["alternatives"]],
        }
        splits = {
            "markets": {m: evaluate([r for r in rows if r["mode"] == m]) for m in MARKETS},
            "settings": {s: evaluate([r for r in rows if r["setting"] == s]) for s in TIMES},
            "profiles": {k: evaluate(v) for k, v in profiles.items()},
        }
        diagnostics = fixed_diagnostics(rows)
        panels[str(base)] = dict(overall=overall, **splits, fewer_per_100_vs_fixed=diagnostics)
        print(f"Panel {base} to {base + 15}")
        weights = [r["weight"] for r in rows]
        print("Opening weight (basis points): min / mean / max", min(weights), mean(weights), max(weights))
        print(
            "Opening weight vs 2500, lower / equal / higher:",
            sum(x < 2500 for x in weights),
            weights.count(2500),
            sum(x > 2500 for x in weights),
        )
        for arm, reported in overall["metrics"].items():
            print(arm, json.dumps(reported))
        for arm in ARMS[:-1]:
            print(
                arm,
                "savings",
                present(overall["savings"][arm]),
                "downside reduction",
                present(overall["less_loss"][arm]),
            )
        for name, pair in diagnostics.items():
            print("Fewer per 100 vs fixed 25%", name, present(pair))
        for group, tables in splits.items():
            for label, agg in tables.items():
                pairs = agg["savings"]
                print(
                    label,
                    agg["n"],
                    " ".join(f"{a} {present(pairs[a])}" for a in ARMS[:-1]),
                    "downside vs fixed 25%",
                    present(agg["less_loss"]["dynamic"]),
                )
                if group == "markets":
                    status[label].extend(pairs[a]["ci"][0] > 0 for a in ARMS[:2])
    checks = sum(sum(v) for v in status.values())
    all_pass = [m for m, values in status.items() if all(values)]
    print("Passes:", checks, "of 20", "stable markets:", all_pass, "stable:", checks == 20)
    print("Per market (panel 1 RC2, EV, panel 2 RC2, EV):", json.dumps(status))
    return {
        "orders": len(entries) // 5,
        "scenarios": len(entries),
        "actions": sum(r["appetite_bids"] for r in entries.values()),
        "panels": panels,
        "stable_markets": all_pass,
        "passes": {a: sum(sum(v[j::2]) for v in status.values()) for j, a in enumerate(ARMS[:2])},
        "stable": checks == 20,
    }


def verify_report(expected, published):
    """Require agreement for every field included in this independent report."""
    count = 0

    def compare(a, b, path):
        nonlocal count
        if isinstance(a, dict):
            require(isinstance(b, dict) and a.keys() == b.keys(), "field mismatch", path)
            for k in a:
                compare(a[k], b[k], path + "/" + k)
        elif isinstance(a, list):
            require(isinstance(b, list) and len(a) == len(b), "invalid array", path)
            for i, (p, q) in enumerate(zip(a, b, strict=True)):
                compare(p, q, path + "/" + str(i))
        elif isinstance(a, float):
            require(
                type(b) in (int, float) and math.isclose(a, b, abs_tol=1e-8, rel_tol=0),
                "different",
                path,
                a,
                b,
            )
            count += 1
        else:
            require(type(a) is type(b) and a == b, "different", path, a, b)
            count += type(a) is int

    compare(expected, published, "")
    print("Agreed numeric fields in the published report:", count)


def sensitivity(entries):
    """Independently check the fixed-rate control added after the main panels."""
    extra = DATA / "appetite_fixed33.csv.gz"
    result = {"exploratory": True, "weight_bps": 3300, "panels": {}}
    groups = {base: [] for base in PANELS}
    with gzip.open(extra, "rt", newline="") as f:
        records = csv.DictReader(f)
        require(records.fieldnames == ["mode", "seed", "index", *METRICS], "bad control header")
        for (mode, seed, index), line in zip(entries, records, strict=True):
            require((mode, str(seed), str(index)) == (line["mode"], line["seed"], line["index"]), "bad control key")
            row = entries[mode, seed, index] | {"fixed33_" + k: int(line[k]) for k in METRICS}
            check_arm(row, "fixed33")
            groups[next(b for b in PANELS if b <= seed < b + 16)].append(row)
    for base, rows in groups.items():
        require(len(rows) == 10240, "missing control cases")
        overall = evaluate(rows, arms=("fixed33", "appetite"))
        result["panels"][str(base)] = dict(overall=overall, fewer_per_100_vs_fixed=fixed_diagnostics(rows, "fixed33"))
        print(
            "Exploratory control, 33%, panel",
            base,
            "savings",
            present(overall["savings"]["fixed33"]),
            "downside reduction",
            present(overall["less_loss"]["fixed33"]),
        )
    return result


if __name__ == "__main__":
    print(CSV.name, hashlib.sha256(CSV.read_bytes()).hexdigest())
    observed = read()
    print(
        "Checked",
        len(observed),
        "opening assessments,",
        len(observed) * len(ARMS),
        "arm observations,",
        public.cache_info().currsize,
        "base orders",
    )
    print("For each payment and event count vector, at least one feasible simulated path exists.")
    print("This checks feasibility. It cannot identify unlogged actions or verify the buyer's ranking.")
    result = summarize(observed)
    verify_report(result, json.loads(REPORT.read_text(encoding="utf-8")))
    verify_report(sensitivity(observed), json.loads((DATA / "appetite_fixed33.json").read_text(encoding="utf-8")))
