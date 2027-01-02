"""Bind the review to immutable paired records, supplier histories and actual outcomes."""

import gzip
import json

import pytest

from research import continuation_review as continuation
from research import fallback_review as experiment
from research import review_checks as checks
from research.calibration_data import AUDIT
from research.calibration_diagnosis import ROOT, load_pairs
from research.calibration_study import PANELS, STREAMS, load
from research.train_calibration import SEEDS


def test_every_archived_change_reconciles_and_one_history_replays():
    with gzip.open(ROOT / "continuation_review.jsonl.gz", "rt") as f:
        rows = [json.loads(line) for line in f]
    expected = {
        (r["mode"], r["seed"], r["idx"]): r for r in load_pairs() if r["first"] and r["take"] and r["seed"] in AUDIT
    }
    assert len(expected) == len(rows) == 3293
    target = {}
    sample = []
    for r in rows:
        saved = expected.pop((r["mode"], r["seed"], r["index"]))
        assert saved["hit"] == r["hit"]
        assert sum(r["components"]) == pytest.approx((saved["expected_saving"] - saved["saving"]) / 100, abs=1e-8)
        if r["turn"] > 0:
            assert r["components"][-1] == pytest.approx(0)
        if (r["mode"], r["seed"]) == ("sell", 8101):
            target[r["index"]] = saved
            sample.append(r)
    assert sample and continuation.stream(("sell", 8101, target)) == sample
    report = continuation.summarize(rows)
    assert report == json.loads((ROOT / "continuation_review.json").read_text())
    hits = report["correct"]
    assert hits["n"] == 2141 and hits["unclassified_bid"] == 320
    assert hits["following_bids"]["read"]["raise"]["n"] == 546
    assert hits["following_bids"]["read"]["raise"]["deal"] == pytest.approx(198 / 546)


def test_review_reconciles_the_full_cost_panel_and_zero_fee_control():
    extra = checks.load_zero()
    report = checks.summarize(list(load()), extra)
    assert report == json.loads(checks.REPORT.read_text())
    assert [r for r in extra if r["seed"] == 9101] == checks.zero_fee(9101)
    assert report["one_sided"] == 2459 and report["switch_n"] == 7465
    assert report["example_cents"]["pooled"]["reason"] == "supported"
    assert report["example_cents"]["partial"]["reason"] == "cost"
    assert report["example_cents"]["both"]["reason"] == "supported"
    assert report["all_picked"]["n"] == 3367


def test_split_experiment_is_fresh_complete_and_reproducible():
    rows = experiment.load()
    fresh = {r["seed"] for r in rows}
    assert fresh.isdisjoint(SEEDS)
    assert fresh.isdisjoint({p + i for p in PANELS for i in range(STREAMS)})
    assert len(fresh) == 32 and len(rows) == 20480
    stats = experiment.summarize(rows)
    assert stats == json.loads((ROOT / "fallback_review.json").read_text())
    assert rows[:128] == experiment.block(experiment.jobs()[0])
    with pytest.raises(ValueError, match="Unexpected scenario"):
        experiment.summarize([rows[1], *rows[1:]])
    for panel in stats["panels"].values():
        p = panel["primary"]
        assert p["wins"] + p["ties"] + p["losses"] == p["n"] == 10240
