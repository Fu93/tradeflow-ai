"""Independent small-tree enumerator for the timed buyer. No planner calls in the reference search."""

from collections import Counter
from dataclasses import dataclass, replace
from functools import cache
import json
from math import fsum, isclose

from src.engine.acceptance_rates import AcceptanceMenus, load_counts
from src.engine.closing import ClosingMenus, endings
from src.engine.downside import DynamicMenus, RiskDecision
from src.engine.drift import Window as History, tables
from src.engine.exchange import Book, Proposal
from src.engine.joint import JointMenus, load_joint
from src.engine.market import Move
from src.engine.packages import Packages
from src.engine.payoff import PayoffMenus
from src.engine.calibration import CalibratedMenus
from src.engine.policy import POLICIES, TurnPlanner
from src.engine.position import conservative
from src.engine.reading import load_reading
from src.engine.response_table import LIMITS, load
from src.engine.timing import Timing, Window
from src.engine.trust import TrustMenus
from src.sim.exchange import market


LOSS_BPS = 2500


@dataclass(frozen=True)
class Distribution:
    amount: float
    exits: float
    loss: float
    probability: float
    worst: int
    anchor: int
    paths: list[tuple[float, int, int]]

    weight: int = LOSS_BPS

    @property
    def score(self):
        return self.amount + self.loss * self.weight / 10000


def reference(pos, order, model, future, fee, *, dynamic=False, appetite=None):
    """Use public forecast cells and approved contracts, independently resolve every timed response."""
    time = pos.timing
    assert time and time.max_extra is None and not time.risk
    windows = {w.seller: w for w in time.windows}
    cover = pos.board.emergency * order.quantity

    @cache
    def invoice(seat, bundle, price):
        contract = pos.book.contracts[seat][bundle]
        terms = contract.terms
        goods = max(order.quantity, terms.moq) * price
        base = goods + terms.freight
        extra_days = max(terms.lead_days, contract.packages.terms[seat].pay_day) - terms.pay_day
        interest = (goods * order.annual_bps * max(0, extra_days) + 3649999) // 3650000
        delay = max(0, terms.lead_days - order.target_days) * order.late_per_day
        return base + (base * terms.duty_bps + 9999) // 10000 + interest + delay

    # Compute the benchmark once from the original public offers. A projected
    # subproblem can lose this purchase option but must keep the same benchmark.
    anchor = min([cover, *(invoice(q.seller, pos.locked.get(q.seller, ()), q.local.ask) for q in pos.board.quotes)])

    weight = LOSS_BPS
    if appetite is not None:
        # Compute directly from independently priced invoices, without consulting the policy.
        standing = []
        for q in pos.board.quotes:
            seat = q.seller
            bundle = pos.locked.get(seat, ())
            days = pos.book.contracts[seat][bundle].terms.lead_days
            standing.append((seat, invoice(seat, bundle, q.local.ask), days))
        weight = 0
        if anchor < cover:
            first, _, days = next(item for item in standing if item[1] == anchor)
            w = windows[first]
            deadline = time.now + (w.late_seconds or w.reply_seconds)
            costs = [cover]
            count = 0
            for seat, cost, lead in standing:
                if seat != first and windows[seat].expires_at > deadline:
                    costs.append(cost)
                    if lead <= order.target_days and cost <= cover and cost - anchor <= appetite.loss_tolerance:
                        count += 1
            gap = min(costs) - anchor
            if gap:
                buffer = appetite.loss_tolerance * (count + 1)
                if days > order.target_days or days + 7 <= order.target_days:
                    buffer *= 2
                stress = gap * (1 + appetite.critical)
                whole, remainder = divmod(10000 * stress, stress + buffer)
                weight = whole + (2 * remainder >= stress + buffer)

    def totals(paths):
        if not isclose(fsum(p for p, _, _ in paths), 1, rel_tol=0, abs_tol=1e-12):
            raise ValueError("Incomplete tree")
        amount = fsum(p * c for p, c, _ in paths)
        exits = fsum(p * x for p, _, x in paths)
        if not dynamic:
            return amount, exits
        # Flatten the distribution of final invoices independently of the
        # planner's recursive aggregation. Exclude impossible paths from maxima.
        losses = [(p, cost - anchor) for p, cost, _ in paths if p > 0 and cost > anchor]
        return Distribution(
            amount,
            exits,
            fsum(p * loss for p, loss in losses),
            fsum(p for p, _ in losses),
            max((loss for _, loss in losses), default=0),
            anchor,
            paths,
            weight,
        )

    @cache
    def enumerate_actions(live, now, depth):
        available = [(cover, Proposal(Move(None, pos.board.emergency)))]
        for seat, state, locked, _ in live:
            available.append((invoice(seat, locked, state.ask), Proposal(Move(seat, state.ask), locked)))
        cost, buy = min(available, key=lambda pair: pair[0])
        choices = {buy: totals([(1, cost, 0)]) if dynamic else (cost, 0)}
        if not depth:
            return choices
        for seat, state, locked, hold in live:
            w = windows[seat]
            source = model if depth == horizon else future
            for bundle in (locked,) if state.turn else pos.book.contracts[seat]:
                menu = source.for_seller(seat, state, bundle) if isinstance(source, JointMenus) else source
                for action in state.actions():
                    if action.kind != "bid":
                        continue
                    bid = action.price
                    row = menu.forecast(state, bid, bundle)
                    if row is None:
                        continue
                    _, accept, walk, cuts = row
                    replies = [(walk, "exit", None)]
                    refusal = 1 - fsum([accept, walk, *(mass for mass, _ in cuts)])
                    for mass, cut in cuts:
                        refused = mass * w.refusal_bps / 10000
                        refusal += refused
                        ask = max(bid + 1, state.ask - round(cut * (state.ask - bid)))
                        replies.append((mass - refused, "counter", ask))
                    replies.append((refusal, "refused", None))
                    waits = [(w.reply_seconds, 10000 - w.late_bps), (w.late_seconds, w.late_bps)]
                    values = [(accept, invoice(seat, bundle, bid), 0)]
                    for seconds, bp in waits:
                        if not bp:
                            continue
                        at = now + seconds
                        others = [x for x in live if x[0] != seat and windows[x[0]].expires_at > at]
                        for mass, event, ask in replies:
                            if mass < -1e-12:
                                raise ValueError("Negative mass")
                            if mass <= 0 or (dynamic and event == "refused" and mass <= 1e-12):
                                continue
                            next_live = list(others)
                            if at < w.expires_at:
                                if event == "refused" and hold:
                                    next_live.append((seat, state.declined(bid), locked, True))
                                if event == "counter":
                                    next_live.append((seat, state.after(bid, ask), bundle, False))
                            options = enumerate_actions(tuple(sorted(next_live)), at, depth - 1)
                            if dynamic:
                                selected = min(options.values(), key=lambda x: (x.score, x.exits))
                                values.extend(
                                    (mass * bp / 10000 * prob, cost, lost + int(event == "exit"))
                                    for prob, cost, lost in selected.paths
                                )
                            else:
                                total, lost = min(options.values(), key=lambda x: (x[0] + fee * x[1], x[1]))
                                values.append((mass * bp / 10000, total, lost + int(event == "exit")))
                    choices[Proposal(Move(seat, bid, True), bundle)] = totals(values)
        return choices

    horizon = min(2, 3 - pos.board.clock)
    initial = tuple(
        (q.seller, q.local, pos.locked.get(q.seller, ()), windows[q.seller].hold == "confirmed")
        for q in pos.board.quotes
    )
    return enumerate_actions(initial, time.now, horizon)


