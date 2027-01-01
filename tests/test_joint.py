"""Supplier linkage, projected-node isolation and independent replay of every joint decision."""

import csv
import gzip
import json
from pathlib import Path

import pytest

from research.joint_study import MODES, PANELS, NEW_PANELS, SEATS, assignments, condition, summarize
from src.engine.joint import EVENTS, JointMenus, likelihood, load_joint
from src.engine.v3 import State
from src.pilot.card import render
from src.pilot.loop import QuoteLoop, SupplierSession
from src.pilot.verify import verify
from tests.test_drift import bid, close, order

KEYS = {"A": "north-co", "B": "river-co", "C": "green-co"}


def evidence(pairs=10):
    return [("A", ("price", 20, "cut0")), ("B", ("price", 20, "split"))] * pairs


def test_probabilities_and_common_support():
    counts, patient = load_joint()
    for mode in ("price", "slack"):
        assert all(k[:2] in patient[mode] for k in patient[mode])
        for gap in counts["rc2"][mode]:
            for column in zip(*(likelihood((mode, int(gap), e)) for e in EVENTS), strict=True):
                assert sum(column) == pytest.approx(1)
    assert JointMenus(evidence(1)).market == "rc2"


def test_two_identical_quotes_and_one_private_history_per_supplier():
    s = State(1000, 1200, (1200,) * 4)
    m = JointMenus(evidence())
    assert m.assess("A", s, ())["selected"] == "hold"
    assert m.assess("B", s, ())["selected"] == "rounded"
    assert m.for_seller("A", s, ()).menu(s, ()) != m.for_seller("B", s, ()).menu(s, ())
    other = JointMenus([("B" if k == "A" else "A", obs) for k, obs in evidence()])
    assert other.assess("B", s, ()) == m.assess("A", s, ())
    assert m.assess("C", s, ())["weight"] == 0
    # A counter in the current supplier's branch changes its own forecast only.
    m = JointMenus(evidence(6))
    before = m.explain()
    assert m.assess("C", s, ())["selected"] == "rc2"
    assert m.assess("C", s.after(800, 900), ())["selected"] == "rounded"
    assert m.assess("C", s.declined(800), ())["current"] is None
    assert m.explain() == before
    m.assess("A", s, ())["local"].clear()
    assert m.explain() == before and len(m.assess("A", s, ())["local"]) == 5


def test_cross_order_mapping_after_seat_rotation_and_no_identity_export():
    session = SupplierSession(demo=True)
    keys = dict(KEYS)
    args = order(1)
    loop = session.start(*args, supplier_keys=keys)
    keys["C"] = "different-co"
    sent = bid(loop)
    loop.receive(sent, clock=0, at=args[2], event="counter", price=900)
    assert loop.current()["market"]["suppliers"]["C"]["matched"] == 1
    assert session.evidence()["n"] == 0
    with pytest.raises(ValueError):
        session.finish()
    close(loop)
    session.finish()
    with pytest.raises(ValueError, match="duplicate"):
        session.start(*args, supplier_keys=KEYS)
    rotated = dict(A=KEYS["C"], B=KEYS["A"], C="new-co")
    next_loop = session.start(*order(2), supplier_keys=rotated)
    saved = next_loop.explain()
    assert saved["market"]["samples"] == {"A": 1}
    assert saved["market"]["suppliers"]["C"]["matched"] == 0
    assert verify(json.loads(json.dumps(saved))) == 1
    assert all(x not in json.dumps(saved) for x in (*KEYS.values(), "new-co"))
    assert "市場和各家供應商" in render(saved)
    assert next_loop.current()["market"] == saved["market"]
    saved["audit"]["inputs"]["market_history"][0][0] = "B"
    with pytest.raises(ValueError, match="mismatch"):
        verify(saved)


def test_projected_and_real_routes_replay_and_permission_checks():
    snap, plan, now = order(0)
    model = JointMenus(evidence())
    plan.update(strategy="joint", max_extra=50000)
    p = plan["offers"]["C"]
    p.update(reply_seconds=0, hold="confirmed", late_seconds=300, late_bps=5000, refusal_bps=2000)
    loop = QuoteLoop(snap, plan, now, demo=True, market=model)
    report = loop.explain()
    assert verify(report) == 1
    rows = [r for r in report["audit"]["ranking"] if r["bid"]]
    assert len({r["supplier_read"]["selected"] for r in rows}) > 1
    assert any("supplier_read" in b["then"] for r in rows for b in r["branches"] if "then" in b)
    rows[0]["supplier_read"]["selected"] = "invented"
    with pytest.raises(ValueError):
        verify(report)
    loop.receive(bid(loop), clock=0, at=now, event="decline")
    assert loop.current()["market"]["suppliers"]["C"]["current"] is None
    assert verify(loop.explain()) == 1
    close(loop)
    assert loop.first_reply is None


