"""Safety, attribution and replay of the quote-response loop."""

from copy import deepcopy
from dataclasses import replace
import csv
import gzip
import json
from pathlib import Path

import pytest
from research.reading_study import ARMS, BATCHES, MODES, N, summarize
from src.engine.exchange import Negotiator
from src.engine.reading import ReadingMenus, load_reading, signal
from src.engine.timing import Window
from src.engine.v3 import State
from src.pilot.__main__ import DEMO
from src.pilot.card import render
from src.pilot.loop import QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify


@pytest.fixture
def order():
    s = json.loads(DEMO.read_text())
    plan = s["plan"]
    plan["strategy"] = "reader"
    for offer in plan["offers"].values():
        offer.update(reply_seconds=0, hold="confirmed")
    return s["snapshot"], plan, s["as_of"]


def test_shared_action_support_and_observable_signals():
    assert [signal(1000, 800, p) for p in (1000, 990, 910, 900, 850)] == ["stall", "small", "partial", "split", "large"]
    for table in load_reading().values():
        assert all(k[:2] in table and sum(c[1:8]) <= c[0] and c[0] >= 60 for k, c in table.items())
    ev, reader = ReadingMenus(False), ReadingMenus()
    base = State(1000, 1200, (1200,) * 4)
    assert reader.menu(base, ()) == ev.menu(base, ())
    a, b = base.after(800, 900), State(910, 1200, (1200,) * 4).after(800, 900)
    assert ev.menu(a, ()) == ev.menu(b, ())
    assert reader.menu(a, ()) != reader.menu(b, ())
    assert reader.menu(base.declined(800), ()) == ev.menu(base.declined(800), ())


@pytest.mark.parametrize("strategy", ["rc2", "reader", "ev"])
def test_plain_refusal_survives_replay_without_locked_unaccepted_concession(order, strategy):
    snap, p, t = order
    p["offers"]["C"]["terms"]["lead_days"] = 10
    loop = QuoteLoop(snap, dict(p, strategy=strategy), t, demo=True)
    sent = next(d.proposal for d in loop.ranked if d.proposal.bundle and d.proposal.move.bid)
    assert sent.move.seller == "C"
    data = loop.receive(sent, clock=1, at=t, event="decline")
    assert data["clock"] == 2 and data["as_of"] == t
    assert loop.pos.locked["C"] == ()
    assert data["profiles"]["C"]["evidence"][0]["signal"] == "decline"
    assert all(d.proposal.move.seller != "C" or d.proposal.move.price > sent.move.price for d in loop.ranked)
    with pytest.raises(ValueError):
        loop.pos.check(sent)
    with pytest.raises(ValueError):
        loop.receive(sent, clock=1, at=t, event="decline")
    saved = loop.explain()
    assert verify(saved) == 1
    p["offers"]["C"].update(history=[[sent.move.price, 1000]], declines=[0])
    p.update(clock=2, strategy=strategy)
    assert review(snap, p, t, demo=True)["suggestion"] == saved["suggestion"]


@pytest.mark.parametrize(
    "event,price,hold,wait,active",
    [
        ("exit", None, None, 0, False),
        ("counter", 900, None, 0, True),
        ("decline", None, "released", 0, False),
        ("decline", None, "confirmed", 299, True),
        ("decline", None, "confirmed", 300, False),
    ],
)
def test_event_clock(order, event, price, hold, wait, active):
    snap, p, t = order
    loop = QuoteLoop(*order, demo=True)
    sent = loop.ranked[0].proposal
    assert sent.move.seller == "C" and sent.move.price == 800
    info = loop.receive(sent, clock=1, at=t + wait, event=event, price=price, hold=hold)
    assert ("C" in info["profiles"]) is active and info["clock"] == 2
    if event == "counter":
        assert info["suggestion"]["price"] == 810 and loop.pos.timing.get("C").hold == "unknown"
    saved = loop.explain()
    assert verify(saved) == 1
    assert "讀牌試算" in render(saved)
    tamper = deepcopy(saved)
    tamper["audit"]["ranking"][0]["expected"] += 100
    with pytest.raises(ValueError):
        verify(tamper)


def test_agreement_stops_decisions_and_duplicate_events(order):
    snap, p, t = order
    loop = QuoteLoop(*order, demo=True)
    first = loop.ranked[0].proposal
    assert loop.receive(first, clock=1, at=t, event="deal")["closed"]
    assert not loop.ranked and "suggestion" not in loop.current()
    with pytest.raises(ValueError):
        loop.receive(first, clock=1, at=t, event="exit")
    snap["headline"] = {"agreed_landed": 10}
    with pytest.raises(ValueError):
        review(*order, demo=True)


