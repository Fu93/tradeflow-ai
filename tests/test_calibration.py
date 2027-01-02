"""The gate must use only prior, public evidence and reconcile to paired simulation bills."""

from collections import Counter
from hashlib import sha256
import json
from statistics import fmean

import pytest

from research.calibration_data import AUDIT
from research.calibration_diagnosis import ROOT, diagnose, load_pairs
from research.calibration_study import ARMS, CASES, ORDERS, PANELS, STREAMS, load, stream, summary
from research.train_calibration import SEEDS, encode, fit, fit_group
from src.engine.calibration import ARTIFACT, DIGEST, CalibratedMenus, estimate
from src.engine.trace import decision_rates
from src.pilot.card import render
from src.pilot.loop import CalibratedSession, QuoteLoop
from src.pilot.verify import verify
from tests.test_drift import close, order
from tests.test_payoff import history


def sample(event="split", fee=75):
    snap, plan, now = order(0)
    return QuoteLoop(
        snap, dict(plan, strategy="calibrated", exit_cost=fee), now, demo=True, market=CalibratedMenus(history(event))
    )


def test_declines_profitable_looking_move_when_exit_charge_reverses_it():
    q = sample()
    d = q.explain()
    r = d["payoff"]
    c = r["calibration"]
    assert r["value"]["net"] > 0 and c["saving"] > 0 and c["net"] < 0
    assert c["reason"] == "cost" and not r["take"] and r["reason"] == "stop"
    assert d["suggestion"]["price"] == r["safe"]["price"] == 878
    assert r["read"]["price"] == 829 and q.current()["payoff"] == r
    assert c["loss_probability"] * c["loss_when_worse"] == pytest.approx(c["loss"])
    assert c["net"] == pytest.approx(c["gain"] - c["loss"] - c["extra_exits"] * 7500)
    assert c["worst_five"] > c["loss_when_worse"]
    assert c["n"] == 2236 and c["version"] == DIGEST and verify(d) == 1
    assert decision_rates(d)["components"]
    assert "歷史核對" in render(d) and "最差 5%" in render(d)
    q.current()["payoff"]["calibration"]["gain"] = 0
    assert q.explain() == d
    c["net"] += 1
    with pytest.raises(ValueError):
        verify(d)


def test_calibrated_loop_reconsiders_after_a_real_counter():
    q = sample("cut1")
    assert q.current()["payoff"]["reason"] == "same"
    q.receive(q.ranked[0].proposal, clock=0, at=q.pos.timing.now, event="counter", price=904)
    d = q.explain()
    c = d["payoff"]["calibration"]
    assert c["group"] == "later/switch/hold" and c["reason"] == "supported"
    assert c["saving"] > c["cash_se"] and c["net"] > c["net_se"]
    assert d["suggestion"]["seller"] == d["payoff"]["read"]["seller"] != d["payoff"]["safe"]["seller"]
    assert d["payoff"]["take"] and verify(json.loads(json.dumps(d))) == 1
    assert "歷史分組只記錄已判定的打法" in render(d)


def test_session_only_learns_from_closed_orders():
    session = CalibratedSession(demo=True)
    snap, plan, now = order(0)
    keys = {k: "private-supplier-" + k for k in plan["offers"]}
    loop = session.start(snap, plan, now, supplier_keys=keys)
    assert loop.strategy == "calibrated" and loop.explain()["payoff"]["reason"] == "no_read"
    with pytest.raises(ValueError):
        session.finish()
    assert not session.evidence()["history"]
    close(loop)
    session.finish()
    assert len(session.evidence()["history"]) == 1 and "private-supplier" not in json.dumps(session.evidence())


@pytest.mark.parametrize(
    "key,reason",
    [
        ("no/such/group", "sparse"),
        ("first/switch/clearance+patient", "sparse"),
        ("first/lower/clearance", "uncertain"),
        ("first/lower/rounded", "cost"),
        ("later/lower/hold", "supported"),
    ],
)
def test_different_reasons_to_stop(key, reason):
    c = estimate(key, 99000, 7500)
    assert c["reason"] == reason
    if reason == "sparse":
        assert "saving" not in c
    if reason == "uncertain":
        assert c["net"] > 0 and c["saving"] > 0 and min(c["net"] - c["net_se"], c["saving"] - c["cash_se"]) <= 0


def test_price_scale_and_exit_covariance():
    x = estimate("later/lower/patient", 99000, 7500)
    y = estimate(x["group"], 198000, 15000)
    for k in ("cash_se", "net_se", "charge", "gain", "loss", "saving", "worst_five"):
        assert y[k] == pytest.approx(2 * x[k])
    assert x["reason"] == y["reason"] and x["loss_probability"] == y["loss_probability"]
    # Repeated variants of a seed stay together. Perfect covariance cancels the charged variation.
    pairs = [dict(seed=i, saving=i * 100, direct=1000, extra_exits=i) for i in (0, 1)]
    a, b = fit_group(pairs), fit_group(4 * pairs)
    for k in ("var_saving", "var_exits", "covariance"):
        assert a[k] == pytest.approx(b[k])
    assert a["var_saving"] + 0.01 * a["var_exits"] - 0.2 * a["covariance"] == pytest.approx(0)


