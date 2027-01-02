"""Chronological prediction, fallback, audit replay and paired accounting."""

import csv
import gzip
import json
from itertools import combinations
from math import prod
from pathlib import Path

import pytest

from research.trust_study import CASES, PANELS, SEATS, assignments, market, paired_roles, summarize, stream
from src.config.heuristics import JOINT_LOCAL_RESET, JOINT_PRIOR
from src.engine.closing import ClosingMenus
from src.engine.joint import JointMenus, likelihood, predict, update
from src.engine.trust import TrustMenus, score
from src.engine.v3 import State
from src.pilot.card import render
from src.pilot.loop import TrustSession, QuoteLoop
from src.pilot.verify import verify
from tests.test_drift import bid, close, order
from tests.test_joint import KEYS

SPLIT = ("price", 20, "split")
TINY = ("price", 20, "cut0")
S = State(1000, 1200, (1200,) * 4)


def test_score_order_and_best_whole_comparator():
    h = [("A", SPLIT), ("A", TINY), ("B", TINY), ("A", SPLIT), ("A", TINY), ("A", SPLIT)]
    t = score(h, "A")
    w = JOINT_PRIOR
    for obs in [SPLIT, TINY, None]:
        w = update(w, obs, JOINT_LOCAL_RESET)
    p = predict(w, JOINT_LOCAL_RESET)
    assert t["scores"][0]["index"] == 3
    assert t["scores"][0]["prediction"] == pytest.approx(sum(a * b for a, b in zip(p, likelihood(SPLIT), strict=True)))
    assert score(h[:4], "A")["scores"][0]["prediction"] == t["scores"][0]["prediction"]
    rates = [likelihood(o) for _, o in h[3:]]
    best = max(
        prod(v[0] for v in rates), *(prod((v[i] + v[j]) / 2 for v in rates) for i, j in combinations(range(5), 2))
    )
    assert t["ratio"] == pytest.approx(prod(r["prediction"] for r in t["scores"]) / best)
    assert len(t["totals"]) == 11
    assert t == score([("B", SPLIT) if k == "B" else (k, o) for k, o in h], "A")


def test_confident_candidate_can_still_be_blocked_and_resume():
    h = [("A", SPLIT)] * 4
    candidate = JointMenus(h).assess("A", S, ())
    assert candidate["selected"] == "rounded"
    model = TrustMenus(h)
    assert model.assess("A", S, ())["decision"] == "abstain"
    assert isinstance(model.for_seller("A", S, ()), ClosingMenus)
    assert TrustMenus(h + [("A", SPLIT)]).assess("A", S, ())["decision"] == "supplier"
    model = TrustMenus(h * 2)
    assert model.assess("A", S, ())["decision"] == "both"
    assert model.assess("C", S, ())["decision"] == "market"
    old = TrustMenus(h * 2 + [(None, None)] * 6)
    assert old.shared["reason"] == old.individual_scores["A"]["reason"] == "stale"
    assert old.assess("A", S, ())["selected"] == "rc2"
    assert TrustMenus(old.history + (("A", SPLIT),)).assess("A", S, ())["selected"] == "rounded"


def test_single_warning_veto_is_private_and_projected_replies_never_change_record():
    h = [("A", SPLIT)] * 8
    model = TrustMenus(h)
    before = model.explain()
    r = model.assess("A", S.after(800, 995), ())
    assert (r["candidate"], r["decision"], r["selected"]) == ("rounded", "counter", "rc2")
    assert model.assess("B", S, ())["selected"] == "rounded"
    assert model.assess("A", S.after(800, 900), ())["selected"] == "rounded"
    assert model.assess("A", S.declined(800), ())["decision"] == "refusal"
    assert model.assess("A", S.after(800, 995).declined(810), ())["selected"] == "rc2"
    assert model.assess("A", S, ())["selected"] == "rounded"
    assert model.explain() == before
    before["test"]["market"]["scores"].clear()
    assert model.explain()["test"]["market"]["scores"]
    assert TrustMenus(h + [("A", TINY)]).assess("A", S, ())["decision"] == "recent"


def test_history_can_look_consistent_without_beating_random_pair():
    model = TrustMenus([("A", TINY), ("B", TINY)] * 7)
    assert model.shared["reason"] == "unproven" and model.market == "hold"
    r = model.assess("C", S, ())
    assert r["candidate"] == "hold" and r["selected"] == "rc2"


