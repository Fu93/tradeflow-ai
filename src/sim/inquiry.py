"""Paired test fixture. Supplier state is used only by the arena."""

from __future__ import annotations

from dataclasses import replace
from random import Random

from src.engine.exchange import Book
from src.engine.inquiry import Band, Channel, Record, Rules, Session
from src.engine.intel import Observation, prepare
from src.sim.exchange import LIMITS, settle
from src.sim.intel import MODEL, answer, probe, world

RULES = Rules(
    (Band(100, 800, 1 / 6, 620, 500), Band(0, 200, 1 / 4, 150, 90), Band(100, 700, 1 / 3, 450, 350)),
    scale=75,
    lapse=0.06,
    silent=0.10,
    exaggerate=0.04,
    random_reply=0.08,
    min_confidence=0.65,
    single_limit=6,
    max_downside=55,
    reserve=1,
)
OPEN = Channel(25, 100, True)
NAIVE = replace(RULES, exaggerate=0, random_reply=0, min_confidence=0, single_limit=1000, max_downside=1000, reserve=0)


def respond(q, private, rng, mode):
    # Same visible choice protocol for both buyers. Preserve v3.5 draws unless testing a new channel.
    if mode == "camouflage" and not q.right:
        weak = getattr(private, q.left) < q.discount_bps
        return "left" if weak and rng.random() < 0.45 else "right"
    if mode in ("promise", "reverse"):
        if q.right:
            return answer(q, private, rng, "standard")
        if mode == "promise":
            return "left"
        return "left" if getattr(private, q.left) < q.discount_bps else "right"
    return answer(q, private, rng, mode)


def inquiry(session, case, seed, index, mode, channel=OPEN):
    records = ()
    trace = []
    while True:
        result = session.evaluate(channel, records)
        trace.append(result)
        req = result.request
        if not req:
            break
        name = req.seller
        wave = sum(r.seller == name for r in records)
        rng = Random(f"response/{seed}/{index}/{name}/{wave}")
        if mode == "coherent":
            # Correlated misrepresentation. Same hidden decision for both discount thresholds.
            fake = Random(f"consistent/{seed}/{index}/{name}").random() < 0.45
            weak = getattr(case.benefits[name], req.question.left) < req.question.discount_bps
            reply = "left" if fake and weak else "right"
            if wave:
                reply = "left"
        else:
            reply = respond(req.question, case.benefits[name], rng, mode)
        records += (Record(name, Observation(req.question, reply)),)
    pos, pol = session.strategy(channel, records)
    return settle(case, pol, pos), trace


def reference35(book, base, tables, case, seed, index, mode):
    if mode == "timed":
        histories = {}
    else:
        histories = probe(case, book, seed, index, mode, responder=respond)
    pos, pol = prepare(book, base, MODEL, tables, histories)
    return settle(case, pol, pos), sum(map(len, histories.values()))


def run(models, seed, index, mode="standard"):
    base, tables = models
    case = world(seed, index, mode)
    book = Book(case.board, case.packages, LIMITS)
    session = Session(book, base, tables, RULES)
    channel = replace(OPEN, free_window=mode != "timed")
    results = {
        "slack": (settle(case, base, session.reference), 0),
        "active": reference35(book, base, tables, case, seed, index, mode),
    }

    def evaluate(key, agent, pricing=channel):
        choice, steps = inquiry(agent, case, seed, index, mode, pricing)
        results[key] = (choice, len(steps) - 1)
        return steps

    trace = evaluate("new", session)
    evaluate("naive", session.alternative(NAIVE))
    if mode == "standard":
        protected = Book(case.board, case.packages, replace(LIMITS, protect_target=True))
        results["protected35"] = reference35(protected, base, tables, case, seed, index, mode)
        evaluate("protected36", Session(protected, base, tables, RULES))
        evaluate("pricey", session, Channel(200, 800, True))
    return case, session, trace, results
