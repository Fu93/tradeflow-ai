"""Check the frozen v3.8 protocol against complete reports. Never authorizes a purchase."""

from pathlib import Path
import json
from math import isfinite


RESULTS = Path(__file__).resolve().parents[1] / "results"
REGIMES = {"original", "hold", "clearance", "patient", "midpoint", "short", "indifferent", "rounded", "half"}


def load(name):
    return json.loads((RESULTS / f"core_v38_{name}.json").read_text())


def evaluate(final, field, probe):
    groups = final["groups"]
    if (
        final["simulation"] is not True
        or final["seeds"] != list(range(3901, 3913))
        or final["n"] != 250
        or set(groups) != REGIMES
        or probe["simulation"] is not True
        or probe["seeds"] != list(range(3861, 3873))
        or field["domain"] != "ebay-best-offer"
    ):
        raise ValueError("Unexpected study design")
    exposure = ("late_pp", "walk_pp", "early_pp")
    upper = {}
    missed = []
    for name, v in groups.items():
        if v["wins"] + v["losses"] + v["ties"] != 3000 or len(final["by_seed"][name]) != 12:
            raise ValueError("Incomplete trials")
        for metric in ("net", "adjusted", *exposure):
            mean, low, high = v[metric]
            if not all(map(isfinite, (mean, low, high))) or not low <= mean <= high:
                raise ValueError("Invalid interval")
            if metric in exposure:
                fail = mean > 1
                if high > 1:
                    upper.setdefault(name, []).append(metric)
            else:
                fail = low <= 0 if name == "original" else mean < 0
            if fail:
                missed.append(f"{name}.{metric}")
    test = field["groups"]["all"]
    coverage = test["n"] / (field["breakdown"]["test"] - field["breakdown"]["test_old_item"])
    empirical = (
        0.9 <= coverage <= 1
        and test["gain"]["history"]["seller_cluster_ci95"][0] > 0
        and test["ece10"]["personal"] <= test["ece10"]["history"]
    )
    questions = probe["groups"]
    if set(questions) != {"standard", "half", "coherent", "switch", "reverse"} or any(
        v["n"] != 6000 for v in questions.values()
    ):
        raise ValueError("Missing inquiry sample")
    return dict(
        version="3.8-rc2",
        status="manual_review_only",
        automatic_execution=False,
        live_procurement_validated=False,
        ebay_prediction_gate=empirical,
        coverage=coverage,
        initial_question_lower_bound_positive=questions["standard"]["incremental"]["net"][1] > 0,
        question_enabled=False,
        procurement_simulation_gate=not missed,
        missed=sorted(missed),
        exposure_upper_above_one_pp=upper,
    )


def report():
    return evaluate(load("closing"), load("replication"), load("procurement"))


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