def inspect(turn, risk_errors=None):
    fee = turn.exit_cost * turn.order.quantity
    continuation = ClosingMenus() if turn.payoff else turn.menu
    dynamic = turn.strategy == "dynamic"
    expected = reference(turn.pos, turn.order, turn.menu, continuation, fee, dynamic=dynamic, appetite=turn.appetite)
    if set(expected) != {row.proposal for row in turn.ranked} or len(expected) != len(turn.ranked):
        raise ValueError("Action set mismatch")
    errors = []
    for decision in turn.ranked:
        row = expected[decision.proposal]
        if dynamic:
            amount, exits = row.amount, row.exits
            if not isinstance(decision, RiskDecision) or fee or decision.weight_bps != row.weight:
                raise ValueError("Unexpected risk preference")
            n = turn.order.quantity
            checks = dict(
                anchor_cents=abs(row.anchor - decision.anchor * n),
                loss_cents=abs(row.loss - decision.loss * n),
                probability=abs(row.probability - decision.probability),
                worst_cents=abs(row.worst - decision.worst * n),
                score_cents=abs(row.score - decision.score * n),
            )
            for field, error in checks.items():
                if not error < (1e-10 if field == "probability" else 1e-7):
                    raise ValueError((field, error, decision.proposal))
                if risk_errors is not None:
                    risk_errors[field] = max(error, risk_errors.get(field, 0))
        else:
            amount, exits = row
        diff = abs(amount - decision.expected * turn.order.quantity)
        if diff > 1e-7 or abs(exits - decision.exits) > 1e-10:
            raise ValueError((turn.strategy, turn.pos.board, decision, amount, exits))
        errors.append(diff)
    if dynamic:
        best = min(x.score for x in expected.values())
    else:
        best = min(c + x * fee for c, x in expected.values())
    if abs(best - turn.ranked[0].score * turn.order.quantity) > 1e-7:
        raise ValueError("Incorrect selected ranking")
    return len(expected), max(errors)


