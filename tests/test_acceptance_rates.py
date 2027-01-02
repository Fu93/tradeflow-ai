"""Cross-check public correction arithmetic, trace integrity and disjoint evaluation panels."""

from copy import deepcopy
import gzip
from hashlib import sha256
import json
from math import fsum

import pytest

from research import acceptance_probe as probe, acceptance_study as study, acceptance_report as report
from research.train_acceptance import SEED, N
from src.config.heuristics import ACCEPTANCE_MIN, ACCEPTANCE_PRIOR, JOINT_PRIOR
from src.engine.acceptance_rates import ARTIFACT, DIGEST, AcceptanceMenus, AcceptancePrices, keys, load_counts
from src.engine.closing import ClosingMenus
from src.engine.joint import PROFILES
from src.engine.response_table import check_forecast
from src.engine.v3 import State
from src.pilot.card import render
from src.pilot.loop import AcceptanceSession, QuoteLoop
from src.pilot.review import review
from src.pilot.verify import verify
from tests.test_drift import bid, close, order

START = State(970, 1200, (1200,) * 4)


def test_counts_and_training_separation():
    assert sha256(ARTIFACT.read_bytes()).hexdigest() == DIGEST
    test = {s for _, s in study.jobs()}
    assert len(test) == 32 and test.isdisjoint(range(SEED, SEED + 2 * len(PROFILES))) and test.isdisjoint(probe.AUDIT)
    for table in load_counts().values():
        for k, counts in table.items():
            assert len(counts) == len(PROFILES)
            assert all(0 <= d <= n <= N for n, d in counts)
            assert sum(n for n, _ in counts) >= ACCEPTANCE_MIN
            if k[0] == 0:
                assert all(n == N for n, _ in counts)


@pytest.mark.parametrize("reply,price,lower", [(788, 776, True), (873, 829, True), (940, 799, False)])
def test_weighted_counts_do_not_presume_every_bid_is_overconfident(reply, price, lower):
    state = START.after(776, reply)
    menu = AcceptancePrices(JOINT_PRIOR)
    raw = ClosingMenus().forecast(state, price, ())
    d = menu.explanation(state, price, ())
    assert d["reason"] == "matched" and d["key"][2] == int(price == 776)
    weights = [w / max(JOINT_PRIOR) for w in JOINT_PRIOR]
    trials, deals = [
        fsum(w * x for w, x in zip(weights, column, strict=True)) for column in zip(*d["counts"], strict=True)
    ]
    expected = (deals + ACCEPTANCE_PRIOR * raw[1]) / (trials + ACCEPTANCE_PRIOR)
    assert expected == pytest.approx(menu.forecast(state, price, ())[1])
    assert (d["deal"] < raw[1]) == lower
    assert d["raw"] == raw[1]


def test_probability_conservation_and_exact_grid_at_every_step():
    base = ClosingMenus()
    for state in (START, START.after(776, 873), START.after(776, 908).after(800, 850)):
        for bundle in ((), ("delivery",)):
            for w in (JOINT_PRIOR, (0, 0, 1, 0, 0), (0, 1, 0, 0, 0)):
                menu = AcceptancePrices(w)
                assert [r[0] for r in menu.menu(state, bundle)] == [r[0] for r in base.menu(state, bundle)]
                for price, *_ in base.menu(state, bundle):
                    before = base.forecast(state, price, bundle)
                    after = menu.forecast(state, price, bundle)
                    check_forecast(after, terminal=state.remaining == 1)
                    assert [v for _, v in before[3]] == [v for _, v in after[3]]

                    def failures(row):
                        masses = [row[2], *(p for p, _ in row[3])]
                        return [*masses, 1 - row[1] - fsum(masses)]

                    assert [v * (1 - before[1]) for v in failures(after)] == pytest.approx(
                        [v * (1 - after[1]) for v in failures(before)]
                    )
                    lookup = list(keys(state, price, before[1]))
                    assert len(set(lookup)) == len(lookup)


