"""Validate a confirmed buyer plan, including history, quote windows and risk limits."""

from __future__ import annotations

from dataclasses import replace

from src.config.heuristics import V3_DEPTH
from src.engine.hazard_fit import load_hazard_fit
from src.engine.position import restore_position
from src.engine.response_table import LIMITS
from src.engine.timing import RiskLimit, Timing, Window
from src.pilot.mandate import build

FIELDS = {
    "order",
    "clock",
    "deal_id",
    "slot_seconds",
    "currency",
    "emergency",
    "exit_cost",
    "offers",
    "allowed",
    "terms_confirmed",
    "locked_delivery",
}


def prepare(snap: dict, plan: dict, now: int, *, demo: bool = False):
    if (
        set(plan) - {"strategy", "max_extra", "loss_weight_bps", "appetite"} != FIELDS
        or ("appetite" in plan and type(plan["appetite"]) is not dict)
        or ("loss_weight_bps" in plan and type(plan["loss_weight_bps"]) is not int)
        or plan["allowed"] not in ([], ["delivery"])
        or plan["terms_confirmed"] is not True
        or snap["stop"] is not False
        or plan["currency"] not in ("USD", "CNY", "EUR", "GBP", "TWD")
        or not isinstance(plan["deal_id"], str)
        or not plan["deal_id"]
    ):
        raise ValueError("Check order confirmations, allowed terms, currency and desk status")
    if "hazard_assumptions" in snap and "risk_tolerance" not in snap["deal"]:
        raise ValueError("Missing desk risk limit")
    if not isinstance(plan["offers"], dict):
        raise ValueError("Invalid offers")
    for spec in plan["offers"].values():
        if set(spec) - {"reply_seconds", "hold", "late_seconds", "late_bps", "refusal_bps", "declines"} != {
            "id",
            "event_id",
            "received_at",
            "expires_at",
            "opening",
            "terms",
            "confirmed",
            "history",
        }:
            raise ValueError("Unexpected quote fields")
        if not all(isinstance(spec[k], str) and spec[k].strip() for k in ("id", "event_id", "received_at")):
            raise ValueError("Missing quote identity")
        if not isinstance(spec["history"], list) or len(spec["history"]) > V3_DEPTH:
            raise ValueError("Invalid history")
        if any(not isinstance(pair, list) or len(pair) != 2 for pair in spec["history"]):
            raise ValueError("Expected previous price-only bids and counters")
        if type(spec["expires_at"]) is not int:
            raise ValueError("Invalid expiry")
        if not isinstance(spec.get("declines", []), list):
            raise ValueError("Expected refusal indices")
    if any(
        not isinstance(c, dict)
        or c.get("quote_confirmed")
        and c.get("walked_away") is not True
        and c["id"] not in {v["id"] for v in plan["offers"].values()}
        for c in snap["suppliers"]
    ):
        raise ValueError("Missing confirmed supplier")
    board, packages = build(snap, plan, now, demo=demo, skip_inactive=True)
    live = {q.seller for q in board.quotes}
    excluded = {}
    cards = {c["id"]: c for c in snap["suppliers"]}
    for name, spec in plan["offers"].items():
        if name in live:
            continue
        if cards[spec["id"]]["walked_away"]:
            excluded[name] = "exit"
        elif cards[spec["id"]]["blocked"]:
            excluded[name] = "blocked"
        elif spec["expires_at"] <= now:
            excluded[name] = "expired"
        else:
            excluded[name] = "mandate"
    if not live:
        raise ValueError("No active feasible quotes. Verify the fallback separately.")
    # Only a confirmed seven-day extension can be carried over. Restore the
    # original terms so the catalog charges the extension exactly once.
    locked = plan["locked_delivery"]
    if (
        not isinstance(locked, list)
        or sorted(set(locked)) != locked
        or not set(locked).issubset(
            {q.seller for q in board.quotes if q.local.turn > len(q.local.declines)} | set(excluded)
        )
        or locked
        and not plan["allowed"]
    ):
        raise ValueError("Invalid delivery history")
    locked = [name for name in locked if name in live]
    original = dict(packages.terms)
    for name in locked:
        actual = original[name]
        original[name] = replace(actual, lead_days=actual.lead_days - LIMITS.later_days)
    packages = replace(packages, terms=original)
    locks: dict[str, tuple[str, ...]] = {
        q.seller: ("delivery",) if q.seller in locked else () for q in board.quotes if q.local.turn
    }
    # Each bid consumes one decision, including a reply within the same second.
    # The historical slot duration is only a fallback estimate for missing reply times.
    risk = None
    if "risk_tolerance" in snap["deal"]:
        params = snap.get("hazard_assumptions", {})
        fit = load_hazard_fit()
        risk = RiskLimit(
            snap["deal"]["risk_tolerance"],
            params.get("intercept", fit.intercept),
            params.get("quote_gap", fit.gap_coef),
        )
    timing = Timing(
        now,
        tuple(
            Window(
                name,
                spec["expires_at"],
                spec.get("reply_seconds", plan["slot_seconds"]),
                spec.get("hold", "unknown"),
                spec.get("late_seconds"),
                spec.get("late_bps", 0),
                spec.get("refusal_bps", 0),
            )
            for name, spec in sorted(plan["offers"].items())
            if name in live
        ),
        risk,
        plan.get("max_extra"),
    )
    pos = restore_position(board, packages, tuple(plan["allowed"]), locks, timing)
    return pos, packages.order, excluded
