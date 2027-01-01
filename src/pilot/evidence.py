"""Optional estimates for an unchanged second bid using the buyer's own earlier observations."""

from __future__ import annotations
from datetime import datetime
from src.engine.acceptance import SellerCalibration, Bid
from src.engine.packages import natural


def compare_history(plan, prediction, archive):
    scope = plan["evidence"]
    if (
        set(scope) != {"market", "sellers", "started_at"}
        or set(scope["sellers"]) != set(plan["offers"])
        or any(type(v) is not str or not v.strip() for v in scope["sellers"].values())
        or len(set(scope["sellers"].values())) != len(plan["offers"])
    ):
        raise ValueError("Specify separate pseudonyms for every active supplier")
    natural(scope["started_at"])
    if (
        set(archive) != {"market", "currency", "rows"}
        or archive["market"] != scope["market"]
        or archive["currency"] != plan["currency"]
        or scope["started_at"] > prediction["recorded_at"]
        or any(
            scope["started_at"] > datetime.fromisoformat(s["received_at"]).timestamp() for s in plan["offers"].values()
        )
        or not isinstance(archive["rows"], list)
    ):
        raise ValueError("Incompatible market or timestamps")

    def events():
        for r in archive["rows"]:
            if set(r) != {"episode", "closed", "seller", "first", "counter", "price", "accepted"}:
                raise ValueError("Unexpected history fields")
            yield r["episode"], r["closed"], Bid(r["seller"], r["first"], r["counter"], r["price"]), r["accepted"]

    table = SellerCalibration(scope["market"], scope["started_at"], events())
    move = prediction["suggestion"]
    seat = move["seller"]
    if (
        move["action"] != "bid"
        or move["terms"]
        or plan["offers"][seat].get("declines")
        or len(plan["offers"][seat]["history"]) != 1
    ):
        return {"status": "incompatible_turn"}
    first, counter = plan["offers"][seat]["history"][0]
    query = Bid(scope["sellers"][seat], first, counter, move["price"])
    estimate = table.predict(scope["market"], prediction["recorded_at"], query)
    if estimate is None:
        return {"status": "insufficient_history"}
    return dict(
        status="reference_only",
        probability=estimate.probability,
        population=estimate.population,
        seller_samples=estimate.seller_samples,
        support=estimate.support,
    )
