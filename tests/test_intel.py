import json
from dataclasses import replace

import pytest

from src.engine.exchange import BUNDLES, ISSUES, Book
from src.engine.intel import Observation, Question, available, prepare
from src.sim.exchange import LIMITS, play
from src.sim.intel import MODEL, build, probe, run, world
from src.sim.intel_demo import DEMO, demo, inspect
from src.sim.intel_followup import FIXED, study
from src.sim.intel_report import ROOT, paired
from src.sim.intel_trials import trial


@pytest.fixture(scope="module")
def models():
    return build()


def ask(history, answer, model=MODEL):
    return history + (Observation(model.infer(ISSUES, history).question, answer),)


@pytest.mark.parametrize("issues", BUNDLES[1:])
@pytest.mark.parametrize("model", [MODEL, FIXED])
def test_all_comparison_paths(issues, model):
    def walk(h):
        b = model.infer(issues, h)
        assert sum(b.top) == pytest.approx(1)
        assert all(0 <= p <= 1 for p in b.top)
        if len(h) == max(2, len(issues)):
            assert b.question is None
            return
        q = b.question
        assert q and q.left in issues and (q.right is None or q.right in issues)
        assert q not in {r.question for r in h}
        silent = h + (Observation(q, "silent"),)
        assert model.infer(issues, silent) == replace(b, question=None)
        with pytest.raises(ValueError):
            model.infer(issues, silent + (Observation(q, "right"),))
        for answer in ("left", "right"):
            walk(h + (Observation(q, answer),))

    walk(())


def test_responses_drive_next_comparison_and_can_reveal_payment():
    left, right = ask((), "left"), ask((), "right")
    assert MODEL.infer(ISSUES, left).question != MODEL.infer(ISSUES, right).question
    assert FIXED.infer(ISSUES, left).question == FIXED.infer(ISSUES, right).question
    b = MODEL.infer(ISSUES, ask(right, "left"))
    assert b.top.index(max(b.top)) == ISSUES.index("payment")
    with pytest.raises(ValueError):
        MODEL.infer(ISSUES, (Observation(Question("volume", None, 300), "right"),))
    with pytest.raises(ValueError):
        MODEL.infer(ISSUES, ask((), "maybe"))
    with pytest.raises(ValueError):
        replace(MODEL, scale=float("nan"))


def test_silence_reverts_exactly_and_no_unauthorized_issues(models):
    for i in range(45):
        case, book, h, arms = run(*models, 3550, i, "silent")
        assert arms["active"][0] == arms["slack"][0]
        assert arms["active"][1] == len(h)
        assert arms["slack"][0] == play(case, models[0], ("delivery",), protect_target=True)
        banned = Book(case.board, case.packages, replace(LIMITS, allowed=()))
        assert not probe(case, banned, 3550, i, "standard")
        assert all(not available(banned, k) for k in banned.contracts)


def test_public_history_and_authorization(models):
    plan = json.loads(DEMO.read_text())
    answers = json.loads((DEMO.parent / "core_v35_answers.json").read_text())
    details = demo(plan, answers, models)
    assert details["suppliers"]["B"]["top_probability"]["delivery"] > 0.9
    assert details["research_if_stop_now"]["best"]["terms"] == ("delivery",)
    assert not details["automatic_execution"]
    before = demo(plan, {}, models, consumes_slots=True)
    assert before["suppliers"] == {} and before["slack_reference"] == details["slack_reference"]
    with pytest.raises(ValueError):
        demo(plan, answers, models, consumes_slots=True)
    with pytest.raises(ValueError):
        inspect({**plan, "allowed": []}, answers)
    with pytest.raises(ValueError):
        inspect(plan, {"Z": []})
    replay = {**plan, "history": [dict(seller="B", bid=712, bundle=["delivery"], reply=820)]}
    after = demo(replay, answers, models)
    assert all(row["next_question"] is None for row in after["suppliers"].values())
    assert after["research_if_stop_now"]["clock"] == 1


def test_frozen_book_and_no_private_input(models):
    case = world(3550, 1, "standard")
    other = world(3550, 1, "indifferent")
    a, b = (Book(x.board, x.packages, LIMITS) for x in (case, other))
    history = probe(case, a, 3550, 1, "standard")
    base, tables = models
    original = {k: dict(v) for k, v in a.contracts.items()}

    def rank(book):
        pos, policy = prepare(book, base, MODEL, tables, history)
        return policy.rank(pos)

    assert rank(a) == rank(b)
    assert a.contracts == original
    with pytest.raises(ValueError):
        prepare(a, base, MODEL, tables, {"Z": ()})
    with pytest.raises(ValueError):
        world(3500, 0, "standard")


def test_paired_cost_includes_unanswered_and_exit_cost():
    a = dict(cents=80500, walks=1, late=False, prepaid=True, questions=3)
    b = dict(a, cents=81000, walks=0, questions=0)
    delta = paired([dict(arms=dict(slack=b, active=a))] * 2)
    assert delta["net"] == [4.25] * 3 and delta["adjusted"] == [-70.75] * 3
    assert delta["walk_pp"][0] == 100 and delta["wins"] == 2


def test_fixed_control_and_deadline(models):
    for i in range(12):
        row = study(*models, 3551, i)
        assert row["arms"]["active"]["questions"] == row["arms"]["fixed"]["questions"]
        case, book, h, arms = run(*models, 3551, i, "timed")
        elapsed = max(map(len, h.values()), default=0)
        for t, step in enumerate(arms["active"][0].trace, start=elapsed):
            assert t <= 3 and (t < 3 or not step.action.move.bid)
            if name := step.action.move.seller:
                assert next(q.through for q in book.initial.quotes if q.seller == name) >= t


def test_frozen_results_and_replay_exactly(models):
    sample = json.loads((ROOT / "core_v35_replay.json").read_text())
    assert len(sample) == 60
    for i, row in enumerate(sample):
        assert json.loads(json.dumps(trial(*models, 3511, i, "standard", replay=True))) == row
    study = json.loads((ROOT / "core_v35.json").read_text())
    for g in study["groups"].values():
        c = g["comparisons"]["slack"]
        assert c["wins"] + c["ties"] + c["losses"] == g["n"]
        assert c["net"][0] == pytest.approx(g["arms"]["slack"]["net"] - g["arms"]["active"]["net"], abs=0.00001)
        if g["ranking"]:
            for wave in g["ranking"]:
                assert wave["n"] == g["suppliers"] - g["single"] - g["ties"]
                assert wave["correct"] == sum(x[0] for x in wave["recall"].values())
    assert not study["groups"]["indifferent"]["ranking"]
    assert study["groups"]["silent"]["comparisons"]["slack"]["gross"] == [0, 0, 0]
