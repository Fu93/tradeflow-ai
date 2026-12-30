"""A local pilot must never print individual records or count a hold as a price."""
import json
import subprocess
import sys

import pytest

from scripts import preflight
from scripts.eval_quote_reader import load
from scripts.quote_pilot import ROOT, summarize


def example():
    return dict(id="private-one", text="We offer copper fittings at CNY 26 per piece.",
                target=25, ceiling=35, currency="CNY", group="plain", own_offer=26)


def test_offline_rules_reproduce_the_post_fix_regression_set():
    rows, _ = load()
    report = summarize(json.dumps(dict(id=r["id"], text=r["text"], own_offer=r["own_offer"],
                                       target=30, ceiling=40, currency="CNY", group="other")) for r in rows)
    assert report["outcomes"] == {"correct": 15, "wrong": 0, "missed": 7, "held": 18}
    assert report["timed_pairs"] == 0 and report["median_manual_minus_assisted_seconds"] is None


def test_wrong_amount_and_held_rows_have_different_denominators():
    wrong = dict(example(), own_offer=25, manual_seconds=15, assisted_seconds=18)
    held = dict(example(), id="private-two", text="No quote yet.", own_offer=None, group="fees",
                manual_seconds=42, assisted_seconds=31)
    result = summarize(map(json.dumps, [wrong, held]))
    assert result["wrong_share_of_reads"] == 1
    assert result["by_group"]["fees"]["held"] == 1
    assert result["median_manual_minus_assisted_seconds"] == 4
    assert summarize([json.dumps(held)])["wrong_share_of_reads"] is None
    assert "private-" not in json.dumps(result) and "copper" not in json.dumps(result)


@pytest.mark.parametrize("update", [
    {"currency": "TWD"},
    {"target": True}, {"manual_seconds": 4}, {"own_offer": float("nan")}, {"group": "supplier name"},
    {"assisted_seconds": -2, "manual_seconds": 1}, {"ceiling": 1}, {"name": "extra private field"},
])
def test_reject_invalid_records(update):
    with pytest.raises(ValueError):
        summarize([json.dumps(dict(example(), **update))])


@pytest.mark.parametrize("update", [{"id": "duplicate-message"}, {"text": "Duplicate ID"}])
def test_reject_duplicate_items(update):
    with pytest.raises(ValueError, match="line 2"):
        summarize(map(json.dumps, [example(), dict(example(), **update)]))


def test_reject_duplicate_label():
    with pytest.raises(ValueError, match="line 1"):
        summarize([json.dumps(example())[:-1] + ', "own_offer": null}'])


def test_cli_rejects_bad_json_without_echoing_private_data(tmp_path):
    path = tmp_path / "quotes.private.jsonl"
    path.write_text(json.dumps(example()) + '\n{"unredacted": "private-message"', encoding="utf-8")
    result = subprocess.run([sys.executable, str(ROOT / "scripts/quote_pilot.py"), str(path)],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode != 0 and not result.stdout
    assert "line 2" in result.stderr and "private-message" not in result.stderr


def test_technical_reference_links_and_offline_example():
    assert preflight._ok(preflight.check_files(ROOT, preflight.documentation_paths()))
    sample = ROOT / "data/eval/quote_pilot_examples.jsonl"
    assert summarize(sample.read_text(encoding="utf-8").splitlines())["outcomes"] == {
        "correct": 2, "wrong": 0, "missed": 0, "held": 2,
    }
