"""Replicate on fresh streams with shared markets, separate observations and paired costs."""

import argparse
import json
from multiprocessing import get_context
from pathlib import Path
from statistics import fmean
from src.engine.exchange import Book
from src.engine.intel import Question
from src.engine.reputation import Ledger, route, scoped
from src.engine.response_table import LIMITS, load
from src.engine.selective import Review, DISCOUNT
from src.sim.exchange import settle
from src.sim.intel import world
from src.sim.reputation import POLICY, Game, environment, play, reply, train
from src.sim.reputation_trials import measures
from research.validate_streams import compare

MODES = ("standard", "half", "coherent", "switch", "reverse")
SEEDS = range(3861, 3873)
N = 500


def pilot(case, ch, seed, i, kinds):
    book = Book(case.board, case.packages, LIMITS)
    review = Review(book, 75, ch)

    def run(answer):
        pos, buyer = review.strategy(answer)
        outcome = settle(case, buyer, pos)
        for step in outcome.trace:
            assert step.action.bundle in ((), ("delivery",), ("volume",))
            if step.action.bundle == ("delivery",):
                term = book.contracts[step.action.move.seller][step.action.bundle]
                assert term.terms.lead_days <= case.packages.order.target_days
        return measures(Game(outcome, ()), ch)

    baseline = run("silent" if review.opportunity else None)
    if not review.opportunity:
        return baseline, baseline, None
    name = review.opportunity.proposal.move.seller
    q = Question("volume", None, DISCOUNT)
    answer = reply(case, name, q, seed, i, 0, kinds[name])
    actual = dict(run(answer) if answer == "left" else baseline)
    actual["q"] = 1
    actual["total"] += ch.charge
    return baseline, actual, answer


def stream(models, seed, mode, n=N):
    ledger = Ledger()
    for i in range(n):
        case, book, ch, aliases, kinds = environment(seed, i, "mixed" if mode == "switch" else mode)
        if mode == "half":
            weaker = world(seed, i, "half")
            assert (case.board, case.packages, case.vendors) == (weaker.board, weaker.packages, weaker.vendors)
            case = weaker
        if mode == "switch" and i >= n // 2:
            kinds = {k: {"standard": "reverse", "reverse": "standard"}.get(v, v) for k, v in kinds.items()}
        old = play(case, book, models, seed, i, kinds, "v34", (), ch)
        choice = route(book, aliases, ledger, ch, POLICY, models[2])
        game = (
            old
            if choice.version == "v34"
            else play(case, scoped(book, choice), models, seed, i, kinds, choice.version, choice.eligible, ch)
        )
        ledger = ledger.close(str(i), book, aliases, game.records, game.events())
        basic, probe, answer = pilot(case, ch, seed, i, kinds)
        arms = dict(v34=measures(old, ch), v37=measures(game, ch), basic=basic, probe=probe)
        yield dict(seed=seed, i=i, mode=mode, arms=arms, answer=answer)


def batch(job):
    folder, mode, seed = job
    path = folder / f"{mode}-{seed}.jsonl"
    with path.open("x") as out:
        for row in stream(models, seed, mode):
            out.write(json.dumps(row, separators=(",", ":")) + "\n")
    return path.name


def report(folder):
    result = {}
    for mode in MODES:
        blocks = []
        for seed in SEEDS:
            rows = [json.loads(line) for line in (folder / f"{mode}-{seed}.jsonl").read_text().splitlines()]
            if len(rows) != N or any((r["seed"], r["i"], r["mode"]) != (seed, i, mode) for i, r in enumerate(rows)):
                raise ValueError("Mispaired data")
            blocks.append([r["arms"] for r in rows])
        totals = {}
        for k in ("v34", "v37", "basic", "probe"):
            series = [r[k] for block in blocks for r in block]
            totals[k] = dict(
                cost=fmean(r["total"] for r in series) / 100,
                questions=sum(r["q"] for r in series),
                **{t: fmean(bool(r[t]) for r in series) for t in ("walks", "late", "early")},
            )
        result[mode] = dict(
            n=N * len(blocks),
            arms=totals,
            vs_v34={k: compare(blocks, "v34", k) for k in ("v37", "basic", "probe")},
            vs_v37={k: compare(blocks, "v37", k) for k in ("basic", "probe")},
            incremental=compare(blocks, "basic", "probe"),
        )
    return dict(simulation=True, seeds=list(SEEDS), groups=result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--run", action="store_true")
    args = parser.parse_args()
    if args.run:
        args.folder.mkdir(parents=True, exist_ok=False)
        models = train()
        load()
        with get_context("fork").Pool(4) as pool:
            for name in pool.imap_unordered(batch, [(args.folder, m, s) for m in MODES for s in SEEDS]):
                print(name, flush=True)
    else:
        print(json.dumps(report(args.folder), indent=2))
