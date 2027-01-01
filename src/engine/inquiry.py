"""Costed pre-bid information acquisition over public contracts only."""

from __future__ import annotations

from copy import copy
from dataclasses import dataclass
from math import exp, isfinite

from src.config.heuristics import BASIS_POINTS_PER_UNIT, ONE_HALF
from src.engine.exchange import ISSUES, Book, Bundle, Decision, Negotiator, Position, Proposal, Responses
from src.engine.intel import Informed, Observation, Question
from src.engine.market import Quote
from src.engine.packages import natural


@dataclass(frozen=True)
class Channel:
    """All costs in minor currency units per order. Unknown timing disables inquiries."""

    fee: int
    budget: int
    free_window: bool = False
    delay_cost: int = 0

    def __post_init__(self):
        natural(self.fee, self.budget, self.delay_cost)
        if type(self.free_window) is not bool:
            raise ValueError("Expected confirmed timing")

    @property
    def charge(self):
        return self.fee + self.delay_cost


@dataclass(frozen=True)
class Band:
    weak: int
    strong: int
    prior: float
    threshold: int
    verify: int

    def __post_init__(self):
        natural(self.weak, self.strong, self.threshold, self.verify)
        if not (self.weak < self.verify < self.threshold < self.strong <= BASIS_POINTS_PER_UNIT and 0 < self.prior < 1):
            raise ValueError("Invalid discount band")


@dataclass(frozen=True)
class Rules:
    bands: tuple[Band, ...]
    scale: float
    lapse: float
    silent: float
    exaggerate: float
    random_reply: float
    min_confidence: float
    single_limit: float  # above this modeled loss insist on a second reply
    max_downside: float  # minor units per required unit
    reserve: float  # minor units per required unit

    def __post_init__(self):
        probabilities = (self.silent, self.exaggerate, self.random_reply, self.min_confidence, self.lapse)
        if len(self.bands) != len(ISSUES) or any(not 0 <= p <= 1 for p in probabilities):
            raise ValueError("Invalid inquiry parameters")
        if self.exaggerate + self.random_reply >= 1 or not 0 < self.lapse < 1 or not 0 < self.scale < float("inf"):
            raise ValueError("Invalid signal model")
        if any(not isfinite(v) or v < 0 for v in (self.reserve, self.max_downside, self.single_limit)):
            raise ValueError("Invalid loss constraints")


@dataclass(frozen=True)
class Option:
    action: Proposal
    upside: float  # whole-order score improvement in minor currency units if the seller values the concession
    weak_gain: float
    units: int

    @property
    def issue(self):
        return self.action.bundle[0]

    @property
    def seller(self):
        return self.action.move.seller


@dataclass(frozen=True)
class Request:
    seller: str
    question: Question


@dataclass(frozen=True)
class Plan:
    option: Option
    request: Request | None
    confidence: float
    suspect: float
    gain: float
    value: float  # incremental expected improvement, net of future charges
    take: bool


