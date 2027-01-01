"""Independent equal-fee questionnaire and delivery-protection replication."""

from dataclasses import replace
from multiprocessing import get_context
import json

from src.engine.exchange import Book
from src.engine.intel import Question, prepare
from src.sim.exchange import LIMITS, play, settle
from src.sim.intel import MODEL, build, probe, world
from src.sim.intel_report import ROOT, paired, describe_arms, interval

FIXED = replace(
    MODEL,
    fixed_order=(
        Question("payment", "delivery", 0),
        Question("delivery", None, 450),
        Question("volume", None, 450),
        Question("payment", None, 180),
    ),
)
SEEDS = range(3531, 3539)


def study(base, tables, seed, index):
    case = world(seed, index, "standard")
    book = Book(case.board, case.packages, LIMITS)
    safe = Book(case.board, case.packages, replace(LIMITS, protect_target=True))
    results = {"slack": (play(case, base, ("delivery",), protect_target=True), 0)}
    ranks = {}
    for key, catalog, model in (("active", book, MODEL), ("fixed", book, FIXED), ("protected", safe, MODEL)):
        h = probe(case, catalog, seed, index, "standard", model=model)
        pos, policy = prepare(catalog, base, model, tables, h)
        result = settle(case, policy, pos)
        results[key] = (result, sum(map(len, h.values())))
        if key == "protected":
            for step in result.trace:
                if "delivery" in step.action.bundle:
                    assert (
                        catalog.contracts[step.action.move.seller][step.action.bundle].terms.lead_days
                        <= case.packages.order.target_days
                    )
            continue
        hits = 0
        n = 0
        for name, history in h.items():
            issues = tuple(b[0] for b in catalog.contracts[name] if len(b) == 1)
            truth = [getattr(case.benefits[name], i) for i in issues]
            if len(truth) > 1 and truth.count(max(truth)) == 1:
                top = model.infer(issues, history).top
                n += 1
                hits += int(truth.index(max(truth)) == top.index(max(top)))
        ranks[key] = (hits, n)
    assert results["active"][1] == results["fixed"][1]
    arms = {
        k: dict(
            cents=r.cost.cash + r.cost.funding + r.cost.delay,
            questions=count,
            walks=r.walks,
            late=r.late,
            prepaid=r.pay < r.lead,
            cover=r.winner.move.seller is None,
            bundle=r.winner.bundle,
        )
        for k, (r, count) in results.items()
    }
    return dict(arms=arms, ranks=ranks)


def batch(seed):
    return [study(*models, seed, i) for i in range(600)]


def report(blocks):
    rows = [r for block in blocks for r in block]
    seed_delta = [paired(b, "fixed")["net"][0] for b in blocks]
    accuracy = {
        k: sum(r["ranks"][k][0] for r in rows) / sum(r["ranks"][k][1] for r in rows) for k in ("fixed", "active")
    }
    return dict(
        n=len(rows),
        seeds=list(SEEDS),
        simulation=True,
        arms=describe_arms(rows),
        accuracy=accuracy,
        active_vs_fixed=paired(rows, "fixed"),
        active_vs_slack=paired(rows),
        per_seed=seed_delta,
        seed_ci=interval(seed_delta, 2.364624),
        protected_vs_slack=paired(rows, arm="protected"),
        active_vs_protected=paired(rows, "protected"),
    )


if __name__ == "__main__":
    models = build()
    with get_context("fork").Pool(4) as pool:
        data = report(pool.map(batch, SEEDS))
    (ROOT / "core_v35_followup.json").write_text(json.dumps(data, indent=2) + "\n")
