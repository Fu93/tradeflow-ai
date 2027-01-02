"""Post-hoc fixed 33% sensitivity check. Does changing the preference each turn help?

The mean opening appetite was 33.12% in the main experiment. Rounded once to
the nearest percentage point. Reuse the same orders but a separate history.
Neither the main experiment nor its success criterion uses these outcomes.
"""

from multiprocessing import get_context

from research.appetite_study import DRIFT_WINDOW, MEASURES, ORDERS, RESULTS, SEATS, jobs, metrics, opening, scenario
from research.fallback_review import write_rows
from src.engine.downside import DynamicMenus, DynamicNegotiator
from src.sim.exchange import settle


OUTPUT = RESULTS / "appetite_fixed33.csv.gz"
WEIGHT = 3300


def block(job):
    mode, seed = job
    history: list = []
    records = []
    for i in range(ORDERS):
        ids, case, pos, _, _ = scenario(mode, seed, i)
        aliases = dict(zip(ids, SEATS, strict=True))
        menus = DynamicMenus([(aliases.get(k), obs) for k, obs in history])
        result = settle(case, DynamicNegotiator(menus, WEIGHT), pos, timing_seed=seed * ORDERS + i)
        values = (
            *metrics(pos, result),
            max(0, result.lead - case.packages.order.target_days),
            int(result.trace[0].action.move.bid),
        )
        records.append(dict(mode=mode, seed=seed, index=i, **dict(zip(MEASURES, values, strict=True))))
        history.append(opening(pos, ids, result))
        del history[:-DRIFT_WINDOW]
    return records


if __name__ == "__main__":
    rows = []
    with get_context("fork").Pool(4) as pool:
        for batch in pool.imap(block, jobs()):
            rows.extend(batch)
            if len(rows) % 2048 == 0:
                print(len(rows), flush=True)
    write_rows(OUTPUT, rows)
