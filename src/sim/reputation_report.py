"""Use independent chronological stream means as the sampling units."""

import argparse
import json
from collections import Counter, defaultdict
from math import ceil
from pathlib import Path
from statistics import fmean

from src.sim.intel_report import ROOT, interval
from src.sim.reputation_trials import N, SEEDS, jobs


def compare(blocks, key):
    def delta(r):
        a, b = r["arms"]["v37"], r["arms"][key]
        return (b["total"] - a["total"]) / 100

    def paired(fn):
        return interval([fmean(fn(r) for r in rows) for rows in blocks], 2.364624)

    ds = [delta(r) for rows in blocks for r in rows]
    return dict(
        net=paired(delta),
        adjusted=paired(lambda r: delta(r) + 75 * (r["arms"][key]["walks"] - r["arms"]["v37"]["walks"])),
        by_seed=[round(fmean(delta(r) for r in rows), 5) for rows in blocks],
        first=paired_halves(blocks, delta, False),
        last=paired_halves(blocks, delta, True),
        win=sum(x > 0 for x in ds),
        tie=ds.count(0),
        loss=sum(x < 0 for x in ds),
    )


def paired_halves(blocks, fn, last):
    return interval([fmean(fn(r) for r in (b[len(b) // 2 :] if last else b[: len(b) // 2])) for b in blocks], 2.364624)


def summary(blocks):
    assert len(blocks) == len(SEEDS) == 8
    rows = [r for b in blocks for r in b]
    arms = {}
    comparisons = {}
    for k in rows[0]["arms"]:
        a = [r["arms"][k] for r in rows]
        ds = sorted((r["arms"]["v34"]["total"] - r["arms"][k]["total"]) / 100 for r in rows)
        arms[k] = dict(
            cost=fmean(x["total"] for x in a) / 100,
            q=fmean(x["q"] for x in a),
            walk=fmean(bool(x["walks"]) for x in a),
            late=fmean(x["late"] for x in a),
            early=fmean(x["early"] for x in a),
            worst5=fmean(ds[: ceil(0.05 * len(ds))]),
        )
        if k != "v37":
            comparisons[k] = compare(blocks, k)
    suppliers = defaultdict(list)
    for r in rows:
        for obs in r["suppliers"].values():
            suppliers[obs["kind"]].append((r["index"], obs))
    flags = {}
    for kind, group in suppliers.items():
        flags[kind] = dict(
            n=len(group),
            muted=sum(o["muted"] for _, o in group),
            first=fmean(o["muted"] for i, o in group if i < N // 2),
            last=fmean(o["muted"] for i, o in group if i >= N // 2),
        )
    reviews = [v for r in rows for v in r["reviews"]]
    confirmed = [v for v in reviews if v["supported"] is not None]
    contract = dict(
        claims=len(reviews),
        comparable=len(confirmed),
        supported=sum(v["supported"] for v in confirmed),
        first_met=sum(v["first"] <= v["target"] for v in confirmed),
        settled=sum(v["settled"] is not None for v in reviews),
        settled_met=sum(v["paid_as_offered"] is True for v in reviews),
    )
    return dict(
        n=len(rows),
        arms=arms,
        comparisons=comparisons,
        routing=dict(Counter(r["version"] for r in rows)),
        reasons=dict(Counter(r["reason"] for r in rows)),
        flags=flags,
        contract=contract,
    )


def report(folder):
    blocks = defaultdict(list)
    replays = {}
    for directory, seed, mode in jobs(folder):
        rows = [json.loads(x) for x in (directory / f"{mode}-{seed}.jsonl").read_text().splitlines()]
        if len(rows) != N or any((r["mode"], r["seed"], r["index"]) != (mode, seed, i) for i, r in enumerate(rows)):
            raise ValueError("Partial or mispaired stream")
        blocks[mode].append(rows)
        if seed == SEEDS.start and "path" in rows[0]:
            replays[mode] = rows
    return dict(simulation=True, seeds=list(SEEDS), groups={k: summary(b) for k, b in blocks.items()}), replays


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    data, sample = report(parser.parse_args().folder)
    (ROOT / "core_v37.json").write_text(json.dumps(data, indent=2) + "\n")
    (ROOT / "core_v37_replay.json").write_text(json.dumps(sample, separators=(",", ":")) + "\n")
