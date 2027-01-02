"""Atomic, versioned review records. Only anonymous aliases and bounded amounts are kept."""

from __future__ import annotations
import json
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from statistics import fmean
from src.engine.packages import natural
from src.engine.trace import decision_rates


def packed(data):
    return json.dumps(data, sort_keys=True, allow_nan=False, separators=(",", ":"))


@contextmanager
def transaction(folder: Path):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "reviews.sqlite3", timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS reviews(
            case_id TEXT PRIMARY KEY, source TEXT NOT NULL UNIQUE,prediction TEXT NOT NULL, observed TEXT)""")
        yield db


def check_key(case):
    if not isinstance(case, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,64}", case):
        raise ValueError("Use an anonymous case key")


def save(folder, case, source, prediction, *, validate=None):
    check_key(case)
    if prediction["demo"] is not False or prediction["automatic_execution"] is not False:
        raise ValueError("Only shadow predictions may be logged")
    if prediction["valid_until_exclusive"] is None:
        raise ValueError("Cannot log a forecast without active quotes")
    with transaction(folder) as db:
        if validate is not None:
            validate()
        row = db.execute("SELECT source,prediction,observed FROM reviews WHERE case_id=?", (case,)).fetchone()
        if row:
            prior = json.loads(row[1])
            # A retry inside the same validity window changes only the observation time.
            # Compare every deadline, assumption and decision, retaining the original record.
            retry = dict(prior, recorded_at=prediction["recorded_at"])
            if "timing" in prior.get("audit", {}).get("inputs", {}):
                audit = prior["audit"]
                inputs = audit["inputs"]
                timing = dict(inputs["timing"], now=prediction["recorded_at"])
                retry["audit"] = dict(audit, inputs=dict(inputs, timing=timing))
            if (
                row[0] != source
                or row[2] is not None
                or prior["recorded_at"] > prediction["recorded_at"]
                or prediction["recorded_at"] >= prior["valid_until_exclusive"]
                or retry != prediction
            ):
                raise ValueError("Case changed, stale or closed")
            return prior
        db.execute("INSERT INTO reviews VALUES (?,?,?,NULL)", (case, source, packed(prediction)))
        return prediction


def resolve(folder, case, actual, now):
    check_key(case)
    with transaction(folder) as db:
        row = db.execute("SELECT prediction,observed FROM reviews WHERE case_id=?", (case,)).fetchone()
        if row is None:
            raise ValueError("Unknown case")
        p = json.loads(row[0])
        if set(actual) != {"at", "seller", "price", "action", "terms", "outcome"}:
            raise ValueError("Unexpected response fields")
        at = actual["at"]
        natural(at, now)
        if not p["recorded_at"] <= at <= now:
            raise ValueError("Outcome time precedes review or is in future")
        if row[1] is not None:
            prior = json.loads(row[1])
            if packed(actual) != packed(prior["actual"]):
                raise ValueError("Observation already recorded")
            return prior
        seller, action, price, terms, result = (actual[k] for k in ("seller", "action", "price", "terms", "outcome"))
        if action == "abstain":
            if (seller, price, terms, result) != (None, None, [], None):
                raise ValueError("Unexpected abstention data")
        else:
            natural(price)
            if not price or terms not in ([], ["delivery"]):
                raise ValueError("Invalid amount or terms")
            if action == "cover":
                if seller is not None or terms or result != "purchase":
                    raise ValueError("Invalid cover")
            else:
                quote = p["quotes"][seller]
                if action == "bid":
                    if (
                        p["clock"] >= 3
                        or not quote["previous"] <= price < quote["price"]
                        or result not in ("deal", "counter", "walk", "decline", "expired", None)
                        or (quote["turn"] and terms != quote["locked"])
                        or not set(terms).issubset(p["allowed"])
                    ):
                        raise ValueError("Invalid bid outcome")
                elif action != "accept" or result != "purchase" or price != quote["price"] or terms != quote["locked"]:
                    raise ValueError("Invalid purchase")
        same = all(actual[k] == p["suggestion"][k] for k in ("seller", "action", "price", "terms"))
        exact = same and at < p["valid_until_exclusive"]
        error = None
        rates = None
        if exact and action == "bid" and result is not None:
            rates = decision_rates(p)
            if not rates:
                raise ValueError("Missing bid forecast")
            error = (rates["deal"] - int(result == "deal")) ** 2
        local = p.get("local_estimate", {})
        local_error = None
        if error is not None and local.get("status") == "reference_only":
            local_error = (local["probability"] - int(result == "deal")) ** 2
        item = dict(
            actual=actual, matched=exact, expired=at >= p["valid_until_exclusive"], brier=error, local_brier=local_error
        )
        if rates and rates["components"]:
            item.update(score_basis="profile_mixture", scored_probability=rates["deal"])
        db.execute("UPDATE reviews SET observed=? WHERE case_id=?", (packed(item), case))
        return item


def summary(folder):
    with transaction(folder) as db:
        rows = db.execute("SELECT observed FROM reviews").fetchall()
    items = [json.loads(r[0]) for r in rows if r[0] is not None]
    losses = [r["brier"] for r in items if r["brier"] is not None]
    paired = [r for r in items if r.get("local_brier") is not None]
    return dict(
        paired=len(paired),
        paired_synthetic_brier=fmean(r["brier"] for r in paired) if paired else None,
        paired_local_brier=fmean(r["local_brier"] for r in paired) if paired else None,
        total=len(rows),
        resolved=len(items),
        pending=len(rows) - len(items),
        matched=sum(r["matched"] for r in items),
        expired=sum(r["expired"] for r in items),
        scored=len(losses),
        matched_brier=fmean(losses) if losses else None,
    )
