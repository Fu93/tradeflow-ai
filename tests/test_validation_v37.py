"""Independent checks for the offline audit. No private archives required."""

from itertools import permutations
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from research import validate_field as field
from research import validate_priorities as priorities
from research import validate_streams as streams
from src.sim import field_audit as audit
from src.sim.intel_report import ROOT


def test_no_label_or_future_turn_inference():
    values = priorities.mentions(["hello, food then water and food", "firewood"])
    assert values["Food"] > values["Water"] > values["Firewood"]
    assert priorities.mentions(["waterfall", "seafood"]) == dict.fromkeys(priorities.LABELS, 0)
    for p in permutations(priorities.LABELS):
        forecasts = priorities.replay(values, p)
        assert len(forecasts) == 4
        assert max(forecasts[2], key=forecasts[2].get) == "Food"
    blank = priorities.score(priorities.mentions([]), "Water")
    assert blank["two"] == pytest.approx(1 / 3)
    assert blank["knockout"] == pytest.approx(1 / 3)


def test_reference_agrees_with_original_score_and_backoff():
    train = [("s", 0, 0, "accept")] * 30 + [("t", 0, 1, "counter")] * 29 + [("t", 1, 1, "counter")]
    predict = field.reference(train)
    assert predict(("new", 0, 0, "decline")) == pytest.approx(31 / 35)
    assert predict(("new", 0, 1, "accept")) == predict(("new", 0, 0, "expire"), False) == pytest.approx(31 / 64)
    assert predict(("new", 1, 1, "decline")) == pytest.approx(31 / 65)
    test = [("a", 0, 0, "accept"), ("b", 0, 1, "counter"), ("c", 1, 1, "expire")]
    all_loss = sum(
        sum((predict_prob(train, row, label) - int(label == row[3])) ** 2 for label in audit.CLASSES) for row in test
    )
    assert all_loss / len(test) == pytest.approx(audit.evaluate(train, test)["test"]["brier"]["history"])


def predict_prob(train, row, label):
    renamed = [(s, g, h, "accept" if y == label else "decline") for s, g, h, y in train]
    return field.reference(renamed)(row)


def test_support_is_exact_in_cents_and_never_imputed():
    model = SimpleNamespace(prior=lambda: (), mix=lambda s, b, p: SimpleNamespace(accept=0.2))
    assert field.supported(model, 10, 8) == (True, 0.2)
    assert field.supported(model, 10, 8.01) == (False, 0.2)
    assert field.supported(model, 10, 8.001) is None
    model.mix = lambda s, b, p: None
    assert field.supported(model, 10, 8) is None


def test_invalid_or_incomplete_inputs_fail_closed(tmp_path: Path):
    file = tmp_path / "bad"
    file.write_text("[]")
    with pytest.raises(ValueError):
        priorities.report(file)
    with pytest.raises(ValueError):
        next(field.segment(file, file))
    (tmp_path / "coherent-3801.jsonl").write_text("")
    with pytest.raises(ValueError):
        streams.report(tmp_path)


def test_totals_and_guards():
    result = json.loads((ROOT / "validation_v37_streams.json").read_text())
    assert result["seeds"] == list(streams.SEEDS)
    for g in result["groups"].values():
        assert g["n"] == len(streams.SEEDS) * streams.N
        assert g["arms"]["guard"]["extension_late"] == 0
        for name, metric in g["vs_v34"].items():
            assert sum(metric[k] for k in ("wins", "losses", "ties")) == g["n"]
            arm = g["arms"][name]
            assert metric["net"][0] == pytest.approx(g["arms"]["v34"]["cost"] - arm["cost"], abs=1e-5)
            if "diagnostic" in arm:
                d = arm["diagnostic"]
                assert d["gross_usd"] - d["fee_usd"] == pytest.approx(metric["net"][0], abs=1e-5)
                assert d["fee_only_losses"] + d["worse_transaction"] + d["saving_below_fee"] == metric["losses"]


def test_field_denominators_and_overlap():
    data = json.loads((ROOT / "validation_v37_field.json").read_text())
    assert data["new_counter_threads"] == sum(data["breakdown"].values())
    forecast = data["frozen_price"]
    groups = forecast["groups"]
    assert sum(v["n"] for v in forecast["legal_discount_pct"].values()) == groups["legal"]["n"]
    assert (
        groups["legal_explicit"]["n"]
        <= groups["legal"]["n"]
        <= groups["bucket"]["n"]
        <= data["empirical"]["test"]["cases"]
    )
    for g in groups.values():
        assert sum(g["outcomes"].values()) == g["n"]
        assert g["observed"] == pytest.approx(g["outcomes"]["accept"] / g["n"])
