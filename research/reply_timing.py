"""Compare reply times on the lab's last bid, holding the price model fixed."""

from dataclasses import replace
import json

from research.lab import EXAMPLES, scenario
from src.engine.closing import ClosingMenus
from src.engine.exchange import Book, Negotiator
from src.engine.inquiry import conservative
from src.engine.response_table import LIMITS
from src.engine.timing import Timing, Window
from src.pilot.review import decision_record
from src.pilot.verify import verify
from src.sim.exchange import resolve_step
from src.sim.market import EXIT_COST


def comparison():
    case = scenario(*EXAMPLES[0])
    pos = conservative(Book(case.board, case.packages, replace(LIMITS, allowed=("delivery",)))).start()
    agent = Negotiator(ClosingMenus(), EXIT_COST)
    for _ in range(2):
        action = agent(pos)
        step, _ = resolve_step(case, pos, action)
        if step.outcome != "counter":
            raise ValueError("The reference order has changed")
        pos = pos.advance(action, step.reply)
    fixed = agent(pos).move
    # Synthetic timestamps for illustration. B and C have one hour left, A has three.
    now = 1798761600
    for wait in (0, 1800, 3600):
        for hold in ("unknown", "released", "confirmed"):
            windows = tuple(
                Window(
                    q.seller,
                    now + (10800 if q.seller == "A" else 3600),
                    wait if q.seller == "B" else 3600,
                    hold if q.seller == "B" else "unknown",
                )
                for q in pos.board.quotes
            )
            timing = Timing(now, windows)
            live = replace(pos, timing=timing)
            data = decision_record(live, case.packages.order, EXIT_COST, "USD")
            data.update(demo=True, recorded_at=now, valid_until_exclusive=timing.valid_until(live.board.clock))
            verify(data)
            row = next(
                r
                for r in data["audit"]["ranking"]
                if r["seller"] == fixed.seller and r["price"] == fixed.price and r["bid"]
            )
            refusal = next(b for b in row["branches"] if b["event"] in ("held", "no_deal"))
            yield (
                dict(
                    reply_seconds=wait,
                    hold=hold,
                    fixed_bid=fixed.price,
                    available_on_refusal=refusal["available"],
                    purchase_on_refusal=refusal["then"]["total"],
                    expected_at_fixed_bid=round(row["expected"]),
                    suggested_seller=data["suggestion"]["seller"],
                    suggested_price=data["suggestion"]["price"],
                    expected_at_suggestion=data["expected_cost"],
                ),
                data,
            )


if __name__ == "__main__":
    print(json.dumps([summary for summary, _ in comparison()], indent=2))