def test_no_unsupported_redistribution_or_double_counted_current_reply():
    menu = AcceptanceMenus([("A", ("price", 20, "split"))] * 4)
    prices = menu.for_seller("A", START, ())
    counter = START.after(776, 788)
    assert menu.for_seller("A", counter, ()) is prices
    assert menu.assess("A", counter, ()) == menu.assess("A", START, ())
    assert prices.explanation(counter, 776, ())["reason"] == "sparse"
    refused = START.declined(776)
    assert prices.explanation(refused, 824, ())["reason"] == "refusal"
    assert prices.forecast(refused, 824, ()) == ClosingMenus().forecast(refused, 824, ())
    assert prices.forecast(counter, 776, ("payment",)) is None
    certain = (100, 1.0, 0.0, ())
    assert prices.calibrate(counter, 776, (), certain) == certain
    with pytest.raises(ValueError):
        AcceptancePrices((1, 1, 0, 0, 0))


def test_immediate_and_timed_replies_replay_all_repriced_branches():
    snap, plan, t = order(0)
    plan["strategy"] = "acceptance"
    plan["offers"]["C"].update(reply_seconds=0, late_seconds=300, late_bps=2500, refusal_bps=2000, hold="confirmed")
    loop = QuoteLoop(snap, plan, t, demo=True)
    record = loop.explain()
    assert record == review(snap, plan, t, demo=True)
    assert record["acceptance"] == loop.current()["acceptance"] == record["audit"]["ranking"][0]["acceptance"]
    assert record["forecast"]["deal"] == record["acceptance"]["deal"]
    assert record["market"]["acceptance_table"] == DIGEST and verify(record)
    assert "逐步核算成交機率" in render(record)
    branches = [b for d in record["audit"]["ranking"] for b in d.get("branches", []) if "then" in b]
    assert any("acceptance" in b["then"] for b in branches)
    assert any(b["event"] == "held" for b in branches)
    tampered = deepcopy(record)
    tampered["acceptance"]["counts"][0][1] += 1
    with pytest.raises(ValueError):
        verify(tampered)
    loop.receive(bid(loop), clock=0, at=t, event="counter", price=900)
    assert verify(loop.explain()) and loop.pos.board.clock == 1


def test_closed_order_is_only_source_of_session_memory():
    session = AcceptanceSession(demo=True)
    snap, plan, t = order(0)
    private = {k: "private-" + k for k in plan["offers"]}
    loop = session.start(snap, plan, t, supplier_keys=private)
    loop.receive(bid(loop), clock=0, at=t, event="counter", price=900)
    assert session.evidence()["history"] == []
    close(loop)
    session.finish()
    q = session.start(*order(1), supplier_keys=private)
    report = q.explain()
    assert verify(report) and report["market"]["samples"] == {"C": 1}
    assert "private-" not in json.dumps(report)


def test_old_probe_is_on_the_identical_raises():
    with gzip.open(probe.OUTPUT.with_suffix(".jsonl.gz"), "rt") as f:
        rows = list(map(json.loads, f))
    assert probe.summarize(rows) == json.loads(probe.OUTPUT.with_suffix(".json").read_text())
    job = probe.jobs()[0]
    assert probe.stream(job) == [r for r in rows if (r["mode"], r["seed"]) == job[:2]]


def test_fresh_panel_and_matching_forecasts_reproduce():
    rows, bids = study.load(study.COSTS), study.load(study.BIDS)
    assert len(rows) == 20480
    stats = report.summary(rows, bids)
    assert stats == json.loads(report.OUTPUT.read_text())
    job = study.jobs()[0]
    expected, forecasts = study.block(job)
    assert expected == rows[:128] and forecasts == bids[: len(forecasts)]
    with pytest.raises(ValueError, match="Missing"):
        report.check(rows, bids[1:])
    with pytest.raises(ValueError, match="scenario"):
        report.check([rows[1], *rows[1:]], bids)
