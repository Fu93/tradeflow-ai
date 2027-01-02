"""Summarize matching orders only. Keep mechanical and small Qwen panels separate."""

import argparse
import csv
from dataclasses import dataclass
import gzip
import json
from math import ceil
from pathlib import Path
from statistics import fmean, median

from research.poker_llm import replay, sample
from research.poker_study import ARMS, EXIT_USD, FIELDS, MODES, N, REPEAT, SEEDS, STYLES, STYLE_SEEDS, measure
from src.sim.intel_report import interval

RESULTS = Path(__file__).resolve().parents[1] / "results"
PANEL = RESULTS / "poker_orders.csv.gz"
SECOND = RESULTS / "poker_repeat.csv.gz"
MODEL = RESULTS / "poker_qwen.jsonl"
REPORT = RESULTS / "poker_study.json"
STYLE_PANEL = RESULTS / "poker_styles.csv.gz"
STYLE_REPORT = RESULTS / "poker_styles.json"
T15 = 2.13144954556


@dataclass(frozen=True)
class Row:
    cents: int
    walks: int
    cover: int
    late: int
    bids: int
    intervened: int = 0

    def __post_init__(self):
        if (
            self.cents <= 0
            or not 0 <= self.walks <= self.bids <= 3
            or any(x not in (0, 1) for x in (self.cover, self.late, self.intervened))
        ):
            raise ValueError("Invalid order")

    def cost_cents(self, adjusted):
        return self.cents + (100 * EXIT_USD * self.walks if adjusted else 0)


def read_panel(path, seeds=SEEDS, modes=MODES):
    panels = {mode: {} for mode in modes}
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt") as f:
        rows = csv.reader(f)
        if tuple(next(rows)) != FIELDS:
            raise ValueError("Unexpected columns")
        for mode, seed, index, arm, *values in rows:
            if mode not in panels:
                raise ValueError("Unexpected market")
            key = (int(seed), int(index))
            group = panels[mode].setdefault(key, {})
            if arm not in ARMS or arm in group or len(values) != 6:
                raise ValueError("Duplicate or malformed arm")
            group[arm] = Row(*map(int, values))
    for panel in panels.values():
        if set(panel) != {(s, i) for s in seeds for i in range(N)}:
            raise ValueError("Order set is incomplete")
        if any(set(group) != set(ARMS) for group in panel.values()):
            raise ValueError("Unpaired order")
    return panels


def seed_means(delta):
    seeds = sorted({s for s, _ in delta})
    if len(seeds) != 16:
        raise ValueError("Intervals require exactly 16 streams")
    return [fmean(v for (s, _), v in delta.items() if s == seed) for seed in seeds]


def by_seed(delta):
    return interval(seed_means(delta), T15)


def compare(panel, baseline, candidate):
    def diff(adjust):
        return {
            key: (pair[baseline].cost_cents(adjust) - pair[candidate].cost_cents(adjust)) / 100
            for key, pair in panel.items()
        }

    net = diff(False)
    values = list(net.values())
    tail = ceil(len(net) * 0.05)
    return dict(
        baseline=baseline,
        candidate=candidate,
        mean_ci=by_seed(net),
        adjusted_ci=by_seed(diff(True)),
        wins=sum(x > 0 for x in values),
        ties=values.count(0),
        losses=sum(x < 0 for x in values),
        worst5_added=round(-fmean(sorted(values)[:tail]), 5),
        tail_n=tail,
        max_added=round(-min(values), 2),
        seed_positive=sum(v > 0 for v in seed_means(net)),
    )


def describe(panel):
    groups = {}
    for arm in next(iter(panel.values())):
        rows = [r[arm] for r in panel.values()]
        groups[arm] = dict(
            mean=round(fmean(r.cents for r in rows) / 100, 5),
            exit_orders=sum(r.walks > 0 for r in rows),
            backup=sum(r.cover for r in rows),
            late=sum(r.late for r in rows),
            bids=round(fmean(r.bids for r in rows), 4),
            interventions=sum(r.intervened for r in rows),
        )
    return dict(orders=len(panel), arms=groups)


