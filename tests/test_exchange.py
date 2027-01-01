"""Paired exchange and price-only contracts, independent of external services."""

from __future__ import annotations

from dataclasses import replace
from itertools import product

import pytest

from src.engine.adaptive import Observations
from src.engine.exchange import BUNDLES, ISSUES, Book, Negotiator, Proposal, Responses
from src.engine.market import Coordinator, Market, Move, Quote, RangeModel
from src.engine.packages import Order, Packages, Terms
from src.engine.v3 import State
from src.sim.exchange import LIMITS, Preferences, market, play
from src.sim.exchange_report import summarize
from src.sim.market import EXIT_COST, fit, play as original_play, world


def room(n=2, through=3, **options):
    s = State(1000, 1200, (1200,) * 4)
    board = Market(0, tuple(Quote(name, through, s) for name in "ABC"[:n]), 1200, 1200)
    terms = Terms(100, 0, 14, 30)
    packages = Packages(replace(Order(100, 120, 130000, 21, 35, 1200, 350), **options), dict.fromkeys("ABC", terms))
    return Book(board, packages, LIMITS).start()


def fitted():
    s = room().board.quotes[0].local
    groups = {}
    for bundle in BUNDLES:
        data = Observations(width=3, bins=4)
        data.add(s, 800, "deal" if bundle else "walk")
        data.add(s, 850, "counter", 920)
        data.add(s.after(850, 920), 874, "deal")
        groups[bundle] = data.fit(minimum=1, walk_cost=0)
    model = RangeModel(groups[()], {"all": groups[()]}, 4)
    return Negotiator(Responses(model, groups, LIMITS), EXIT_COST)


def test_complete_menu_has_binding_terms_and_lost_credit_is_charged():
    p = room()
    q = p.board.quotes[0]
    assert set(p.options(q)) == set(BUNDLES) and len(BUNDLES) == 8
    contract = p.check(Proposal(Move("A", 800, True), ISSUES))
    assert contract.terms == Terms(105, 0, 21, 16)
    c = contract.cost(800)
    assert (c.units, c.cash, c.funding, c.delay) == (105, 84000, 387, 0)
    assert p.book.contracts["A"][("payment",)].cost(800).funding == 369
    assert p.book.contracts["A"][()].cost(800).funding == 0
    assert p.book.contracts["A"][("volume",)].cost(960).per_unit > 1000


def test_approval_and_cost_bounds():
    assert all("volume" not in b for b in room(max_units=104).book.contracts["A"])
    assert all("delivery" not in b for b in room(latest_days=20, target_days=19).book.contracts["A"])
    with pytest.raises(ValueError):
        replace(LIMITS, allowed=("payment", "payment"))
    with pytest.raises(ValueError):
        replace(LIMITS, earliest_payment=20).apply(100, Terms(100, 0, 14, 30), ("payment",))
    with pytest.raises(ValueError):
        room(budget=119999)
    p = room()
    p.book.limits = replace(LIMITS, later_days=6)
    with pytest.raises(ValueError):
        fitted().rank(p)


def test_supplier_counter_preserves_only_that_bundle_and_cannot_reset():
    p = room()
    a = Proposal(Move("A", 800, True), ("delivery", "payment"))
    with pytest.raises(ValueError):
        p.check(a)
    with pytest.raises(ValueError):
        p.check(Proposal(Move("A", 1000), ("delivery",)))
    p = p.advance(Proposal(Move("A", 800, True), ("delivery",)), 960)
    assert p.locked == {"A": ("delivery",)}
    assert p.options(p.board.quotes[1]) == BUNDLES
    assert p.check(Proposal(Move("A", 960), ("delivery",))).terms.lead_days == 21
    for b in [(), ("delivery", "volume"), ("volume",)]:
        with pytest.raises(ValueError):
            p.check(Proposal(Move("A", 864, True), b))
    p = p.advance(Proposal(Move("B", 800, True), ("payment",)), 900)
    assert p.locked == {"A": ("delivery",), "B": ("payment",)}
    p = p.advance(Proposal(Move("A", 864, True), ("delivery",)), None)
    assert p.locked == {"B": ("payment",)}
    assert fitted()(p) == Proposal(Move("B", 900), ("payment",))
    with pytest.raises(ValueError):
        p.advance(fitted()(p), None)