def examples():
    for index in range(8):
        case = market(8501, index)
        terms = {s: replace(t, duty_bps=125 * index) for s, t in case.packages.terms.items()}
        packages = Packages(case.packages.order, terms)
        pos = conservative(Book(case.board, packages, replace(LIMITS, allowed=("delivery",)))).start()
        if not pos.board.quotes:
            raise ValueError("Empty audit scenario")
        windows = tuple(
            Window(
                q.seller,
                5 + j,
                0,
                ("confirmed", "unknown", "released")[(index + j) % 3],
                5 + index % 3,
                4000,
                (0, 2500, 10000)[(index + j) % 3],
            )
            for j, q in enumerate(pos.board.quotes)
        )
        pos = replace(pos, timing=Timing(0, windows))
        for clock in range(3):
            yield pos, packages.order
            if clock == 2:
                break
            q = pos.board.quotes[0]
            a = next(a for a in q.local.actions() if a.kind == "bid")
            p = Proposal(Move(q.seller, a.price, True), pos.options(q)[-1])
            if clock == 0 and index % 3 == 0:
                pos = pos.advance(p, None, declined=True, elapsed=0)
            else:
                pos = pos.advance(p, (a.price + q.local.ask + 1) // 2, elapsed=0)


def planners():
    obs = ("price", 20, "split")
    rows = [("A", obs), ("C", obs)] * 4
    histories = {
        "stream": History((obs,) * 8),
        "joint": JointMenus(rows),
        "acceptance": AcceptanceMenus(rows),
        "trust": TrustMenus(rows),
        "payoff": PayoffMenus(rows),
        "calibrated": CalibratedMenus(rows),
    }
    return [
        TurnPlanner(0, strategy, DynamicMenus(rows), loss_weight_bps=LOSS_BPS)
        if strategy == "dynamic"
        else TurnPlanner(75, strategy, histories.get(strategy))
        for strategy in POLICIES
    ]


def model_checks():
    """Check the frozen counts directly, including cells never visited by these orders."""
    cells = Counter()
    for name, model in (("base", load()), ("closing", endings())):
        for group in model.values():
            for key, (n, a, w, cuts) in group.items():
                total = fsum([a, w, *(m for m, _ in cuts)])
                terminal = name == "closing" or key[0] == 2
                if not (
                    n > 0
                    and 0 <= a <= 1
                    and 0 <= w <= 1
                    and 0 <= total <= 1 + 1e-12
                    and (terminal or abs(total - 1) < 1e-12)
                    and all(0 <= v <= 1 for pair in cuts for v in pair)
                ):
                    raise ValueError((name, key))
                cells[name] += 1
    for name, model in {"reader": load_reading(), **tables(), "joint_patient": load_joint()[1]}.items():
        for group in model.values():
            for key, row in group.items():
                total = sum(row[1:8])
                if not (
                    0 < row[0]
                    and total <= row[0]
                    and (key[0] == 2 or total == row[0])
                    and key[:2] in group
                    and all(0 <= s <= n for s, n in zip(row[8:], row[3:8], strict=True))
                    and all(type(n) is int and n >= 0 for n in row[:8])
                ):
                    raise ValueError((name, key))
                cells[name] += 1
    for group in load_counts().values():
        for key, counts in group.items():
            if any(not (type(n) is type(won) is int and 0 <= won <= n) for n, won in counts):
                raise ValueError(("acceptance", key))
            cells["acceptance"] += 1
    return dict(cells)


def run():
    counts = Counter()
    top = 0
    positions = 0
    risk_errors: dict[str, float] = {}
    for pos, order in examples():
        for planner in planners():
            candidates, error = inspect(planner.evaluate(pos, order), risk_errors)
            counts[planner.strategy] += candidates
            top = max(top, error)
        positions += 1
    return dict(
        positions=positions,
        candidates=dict(counts),
        max_error_cents=top,
        dynamic_max_error=risk_errors,
        cells=model_checks(),
    )


if __name__ == "__main__":
    print(json.dumps(run(), indent=2, allow_nan=False))