@pytest.mark.parametrize("keys", [None, {"A": "one"}, dict(KEYS, C=KEYS["B"]), dict(KEYS, C=" ")])
def test_missing_or_ambiguous_linkage_fails_before_learning(keys):
    session = SupplierSession(demo=True)
    with pytest.raises(ValueError, match="stable supplier"):
        session.start(*order(5), supplier_keys=keys)
    assert session.evidence()["n"] == 0


@pytest.mark.parametrize(
    "history",
    [[["A", ["price", True, "walk"]]], [["private", None]], [["A", ["price", 5, "bad"]]], [[None, None]] * 25],
)
def test_invalid_audit_history(history):
    with pytest.raises(ValueError):
        JointMenus.restore(history)


def test_stable_tactic_is_independent_of_seat_and_reverses_only_for_one_supplier():
    def labels(mode, i):
        ids = assignments(6501, i)
        case = condition(mode, 6501, i, ids)
        return {identity: case.vendors[seat].tactic for seat, identity in zip(SEATS, ids, strict=True)}

    assert len({assignments(6501, i) for i in range(24, 104)}) == 6
    assert labels("mixed", 24) == labels("mixed", 100)
    assert sum(k != labels("single", 64)[i] for i, k in labels("single", 63).items()) == 1


def test_recent_counter_evidence_can_override_market_without_leaking_to_rivals():
    h = [("C", ("price", 20, "cut0"))] * 10 + [("A", ("price", 20, "split")), ("B", ("price", 20, "split"))]
    model = JointMenus(h)
    s = State(1000, 1200, (1200,) * 4)
    assert model.market == "rounded" and model.supporters == {"A", "B"}
    assert model.assess("C", s, ())["selected"] == "hold"
    assert model.assess("C", s, ())["conflict"]
    assert model.assess("A", s, ())["weight"] == 0
    assert model.assess("A", s.after(800, 995), ())["conflict"]
    assert model.assess("B", s, ())["weight"] == 0
    assert not JointMenus([("A", ("price", 20, "split"))] * 8).assess("A", s, ())["corroborated"]


@pytest.mark.parametrize("suffix,panels", [("", PANELS), ("_follow", NEW_PANELS)])
def test_saved_policy_and_costs_use_only_prior_orders(suffix, panels):
    saved = json.loads(Path(f"results/joint{suffix}.json").read_text())
    with gzip.open(f"results/joint{suffix}.csv.gz", "rt") as f:
        reader = csv.DictReader(f)
        for start in panels:
            for mode in MODES:
                groups = []
                for seed in range(start, start + 16):
                    past = []
                    group = []
                    for i in range(128):
                        r = next(reader)
                        ids = assignments(seed, i)
                        assert (r["ids"], r["mode"], int(r["seed"]), int(r["index"])) == (ids, mode, seed, i)
                        aliases = dict(zip(ids, SEATS, strict=True))
                        model = JointMenus([(aliases.get(k), obs) for k, obs in past], consensus=bool(suffix))
                        assert model.market == r["joint"]
                        for s in SEATS:
                            assert r[s] == model.assess(s, None, ())["selected"]
                        obs = None if r["contact"] == "-" else (r["terms"], int(r["gap"]), r["event"])
                        past = (past + [(r["contact"], obs)])[-24:]
                        group.append(r)
                    groups.append(group)
                assert summarize(groups, mode) == saved[f"{start}-{mode}"]
        assert next(reader, None) is None


def test_joint_demo_on_desktop_and_phone():
    from playwright.sync_api import sync_playwright
    from research.joint_demo import build

    path = Path("docs/demo/joint.html").resolve()
    assert path.read_text() == build()
    with sync_playwright() as client:
        browser = client.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(path.as_uri())
        for width in (320, 768, 1080):
            page.set_viewport_size({"width": width, "height": 950})
            for mode in MODES:
                page.select_option("#mode", mode)
                page.locator("#index").fill("1")
                assert page.locator("#evidence li").count() == 0
                page.locator("#reverse").click()
                assert page.locator("#number").inner_text() == "第 65 筆"
                assert page.locator("#evidence li").count() == 24
                assert page.locator("#vendors article").count() == 3
                assert page.locator(".strip i").count() == 5 * 128
                page.locator("#change").click()
                page.locator("details").evaluate("el=>el.open=true")
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        browser.close()
        assert not errors