def test_live_session_across_changing_aliases_and_tamper_detection():
    session = TrustSession(demo=True)
    for i in range(6):
        args = order(i)
        loop = session.start(*args, supplier_keys=KEYS)
        loop.receive(bid(loop), clock=0, at=args[2], event="counter", price=900)
        assert session.evidence()["n"] == i
        close(loop)
        session.finish()
    loop = session.start(*order(7), supplier_keys={"A": KEYS["C"], "B": KEYS["B"], "C": "new"})
    report = json.loads(json.dumps(loop.explain()))
    assert report["market"]["suppliers"]["A"]["decision"] == "supplier"
    assert report["market"]["suppliers"]["C"]["decision"] == "abstain"
    assert all(x not in json.dumps(report) for x in KEYS.values())
    assert report["strategy"] == "trust" and verify(report) == 1
    assert "預測贏過對照" in render(report)
    report["market"]["test"]["suppliers"]["A"]["scores"][0]["prediction"] = 1.0
    with pytest.raises(ValueError, match="mismatch"):
        verify(report)


def test_consistent_strategy_and_live_replay():
    snap, plan, now = order(0)
    plan["strategy"] = "trust"
    with pytest.raises(ValueError):
        QuoteLoop(snap, plan, now, demo=True, market=JointMenus([]))
    loop = QuoteLoop(snap, plan, now, demo=True, market=TrustMenus([("C", SPLIT)] * 8))
    loop.receive(bid(loop), clock=0, at=now, event="counter", price=995)
    record = loop.explain()
    assert verify(record) == 1
    assert record["market"]["suppliers"]["C"]["decision"] == "counter"
    assert "本單首次還價與預測衝突" in render(record)


def test_controls_keep_same_multiset_but_break_identity():
    all_roles = {}
    for mode in ("fixed", "shuffled"):
        seen = set()
        for i in range(24, 104):
            ids = assignments(6901, i)
            case = market(mode, 6901, i, ids)
            profile = {key: case.vendors[seat].tactic for key, seat in zip(ids, SEATS, strict=True)}
            assert sorted(profile.values()) == ["hold", "patient", "rounded"]
            seen.add(tuple(sorted(profile.items())))
        all_roles[mode] = len(seen)
    assert all_roles == {"fixed": 1, "shuffled": 6}


def test_saved_costs_and_reproduce_selected_stream():
    report = json.loads(Path("results/trust.json").read_text())
    with gzip.open("results/trust.csv.gz", "rt") as f:
        reader = csv.DictReader(f)
        for panel in PANELS:
            for mode in CASES:
                groups = []
                for seed in range(panel, panel + 16):
                    rows = [next(reader) for _ in range(128)]
                    assert all(
                        (r["mode"], int(r["seed"]), int(r["index"]), r["ids"]) == (mode, seed, i, assignments(seed, i))
                        for i, r in enumerate(rows)
                    )
                    if mode == "loss" and seed == panel:
                        assert rows == [{k: str(v) for k, v in r.items()} for r in stream((mode, seed))]
                    groups.append(rows)
                summary = summarize(groups, mode)
                if mode == "fixed":
                    fixed = groups
                if mode == "shuffled":
                    summary["fixed_minus_shuffled"] = paired_roles(fixed, groups)
                assert report[f"{panel}-{mode}"] == summary
        assert next(reader, None) is None


def test_offline_replay():
    from playwright.sync_api import sync_playwright
    from research.trust_demo import build

    path = Path("docs/demo/trust.html").resolve()
    assert path.read_text() == build()
    with sync_playwright() as client:
        browser = client.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(path.as_uri())
        for width in (320, 768, 1080):
            page.set_viewport_size({"width": width, "height": 960})
            for mode in CASES:
                page.select_option("#mode", mode)
                page.locator("#index").fill("1")
                assert page.locator("#evidence li").count() == 0
                page.locator("#reverse").click()
                assert page.locator("#number").inner_text() == "第 65 筆"
                assert page.locator("#vendors article").count() == 3
                assert page.locator(".strip i").count() == 3 * 128
                page.locator("details").evaluate("el=>el.open=true")
                assert page.locator("#evidence li").count() >= 12
                for button in ("stop", "resume"):
                    if page.locator("#" + button).is_enabled():
                        page.locator("#" + button).click()
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        browser.close()
        assert not errors


def test_label_counts_are_post_hoc_and_reconcile_with_paired_study():
    from research.trust_labels import count

    labels = json.loads(Path("results/trust_labels.json").read_text())
    assert count() == labels
    report = json.loads(Path("results/trust.json").read_text())
    for mode in CASES:
        c = labels[mode]
        groups = [report[f"{p}-{mode}"]["stress"]["routes"] for p in PANELS]
        assert c["seats"] == sum(g["n"] for g in groups)
        assert c["individual"] == sum(g["supplier"] + g["both"] for g in groups)
        assert c["trust"] == c["individual"] + sum(g["market"] for g in groups)
        assert c["joint"] == sum(g["joint"] for g in groups)
        assert c["candidate"] == c["seats"] - sum(g["base"] for g in groups)
