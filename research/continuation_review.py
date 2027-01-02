"""Replay archived Payoff changes, separating response branches from later pricing errors."""

from __future__ import annotations

import gzip
import json
from functools import cache
from math import fsum, isclose
from multiprocessing import get_context
from random import Random
from statistics import fmean

from research.calibration_data import AUDIT, ORDERS
from research.calibration_diagnosis import ROOT, load_pairs
from research.payoff_study import CASES, EXIT_USD, SEATS, assignments, market, opening
from src.config.heuristics import DRIFT_WINDOW, V3_DEPTH
from src.engine.exchange import Book, purchase
from src.engine.joint import pricing
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.position import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import resolve_step, settle


def require_same(x, y):
    if not isclose(x, y, abs_tol=1e-7, rel_tol=0):
        raise ValueError(f"Reconstruction mismatch {x} versus {y}")


def reference(case, pos, proposal, report, models):
    """Reprice the nominated action from the raw response cells and immutable contracts.

    Slot market only. Does not call rank, advance, settle or the engine cost functions.
    Suppliers with no supported read retain the standard forecast.
    """
    if pos.timing is not None:
        raise ValueError("Only the archived slot experiment is supported")
    order = case.packages.order
    fallback = pos.board.emergency * order.quantity
    step = pos.board.clock
    fee = EXIT_USD * order.quantity

    @cache
    def invoice(s, b, price):
        if s is None:
            return fallback
        contract = pos.book.contracts[s][b]
        term = contract.terms
        goods = max(term.moq, order.quantity) * price
        subtotal = goods + term.freight
        days = max(0, max(term.lead_days, case.packages.terms[s].pay_day) - term.pay_day)
        return (
            subtotal
            + (subtotal * term.duty_bps + 9999) // 10000
            + (goods * order.annual_bps * days + 3649999) // 3650000
            + max(term.lead_days - order.target_days, 0) * order.late_per_day
        )

    def replies(forecast, ask, price):
        _, accept, walk, cuts = forecast
        uncovered = 1 - fsum([accept, *(mass for mass, _ in cuts)])
        if uncovered < walk - 1e-12:
            raise ValueError("Inconsistent response mass")
        yield max(0.0, uncovered), None
        for mass, cut in cuts:
            yield mass, max(price + 1, ask - round((ask - price) * cut))

    move, b = proposal.move, proposal.bundle
    s = move.seller
    amount = invoice(s, b, move.price)
    if not move.bid:
        return amount, 1.0, amount, 0.0
    target = pos.board.check(move)

    @cache
    def next_choice(counter):
        live = []
        for q in pos.board.quotes:
            if q.through <= step:
                continue
            if q.seller == s:
                if counter is None:
                    continue
                local = q.local.after(move.price, counter)
                locked = b
            else:
                local = q.local
                locked = pos.locked.get(q.seller, ())
            live.append((q.seller, local, locked, q.through))
        buy = min([fallback] + [invoice(t, locked, local.ask) for t, local, locked, _ in live])
        best = (buy, 0.0, buy)
        if step + 1 == V3_DEPTH:
            return buy, 0.0
        for t, local, locked, end in live:
            backup = min(
                [fallback]
                + [invoice(name, deal, z.ask) for name, z, deal, last in live if name != t and last >= step + 2]
            )
            for terms in (locked,) if local.turn else pos.book.contracts[t]:
                for a in local.actions():
                    if a.kind != "bid":
                        continue
                    r = models["rc2"].forecast(local, a.price, terms)
                    if r is None:
                        continue
                    costs = [r[1] * invoice(t, terms, a.price)]
                    for mass, ask in replies(r, local.ask, a.price):
                        cost = backup if ask is None or end < step + 2 else min(backup, invoice(t, terms, ask))
                        costs.append(mass * cost)
                    val = fsum(costs)
                    best = min(best, (val + r[2] * fee, r[2], val))
        return best[2], best[1]

    mixture = {}
    for w in report["scenarios"]:
        key = w["world"].get(s, "rc2")
        mixture.setdefault(key, []).append(w["mass"])
    total, prob, exits = [], [], []
    for key, weights in mixture.items():
        f = models[key].forecast(target.local, move.price, b)
        w = fsum(weights)
        prob.append(w * f[1])
        total.append(w * f[1] * amount)
        exits.append(w * f[2])
        for mass, ask in replies(f, target.local.ask, move.price):
            if mass <= 0:
                continue
            cost, future = next_choice(ask)
            total.append(w * mass * cost)
            exits.append(w * mass * future)
    return amount, fsum(prob), fsum(total), fsum(exits)


