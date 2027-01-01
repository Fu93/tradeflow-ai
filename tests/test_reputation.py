import json
from dataclasses import asdict, replace

import pytest

from src.engine.exchange import Proposal
from src.engine.inquiry import Channel, Record
from src.engine.intel import Observation, Question
from src.engine.market import Move
from src.engine.reputation import Event, Ledger, Likelihood, Review, rating, reconcile, route, scoped
from src.sim.exchange_demo import read
from src.sim.intel_report import ROOT
from src.sim.reputation import POLICY, environment, train
from src.sim.reputation_demo import DEMO, decide, event, load_ledger, parse
from src.sim.reputation_trials import stream


@pytest.fixture(scope="module")
def models():
    return train()


def example():
    data = json.loads(DEMO.read_text())
    return (
        read(data["plan"]).book,
        data["aliases"],
        tuple(map(parse, data["records"])),
        tuple(map(event, data["events"])),
    )


def test_exact_threshold_censored_and_unmatched():
    b, aliases, records, events = example()
    (r,) = reconcile(b, aliases, records, events)
    assert (r.supplier, r.issue, r.discount, r.target, r.opening) == ("vendor-2", "volume", 450, 907, 950)
    assert r.counter == 934 and r.supported is False and r.paid_as_offered is None
    assert replace(r, counter=907, first=907).supported is True
    assert replace(r, counter=908, first=908).supported is False
    assert replace(r, bid=912).supported is None
    # Explicit acceptance subsequently improves the first counter.
    assert replace(r, settled=899).supported is True
    direct = Event(Proposal(Move("B", 950)), "accept")
    assert reconcile(b, aliases, records, (direct,))[0].supported is None
    lost = replace(events[0], outcome="walk", reply=None)
    assert reconcile(b, aliases, records, (lost, *events[1:]))[0].supported is None
    # A relative preference has no verifiable discount.
    assert reconcile(b, aliases, records[:1], events) == ()


def test_bad_public_input_and_duplicate_awards():
    book, aliases, records, events = example()
    for ids in ({}, dict(aliases, B="vendor-1"), dict(aliases, B="")):
        with pytest.raises(ValueError):
            reconcile(book, ids, records, events)
    for steps in (events[:-1], events + events, (replace(events[0], reply=None), *events[1:])):
        with pytest.raises(ValueError):
            reconcile(book, aliases, records, steps)
    with pytest.raises(ValueError):
        reconcile(book, aliases, (Record("Z", Observation(Question("delivery", None, 100), "left")),), events)
    ledger = Ledger().close("1", book, aliases, records, events)
    with pytest.raises(ValueError):
        ledger.close("1", book, aliases, records, events)
    with pytest.raises(ValueError):
        replace(ledger, evidence=ledger.evidence * 2)
    with pytest.raises(ValueError):
        replace(ledger.evidence[0].review, opening=0)


def test_snapshot_rotation_no_leakage_and_cli(models):
    data = json.loads(DEMO.read_text())
    pending, snapshot = decide(dict(data, events=[], records=[]), Ledger(), models)
    assert pending["route"]["version"] == "v35" and snapshot is None
    assert pending["next_question"] and not pending["automatic_execution"]
    closed, ledger = decide(data, Ledger(), models)
    assert closed["closed"] and closed["reviews"][0]["supported"] is False
    assert load_ledger(json.loads(json.dumps(asdict(ledger)))) == ledger
    with pytest.raises(ValueError):
        decide(data, ledger, models)
    next_order = json.loads(DEMO.with_name("core_v37_next.json").read_text())
    out, updated = decide(next_order, ledger, models)
    assert out["route"]["version"] == "v36" and updated is None
    assert out["route"]["ratings"]["A"]["comparable"] == 1
    assert out["route"]["ratings"]["B"]["comparable"] == 0
    assert out["route"]["ratings"]["A"]["rate"] == pytest.approx(4 / 7)
    assert decide(dict(next_order, shared_channel=True), ledger, models)[0] == out
    for field in ("records", "events"):
        broken = json.loads(DEMO.read_text())
        if field == "records":
            broken[field][0]["seller"] = "Z"
        else:
            broken[field][0]["action"]["move"]["price"] = 123
        with pytest.raises(ValueError):
            decide(broken, Ledger(), models)


def test_mute_only_new_information_and_recover():
    book, aliases, records, events = example()
    history = Ledger()
    model = Likelihood(100, {})
    for i in range(8):
        history = history.close(str(i), book, aliases, records, events)
        assert rating(history, "vendor-2", POLICY, model).muted == (i == 7)
    choice = route(book, aliases, history, Channel(25, 225, True), POLICY, model)
    assert "B" not in choice.eligible and "A" in choice.eligible
    assert () in scoped(book, choice).contracts["B"] and ("volume",) in book.contracts["B"]
    assert not rating(history, "vendor-3", POLICY, model).muted
    stale = replace(history, orders=history.orders + tuple(f"unobserved-{i}" for i in range(2000)))
    assert not rating(stale, "vendor-2", POLICY, model).muted
    # Two independent supplier histories required for a shared-channel pause.
    ch = Channel(25, 225, True)
    assert route(book, aliases, history, ch, POLICY, model, shared_channel=True).version == "v35"
    other = dict(aliases, B="vendor-4")
    combined = history.close("9", book, other, records, events)
    assert route(book, aliases, combined, ch, POLICY, model, shared_channel=True).reason == "channel_risk"
    assert route(book, aliases, combined, ch, POLICY, model).version == "v35"


def test_routing_protection_and_confidence():
    book, aliases, *_ = example()
    model = Likelihood(100, {})
    for ch, arm in (
        (Channel(25, 225), "v34"),
        (Channel(25, 24, True), "v34"),
        (Channel(25, 100, True), "v36"),
        (Channel(25, 225, True), "v35"),
    ):
        assert route(book, aliases, Ledger(), ch, POLICY, model).version == arm
    _, b, ch, ids, _ = next(
        v
        for i in range(50)
        if (v := environment(3790, i, "expensive"))[1].contracts
        and route(v[1], v[3], Ledger(), v[2], POLICY, model).reason == "delay_exposure"
    )
    assert route(b, ids, Ledger(), ch, POLICY, model).version == "v34"
    with pytest.raises(ValueError):
        environment(3700, 0, "standard")
    with pytest.raises(ValueError):
        Likelihood(0, {})


def test_replay_frozen_and_nonanticipation(models):
    samples = json.loads((ROOT / "core_v37_replay.json").read_text())
    for mode in ("coherent", "standard", "mixed"):
        replay = list(stream(models, 3711, mode, 25))
        assert json.loads(json.dumps(replay)) == samples[mode][:25]
        for row in samples[mode]:
            for review in row["reviews"]:
                saved = Review(
                    **{k: v for k, v in review.items() if k not in ("supported", "target", "paid_as_offered")}
                )
                assert saved.supported == review["supported"] and saved.target == review["target"]
    # Same initial world. Private channel behavior enters only after routing.
    a = next(stream(models, 3790, "coherent", 1))
    b = next(stream(models, 3790, "high", 1))
    assert a["version"] == b["version"] and a["reason"] == b["reason"]
    for k in a["suppliers"]:
        assert a["suppliers"][k]["prob"] == b["suppliers"][k]["prob"]
    data = json.loads((ROOT / "core_v37.json").read_text())
    for g in data["groups"].values():
        assert sum(g["routing"].values()) == g["n"]
        for k, c in g["comparisons"].items():
            assert c["net"][0] == pytest.approx(g["arms"][k]["cost"] - g["arms"]["v37"]["cost"], abs=1e-5)