def test_invoice_and_per_bid_tax_risk_and_mandate(order):
    snap, p, t = order
    event = next(e for e in snap["events"] if e["id"] == "event-B")
    event["parsed"].update(duty_rate=0.30, freight=0.14, fees=0)
    out = review(*order, demo=True)
    assert "B" not in out["quotes"] and out["excluded"] == {"B": "mandate"}
    p["order"]["budget"] = 135000
    snap["deal"]["risk_tolerance"] = 0.03
    out = review(*order, demo=True)
    audit = out["audit"]
    b = next(r for r in audit["purchases"] if r["seller"] == "B")
    assert b["total"] == 128700 and b["duty"] == 29700
    for r in audit["ranking"]:
        if r["bid"]:
            assert r["desk_risk"] <= 0.03
        if r["seller"] == "B":
            assert r["total"] == (r["price"] + 14) * 130
    assert any(r.get("reason") == "risk" for r in audit["unsupported"])
    assert "關稅" in render(out) and verify(out) == 1
    p["offers"]["B"]["terms"]["freight"] = 10
    with pytest.raises(ValueError):
        review(*order, demo=True)


def test_held_refusal_early_and_mixed_wait_replay(order):
    snap, p, t = order
    p["offers"]["C"].update(late_seconds=300, late_bps=5000, refusal_bps=2000)
    out = review(*order, demo=True)
    assert verify(out) == 1
    row = next(r for r in out["audit"]["ranking"] if r["bid"] and r["seller"] == "C")
    paths = row["branches"]
    assert {"held", "no_deal", "counter", "expired"} <= {b["event"] for b in paths}
    assert sum(b["probability"] for b in paths) == pytest.approx(1)
    assert sum(b["probability"] * b["cost"] for b in paths) == pytest.approx(row["expected"])
    assert "50.0%" in render(out)
    p["max_extra"] = 0
    for offer in p["offers"].values():
        offer.update(reply_seconds=9999, late_seconds=None, late_bps=0)
    safe = review(*order, demo=True)
    assert safe["suggestion"]["action"] == "accept" and verify(safe)
    assert any(v.get("reason") == "loss" for v in safe["audit"]["unsupported"])


@pytest.mark.parametrize(
    "bad",
    [
        dict(late_seconds=1),
        dict(late_bps=1),
        dict(late_seconds=0, late_bps=5000),
        dict(late_seconds=50, late_bps=10001),
        dict(refusal_bps=True),
        dict(refusal_bps=-1),
    ],
)
def test_invalid_wait_mixtures(bad):
    with pytest.raises(ValueError):
        Window("A", 100, 0, **bad)


def test_mixture_changes_last_bid_at_equal_average_wait():
    from research.reply_timing import comparison
    from src.pilot.verify import public_position
    from src.engine.closing import ClosingMenus

    row = next(d for info, d in comparison() if info["hold"] == "confirmed")
    pos = public_position(row["audit"]["inputs"])

    def pick(delay, late, bps):
        windows = tuple(replace(w, reply_seconds=delay, late_seconds=late, late_bps=bps) for w in pos.timing.windows)
        state = replace(pos, timing=replace(pos.timing, windows=windows))
        return Negotiator(ClosingMenus(), 75)(state).move.price

    assert pick(1800, None, 0) == 752
    assert pick(0, 3600, 5000) == 759


def test_all_saved_pairs_match_report():
    report = json.loads(Path("results/reading.json").read_text())
    with gzip.open("results/reading.csv.gz", "rt") as f:
        rows = csv.reader(f)
        next(rows)
        for start in BATCHES:
            for mode in MODES:
                groups = []
                for seed in range(start, start + 16):
                    group = []
                    for i in range(N):
                        arms = set()
                        for _ in ARMS:
                            m, s, j, a, *vals = next(rows)
                            assert (m, int(s), int(j)) == (mode, seed, i)
                            arms.add(a)
                            group.append((m, seed, i, a, *map(int, vals[:5]), *vals[5:]))
                        assert arms == set(ARMS)
                    groups.append(group)
                for arm in ("ev", "rc2"):
                    assert summarize(groups, arm) == report[f"{start}-{mode}"][arm]
        assert next(rows, None) is None


def test_demo_replays_all_choices_in_browser():
    from playwright.sync_api import sync_playwright
    from research.reading_demo import build

    path = Path("docs/demo/reading.html").resolve()
    assert path.read_text() == build()
    with sync_playwright() as client:
        browser = client.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda err: errors.append(str(err)))
        page.goto(path.as_uri())
        for width in (320, 1024):
            page.set_viewport_size({"width": width, "height": 900})
            for i in range(6):
                page.locator("nav button").nth(i).click()
                panel = page.locator("#results>section:visible")
                assert panel.count() == 1
                if i == 0:
                    assert "8.64" in panel.locator(".ev").inner_text()
                    assert "8.78" in panel.locator(".reader").inner_text()
                panel.locator("details").evaluate_all("(rows) => rows.forEach(el=>el.open=true)")
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        assert not errors
        browser.close()