def check_side(case, pos, action, report, side, agent, archive, models):
    """Bridge four quantities to the actual bill with telescoping differences.

    First reveal only a purchase vs no purchase. Then reveal the actual counter
    or lost offer. Settle one more bid under the original horizon, then compare
    against rolling RC2. The conditional estimate uses the original model.
    """
    invoice, p, expected, exits = reference(case, pos, action, report, models)
    require_same(invoice, archive["invoice"])
    require_same(expected, report["value"][side + "_cost"])
    require_same(expected, archive["expected"])
    require_same(exits, report["value"][side + "_exits"])
    require_same(p, archive["deal"])
    first, bill = resolve_step(case, pos, action)
    done = first.outcome in ("deal", "accept", "cover")
    require_same(int(done), archive["first"])
    require_same(bill.cash + bill.delay + bill.funding, invoice)

    def full(q):
        return action if q is pos else agent.baseline(q)

    actual = settle(case, full, pos)
    paid = actual.cost.cash + actual.cost.delay + actual.cost.funding
    require_same(paid, archive["actual"])
    require_same(actual.walks, archive["walks"])
    detail = None
    if done:
        conditional = after = limited = invoice
    else:
        if p >= 1:
            raise ValueError("Non-purchase with a certain purchase forecast")
        conditional = (expected - p * invoice) / (1 - p)
        follow = pos.advance(action, first.reply, declined=first.outcome == "deadline")
        decision = agent.baseline.rank(follow, lookahead=False)[0]
        after = decision.expected * case.packages.order.quantity
        result = settle(case, lambda q: decision.proposal if q is follow else purchase(q).proposal, follow)
        limited = result.cost.cash + result.cost.funding + result.cost.delay
        next_action = decision.proposal
        if next_action.move.bid:
            nxt = follow.board.check(next_action.move).local
            price = next_action.move.price
            kind = "new" if not nxt.turn else "repeat" if price == nxt.history[-1][0] else "raise"
            rate = models["rc2"].forecast(nxt, price, next_action.bundle)[1]
            detail = dict(kind=kind, p=rate, deal=int(result.trace[0].outcome == "deal"), error=(limited - after) / 100)
        else:
            require_same(limited, after)
    if pos.board.clock > 0:
        require_same(limited, paid)
    return (conditional - expected, after - conditional, limited - after, paid - limited), detail


def stream(job):
    mode, seed, targets = job
    history, output = [], []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        alias = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        agent = PayoffAgent(PayoffMenus([(alias.get(k), obs) for k, obs in history]), EXIT_USD)
        first = []

        def choose(q, first=first, agent=agent):
            a = agent(q)
            if not first and agent.last["value"] is not None:
                first.append((q, agent.last, agent.safe_rank[0].proposal, agent.read_rank[0].proposal))
            return a

        result = settle(case, choose, pos)
        history = (history + [opening(pos, ids, result)])[-DRIFT_WINDOW:]
        if bool(first and first[0][1]["take"]) != (i in targets):
            raise ValueError((mode, seed, i, "Eligibility mismatch"))
        if i not in targets:
            continue
        q, r, a, b = first[0]
        ref = targets[i]
        models = {k: pricing(k) for k in r["profiles"]}
        hit = all(
            r["estimates"][s]["profile"] == getattr(case.vendors[s], "tactic", "rc2")
            for s in r["scenarios"][0]["world"]
        )
        if hit != ref["hit"] or q.board.clock != ref["clock"]:
            raise ValueError("Mismatch in label or turn")
        parts = []
        bids = {}
        for side, action in (("safe", a), ("read", b)):
            part, bids[side] = check_side(case, q, action, r, side, agent, ref[side], models)
            parts.append(part)
        delta = [(v - u) / 100 for u, v in zip(*parts, strict=True)]
        require_same(fsum(delta), (ref["expected_saving"] - ref["saving"]) / 100)
        require_same(delta[0], (ref["read"]["rate_error"] - ref["safe"]["rate_error"]) / 100)
        called = r["scenarios"][0]["world"]
        partial = any(x.move.bid and x.move.seller not in called for x in (a, b))
        output.append(
            dict(
                mode=mode,
                seed=seed,
                index=i,
                hit=hit,
                turn=q.board.clock,
                components=delta,
                partial=partial,
                bids=bids,
                realized=ref["saving"] / 100,
            )
        )
    return output


