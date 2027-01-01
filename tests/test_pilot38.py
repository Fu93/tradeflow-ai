"""Regression, replay, concurrency and negative tests of the 3.8 review boundary."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
import sqlite3
from pathlib import Path
import pytest

from src.engine.acceptance import Bid, SellerCalibration
from src.engine.closing import ClosingMenus, closing_keys
from src.engine.exchange import Book
from src.engine.inquiry import Channel
from src.engine.response_table import LIMITS, load
from src.engine.selective import Review
from src.engine.v3 import State
from src.pilot import __main__ as cli
from src.pilot.card import render
from src.pilot.journal import save, resolve, summary, transaction
from src.pilot.review import review
from src.sim.exchange import market


def test_domain_isolation_and_no_future_or_duplicate_rows():
    x = Bid("vendor", 700, 900, 800)
    train = [(str(i), i, replace(x, seller="a" if i < 50 else "b"), i < 50) for i in range(100)]
    model = SellerCalibration("verified", 100, train)

    def pred(seller):
        return model.predict("verified", 100, replace(x, seller=seller))

    assert pred("a").probability > pred("vendor").probability > pred("b").probability
    assert pred("vendor").probability == pytest.approx(pred("a").population)
    assert model.predict("verified", 101, replace(x, price=899)) is None
    for name, at in [("other", 100), ("verified", 99)]:
        with pytest.raises(ValueError):
            model.predict(name, at, x)
    for rows in (train + train[:1], [("case", 100, x, True)], [("case", 0, x, 1)]):
        with pytest.raises(ValueError):
            SellerCalibration("verified", 100, rows)


def test_artifacts_and_closing_features():
    menu = ClosingMenus()
    s = State(1000, 1200, (1200,) * 4).after(800, 900).after(810, 900)
    assert next(closing_keys(s, 855))[1:3] == (10, -1)
    for table in [*menu.endings.values(), *load().values()]:
        for n, a, w, counters in table.values():
            assert n >= 60 and 0 <= a <= 1 and 0 <= w <= 1 and a + w + sum(p for p, c in counters) <= 1.0000001
    for _, a, w, counters in menu.menu(s, ()):
        assert not counters and 0 <= a + w <= 1.000001


def test_question_budget_and_mute():
    def one(i):
        c = market(3920, i)
        return Review(Book(c.board, c.packages, LIMITS), 75, Channel(25, 50, True))

    candidate = next(r for i in range(300) if (r := one(i)).opportunity)
    assert candidate.opportunity.question_value > 0
    with pytest.raises(ValueError):
        candidate.strategy()
    pos, agent = candidate.strategy("silent")
    assert agent(pos) == candidate.baseline.proposal
    pos, agent = candidate.strategy("left")
    assert agent(pos).bundle == ("volume",)
    for ch in (Channel(25, 50), Channel(25, 24, True), Channel(100, 500, True)):
        r = Review(candidate.book, 75, ch)
        assert r.opportunity is None
        with pytest.raises(ValueError):
            r.strategy("left")
    assert not Review(candidate.book, 75, candidate.channel, candidate.book.sellers).opportunity


@pytest.fixture
def sample():
    d = json.loads(cli.DEMO.read_text())
    for card in d["snapshot"]["suppliers"]:
        card["origin"] = "live"
    return d["snapshot"], d["plan"], d["as_of"]


def test_demo_is_deterministic_and_never_approves(sample, tmp_path):
    d = cli.demo()
    assert d == json.loads(Path("results/core_v38_demo.json").read_text())
    assert d["demo"] and d["review_required"] and not d["automatic_execution"]
    assert "示範資料" in render(d) and "supplier-" not in render(d)
    with pytest.raises(ValueError):
        save(tmp_path, "X", "sample", d)
    live = review(*sample)
    assert {**live, "demo": True} == d and live["valid_until_exclusive"] > live["recorded_at"]
    assert live["suggestion"]["total"] == sum(live["suggestion"][k] for k in ("cash", "delay", "funding"))


@pytest.mark.parametrize(
    "field",
    [
        "terms_confirmed",
        "stop",
        "review",
        "anchor_pending",
        "stale",
        "origin",
        "offer",
        "budget",
        "event",
        "currency",
        "unverified",
        "unknown",
        "extra",
        "locked",
        "history",
        "quantity",
        "late",
        "bool",
    ],
)
def test_reject_unsafe_input(sample, field):
    snap, plan, t = sample
    c = snap["suppliers"][0]
    if field == "terms_confirmed":
        plan["terms_confirmed"] = 1
    elif field == "stop":
        snap["stop"] = True
    elif field == "review":
        snap["review"] = [{}]
    elif field == "anchor_pending":
        snap["anchor_pending"] = True
    elif field == "stale":
        plan["offers"]["A"]["expires_at"] = 0
    elif field == "origin":
        c["origin"] = "fixture"
    elif field == "offer":
        plan["offers"].pop("C")
    elif field == "budget":
        plan["order"]["budget"] = 1
    elif field == "event":
        snap["events"][0]["parsed"]["unit_price"] = 12
    elif field == "currency":
        c["currency"] = "CNY"
    elif field == "unverified":
        c["quote_confirmed"] = False
    elif field == "unknown":
        plan["allowed"] = ["payment"]
    elif field == "extra":
        plan["offers"]["A"]["extra"] = 1
    elif field == "locked":
        plan["locked_delivery"] = ["A"]
    elif field == "history":
        plan["offers"]["B"]["history"] = [[999, 976]]
    elif field == "quantity":
        plan["order"]["quantity"] = True
    elif field == "late":
        plan["order"]["latest_days"] = 16
    elif field == "bool":
        plan["clock"] = True
    with pytest.raises(ValueError):
        review(snap, plan, t)


def test_terms_remain_locked_and_clock_expires(sample):
    snap, plan, t = sample
    plan["locked_delivery"] = ["B"]
    result = review(*sample)
    assert result["quotes"]["B"]["locked"] == ["delivery"]
    if result["suggestion"]["seller"] == "B":
        assert result["suggestion"]["lead"] == 17
        assert result["suggestion"]["terms"] == ["delivery"]
    plan["offers"]["B"]["terms"]["lead_days"] = 19
    with pytest.raises(ValueError):
        review(*sample)
    plan["locked_delivery"] = []
    plan["offers"]["A"]["expires_at"] = t + 3602
    # Exactly at expiry the quote is unavailable, even on a forecast branch.
    assert review(*sample)["valid_until_exclusive"] == t + 2
    plan["clock"] = 3
    assert review(*sample)["forecast"] is None


def test_desk_snapshot_readonly_and_recheck(sample, tmp_path, monkeypatch):
    snap, plan, t = sample
    path = tmp_path / "desk.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE snapshots(deal_id TEXT, payload_json TEXT)")
        db.execute("INSERT INTO snapshots VALUES(?,?)", (plan["deal_id"], json.dumps(snap)))
    db.close()
    before = path.read_bytes()
    monkeypatch.setattr(cli, "time", lambda: t)
    folder = tmp_path / "history"
    a = cli.predict(folder, "p1", path, plan)
    assert cli.predict(folder, "p1", path, plan) == a
    assert path.read_bytes() == before
    with pytest.raises(sqlite3.IntegrityError):
        cli.predict(folder, "p2", path, plan)
    with pytest.raises(ValueError):
        cli.predict(folder, "p1", path, dict(plan, exit_cost=77))
    change = iter((snap, dict(snap, anchor_pending=True)))
    monkeypatch.setattr(cli, "snapshot", lambda *args: next(change))
    with pytest.raises(ValueError):
        cli.predict(folder, "p3", path, plan)
    assert summary(folder)["pending"] == 1


def observation(p):
    s = p["suggestion"]
    assert s["action"] == "bid"
    return dict(at=p["recorded_at"] + 1, outcome="counter", **{k: s[k] for k in ("seller", "action", "terms", "price")})


def test_atomic_retries_rollback_and_conflicts(sample, tmp_path):
    p = review(*sample)
    with ThreadPoolExecutor(6) as pool:
        assert list(pool.map(lambda _: save(tmp_path, "x", "one", p), range(12))) == [p] * 12
    with pytest.raises(RuntimeError), transaction(tmp_path) as db:
        db.execute("DELETE FROM reviews")
        raise RuntimeError()
    assert summary(tmp_path)["total"] == 1
    a = observation(p)
    with ThreadPoolExecutor(6) as pool:
        rows = list(pool.map(lambda _: resolve(tmp_path, "x", a, a["at"]), range(12)))
    assert all(r == rows[0] for r in rows)
    assert summary(tmp_path)["scored"] == 1
    with pytest.raises(ValueError):
        resolve(tmp_path, "x", dict(a, outcome="deal"), a["at"])
    with pytest.raises(ValueError):
        save(tmp_path, "x", "one", p)


def test_no_score_for_stale_or_different_bids(sample, tmp_path):
    p = review(*sample)
    a = observation(p)
    for i, v in enumerate((dict(a, at=p["valid_until_exclusive"]), dict(a, price=a["price"] + 1))):
        save(tmp_path, str(i), str(i), p)
        assert resolve(tmp_path, str(i), v, v["at"])["brier"] is None
    assert summary(tmp_path)["scored"] == 0
    save(tmp_path, "new", "new", p)
    with pytest.raises(ValueError):
        resolve(tmp_path, "new", a, a["at"] - 1)
    with pytest.raises(ValueError):
        resolve(tmp_path, "new", dict(a, price=True), a["at"])


@pytest.mark.parametrize("raw", ['{"x":1,"x":2}', '{"x":true,"y":NaN}', '{"x":0.1}', "9" * 16, " " * 65537])
def test_bounded_json(raw, tmp_path):
    f = tmp_path / "plan.json"
    f.write_text(raw)
    with pytest.raises(ValueError):
        cli.read(f)


def test_local_history_only_scores_matched_second_bids(sample, tmp_path, monkeypatch):
    snap, plan, t = sample
    monkeypatch.setattr(cli, "time", lambda: t)
    monkeypatch.setattr(cli, "snapshot", lambda *args: snap)
    plan["offers"] = {"B": plan["offers"]["B"]}
    snap["suppliers"] = snap["suppliers"][1:2]
    baseline = review(*sample)
    scope = dict(market="widgets", sellers={"B": "v1"}, started_at=t - 6000)
    plan["evidence"] = scope
    archive = dict(
        market="widgets",
        currency="USD",
        rows=[
            dict(episode=str(i), closed=i, first=850, counter=976, price=878, seller="v1", accepted=i < 20)
            for i in range(35)
        ],
    )
    p = cli.predict(tmp_path, "p1", tmp_path / "desk", plan, archive)
    assert p["suggestion"] == baseline["suggestion"]
    assert p["local_estimate"]["support"] == 35
    assert "只供比較" in render(p)
    a = observation(p)
    resolve(tmp_path, "p1", a, a["at"])
    stats = summary(tmp_path)
    assert stats["paired"] == 1
    assert stats["paired_local_brier"] == pytest.approx(p["local_estimate"]["probability"] ** 2)
    assert stats["paired_synthetic_brier"] == stats["matched_brier"]
    assert cli.compare_history(plan, p, dict(archive, rows=archive["rows"][:29])) == {"status": "insufficient_history"}
    for bad in [
        dict(archive, market="other"),
        dict(archive, currency="CNY"),
        dict(archive, rows=[dict(archive["rows"][0], closed=scope["started_at"])]),
    ]:
        with pytest.raises(ValueError):
            cli.compare_history(plan, p, bad)
    scope["started_at"] = t - 1
    with pytest.raises(ValueError):
        cli.compare_history(plan, p, archive)


def test_release_requires_complete_stress_comparisons():
    from research.release_v38 import evaluate, load, report

    v = report()
    assert v == load("release")
    assert v["ebay_prediction_gate"] and not v["procurement_simulation_gate"]
    assert not v["automatic_execution"] and not v["question_enabled"]
    assert v["missed"] == ["clearance.adjusted", "clearance.net"]
    data = load("closing")
    del data["groups"]["clearance"]
    with pytest.raises(ValueError):
        evaluate(data, load("replication"), load("procurement"))
