"""Independent follow-up on pooling evidence within an explicitly shared context."""

import json
from multiprocessing import get_context

from src.engine.intel import available
from src.engine.reputation import Ledger, route, scoped
from src.sim.intel_report import ROOT, interval
from src.sim.reputation import POLICY, environment, play, train
from src.sim.reputation_trials import measures

SEEDS = range(3731, 3743)
MODES = ("coherent", "high", "isolated")
N = 400


def stream(models, seed, mode, n=N):
    memories = {"personal": Ledger(), "pooled": Ledger()}
    saved = {k: [] for k in ("v36", "personal", "pooled")}
    paused = []
    for i in range(n):
        case, book, ch, aliases, types = environment(seed, i, "coherent" if mode == "coherent" else "high")
        if mode == "isolated":
            types = {name: "coherent" if key == "vendor-3" else "standard" for name, key in aliases.items()}
        cache = {}

        def execute(version, eligible, selected, *, cache=cache, case=case, i=i, types=types, ch=ch):
            key = (version, eligible)
            if key not in cache:
                cache[key] = play(case, selected, models, seed, i, types, version, eligible, ch)
            return cache[key]

        baseline = measures(execute("v34", (), book), ch)["total"]
        full = tuple(name for name in book.contracts if available(book, name))
        saved["v36"].append((baseline - measures(execute("v36", full, book), ch)["total"]) / 100)
        for k, ledger in memories.items():
            decision = route(book, aliases, ledger, ch, POLICY, models[2], shared_channel=k == "pooled")
            if decision.reason == "channel_risk":
                paused.append(i + 1)
            g = execute(decision.version, decision.eligible, scoped(book, decision))
            saved[k].append((baseline - measures(g, ch)["total"]) / 100)
            memories[k] = ledger.close(str(i), book, aliases, g.records, g.events())
    return dict(
        seed=seed, first=paused[0] if paused else None, paused=len(paused), **{k: sum(v) / n for k, v in saved.items()}
    )


def batch(task):
    seed, mode = task
    return mode, stream(models, seed, mode)


def summarize(rows):
    return dict(
        streams=rows,
        paused=sum(r["paused"] for r in rows),
        ever=sum(r["paused"] > 0 for r in rows),
        **{k: interval([r[k] for r in rows], 2.200985) for k in ("v36", "personal", "pooled")},
        incremental=interval([r["pooled"] - r["personal"] for r in rows], 2.200985),
    )


if __name__ == "__main__":
    models = train()
    groups: dict[str, list] = {m: [] for m in MODES}
    with get_context("fork").Pool(4) as pool:
        for mode, row in pool.imap(batch, [(seed, mode) for mode in MODES for seed in SEEDS]):
            groups[mode].append(row)
    data = dict(simulation=True, orders=N, groups={m: summarize(v) for m, v in groups.items()})
    (ROOT / "core_v37_channel.json").write_text(json.dumps(data, indent=2) + "\n")