@pytest.mark.parametrize("seats", ["AB", "ABC"])
def test_live_desk_snapshot_to_pilot(tmp_path, seats):
    from src.desk import service
    from src.desk.store import DeskStore
    from time import time

    cap = 0.5 if seats == "ABC" else 0.03
    store = DeskStore(str(tmp_path / "desk.db"))
    try:
        snap = service.create_deal(
            store,
            product="umbrella",
            quantity=100,
            target_price=8,
            ceiling_price=12,
            risk_tolerance=cap,
            seed=11,
            currency="USD",
            suppliers=[dict(name=n, address=n.lower() + "@example.test", channel="email") for n in seats],
        )
        deal = snap["deal"]["id"]
        ids = {c["name"]: c["id"] for c in snap["suppliers"]}
        plan = json.loads(DEMO.read_text())["plan"]
        plan.update(clock=0, deal_id=deal, strategy="reader")
        plan["offers"] = {k: v for k, v in plan["offers"].items() if k in seats}
        for name, offer in plan["offers"].items():
            price = {"A": 940, "B": 976, "C": 1000}[name]
            event = service.ingest_message(
                store,
                deal,
                source="paste",
                raw_text=f"Unit price USD {price / 100:.2f} per unit.",
                supplier_id=ids[name],
                freight={"A": 0.18, "B": 0.14, "C": 0}[name],
                fees=0,
                duty_rate=0.30 if name == "B" else 0,
            )["event"]
            token = event["provenance"].get("suggested_token") or event["provenance"]["candidates"][0]
            snap = service.accept_review(store, deal, event["id"], ids[name], chosen_token=token)
            card = next(c for c in snap["suppliers"] if c["id"] == ids[name])
            offer.update(
                id=ids[name],
                event_id=event["id"],
                received_at=card["quote_received_at"],
                expires_at=int(time()) + 900,
                opening=price,
                history=[],
            )
        plan["offers"]["A"]["terms"]["freight"] = 2160
        now = int(time()) + 1
        assert next(c for c in snap["suppliers"] if c["id"] == ids["B"])["landed_cost"] == 12.87
        out = review(snap, plan, now)
        assert out["excluded"] == {"B": ("mandate" if seats == "ABC" else "blocked")} and verify(out) == 1
        assert out["audit"]["inputs"]["timing"]["risk"]["cap"] == cap
        plan["order"]["budget"] = 135000
        out = review(snap, plan, now)
        if "C" not in seats:
            assert out["excluded"] == {"B": "blocked"} and set(out["quotes"]) == {"A"}
        if "C" in seats:
            assert next(p for p in out["audit"]["purchases"] if p["seller"] == "B")["total"] == 128700
            plan["offers"]["C"]["expires_at"] = now + 1
            assert set(review(snap, plan, now + 1)["quotes"]) == {"A", "B"}
            snap = service.record_outcome(store, deal, ids["C"], outcome="walk_away")
            assert review(snap, plan, now)["excluded"] == {"C": "exit"}
            del plan["offers"]["C"]
            assert set(review(snap, plan, now)["quotes"]) == {"A", "B"}
        snap = service.record_outcome(store, deal, ids["A"], outcome="agreed", agreed_price=9.40)
        from src.pilot.confirmed import snapshot

        with pytest.raises(ValueError, match="already agreed"):
            snapshot(tmp_path / "desk.db", deal)
        assert snap["stop"] and all(c["counter"] is None for c in snap["suppliers"])
        assert not any(d["status"] == "draft" for d in store.drafts(deal))
        with pytest.raises(ValueError):
            review(snap, plan, now)
        with pytest.raises(service.DeskRejected):
            service.record_outcome(store, deal, ids["B"], outcome="agreed", agreed_price=9.76)
    finally:
        store.close()


def test_frozen_common_probe_results():
    from research.reading_forecasts import summarize as diagnostic

    data = json.loads(Path("results/reading_forecasts.json").read_text())
    assert diagnostic("original") == data["original"]
    assert diagnostic("hold") == data["hold"]
    assert data["original"]["ci"][0] > 0 > data["hold"]["ci"][1]


def test_all_expired_and_conflicting_confirmation_are_not_bypassed(order):
    snap, p, t = order
    with pytest.raises(ValueError, match="No active"):
        review(snap, p, t + 7500, demo=True)
    snap["suppliers"][0]["quote_confirmed"] = False
    with pytest.raises(ValueError, match="unconfirmed"):
        review(snap, p, t + 300, demo=True)


def test_same_second_response_is_scored(order, tmp_path):
    from src.pilot.journal import save, resolve

    snap, p, t = order
    for card in snap["suppliers"]:
        card["origin"] = "live"
    record = review(*order)
    save(tmp_path, "first", "source", record)
    action = {k: record["suggestion"][k] for k in ("seller", "price", "terms", "action")}
    result = resolve(tmp_path, "first", dict(action, at=t, outcome="decline"), t)
    assert result["matched"] and result["brier"] is not None
