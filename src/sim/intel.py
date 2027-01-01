"""Synthetic comparison channel, independently fitted response tables and paired controls."""

from __future__ import annotations

from dataclasses import replace
from random import Random

from src.engine.adaptive import Observations
from src.engine.exchange import ISSUES, Book, Negotiator, Responses
from src.engine.intel import Model, Observation, Question, available, prepare
from src.sim.adaptive import MINIMUM, WALK_COST
from src.sim.arena import scenario
from src.sim.exchange import LIMITS, Case, Preferences, market, play, preferences, settle, train
from src.sim.exchange_costs import credits
from src.sim.market import EXIT_COST

MODEL = Model(
    ((0, 0, 120, 300, 520, 760), (0, 0, 60, 100, 160, 220), (0, 0, 100, 320, 540, 740)),
    (80, 180, 300, 450, 600),
    75,
    0.08,
    (600, 150, 500),
)
FEE = 0.25  # per supplier per comparison in USD for the benchmark's 100-unit order


def fit_tables(base: Negotiator, cases: int = 16000) -> dict[int, Responses]:
    groups = {k: Observations(width=3, bins=4) for k in range(0, 801, 100)}
    rng = Random("credit/3500")
    for i in range(cases):
        initial, seller = scenario(3500, i)
        draws = [rng.random() for _ in range(initial.remaining)]
        for k, obs in groups.items():
            vendor = replace(seller, floor=seller.floor - round(k * initial.opening / 10000))
            state = initial
            while True:
                bids = [a.price for a in state.actions() if a.kind == "bid"]
                if not bids:
                    break
                bid = bids[int(draws[state.turn] * len(bids))]
                outcome, reply = vendor.reply(state, bid)
                obs.add(state, bid, outcome, reply if outcome == "counter" else None)
                if outcome != "counter":
                    break
                state = state.after(bid, reply)
    tables = {}
    for k, obs in groups.items():
        planner = obs.fit(minimum=MINIMUM, walk_cost=WALK_COST)
        tables[k] = Responses(base.responses.plain, {(i,): planner for i in ISSUES}, LIMITS)
    return tables


def build():
    base = Negotiator(train(), EXIT_COST)
    return base, fit_tables(base)


def world(seed: int, i: int, mode: str) -> Case:
    if seed in (3401, 3500):
        raise ValueError("Training seed")
    case = market(seed, i, mode if mode in ("half", "indifferent", "expensive", "tight") else "standard")
    if mode not in ("costs", "rotated"):
        return case
    rng = Random(f"supply-cost/{seed}/{i}")
    benefits = {}
    for q in case.board.quotes:
        name = q.seller
        t = case.packages.terms[name]
        b = case.benefits[name]
        benefits[name] = (
            Preferences(b.payment, b.delivery, b.volume)
            if mode == "rotated"
            else credits(
                case.vendors[name].floor,
                q.local.ask,
                max(t.moq, case.packages.order.quantity),
                t.lead_days,
                rng.randint(5, 25),
                rng.randint(6, 24),
                rng.randint(14, 28),
                rng.randint(0, 5),
            )
        )
    return replace(case, benefits=benefits)


def answer(q: Question, private: Preferences, rng: Random, mode: str) -> str:
    # Different likelihood from the buyer. Never return the gap, floor or magnitude.
    if mode == "silent" or rng.random() < 0.10:
        return "silent"
    gap = getattr(private, q.left) - q.discount_bps - (getattr(private, q.right) if q.right else 0)
    left = gap + rng.gauss(0, 240 if mode == "noisy" else 95) > 0
    if rng.random() < (0.35 if mode == "bluff" else 0.03):
        left = not left
    return "left" if left else "right"


def probe(
    case: Case,
    book: Book,
    seed: int,
    index: int,
    mode: str,
    placebo: bool = False,
    *,
    model: Model = MODEL,
    responder=answer,
):
    histories = {}
    for j, name in enumerate(book.contracts):
        issues = available(book, name)
        if not issues:
            continue
        private = preferences(-seed, 3 * index + j, "standard") if placebo else case.benefits[name]
        history: tuple[Observation, ...] = ()
        for wave in range(max(2, len(issues))):
            if (
                mode == "timed"
                and book.initial.quotes
                and next(x.through for x in book.initial.quotes if x.seller == name) < wave
            ):
                break
            q = model.infer(issues, history).question
            if q is None:
                break
            rng = Random(f"response/{seed}/{index}/{name}/{wave}")
            history += (Observation(q, responder(q, private, rng, mode)),)
        histories[name] = history
    return histories


def run(base, tables, seed, index, mode, controls=False):
    case = world(seed, index, mode)
    book = Book(case.board, case.packages, LIMITS)
    baseline = play(case, base, ("delivery",), protect_target=True)
    histories = probe(case, book, seed, index, mode)
    arms = {"active": histories}
    if controls:
        arms["two"] = {s: h[:2] for s, h in histories.items()}
        scoped = Book(case.board, case.packages, replace(LIMITS, allowed=("delivery",), protect_target=True))
        scoped_records = probe(case, scoped, seed, index, mode)
        arms.update(
            blind={}, one={s: h[:1] for s, h in histories.items()}, placebo=probe(case, book, seed, index, mode, True)
        )
    results = {"slack": (baseline, 0)}
    if controls:
        results["full"] = (play(case, base), 0)
        scoped_pos, scoped_policy = prepare(scoped, base, MODEL, tables, scoped_records)
        results["restricted"] = (settle(case, scoped_policy, scoped_pos), sum(map(len, scoped_records.values())))
    for key, records in arms.items():
        position, policy = prepare(book, base, MODEL, tables, records, blind=key == "blind")
        count = sum(map(len, records.values()))
        if mode == "timed":
            clock = max(map(len, records.values()), default=0)
            position = replace(
                position,
                board=replace(
                    position.board, clock=clock, quotes=tuple(q for q in position.board.quotes if q.through >= clock)
                ),
            )
        results[key] = (settle(case, policy, position), count)
    return case, book, histories, results