def test_expiry_cancels_any_quoted_term_and_exits_remove_no_rival():
    p = room(1, 0)
    action = Proposal(Move("A", 800, True), ISSUES)
    expired = p.advance(action, 910)
    assert expired.locked == {}
    assert fitted()(expired) == Proposal(Move(None, 1200))
    with pytest.raises(ValueError):
        expired.check(action)
    p = room()
    assert p.advance(action, None).board.quotes == (p.board.quotes[1],)
    with pytest.raises(ValueError):
        p.check(Proposal(Move(None, 1200), ISSUES))


def test_enumerated_expected_values_price_every_counter_and_rival():
    p = room(1)
    policy = fitted()
    values = {c.proposal: c for c in policy.rank(p)}
    assert values[Proposal(Move("A", 800, True))].score == 1275
    assert values[Proposal(Move("A", 800, True), ("volume",))].expected == 840
    assert values[Proposal(Move("A", 850, True), ("volume",))].expected == pytest.approx(874 * 1.05)
    assert (
        values[Proposal(Move("A", 850, True), ("payment",))].expected
        == p.book.contracts["A"][("payment",)].cost(874).per_unit
    )
    assert policy(p) == Proposal(Move("A", 800, True), ("delivery",))
    q = room(1, 0)
    expired = {c.proposal: c for c in policy.rank(q)}
    assert expired[Proposal(Move("A", 850, True), ("volume",))].expected == 1200


def test_hidden_preferences_have_no_effect_on_public_quotes_or_plain_bids():
    original = market(3490, 0)
    zero = market(3490, 0, "indifferent")
    assert original.board == zero.board and original.packages == zero.packages
    supplier = original.vendors["A"]
    assert Preferences(800, 220, 700).vendor(supplier, 1000, ()).floor == supplier.floor
    assert Preferences(800, 220, 700).vendor(supplier, 1000, ISSUES).floor == supplier.floor - 100
    assert Preferences(0, 0, 0).vendor(supplier, 1000, ISSUES) == supplier
    assert not hasattr(room(), "vendors")
    with pytest.raises(ValueError):
        market(3401, 1)


def test_no_swap_matches_every_v33_action_and_cost():
    base = fit(6000)
    policy = Negotiator(Responses(base, {}, LIMITS), EXIT_COST)
    for i, regime in product(range(12), ("standard", "tight", "expensive")):
        case = market(3499, i, regime)
        board = case.packages.feasible(case.board)
        incumbent = Coordinator(base, update=False, walk_cost=EXIT_COST, unit_cost=case.packages)
        before = original_play(replace(world(3499, i), initial=board), incumbent, terminal=incumbent)
        after = play(case, policy, ())
        assert before.trace == tuple((t.action.move, t.outcome, t.reply) for t in after.trace)
        assert before.walks == after.walks
        assert after.cost.per_unit == (case.packages(before.winner, before.cost) if before.winner else before.cost)
        assert after == play(case, policy)
    report = summarize([after, after], [after, after])
    assert report["wins_ties_losses"] == [0, 2, 0]


def test_public_plan_roundtrip_and_locked_followup():
    import json
    from src.sim.exchange_demo import DEMO, read, recommend

    plan = json.loads(DEMO.read_text())
    pos = read(plan)
    assert pos.board.clock == 0
    plan["history"] = [dict(seller="A", bid=795, bundle=["delivery"], reply=875)]
    pos = read(plan)
    assert pos.locked == {"A": ("delivery",)}
    assert pos.board.quotes[0].local.ask == 875
    assert recommend(pos, fitted())["clock"] == 1
    plan["history"].append(dict(seller="A", bid=831, bundle=["delivery"], reply=859))
    assert read(plan).check(Proposal(Move("A", 859), ("delivery",))).terms.lead_days == 20
    for key, value in [("allowed", []), ("exit_cost", -1), ("extra", "private"), ("history", ["bad"])]:
        with pytest.raises(ValueError):
            read(plan | {key: value})


def test_slack_rule_preserves_original_quotes_and_restricts_new_delays():
    import json
    from src.sim.exchange_demo import DEMO, read

    plan = json.loads(DEMO.read_text())
    plan.update(allowed=["delivery"], protect_target=True)
    pos = read(plan)
    assert set(pos.book.contracts) == {"A", "B", "C"}
    assert tuple(pos.book.contracts["A"]) == ((), ("delivery",))
    assert tuple(pos.book.contracts["B"]) == ((),)
    plan["earliest_payment"] = 20
    plan["allowed"] = ["payment"]
    assert tuple(read(plan).book.contracts["B"]) == ((),)