def summarize(panel):
    out = describe(panel)
    out["effects"] = {
        "history": compare(panel, "pooled", "full"),
        "planning": compare(panel, "history_now", "full"),
        "history_one_step": compare(panel, "pooled_now", "history_now"),
        "planning_pooled": compare(panel, "pooled_now", "pooled"),
        "joint": compare(panel, "pooled_now", "full"),
        "exit_penalty": compare(panel, "no_exit", "full"),
        "guard": compare(panel, "full", "guard"),
        "vs_buy": compare(panel, "buy", "full"),
        "vs_fixed": compare(panel, "fixed", "full"),
    }
    return out


def stats(values):
    return dict(
        n=len(values), median_ms=round(median(values), 4), p95_ms=round(sorted(values)[ceil(len(values) * 0.95) - 1], 4)
    )


def timings(path):
    samples = {arm: [] for arm in ARMS}
    with path.open() as f:
        for arm, ns in csv.reader(f):
            samples[arm].append(int(ns) / 1e6)
    return {k: stats(v) for k, v in samples.items()}


def replication(path):
    panels = read_panel(path, REPEAT)
    checks = {}
    for mode, panel in panels.items():
        contrasts = {"planning": "history_now"}
        if mode in ("standard", "clearance"):
            contrasts["history"] = "pooled"
        for effect, ref in contrasts.items():
            delta = {k: (g[ref].cents - g["full"].cents) / 100 for k, g in panel.items()}
            # t.ppf(1 - .05 / (2 * 6), df=15), six simultaneous intervals.
            corrected = interval(seed_means(delta), 3.0362832228211665)
            negative = mode == "clearance" and effect == "history"
            checks[f"{mode}.{effect}"] = dict(
                simultaneous=corrected, confirmed=corrected[2] < 0 if negative else corrected[1] > 0
            )
    return dict(
        markets={k: summarize(p) for k, p in panels.items()},
        checks=checks,
        all_confirmed=all(c["confirmed"] for c in checks.values()),
    )


def style_report(path=STYLE_PANEL):
    """Eight pre-specified planning contrasts under four supplier rules."""
    panels = read_panel(path, STYLE_SEEDS, STYLES)
    groups = {}
    for mode, panel in panels.items():
        group = describe(panel)
        effects = {}
        for name, base, candidate in (
            ("history", "history_now", "full"),
            ("pooled", "pooled_now", "pooled"),
        ):
            effect = compare(panel, base, candidate)
            delta = {k: (g[base].cents - g[candidate].cents) / 100 for k, g in panel.items()}
            # t.ppf(1 - .05 / (2 * 8), df=15).
            effect["simultaneous"] = interval(seed_means(delta), 3.177104299728672)
            effects[name] = effect
        groups[mode] = dict(**group, planning=effects)
    return dict(
        markets=groups,
        all_positive=all(effect["simultaneous"][1] > 0 for g in groups.values() for effect in g["planning"].values()),
    )


def report(path=PANEL, model=MODEL, repeat=SECOND):
    panels = read_panel(path)
    groups = {k: summarize(p) for k, p in panels.items()}
    llm = replay(model)
    small = {key: dict(panels["standard"][key], qwen=Row(*measure(llm[key]))) for key in sample()}
    pilot = describe(small)
    pilot["vs_qwen"] = compare(small, "qwen", "full")
    pilot["decisions"] = stats([c["ms"] for line in model.read_text().splitlines() for c in json.loads(line)["calls"]])
    return dict(
        markets=groups,
        qwen_pilot=pilot,
        replication=replication(repeat),
        primary_positive=groups["standard"]["effects"]["history"]["mean_ci"][1] > 0,
        robust=all(g["effects"]["history"]["mean_ci"][1] > 0 for g in groups.values()),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", type=Path, default=PANEL)
    parser.add_argument("--repeat", type=Path, default=SECOND)
    extra = parser.add_mutually_exclusive_group()
    extra.add_argument("--styles", type=Path, nargs="?", const=STYLE_PANEL)
    extra.add_argument("--timings", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.timings:
        print(json.dumps(timings(args.timings), indent=2))
    else:
        results = style_report(args.styles) if args.styles else report(args.panel, repeat=args.repeat)
        expected = STYLE_REPORT if args.styles else REPORT
        if args.check:
            if results != json.loads(expected.read_text()):
                raise SystemExit("Report drift")
            print(f"Verified {expected.name}")
        else:
            print(json.dumps(results, indent=2))