def assess(option: Option, rules: Rules, channel: Channel, answers: tuple[str, ...], remaining: int) -> Plan:
    """Backward induction for a single concession. No-answer closes the thread."""
    band = rules.bands[ISSUES.index(option.issue)]
    cuts = (band.threshold, band.verify)
    if len(answers) > len(cuts) or any(a not in ("left", "right", "silent") for a in answers):
        raise ValueError("Bad comparison answers")
    # Joint latent state (strong willingness, reporting style). Style persists across replies.
    weights = {}
    for high, p in ((True, band.prior), (False, 1 - band.prior)):
        for style, mass in (
            ("honest", 1 - rules.exaggerate - rules.random_reply),
            ("always", rules.exaggerate),
            ("random", rules.random_reply),
        ):
            weights[high, style] = p * mass

    def like(high: bool, style: str, cut: int) -> float:
        if style == "always":
            return 1.0
        if style == "random":
            return ONE_HALF
        x = ((band.strong if high else band.weak) - cut) / rules.scale
        prob = 1 / (1 + exp(-abs(x)))
        return rules.lapse / 2 + (1 - rules.lapse) * (prob if x >= 0 else 1 - prob)

    def solve(depth: int, prior: dict, allowance: int) -> Plan:
        high = sum(p for (good, _), p in prior.items() if good)
        suspect = sum(p for (_, style), p in prior.items() if style != "honest")
        gain = high * option.upside + (1 - high) * option.weak_gain
        # Unverified exchanges are never enabled solely by a prior.
        take = bool(
            depth
            and (depth == len(cuts) or option.weak_gain >= -rules.single_limit * option.units)
            and high >= rules.min_confidence
            and gain > rules.reserve * option.units
            and option.weak_gain >= -rules.max_downside * option.units
        )
        now = gain if take else 0.0
        stop = Plan(option, None, high, suspect, gain, 0.0, take)
        if depth == len(cuts) or not channel.free_window or allowance < channel.charge:
            if len(answers) > depth:
                raise ValueError("Comparison after stop")
            return stop
        cut = cuts[depth]
        req = Request(option.seller, Question(option.issue, None, cut))
        joint = {k: w * like(k[0], k[1], cut) for k, w in prior.items()}
        yes = sum(joint.values())
        # A negative or silent response vetoes this concession. Stop even if it contradicts a prior positive.
        updated = {k: w / yes for k, w in joint.items()}
        if len(answers) > depth:
            # Session validates each request against the previous prefix before calling assess.
            if answers[depth] != "left":
                if len(answers) != depth + 1:
                    raise ValueError("Closed thread")
                return Plan(
                    option,
                    None,
                    high if answers[depth] == "silent" else sum(prior[k] - joint[k] for k in prior if k[0]) / (1 - yes),
                    suspect
                    if answers[depth] == "silent"
                    else sum(prior[k] - joint[k] for k in prior if k[1] != "honest") / (1 - yes),
                    0.0,
                    0.0,
                    False,
                )
            return solve(depth + 1, updated, allowance - channel.charge)
        future = solve(depth + 1, updated, allowance - channel.charge)
        next_value = (future.gain if future.take else 0.0) + future.value
        value = (1 - rules.silent) * yes * next_value - channel.charge - now
        return Plan(option, req, high, suspect, gain, value, take) if value > 0 else stop

    return solve(0, weights, remaining)


def conservative(book: Book) -> Book:
    scoped = copy(book)
    scoped.contracts = {
        name: {
            b: c
            for b, c in catalog.items()
            if not b or (b == ("delivery",) and c.terms.lead_days <= c.packages.order.target_days)
        }
        for name, catalog in book.contracts.items()
    }
    return scoped


class Survey(Informed):
    """Evaluate alternatives on the opening bid. Every untouched rival keeps the reference menu."""

    def __init__(self, base, overrides, reference):
        super().__init__(base, overrides)
        self.reference = reference

    def options(self, position: Position, quote: Quote, *, rival: bool) -> tuple[Bundle, ...]:
        if rival:
            return self.reference.options(quote)
        return tuple(b for name, b in self.overrides if name == quote.seller)


def candidates(
    book: Book, base: Negotiator, tables: dict[int, Responses], rules: Rules, reference: Position, baseline: Decision
) -> tuple[Option, ...]:
    menu = {
        (name, (i,)): band
        for name, cat in book.contracts.items()
        for i, band in zip(ISSUES, rules.bands, strict=True)
        if (i,) in cat and (i,) not in reference.book.contracts[name]
    }
    if not menu:
        return ()

    def sweep(strong: bool):
        overrides = {key: tables[band.strong if strong else band.weak] for key, band in menu.items()}
        return {
            d.proposal: d.score for d in Survey(base, overrides, reference).rank(book.start()) if d.proposal.move.bid
        }

    high = sweep(True)
    if not any(v < baseline.score for v in high.values()):
        return ()
    low = sweep(False)
    options = []
    for action, score in high.items():
        if score >= baseline.score or action not in low:
            continue
        n = book.contracts[action.move.seller][action.bundle].packages.order.quantity
        gain = (baseline.score - score) * n
        weak = (baseline.score - low[action]) * n
        if weak < gain:
            options.append(Option(action, gain, weak, n))
    return tuple(options)


