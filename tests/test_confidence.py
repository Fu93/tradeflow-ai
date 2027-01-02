"""Adaptive bid selection, auditable public inputs and matched frozen results."""

import csv
import gzip
import json
from pathlib import Path

import pytest

from research.confidence_demo import CASES, build, example
from research.confidence_study import ARMS, BATCHES, MODES, N, summarize
from research.reading_demo import start
from src.engine.confidence import ConfidenceMenus, assess_cell
from src.engine.reading import ReadingMenus
from src.engine.v3 import State
from src.pilot.card import render
from src.pilot.review import response_model
from src.pilot.verify import verify


def test_thresholds_and_sampling_noise():
    # Constant paired gain, exactly on both bias limits.
    totals = [150, 30, 45, 1.5, 60, 15, 75, 22.5, 90]
    assert assess_cell(None)["reason"] == "few_cases"
    assert assess_cell([149, *totals[1:]])["reason"] == "few_cases"
    assert assess_cell(totals)["reason"] == "validated"
    noisy = totals.copy()
    noisy[3] = 90
    assert assess_cell(noisy)["reason"] == "uncertain"
    totals[7] += 1
    assert assess_cell(totals)["reason"] == "bias"
    totals[6] += 1
    assert assess_cell(totals)["reason"] == "both_optimistic"
    assert assess_cell(totals, guard=False)["choice"] == "ev"


def test_live_read_can_lose_confidence_even_after_successful_validation():
    model = ConfidenceMenus()
    ev, reader = ReadingMenus(False), ReadingMenus()
    s = State(1000, 1200, (1200,) * 4)
    for base in (s, s.declined(800), s.declined(800).after(850, 920)):
        assert model.menu(base, ()) == ev.menu(base, ())
    t = s.after(800, 900)
    assert model.assess(t, 810, ())["choice"] == "reader"
    assert model.forecast(t, 810, ()) == reader.forecast(t, 810, ()) != ev.forecast(t, 810, ())
    u = t.after(810, 850)
    assert model.assess(u, 810, ())["reason"] == "few_cases"
    assert model.forecast(u, 810, ()) == ev.forecast(u, 810, ())
    assert model.assess(u, 833, ())["choice"] == "reader"
    assert model.assess(u, 833, ("delivery",))["mode"] == "slack"
    assert model.menu(t.after(810, 900), ()) == ()
    assert model.assess(t, 810, ("volume",))["choice"] == "unsupported"


@pytest.mark.parametrize("reply,reason", [(900, "validated"), (920, "uncertain"), (850, "bias"), (810, "few_cases")])
def test_actual_reply_reprices_and_audit_detects_tampering(reply, reason):
    loop = start("adaptive")
    assert loop.current()["confidence"]["reason"] == "no_history"
    sent = loop.ranked[0].proposal
    state = loop.receive(sent, clock=1, at=loop.pos.timing.now, event="counter", price=reply)
    assert state["confidence"]["reason"] == reason
    saved = loop.explain()
    assert saved["confidence"] == state["confidence"] == saved["audit"]["ranking"][0]["confidence"]
    assert "逐筆檢查讀牌" in render(saved)
    assert verify(saved) == 1
    saved["audit"]["ranking"][0]["confidence"]["n"] += 1
    with pytest.raises(ValueError, match="Decision mismatch"):
        verify(saved)


def test_screened_bids_are_explained_and_cannot_be_sent():
    loop = start("adaptive")
    sent = next(d.proposal for d in loop.ranked if d.proposal.move.seller == "C" and d.proposal.move.price == 750)
    loop.receive(sent, clock=1, at=loop.pos.timing.now, event="counter", price=878)
    saved = loop.explain()
    row = next(r for r in saved["audit"]["unsupported"] if r["seller"] == "C" and r["price"] == 750)
    assert row["reason"] == "both_optimistic" and verify(saved)
    assert "兩種方法都過度高估" in render(saved)
    with pytest.raises(ValueError, match="Unranked"):
        loop.receive(sent, clock=2, at=loop.pos.timing.now, event="deal")
    assert response_model("ev").forecast(loop.pos.board.check(sent.move).local, 750, ())


def test_confirmed_refusal_and_expiry():
    held = example("adaptive", 800, None, 0)
    assert "C" in held["quotes"]
    assert all(
        r["confidence"]["reason"] == "refusal" for r in held["audit"]["ranking"] if r["seller"] == "C" and r["bid"]
    )
    assert example("adaptive", 800, None, 300)["excluded"]["C"] == "expired"


def test_saved_paired_costs_and_usage():
    report = json.loads(Path("results/confidence.json").read_text())
    audit = json.loads(Path("results/confidence_audit.json").read_text())
    with gzip.open("results/confidence.csv.gz", "rt") as f:
        rows = csv.reader(f)
        next(rows)
        for start_seed in BATCHES:
            for mode in MODES:
                name = f"{start_seed}-{mode}"
                groups = []
                counts = 0
                for seed in range(start_seed, start_seed + 16):
                    group = []
                    for i in range(N):
                        arms = set()
                        for _ in ARMS:
                            m, s, j, a, *vals = next(rows)
                            assert (m, int(s), int(j)) == (mode, seed, i)
                            arms.add(a)
                            if a in ("adaptive", "switch"):
                                assert int(vals[-2]) + int(vals[-1]) == int(vals[4])
                            if a == "adaptive":
                                counts += int(vals[-2])
                            group.append((m, seed, i, a, *map(int, vals[:5]), *vals[5:]))
                        assert arms == set(ARMS)
                    groups.append(group)
                for arm in ARMS[:-1]:
                    assert summarize(groups, arm) == report[name][arm]
                for arm in ARMS:
                    costs = sorted(r[4] for group in groups for r in group if r[3] == arm)
                    assert sum(costs[-51:]) / 5100 == pytest.approx(audit[name]["most_expensive_5pct"][arm])
                assert report[name]["adaptive_stats"]["trusted"] == counts == audit[name]["bid_reasons"]["validated"]
                assert report[name]["ev"]["worst5"] == audit[name]["added_cost_vs_ev"]["adaptive"]["worst5"]
        assert next(rows, None) is None


def test_probe_reproduces_shift():
    from research.confidence_probe import summarize as probe

    saved = json.loads(Path("results/confidence_probe.json").read_text())
    for tactic in ("original", "hold"):
        assert saved[tactic] == probe(tactic)
    assert saved["original"]["groups"]["reader"]["ci"][0] > 0 > saved["hold"]["groups"]["reader"]["ci"][1]


def test_offline_demo():
    from playwright.sync_api import sync_playwright

    path = Path("docs/demo/confidence.html").resolve()
    assert path.read_text() == build()
    with sync_playwright() as client:
        browser = client.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(path.as_uri())
        for width in (320, 768, 1024):
            page.set_viewport_size({"width": width, "height": 900})
            for i in range(len(CASES)):
                page.locator("nav button").nth(i).click()
                panel = page.locator("#results>section:visible")
                assert panel.count() == 1 and panel.locator("article").count() == 3
                panel.locator("details").evaluate_all("(rows) => rows.forEach(el=>el.open=true)")
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        assert not errors
        browser.close()