def run():
    groups = {(m, s): {} for m in CASES for s in AUDIT}
    for item in load_pairs():
        if item["first"] and item["take"] and item["seed"] in AUDIT:
            g = groups[item["mode"], item["seed"]]
            if item["idx"] in g:
                raise ValueError("Duplicate change")
            g[item["idx"]] = item
    with get_context("fork").Pool(3) as pool:
        return [r for batch in pool.imap(stream, [(m, s, v) for (m, s), v in groups.items()]) for r in batch]


def metrics(group):
    """Resample whole histories together with all their market variants."""

    def values(row):
        v = row["components"]
        return [*v, fsum(v[1:]), fsum(v), row["realized"]]

    names = ("immediate", "reply_mix", "next_bid", "rolling", "continuation", "total", "realized")
    streams = {seed: [] for seed in AUDIT}
    for row in group:
        streams[row["seed"]].append(values(row))
    if not all(streams.values()):
        raise ValueError("Missing held-out seed")
    totals = [(len(rows), *(fsum(col) for col in zip(*rows, strict=True))) for rows in streams.values()]
    rng = Random(8502)
    samples = []
    for _ in range(4096):
        draw = rng.choices(totals, k=len(totals))
        n, *sums = (fsum(col) for col in zip(*draw, strict=True))
        samples.append([x / n for x in sums])
    columns = zip(*map(values, group), strict=True)
    terms = {}
    for name, column, boot in zip(names, columns, zip(*samples, strict=True), strict=True):
        ranked = sorted(boot)
        terms[name] = dict(
            mean=fmean(column),
            mean_absolute=fmean(map(abs, column)),
            ci=[ranked[int(len(boot) * p)] for p in (0.025, 0.975)],
        )
    branches = {}
    for side in ("safe", "read"):
        bids = [r["bids"][side] for r in group if r["bids"][side] is not None]
        branches[side] = {}
        for key in ("all", "new", "repeat", "raise"):
            sub = [b for b in bids if key == "all" or b["kind"] == key]
            if sub:
                branches[side][key] = dict(
                    n=len(sub),
                    forecast=fmean(b["p"] for b in sub),
                    deal=fmean(b["deal"] for b in sub),
                    bias=fmean(b["error"] for b in sub),
                    per_pair=fsum(b["error"] for b in sub) / len(group),
                )
    require_same(branches["read"]["all"]["per_pair"] - branches["safe"]["all"]["per_pair"], terms["next_bid"]["mean"])
    return dict(n=len(group), unclassified_bid=sum(r["partial"] for r in group), terms=terms, following_bids=branches)


def summarize(rows):
    return {
        key: metrics([r for r in rows if hit is None or r["hit"] == hit])
        for key, hit in (("all", None), ("correct", True), ("mistaken", False))
    }


def save(rows):
    report = summarize(rows)
    with gzip.GzipFile(ROOT / "continuation_review.jsonl.gz", "wb", mtime=0) as f:
        for row in rows:
            f.write((json.dumps(row, allow_nan=False, separators=(",", ":")) + "\n").encode())
    (ROOT / "continuation_review.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    save(run())