@dataclass(frozen=True)
class Record:
    seller: str
    observation: Observation


@dataclass(frozen=True)
class Result:
    plan: Plan | None
    records: tuple[Record, ...]
    reason: str
    charge: int
    contradictions: int

    @property
    def request(self):
        return self.plan.request if self.plan else None

    @property
    def chosen(self):
        return self.plan.option if self.plan and self.plan.take and not self.request else None


class Opening(Informed):
    def __init__(self, base, overrides, action):
        super().__init__(base, overrides)
        self.action = action

    def __call__(self, position: Position) -> Proposal:
        if not position.board.clock:
            position.check(self.action)
            return self.action
        return super().__call__(position)


class Session:
    """One unopened order. Replay public records to request a question or settle on a bid."""

    def __init__(self, book: Book, base: Negotiator, tables: dict[int, Responses], rules: Rules):
        self.book = book
        self.base = base
        self.tables = tables
        self.rules = rules
        self.reference = conservative(book).start()
        self.baseline = base.rank(self.reference)[0]
        self._options: tuple[Option, ...] | None = None

    def alternative(self, rules: Rules) -> Session:
        """Reuse the identical action scores for matched signal-model ablations."""
        if rules.bands != self.rules.bands:
            raise ValueError("Reprice changed discount hypotheses")
        other = copy(self)
        other.rules = rules
        return other

    def evaluate(self, channel: Channel, records: tuple[Record, ...] = ()) -> Result:
        index = 0
        spent = 0
        contradictions = 0
        closed = set()
        pending: Plan | None = None
        reason = "no-value"
        if not channel.free_window:
            reason = "timing"
        elif channel.charge > channel.budget:
            reason = "budget"
        else:
            if self._options is None:
                self._options = candidates(self.book, self.base, self.tables, self.rules, self.reference, self.baseline)
            while True:
                remaining = channel.budget - spent
                if remaining < channel.charge:
                    reason = "budget"
                    break
                best = max(
                    (assess(o, self.rules, channel, (), remaining) for o in self._options if o.seller not in closed),
                    key=lambda p: p.value,
                    default=None,
                )
                if not best or not best.request:
                    break
                pending = best
                answers: tuple[str, ...] = ()
                while pending.request:
                    if len(records) == index:
                        return Result(pending, records, "ask", spent, contradictions)
                    r = records[index]
                    index += 1
                    if r.seller != pending.request.seller or r.observation.question != pending.request.question:
                        raise ValueError("Unrequested question")
                    answers += (r.observation.answer,)
                    spent += channel.charge
                    pending = assess(best.option, self.rules, channel, answers, remaining)
                if pending.take:
                    reason = "exchange"
                    break
                contradictions += int(answers == ("left", "right"))
                closed.add(best.option.seller)
                pending = None
                reason = "declined"
        if len(records) != index:
            raise ValueError("Answer after stopping")
        return Result(pending, records, reason, spent, contradictions)

    def strategy(self, channel: Channel, records: tuple[Record, ...]) -> tuple[Position, Negotiator]:
        result = self.evaluate(channel, records)
        if result.request:
            raise ValueError("Comparison pending")
        option = result.chosen
        if option is None:
            return self.reference, Opening(self.base, {}, self.baseline.proposal)
        b = option.action.bundle
        name = option.seller
        scoped = conservative(self.book)
        scoped.contracts[name][b] = self.book.contracts[name][b]
        level = self.rules.bands[ISSUES.index(option.issue)].strong
        return scoped.start(), Opening(self.base, {(name, b): self.tables[level]}, option.action)
