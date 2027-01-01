import json
from dataclasses import asdict, replace

import pytest

from src.engine.exchange import Book, Proposal
from src.engine.inquiry import Band, Channel, Option, Record, Result, Session, assess
from src.engine.intel import Observation, Question
from src.engine.market import Move
from src.sim.exchange import LIMITS, play
from src.sim.inquiry import OPEN, RULES, run
from src.sim.inquiry_demo import DEMO, demo, parse
from src.sim.inquiry_streams import DUAL, MONITOR, REPLICATION, STREAMS, summarize
from src.sim.inquiry_trials import trial
from src.sim.intel import build, world
from src.sim.intel_report import ROOT, paired


@pytest.fixture(scope="module")
def models():
    return build()


def example():
    return json.loads(DEMO.read_text())


def test_monotone_charge_and_exact_value():
    offer = Option(Proposal(Move("A", 750, True), ("delivery",)), 2000, -1800, 100)
    plan = assess(offer, RULES, OPEN, (), 100)
    assert plan.value > 0 and plan.request
    second = assess(offer, RULES, OPEN, ("left",), 100)
    assert not second.take and second.request.question.discount_bps < plan.request.question.discount_bps
    accepted = assess(offer, RULES, OPEN, ("left", "left"), 100)
    assert accepted.take and accepted.confidence > second.confidence > plan.confidence
    assert accepted.gain == pytest.approx(3800 * accepted.confidence - 1800)
    assert assess(offer, RULES, Channel(25, 25, True), (), 25).request is None
    assert assess(offer, RULES, Channel(0, 5000, True, 2000), (), 5000).request is None
    assert not assess(replace(offer, weak_gain=-6500), RULES, OPEN, (), 100).request
    assert not assess(offer, replace(RULES, silent=1), OPEN, (), 100).request


def test_cost_and_band_validation():
    for args in [(-1, 0), (1, False), (1, 1, "yes"), (0, 0, True, -1)]:
        with pytest.raises(ValueError):
            Channel(*args)
    with pytest.raises(ValueError):
        Band(0, 200, 0.5, 110, 120)
    with pytest.raises(ValueError):
        replace(RULES, exaggerate=0.95, random_reply=0.1)
    with pytest.raises(ValueError):
        replace(MONITOR, evidence=float("nan"))


def test_demo_replay_and_order_lock(models):
    d = example()
    out = demo(d, models)
    assert out["next_question"]["question"]["discount_bps"] == 350
    assert out["charge"] == 25 and "proposal" not in out
    d["records"].append(dict(seller="C", observation=dict(question=out["next_question"]["question"], answer="left")))
    final = demo(d, models)
    assert final["proposal"]["bundle"] == ("delivery",) and final["charge"] == 50
    assert final["terms"]["lead_days"] == 33
    assert not final["automatic_execution"]
    d["plan"]["history"] = [dict(seller="C", bid=712, bundle=["delivery"], reply=850)]
    assert demo(d, models)["next_question"] is None
    d["plan"]["history"].append(dict(seller="C", bid=807, bundle=[], reply=830))
    with pytest.raises(ValueError):
        demo(d, models)


def test_guarded_inputs(models):
    d = example()
    for change in (dict(free_window=False), dict(budget=0)):
        d["channel"] = {**asdict(OPEN), **change}
        with pytest.raises(ValueError):
            demo(d, models)
        closed = demo({**d, "records": []}, models)
        assert closed["charge"] == 0 and closed["next_question"] is None
    d = example()
    d["plan"]["protect_target"] = True
    with pytest.raises(ValueError):
        demo(d, models)
    d["plan"]["allowed"] = []
    assert demo({**d, "records": []}, models)["proposal"]["bundle"] == ()
    for field, value in (("seller", "D"), ("seller", "A")):
        bad = example()
        bad["records"][0][field] = value
        with pytest.raises(ValueError):
            demo(bad, models)
    with pytest.raises(ValueError):
        demo(dict(example(), monitor=asdict(replace(DUAL, evidence=9))), models)


def test_independence_and_budget(models):
    for i in range(24):
        public = world(3683, i, "standard")
        other = world(3683, i, "indifferent")
        for ch in (OPEN, Channel(0, 0, True), Channel(25, 24, True), Channel(1, 100)):
            sessions = [Session(Book(c.board, c.packages, LIMITS), *models, RULES) for c in (public, other)]
            a, b = [s.evaluate(ch) for s in sessions]
            assert a == b
            if a.request:
                record = Record(a.request.seller, Observation(a.request.question, "silent"))
                follow = sessions[0].evaluate(ch, (record,))
                assert follow.charge == ch.charge
                assert follow.request is None or follow.request.seller != record.seller
                with pytest.raises(ValueError):
                    sessions[0].strategy(ch, ())
                with pytest.raises(ValueError):
                    sessions[0].evaluate(ch, (record, record))
            if not ch.free_window or ch.budget < ch.fee:
                assert not a.request and not a.chosen


def test_sequential_alarm_and_no_double_count():
    first = parse(example()["records"][0])
    second = Record(first.seller, Observation(Question("delivery", None, 350), "right"))
    decline = replace(first, observation=Observation(first.observation.question, "right"))
    handled = Result(None, (first, second), "declined", 50, 1)
    normal = Result(None, (decline,), "declined", 25, 0)
    monitor = DUAL
    for _ in range(5):
        monitor = monitor.update(normal).update(handled)
    assert monitor.paused and monitor.evidence < monitor.threshold and monitor.orders == 10
    assert not monitor.screen(OPEN).free_window
    assert monitor.update(Result(None, (), "timing", 0, 0)) == monitor
    with pytest.raises(ValueError):
        monitor.update(normal)
    assert not DUAL.paused
    m = MONITOR
    for _ in range(9):
        m = m.update(handled)
    assert m.paused and m.orders == 9 and m.check_evidence == 0


def test_all_archived_replays_and_seeds(models):
    sample = json.loads((ROOT / "core_v36_replay.json").read_text())
    assert len(sample) == 60
    for i, row in enumerate(sample):
        assert json.loads(json.dumps(trial(models, 3611, i, "standard", True))) == row
    report = json.loads((ROOT / "core_v36.json").read_text())
    for g in report["groups"].values():
        d = g["comparisons"]["vs34"]
        assert d["wins"] + d["losses"] + d["ties"] == g["n"]
        assert d["net"][0] == pytest.approx(g["arms"]["slack"]["net"] - g["arms"]["new"]["net"], abs=0.00001)
        assert g["arms"]["new"]["questions"] <= 4
    for name, seeds in (("streams", STREAMS), ("dual", REPLICATION)):
        saved = json.loads((ROOT / f"core_v36_{name}.json").read_text())
        assert summarize(saved["streams"], seeds) == saved


def test_timing_and_cash_controls(models):
    for i in range(10):
        case, session, trace, data = run(models, 3684, i, "timed")
        assert data["new"] == data["active"] == data["slack"]
        assert trace[-1].reason == "timing"
        assert data["slack"][0] == play(case, models[0], ("delivery",), protect_target=True)
    a = dict(cents=90000, walks=0, late=False, prepaid=False, questions=2)
    b = dict(a, questions=0)
    assert paired([dict(arms=dict(slack=b, active=a))] * 2, fee=2)["net"] == [-4] * 3
