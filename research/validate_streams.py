"""Paired validation only. No buyer parameters are estimated on evaluation cases."""

import argparse
import json
from dataclasses import replace
from multiprocessing import get_context
from pathlib import Path
from statistics import fmean, median

from src.engine.exchange import Book
from src.engine.reputation import Ledger, route, scoped
from src.sim.intel import world
from src.sim.intel_report import interval
from src.sim.reputation import POLICY, environment, play, train
from src.sim.reputation_trials import measures

MODES = ("coherent", "standard", "half", "switch")
SEEDS = range(3801, 3813)
N = 500


def run(models, mode, seed, n=N):
    memory = {k: Ledger() for k in ("v37", "guard", "slots")}
    for i in range(n):
        case, book, channel, ids, kinds = environment(seed, i, "mixed" if mode == "switch" else mode)
        if mode == "switch" and i >= n // 2:
            kinds = {k: {"standard": "reverse", "reverse": "standard"}.get(v, v) for k, v in kinds.items()}
        if mode == "half":
            weaker = world(seed, i, "half")
            assert (case.board, case.packages, case.vendors) == (weaker.board, weaker.packages, weaker.vendors)
            case = weaker
        safe = Book(case.board, case.packages, replace(book.limits, protect_target=True))
        cache = {}
        results = {}
        for arm in ("v34", "static", "v37", "guard", "slots"):
            if arm == "slots" and mode != "switch":
                continue
            aliases = {name: name for name in ids} if arm == "slots" else ids
            public = safe if arm == "guard" else book
            ledger = memory.get(arm, Ledger())
            if arm == "v34":
                version, eligible, selected = "v34", (), book
            else:
                choice = route(public, aliases, ledger, channel, POLICY, models[2])
                version, eligible, selected = choice.version, choice.eligible, scoped(public, choice)
            key = (arm == "guard", version, eligible)
            if key not in cache:
                cache[key] = play(case, selected, models, seed, i, kinds, version, eligible, channel)
            game = cache[key]
            if arm in memory:
                memory[arm] = ledger.close(str(i), public, aliases, game.records, game.events())
            r = measures(game, channel)
            r["extension_late"] = "delivery" in game.result.winner.bundle and r["late"]
            assert arm != "guard" or not r["extension_late"]
            if not channel.free_window:
                assert not r["q"]
                if arm != "v34":
                    assert r == results["v34"]
            results[arm] = r
        yield results


def batch(job):
    folder, mode, seed = job
    path = folder / f"{mode}-{seed}.jsonl"
    with path.open("x") as out:
        for i, arms in enumerate(run(models, mode, seed)):
            out.write(json.dumps(dict(mode=mode, seed=seed, i=i, arms=arms), separators=(",", ":")) + "\n")
    return path.name


def compare(blocks, base, arm):
    def pairs(block):
        return [(x[base], x[arm]) for x in block]

    def estimate(fn, part=slice(None)):
        return interval([fmean(fn(b, a) for b, a in pairs(block[part])) for block in blocks], 2.200985)

    def saving(b, a):
        return (b["total"] - a["total"]) / 100

    values = sorted(saving(b, a) for block in blocks for b, a in pairs(block))
    return dict(
        net=estimate(saving),
        first=estimate(saving, slice(None, N // 2)),
        last=estimate(saving, slice(N // 2, None)),
        by_seed=[round(fmean(saving(b, a) for b, a in pairs(block)), 5) for block in blocks],
        wins=sum(x > 0 for x in values),
        ties=values.count(0),
        losses=sum(x < 0 for x in values),
        median=median(values),
        worst5=fmean(values[: len(values) // 20]),
        adjusted=estimate(lambda b, a: saving(b, a) + 75 * (b["walks"] - a["walks"])),
        exposure_pp={
            k: estimate(lambda b, a, k=k: 100 * (bool(a[k]) - bool(b[k]))) for k in ("late", "walks", "early")
        },
    )


def report(folder):
    data = {}
    for mode in MODES:
        blocks = []
        for seed in SEEDS:
            raw = [json.loads(row) for row in (folder / f"{mode}-{seed}.jsonl").read_text().splitlines()]
            if len(raw) != N or any((r["mode"], r["seed"], r["i"]) != (mode, seed, i) for i, r in enumerate(raw)):
                raise ValueError("Missing or mismatched case")
            blocks.append([r["arms"] for r in raw])
        keys = blocks[0][0].keys()
        summary = {}
        for k in keys:
            rows = [r[k] for block in blocks for r in block]
            summary[k] = dict(
                cost=fmean(r["total"] for r in rows) / 100,
                questions=fmean(r["q"] for r in rows),
                **{t: fmean(bool(r[t]) for r in rows) for t in ("walks", "early", "late", "extension_late")},
            )
        # Fixed-fee arms only. No reoptimization or inference about other fee policies.
        if mode != "switch":
            fee = 200 if mode == "coherent" else 25
            for arm in ("v37", "guard"):
                pairs = [(r["v34"], r[arm]) for block in blocks for r in block]
                net = [b["total"] - a["total"] for b, a in pairs]
                fees = [a["q"] * fee for _, a in pairs]
                gross = [v + charge for v, charge in zip(net, fees, strict=True)]
                summary[arm]["diagnostic"] = dict(
                    fee_usd=fmean(fees) / 100,
                    gross_usd=fmean(gross) / 100,
                    fee_only_losses=sum(g == 0 and d < 0 for g, d in zip(gross, net, strict=True)),
                    worse_transaction=sum(g < 0 for g in gross),
                    saving_below_fee=sum(g > 0 and d < 0 for g, d in zip(gross, net, strict=True)),
                    without_best_5pct_usd=fmean(sorted(net)[: -len(net) // 20]) / 100,
                    trimmed_both_5pct_usd=fmean(sorted(net)[len(net) // 20 : -len(net) // 20]) / 100,
                    average_win_usd=fmean(x for x in net if x > 0) / 100 if max(net) > 0 else None,
                    average_loss_usd=fmean(x for x in net if x < 0) / 100 if min(net) < 0 else None,
                )
        data[mode] = dict(
            n=N * len(blocks),
            arms=summary,
            vs_v34={k: compare(blocks, "v34", k) for k in keys if k != "v34"},
            v37_vs={k: compare(blocks, k, "v37") for k in keys if k not in ("v34", "v37")},
        )
    return dict(simulation=True, seeds=list(SEEDS), groups=data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run:
        args.folder.mkdir(parents=True, exist_ok=False)
        models = train()
        with get_context("fork").Pool(4) as pool:
            for name in pool.imap_unordered(batch, [(args.folder, m, s) for m in MODES for s in SEEDS]):
                print(name, flush=True)
    else:
        print(json.dumps(report(args.folder), indent=2))
