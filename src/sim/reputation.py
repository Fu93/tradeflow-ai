"""Repeated public negotiations. Only completed records from the selected strategy enter each ledger."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, replace
from math import log
from random import Random

from src.engine.exchange import ISSUES, Book
from src.engine.inquiry import Channel, Record, Session
from src.engine.intel import Observation, available, prepare
from src.engine.reputation import Event, Ledger, Likelihood, Policy, route, scoped
from src.sim.arena import scenario
from src.sim.exchange import LIMITS, Result, settle
from src.sim.inquiry import RULES, respond
from src.sim.intel import MODEL, build, world

TRAIN = 3700
POLICY = Policy(0.999, 4, 2, 8, 0.45, 2.3, 1.5, 50, 400)
SUPPLIERS = ("vendor-1", "vendor-2", "vendor-3")


def fit(n=60000):
    """Conditional distribution of first firm price, excluding censored exits and unsupported cells."""
    counts = Counter()
    totals = Counter()
    width = 100
    for i in range(n):
        state, seller = scenario(TRAIN, i)
        bids = [a.price for a in state.actions() if a.kind == "bid"]
        bid = bids[i % len(bids)]
        gap = round((state.opening - bid) * 10000 / state.opening / width)
        for issue, levels in zip(ISSUES, ((150, 650), (50, 175), (100, 625)), strict=True):
            for high, level in enumerate(levels):
                vendor = replace(seller, floor=seller.floor - round(state.opening * level / 10000))
                outcome, price = vendor.reply(state, bid)
                if outcome not in ("deal", "counter"):
                    continue
                cut = -1 if outcome == "deal" else (state.opening - price) * 10000 // (state.opening * width)
                counts[issue, gap, cut, high] += 1
                totals[issue, gap, high] += 1
    ratios = {}
    for issue, gap, cut, _ in counts:

        def mass(high, issue=issue, gap=gap, cut=cut):
            return (counts[issue, gap, cut, high] + 1) / (totals[issue, gap, high] + gap + 2)

        ratios[issue, gap, cut] = log(mass(1) / mass(0))
    return Likelihood(width, ratios)


def train():
    return (*build(), fit())


@dataclass(frozen=True)
class Game:
    result: Result
    records: tuple[Record, ...]

    def events(self):
        return tuple(Event(step.action, step.outcome, step.reply) for step in self.result.trace)


def reply(case, name, q, seed, i, wave, mode):
    private = case.benefits[name]
    rng = Random(f"response/{seed}/{i}/{name}/{wave}")
    if mode == "coherent" and not q.right:
        fake = Random(f"consistent/{seed}/{i}/{name}").random() < 0.45
        weak = getattr(private, q.left) < q.discount_bps
        return "left" if fake and weak else "right"
    return respond(q, private, rng, mode)


def play(case, book, models, seed, index, modes, version, eligible, channel) -> Game:
    base, tables, _ = models
    records: tuple[Record, ...] = ()
    if version == "v35":
        histories = {}
        for name in eligible:
            issues = available(book, name)
            h: tuple[Observation, ...] = ()
            while q := MODEL.infer(issues, h).question:
                value = reply(case, name, q, seed, index, len(h), modes[name])
                h += (Observation(q, value),)
                records += (Record(name, h[-1]),)
            histories[name] = h
        pos, agent = prepare(book, base, MODEL, tables, histories)
    elif version == "v36":
        session = Session(book, base, tables, RULES)
        while req := session.evaluate(channel, records).request:
            name = req.seller
            wave = sum(r.seller == name for r in records)
            value = reply(case, name, req.question, seed, index, wave, modes[name])
            if wave and modes[name] == "coherent":
                value = "left"
            records += (Record(name, Observation(req.question, value)),)
        pos, agent = session.strategy(channel, records)
    elif version == "v34":
        pos, agent = prepare(book, base, MODEL, tables, {})
    else:
        raise ValueError("Unknown strategy")
    assert len(records) * channel.charge <= channel.budget
    return Game(settle(case, agent, pos), records)


def environment(seed, index, mode):
    if seed in (3401, 3500, TRAIN):
        raise ValueError("Training seed")
    names = list(SUPPLIERS)
    Random(f"rotation/{seed}/{index}").shuffle(names)
    aliases = dict(zip("ABC", names, strict=True))
    case = world(seed, index, "expensive" if mode == "expensive" else "standard")
    book = Book(case.board, case.packages, LIMITS)
    channel = Channel(200 if mode in ("high", "coherent") else 25, 1800, mode != "timed")
    if mode == "mixed":
        rng = Random(f"channel/{seed}/{index}")
        channel = rng.choice((Channel(25, 225, True), Channel(200, 1800, True), Channel(25, 225, False)))
    modes = {}
    for name, key in aliases.items():
        kind = mode if mode in ("coherent", "reverse", "promise", "bluff") else "standard"
        if mode == "mixed":
            kind = {"vendor-1": "standard", "vendor-2": "coherent", "vendor-3": "reverse"}[key]

        modes[name] = kind
    return case, book, channel, aliases, modes


def step(models, seed, index, mode, memories: dict[str, Ledger], *, policy=POLICY):
    case, book, channel, aliases, modes = environment(seed, index, mode)
    cache = {}

    def execute(version, eligible, selected):
        if not channel.free_window:
            version = "v34"
        key = (version, () if version == "v34" else eligible)
        if key not in cache:
            cache[key] = play(case, selected, models, seed, index, modes, version, eligible, channel)
        return cache[key]

    all_names = tuple(name for name in book.contracts if available(book, name))
    games = {v: execute(v, all_names, book) for v in ("v34", "v35", "v36")}
    choices = {}
    for k, ledger in memories.items():
        likelihood = Likelihood(100, {}) if k == "rate" else models[2]
        choice = route(book, aliases, ledger, channel, policy, likelihood)
        choices[k] = choice
        game = execute(choice.version, choice.eligible, scoped(book, choice))
        games[k] = game
        if k != "static":
            memories[k] = ledger.close(str(index), book, aliases, game.records, game.events())
    return games, choices, channel, aliases, modes, case
