"""Read-only snapshot adapter shared by the legacy experiment and the pilot."""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path

from src.engine.market import Market, Quote
from src.engine.packages import Order, Packages, Terms, natural
from src.engine.v3 import State


def cents(value: object) -> int:
    if type(value) not in (int, float, str) or not re.fullmatch(r"\d{1,12}(?:\.\d{1,8})?", str(value)):
        raise ValueError("Invalid desk amount")
    d = Decimal(str(value)) * 100
    if not d.is_finite() or d <= 0 or d != d.to_integral_value():
        raise ValueError("Desk amount must be exact to cents")
    return int(d)


def snapshot(path: Path, deal_id: str) -> dict:
    """Never open DeskStore, which can migrate or create a database."""
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        # Outcome and snapshot publication are separate writes. Check both in one
        # read transaction, including older snapshots lacking a terminal flag.
        db.execute("BEGIN")
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hazard_outcomes'").fetchone():
            if db.execute(
                "SELECT 1 FROM hazard_outcomes WHERE deal_id=? AND outcome='agreed' LIMIT 1", (deal_id,)
            ).fetchone():
                raise ValueError("Order already agreed")
        row = db.execute("SELECT payload_json FROM snapshots WHERE deal_id=?", (deal_id,)).fetchone()
    if row is None:
        raise ValueError("Missing snapshot")
    return json.loads(row[0])


def build(
    snap: dict, plan: dict, now: int, *, demo: bool = False, skip_inactive: bool = False
) -> tuple[Market, Packages]:
    deal = snap["deal"]
    if (
        snap.get("stop") is True
        or (snap.get("headline") or {}).get("agreed_landed") is not None
        or deal["id"] != plan["deal_id"]
        or deal["currency"] != plan["currency"]
        or not re.fullmatch("[A-Z]{3}", plan["currency"])
        or deal["include_unverified"] is not False
        or snap["anchor_pending"] is not False
        or snap["unconfirmed_numbers_used"] != 0
        or snap["review"] != []
    ):
        raise ValueError("Unconfirmed or incompatible desk snapshot")
    order = Order(**plan["order"])
    if order.quantity != deal["quantity"] or type(deal["quantity"]) is bool:
        raise ValueError("Order quantity changed")
    ceiling = cents(deal["ceiling_price"])
    clock, slot, cover = plan["clock"], plan["slot_seconds"], plan["emergency"]
    natural(now, clock, slot, cover, plan["exit_cost"])
    if clock > 3 or not slot or not 1 <= len(plan["offers"]) <= 5:
        raise ValueError("Invalid clock or supplier count")
    cards = {c["id"]: c for c in snap["suppliers"]}
    if len(cards) != len(snap["suppliers"]):
        raise ValueError("Duplicate supplier")
    quotes = []
    terms = {}
    for alias, spec in sorted(plan["offers"].items()):
        if alias not in ("A", "B", "C", "D", "E") or spec["confirmed"] is not True:
            raise ValueError("Expected confirmed terms for a unique anonymous seat")
        if spec["id"] not in cards:
            raise ValueError("Unknown or repeated supplier")
        card = cards.pop(spec["id"])
        if skip_inactive and (card["walked_away"] is True or card["blocked"] is True):
            continue
        if (
            card["quote_confirmed"] is not True
            or card["currency"] != plan["currency"]
            or card["origin"] != ("fixture" if demo else "live")
            or any(
                card[k] is not False
                for k in ("blocked", "needs_keep_confirmation", "excluded_from_decision", "walked_away", "counter_held")
            )
            or not card["accepted_event_ids"]
            or card["accepted_event_ids"][-1] != spec["event_id"]
            or card["quote_received_at"] != spec["received_at"]
        ):
            raise ValueError("Quote unconfirmed, replaced or blocked")
        events = [e for e in snap["events"] if e["id"] == spec["event_id"]]
        if len(events) != 1:
            raise ValueError("Expected one accepted event")
        event = events[0]
        if (
            event["supplier_id"] != spec["id"]
            or event["status"] != "accepted"
            or event["received_at"] != spec["received_at"]
            or event["parsed"].get("currency") not in (None, plan["currency"])
            or cents(event["parsed"]["unit_price"]) != cents(card["latest_quote"])
        ):
            raise ValueError("Event and supplier card disagree")
        stamp = datetime.fromisoformat(spec["received_at"])
        expiry = spec["expires_at"]
        natural(expiry)
        if stamp.tzinfo is None or stamp.timestamp() > now or expiry <= stamp.timestamp():
            raise ValueError("Quote stale or not yet observed")
        validity = card.get("quote_validity")
        if validity and (
            validity["status"] != "stated"
            or datetime.fromtimestamp(expiry, timezone.utc).date() > date.fromisoformat(validity["valid_until"])
        ):
            raise ValueError("Conflicting or overstated validity")
        if expiry <= now:
            if not skip_inactive:
                raise ValueError("Expired quote")
            continue
        through = min(3, clock + (expiry - now - 1) // slot)
        local = State(
            spec["opening"],
            ceiling,
            (cover,) * 4,
            tuple(tuple(pair) for pair in spec["history"]),
            tuple(spec.get("declines", [])),
        )
        if local.ask != cents(card["latest_quote"]):
            raise ValueError("History and current price disagree")
        quotes.append(Quote(alias, through, local))
        contract = Terms(**spec["terms"])
        parsed = event["parsed"]
        # Desk charges are per unit, plan freight includes all fixed shipping and fees.
        # Never import a tax-inclusive adder as a constant across bid prices.
        freight, fees, duty = (parsed.get(k) for k in ("freight", "fees", "duty_rate"))
        if duty is not None:
            rate = Decimal(str(duty)) * 10000
            if not rate.is_finite() or rate < 0 or rate != rate.to_integral_value():
                raise ValueError("Duty must be exact to a basis point")
            if "duty_bps" in spec["terms"] and contract.duty_bps != rate:
                raise ValueError("Conflicting duty rates")
            contract = replace(contract, duty_bps=int(rate))
        elif "landed_status" in card and "duty_bps" not in spec["terms"]:
            raise ValueError("Confirm duty_bps explicitly for incomplete desk costs")
        if freight is not None or fees is not None:
            fixed = sum(Decimal(str(x)) for x in (freight, fees) if x is not None)
            amount = fixed * max(order.quantity, contract.moq) * 100
            if amount > contract.freight or (None not in (freight, fees) and amount != contract.freight):
                raise ValueError("Desk shipping and fees disagree with confirmed order freight")
        for key, field, amount in (
            ("supplier_moq", "quantity", contract.moq),
            ("supplier_lead_time", "days", contract.lead_days),
        ):
            stated = card.get(key)
            if stated and (stated["status"] != "stated" or stated[field] != amount):
                raise ValueError("Conflicting order terms")
        terms[alias] = contract
    packages = Packages(order, terms)
    board = packages.feasible(Market(clock, tuple(quotes), ceiling, cover))
    return board, packages
