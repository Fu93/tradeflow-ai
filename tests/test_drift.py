"""Public evidence, sequential decisions, replay and experimental accounting."""

import csv
import gzip
import json
from pathlib import Path

import pytest

from research.drift_study import MODES, PANELS, CONTROLS, FOLLOW_MODES, FOLLOW_PANELS, summarize
from src.engine.drift import EVENTS, SPECIALISTS, Window, contribution, rates, tables
from src.pilot.__main__ import DEMO
from src.pilot.card import render
from src.pilot.loop import MarketSession
from src.pilot.verify import verify


def order(i):
    sample = json.loads(DEMO.read_text())
    snap, plan = sample["snapshot"], sample["plan"]
    plan["deal_id"] = snap["deal"]["id"] = str(i)
    plan["clock"] = 0
    plan["offers"]["B"].update(history=[], opening=976)
    return snap, plan, sample["as_of"]


def bid(loop):
    return next(
        d.proposal
        for d in loop.ranked
        if d.proposal.move.seller == "C" and d.proposal.move.price == 800 and not d.proposal.bundle
    )


def close(loop):
    chosen = next(d.proposal for d in loop.ranked if not d.proposal.move.bid)
    loop.receive(chosen, clock=loop.pos.board.clock, at=loop.pos.timing.now, event="purchase")


def test_opening_distributions_and_clipping():
    for mode, rows in tables()["original"].items():
        for _, gap in rows:
            probs = [rates((mode, gap, event)) for event in EVENTS]
            for col in zip(*probs, strict=True):
                assert sum(col) == pytest.approx(1)
            for event in EVENTS:
                assert all(abs(x) <= 2 for x in contribution((mode, gap, event)))
    for specialist in SPECIALISTS:
        for rows in tables()[specialist].values():
            assert all(k[:2] in rows and sum(v[1:8]) <= v[0] for k, v in rows.items())


def test_stale_evidence_expires_and_one_shock_is_insufficient():
    split = ("price", 20, "split")
    routine = ("price", 20, "walk")
    win = Window((routine,) * 16 + (split,) * 2)
    assert win.explain()["selected"] == "rc2"
    win = Window((split,) * 8)
    assert win.explain()["selected"] == "rounded"
    for _ in range(24):
        win = win.after(None)
    assert win.explain()["usable"] == 0
    assert win.explain()["selected"] == "rc2"


@pytest.mark.parametrize(
    "raw",
    [
        None,
        [None] * 25,
        [["price", True, "deal"]],
        [["price", 5, "refusal"]],
        [["volume", 10, "deal"]],
        [["price", 7, "walk"]],
    ],
)
def test_reject_invalid_history(raw):
    with pytest.raises(ValueError):
        Window.restore(raw)


def test_session_records_only_confirmed_opening_once_and_replays():
    session = MarketSession(demo=True)
    for i in range(9):
        args = order(i)
        loop = session.start(*args)
        expected = "rc2" if i < 8 else "hold"
        assert loop.current()["market"]["selected"] == expected
        with pytest.raises(ValueError, match="Finish"):
            session.start(*args)
        if i == 8:
            saved = loop.explain()
            assert verify(saved) == 1 and "很少讓步" in render(saved)
            saved["market"]["steps"][0]["points"][0] += 1
            with pytest.raises(ValueError):
                verify(saved)
        sent = bid(loop)
        with pytest.raises(ValueError):
            loop.receive(sent, clock=0, at=args[2], event="counter", price=799)
        assert loop.first_reply is None
        if i == 0:
            loop.receive(sent, clock=0, at=args[2], event="exit")
        else:
            loop.receive(sent, clock=0, at=args[2], event="counter", price=980)
        with pytest.raises(ValueError, match="confirmed closed"):
            session.finish()
        assert session.evidence()["usable"] == i and loop.current()["market"]["selected"] == expected
        assert verify(loop.explain()) == 1
        close(loop)
        assert session.finish()["usable"] == i + 1
        with pytest.raises(ValueError):
            session.finish()
        with pytest.raises(ValueError, match="duplicate"):
            session.start(*args)
    assert MarketSession(demo=True).evidence()["usable"] == 0


@pytest.mark.parametrize("event,expected", [("deal", "deal"), ("exit", "walk"), ("decline", None), ("purchase", None)])
def test_opening_event_and_chronology(event, expected):
    session = MarketSession(demo=True)
    args = order(0)
    loop = session.start(*args)
    if event != "purchase":
        loop.receive(bid(loop), clock=0, at=args[2] + 1, event=event)
    if not loop.closed:
        close(loop)
    assert session.finish()["history"] == [["price", 20, expected] if expected else None]
    if event != "purchase":
        with pytest.raises(ValueError, match="Stale"):
            session.start(*order(1))


def test_patience_competes_only_with_hold():
    window = Window((("price", 20, "small"),) * 8)
    assert window.explain(guard=False)["selected"] == "hold"
    assert window.explain()["reason"] == "patient"
    assert window.explain()["selected"] == "rc2"


@pytest.mark.parametrize(
    "suffix,modes,panels",
    [("", MODES, PANELS), ("_follow", FOLLOW_MODES, FOLLOW_PANELS), ("_controls", CONTROLS, FOLLOW_PANELS)],
)
def test_all_saved_streams_are_causal_and_match_paired_report(suffix, modes, panels):
    follow = bool(suffix)
    saved = json.loads(Path(f"results/drift{suffix}.json").read_text())
    with gzip.open(f"results/drift{suffix}.csv.gz", "rt") as f:
        rows = csv.DictReader(f)
        for panel in panels:
            for mode in modes:
                groups = []
                for seed in range(panel, panel + 16):
                    window = Window()
                    previous = Window()
                    block = []
                    for i in range(128):
                        row = next(rows)
                        assert (row["mode"], int(row["seed"]), int(row["index"])) == (mode, seed, i)
                        if follow:
                            old = previous.explain(guard=False)
                            assert (
                                old["selected"] == row["original_selected"] and old["reason"] == row["original_reason"]
                            )
                            previous = previous.after(
                                None
                                if row["original_reply"] == "-"
                                else (row["original_contract"], int(row["original_gap"]), row["original_reply"])
                            )
                        decision = window.explain(guard=follow)
                        assert row["selected"] == decision["selected"] and row["reason"] == decision["reason"]
                        if row["selected"] == "rc2":
                            for field in ("cents", "cover", "late", "bids", "walks"):
                                assert row["stream_" + field] == row["rc2_" + field]
                        obs = None if row["reply"] == "-" else (row["contract"], int(row["gap"]), row["reply"])
                        window = window.after(obs)
                        block.append(row)
                    groups.append(block)
                assert summarize(groups, mode, follow) == saved[f"{panel}-{mode}"]
        assert next(rows, None) is None


def test_offline_drift_replay():
    from playwright.sync_api import sync_playwright
    from research.drift_demo import build

    path = Path("docs/demo/drift.html").resolve()
    assert path.read_text() == build()
    with sync_playwright() as client:
        browser = client.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(path.as_uri())
        for width in (320, 1024):
            page.set_viewport_size({"width": width, "height": 900})
            for mode in (*FOLLOW_MODES, *CONTROLS):
                page.select_option("#mode", mode)
                page.locator("#step").fill("1")
                assert page.locator("#history li").count() == 0
                assert page.locator("#choice").inner_text() == "RC2 原策略"
                page.locator("#change").click()
                page.locator("#step").fill("128")
                assert page.locator("#history li").count() == 24
                assert page.locator("#bar span").count() == 128
                assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        browser.close()
        assert not errors