def test_metrics_use_paired_cost_not_cheapest_unit():
    from src.engine.packages import Cost
    from src.sim.exchange import Result, Step

    def result(price, units, terms):
        return Result(
            Cost(units, units * price, 0, 0, 100),
            0,
            (Step(Proposal(Move("A", price, True), terms), "deal", None),),
            10,
            15,
            False,
        )

    base = result(1000, 100, ())
    swapped = result(980, 105, ("volume",))
    stats = summarize([swapped] * 2, [base] * 2)
    assert stats["baseline_minus_policy"]["economic"]["mean"] == -29
    assert stats["cheaper_unit_but_costlier_order"] == 2
    assert stats["wins_ties_losses"] == [0, 0, 2]


def test_conservative_cli_never_expands_permission():
    import json
    from src.sim.exchange_demo import DEMO, read

    plan = json.loads(DEMO.read_text())
    guarded = read(plan, slack_only=True)
    assert tuple(guarded.book.contracts["A"]) == ((), ("delivery",))
    assert all(tuple(guarded.book.contracts[k]) == ((),) for k in "BC")
    denied = read(plan | {"allowed": ["volume"]}, slack_only=True)
    assert all(tuple(d) == ((),) for d in denied.book.contracts.values())


def test_supplier_cost_check_only_avoids_existing_rush_charges():
    from src.sim.exchange_costs import credits

    assert credits(800, 1000, 100, 10, 20, 12, 20, 5) == Preferences(76, 37, 350)
    assert credits(800, 1000, 100, 20, 20, 12, 20, 5).delivery == 0
    assert credits(800, 1000, 100, 19, 20, 12, 20, 5).delivery == 50


def test_bundle_cannot_consume_unapproved_cash_on_a_counter():
    p = room()
    order = Order(100, 120, 120000, 21, 35, 1200, 350)
    # Current price is feasible. A 5-unit increase risks exceeding cash authorization on a counter.
    packages = Packages(order, dict.fromkeys("AB", Terms(100, 16500, 14, 30)))
    book = Book(p.board, packages, LIMITS)
    assert () in book.contracts["A"]
    assert ("volume",) not in book.contracts["A"]
    with pytest.raises(ValueError):
        book.start().check(Proposal(Move("A", 800, True), ("volume",)))


def test_all_archived_replays_obey_authority_and_reconcile():
    import json
    from src.sim.exchange_demo import DEMO

    games = json.loads((DEMO.parents[2] / "results/core_v34_replay.json").read_text())["games"]
    assert len(games) == 80
    for index, g in enumerate(games):
        case = market(3402, index)
        assert index == g["index"]
        for b in BUNDLES + (("slack",),):
            guarded = b == ("slack",)
            options = ("delivery",) if guarded else b
            limits = replace(LIMITS, allowed=options, protect_target=guarded)
            pos = Book(case.board, case.packages, limits).start()
            row = (
                g["slack"]
                if guarded
                else g["exchange"]
                if b == ISSUES
                else g["price"]
                if not b
                else g["alternatives"]["+".join(b)]
            )
            for step in row["trace"]:
                action = Proposal(Move(step["seller"], step["price"], step["bid"]), tuple(step["bundle"]))
                c = pos.check(action)
                if c is not None:
                    assert step["lead"] == c.terms.lead_days and step["pay"] == c.terms.pay_day
                    assert step["units"] == c.cost(action.move.price).units
                    if action.move.bid:
                        q = pos.board.check(action.move)
                        vendor = case.benefits[q.seller].vendor(case.vendors[q.seller], q.local.opening, action.bundle)
                        outcome, price = vendor.reply(q.local, action.move.price)
                        assert outcome == step["outcome"]
                        assert step["reply"] == (price if outcome == "counter" else None)
                if step["outcome"] in ("counter", "walk", "deadline"):
                    pos = pos.advance(action, step["reply"])
            assert step["outcome"] in ("cover", "accept", "deal")
            assert row["economic"] == (c.cost(step["price"]).per_unit if c else case.board.emergency)
