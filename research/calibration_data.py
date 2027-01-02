"""Reconstruct old Payoff disagreements. Hidden responses are available to the evaluator only."""

from math import fsum
from multiprocessing import get_context

from research.payoff_study import CASES, EXIT_USD, SEATS, assignments, market, measure, opening
from src.config.heuristics import DRIFT_WINDOW
from src.engine.exchange import Book, purchase
from src.engine.joint import pricing
from src.engine.payoff import PayoffAgent, PayoffMenus
from src.engine.position import conservative
from src.engine.response_table import LIMITS
from src.sim.exchange import resolve_step, settle

AUDIT = tuple(range(8101, 8109)) + tuple(range(8201, 8209))
ORDERS = 128


def inspect(case, state, report, actions, baseline):
    """Force each public choice, then use the identical, unprivileged RC2 continuation."""
    worlds = report["scenarios"]
    seats = list(worlds[0]["world"])
    called = {s: report["estimates"][s]["profile"] for s in seats}
    hit = all(getattr(case.vendors[s], "tactic", "rc2") == v for s, v in called.items())
    v = report["value"]
    row = dict(
        take=report["take"],
        hit=hit,
        clock=state.board.clock,
        profile="+".join(sorted(set(called.values()))),
        sellers=len(state.board.quotes),
        direct=round(purchase(state).expected * case.packages.order.quantity),
        same=actions[0].move.seller == actions[1].move.seller,
        **v,
    )
    for label, action in zip(("safe", "read"), actions, strict=True):

        def policy(pos, a=action):
            return a if pos is state else baseline(pos)

        seat = action.move.seller
        q = state.board.check(action.move)
        step, bill = resolve_step(case, state, action)
        trial = settle(case, policy, state)
        amount, exits, cover, *_ = measure(trial)
        expected = v[label + "_cost"]
        cost = bill.cash + bill.funding + bill.delay
        prob = 1.0
        if action.move.bid:
            rates = {
                key: pricing(key).forecast(q.local, action.move.price, action.bundle)[1] for key in report["profiles"]
            }
            prob = fsum(w["mass"] * rates[w["world"].get(seat, "rc2")] for w in worlds)
        # Assign all incremental spend beyond a first-try purchase to the non-deal branch.
        followup = (expected - cost) / (1 - prob) if prob < 1 else 0
        first = int(step.outcome in ("deal", "cover", "accept"))
        row[label] = dict(
            price=action.move.price,
            terms=bool(action.bundle),
            bid=action.move.bid,
            style=called.get(seat, "rc2"),
            turn=q.local.turn if q else None,
            deal=prob,
            first=first,
            response=step.outcome,
            invoice=cost,
            actual=amount,
            walks=exits,
            cover=cover,
            error=amount - expected,
            rate_error=(prob - first) * followup,
            continuation_error=amount - cost - (1 - first) * followup,
        )
    row["saving"] = row["safe"]["actual"] - row["read"]["actual"]
    row["extra_exits"] = row["read"]["walks"] - row["safe"]["walks"]
    return row


def stream(job):
    mode, seed = job
    past, rows = [], []
    for i in range(ORDERS):
        ids = assignments(seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        case = market(mode, seed, i, ids)
        pos = conservative(Book(case.board, case.packages, LIMITS)).start()
        model = PayoffMenus([(aliases.get(k), obs) for k, obs in past])
        agent = PayoffAgent(model, EXIT_USD)
        order = []

        def choose(state, agent=agent, order=order):
            action = agent(state)
            if agent.last["value"] is not None:
                order.append((state, agent.last, (agent.safe_rank[0].proposal, agent.read_rank[0].proposal)))
            return action

        result = settle(case, choose, pos)
        for j, (state, report, actions) in enumerate(order):
            row = inspect(case, state, report, actions, agent.baseline)
            rows.append(dict(mode=mode, seed=seed, idx=i, first=j == 0, **row))
        past = (past + [opening(pos, ids, result)])[-DRIFT_WINDOW:]
    return rows


def collect(seeds):
    with get_context("fork").Pool(4) as pool:
        return [r for block in pool.imap(stream, [(m, s) for m in CASES for s in seeds]) for r in block]