def test_calibration_inputs_are_past_and_refit_byte_for_byte():
    heldout = {b + i for b in PANELS for i in range(STREAMS)}
    assert len(SEEDS) == len(set(SEEDS)) == 48 and not heldout.intersection(SEEDS)
    with pytest.raises(ValueError):
        fit([dict(seed=PANELS[0])])
    rows = list(load_pairs())
    assert len(rows) == 18491 and len({(r["seed"], r["mode"], r["idx"], r["clock"]) for r in rows}) == len(rows)
    assert encode(fit(rows)) == ARTIFACT.read_bytes()
    assert sha256(ARTIFACT.read_bytes()).hexdigest() == DIGEST
    # Mutating privileged labels must not change which examples enter each bucket.
    assert encode(fit([dict(r, hit=not r["hit"], mode="hidden") for r in rows])) == ARTIFACT.read_bytes()


def test_original_diagnostic_reconciles_invoices_and_prior_audit():
    rows = list(load_pairs())
    for row in rows:
        for k in ("safe", "read"):
            r = row[k]
            assert r["rate_error"] + r["continuation_error"] == pytest.approx(r["actual"] - r["expected"], abs=1e-7)
        assert row["saving"] == row["safe"]["actual"] - row["read"]["actual"]
        assert row["extra_exits"] == row["read"]["walks"] - row["safe"]["walks"]
    d = diagnose(rows)
    assert d == json.loads((ROOT / "calibration_diagnosis.json").read_text())
    old = json.loads((ROOT / "decision_audit.json").read_text())
    assert d["correct"]["n"] == old["changed_by_hit"]["correct"]["n"]
    assert d["chosen"]["realized"] == pytest.approx(old["aggregate"]["realized_usd"])
    matched = [r for r in rows if r["first"] and r["seed"] in AUDIT]
    assert len(matched) == old["aggregate"]["changed"]


def test_study_panel_math_and_first_trajectory():
    rows = list(load())
    report = json.loads((ROOT / "calibration.json").read_text())
    assert summary(rows) == report
    assert len(rows) == len(CASES) * len(PANELS) * STREAMS * ORDERS
    assert stream((CASES[0], PANELS[0], ARMS)) == rows[:ORDERS]
    for base in PANELS:
        b = report["panels"][str(base)]
        seeds = range(base, base + STREAMS)
        panel = [r for r in rows if r["seed"] in seeds]
        assert Counter(r["seed"] for r in panel) == dict.fromkeys(seeds, ORDERS * len(CASES))
        for arm in ARMS[:-1]:
            delta = fmean(r[arm + "_cents"] - r["calibrated_cents"] for r in panel) / 100
            assert b["all"]["savings"][arm]["mean"] == pytest.approx(delta)
    assert all((r["calibrated_reason"] == "supported") == bool(r["calibrated_take"]) for r in rows)
    assert all(r["calibrated_forecast"] is None or r["calibrated_turn"] >= 0 for r in rows)


def test_exploratory_buffer_replay_is_paired():
    import csv
    import gzip
    from research.calibration_ablation import block, compare

    with gzip.open(ROOT / "calibration_ablation.csv.gz", "rt") as f:
        rows = [{k: (v if k == "mode" else int(v)) for k, v in r.items()} for r in csv.DictReader(f)]
    assert block((CASES[0], PANELS[0])) == rows[:ORDERS]
    assert compare(rows, load()) == json.loads((ROOT / "calibration_ablation.json").read_text())
    rows[0]["index"] = 1
    with pytest.raises(ValueError):
        compare(rows, load())


def test_public_demo_replays_every_fee_and_market_at_mobile_width():
    from playwright.sync_api import sync_playwright
    from research.calibration_demo import PAGE, build
    from research.calibration_example import example

    assert PAGE.read_text() == build()
    predictions = {fee: example(fee) for fee in (0, 20, 50, 75, 125, 175)}
    with sync_playwright() as api:
        browser = api.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(PAGE.as_uri())
        for width in (320, 768, 1280):
            page.set_viewport_size({"width": width, "height": 900})
            assert page.locator("#fees button").count() == len(predictions)
            for fee, record in predictions.items():
                page.locator(f'#fees button[value="{fee}"]').click()
                price = record["suggestion"]["price"]
                assert f"${price / 100:.2f}" in page.locator("#case h3").inner_text()
                if c := record["payoff"].get("calibration"):
                    assert f"${abs(c['net']) / 100:.2f}" in page.locator("#case").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            for kind, rate in (("repeat", "2.7%"), ("new", "34.4%"), ("all", "34.3%"), ("raise", "36.3%")):
                page.select_option("#follow", kind)
                assert rate in page.locator("#outcomes").inner_text()
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            for market in ("primary", "all", *CASES):
                page.select_option("#market", market)
                assert page.locator("#results tr").count() == 3
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
            assert not errors
        browser.close()
