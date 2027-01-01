# Core v3.3 · Pricing an order and checking predictions

The [research notes](CORE_V33_RESEARCH.md) explain the evidence, planned comparisons and follow-ups. This version adds a local experiment alongside the desk. It cannot approve quotes, send messages, execute orders or change the production policy. No factory data was available. The historical audit, simulated markets and shadow journal are separate sources of evidence.

## Quick start

From the repository root on Python 3.12, use the standard library for the demo and reports. Tests use the repository development environment.

```sh
python -m src.sim.shadow_pilot demo
python -m src.sim.pilot_html > tradeflow.html
python -m src.sim.pilot_report latency
for mode in standard midpoint rounded shared terms; do python -m src.sim.pilot_report "$mode"; done
python -m src.sim.drift
python -m src.sim.drift --targeted
python -m pytest -q tests/test_pilot.py tests/test_market.py
```

The [fictional order](../data/eval/core_v33_demo.json) needs 100 units. A asks $9.40 but requires 120 pieces. B asks $9.76, for $990 with freight. C asks $10 and expires after this slot. There are two bid slots left. The [demo](../results/core_v33_demo.json) prefers buying B immediately if no more bids are allowed. With time to negotiate, it offers C $8.50 first while B is still available next slot. The Traditional Chinese HTML explorer includes all 288 precomputed variants. It reads no private data.

## Public historical evidence

Source and attribution — Matthew Backus, Thomas Blake, Bradley Larsen and Steven Tadelis (2020), [Sequential Bargaining in the Field](https://doi.org/10.1093/qje/qjaa003), Quarterly Journal of Economics. The [NBER Best Offer data](https://www.nber.org/research/data/best-offer-sequential-bargaining) are for research. The original anonymous rows and seller IDs are excluded from this project.

```sh
mkdir -p private-pilot
curl -fSL --range 0-67108863 https://back.nber.org/appendix/w24306/bargaining/anon_bo_threads.csv.gz -o private-pilot/threads-prefix.gz
python -m src.sim.field_audit private-pilot/threads-prefix.gz
```

[The audit](../src/sim/field_audit.py) verifies the prefix digest, drops the last partial line and groups records by thread. It requires the first three timestamp-ordered offers to be buyer, seller, buyer with two prior counter statuses. Buyer 2 must be no lower than buyer 1 and below the seller counter. Only buyer 2 is scored. The [codebook](https://back.nber.org/appendix/w24306/bargaining/Codebook.xlsx) distinguishes acceptance (1, 9), decline (2, 6), another counter (7), expiry (0) and sale to someone else (8). All five are retained.

Of 97,167 threads with a buyer counter in the prefix, 6,606 were incomplete, 7,253 nonstandard, 2,463 incompatible and 566 within or crossing the time buffer. Fit on 35,390 counters before 30 December 2012 and test on 44,889 threads beginning on or after 1 January 2013. The 48-hour gap allows outcomes to mature. Missing rows elsewhere in the archive can affect inclusion. The sample is clustered and does not represent all sellers or factory negotiations.

The global model uses five outcome frequencies. The gap model groups the discount to the seller's latest ask in five-percentage-point bins. The history model also bins the fraction of the previous gap closed by the buyer in fifths, with an extra bin for exact midpoint. Cells below 30 observations back off to the simpler model. All cells have one pseudo-count per class. The Brier error sums squared errors across classes. Lower is better.

| [Held-out replies](../results/core_v33_field.json) | Cases | Global | Gap | Gap and history | Paired error reduction vs gap, seller-clustered 95% interval |
|---|---:|---:|---:|---:|---:|
| All | 44,889 | 0.6796 | 0.6390 | 0.6216 | 0.0174 [0.0150, 0.0198] |
| Sellers absent from fit | 6,604 | 0.7205 | 0.6876 | 0.6752 | 0.0124 [0.0085, 0.0164] |

Intervals use seller sums of centered paired losses and a finite-cluster correction, conditional on the fitted models. They do not capture prefix selection bias. The incremental signal belongs to the buyer's own concession history. These numbers establish no ability to recover supplier floors or price unobserved actions. Marketplace declines are never relabelled as factory exits.

## Model selection and behaviour changes

The [selector](../src/sim/response_selection.py) defaults to v3.2's uniform type weights. The challengers update type probabilities or learn a single response table from local observed histories. We average multiclass Brier loss within each episode, covering deals, walks, deadline refusals and four counter bins. The candidate and baseline must support every bid in at least 90% of validation episodes and at least 30 episodes. The largest positive lower endpoint of the paired 95% error improvement interval wins. These thresholds are heuristic. Selection across multiple candidates and repeated sellers can make confidence look stronger than it is. Unsupported bids in a selected local model are omitted.

Each simulated regime fits on 18,000 randomized single-supplier trajectories from seed 3301, selects on 4,000 from 3302 and tests in 1,000 three-supplier markets from 3303. All adaptive policies plan with 75 cents per exit. The [v3.2 ladder](CORE_V32.md) uses 80%, 95%, then buys. Savings are ladder price minus selected price in cents per item. The intervals use paired market differences and no multiple-comparison adjustment. Regimes share draws, so do not pool them as independent replications.

| Regime | Selected | Savings and 95% interval | Markets with exit, ladder → selected |
|---|---|---:|---:|
| [Standard](../results/core_v33_standard.json) | Type updates | 22.83 [18.73, 26.93] | 201 → 208 |
| [Midpoint](../results/core_v33_midpoint.json) | Local table | 28.73 [24.10, 33.36] | 211 → 223 |
| [Rounded midpoint](../results/core_v33_rounded.json) | Local table | 29.52 [24.91, 34.12] | 211 → 213 |
| [Shared seller characteristics](../results/core_v33_shared.json) | Type updates | 2.29 [−1.86, 6.43] | 211 → 246 |

The midpoint gains require earlier data from similar sellers. With a standard-trained selector, type updates cost 38.58 cents more than the midpoint-trained table on the same markets. The shared market cannot be recognized from the single-seller training stream. It shows a material exit penalty and uncertain savings.

The [first rolling test](../results/core_v33_drift.json) revalidated every 200 markets. All three runs stopped updating after one block and never resumed. A targeted [follow-up](../results/core_v33_guard.json) instead watches sustained midpoint responses every 50 markets. On three fresh 1,800-market streams with rounded midpoint sellers in the middle 600, it froze at market 651 and resumed at 1,251 each time. It used only replies to the chosen bids. Average costs were 844.94 cents for the guard, 845.50 for frozen weights and 853.80 for continuous updates. Exit counts were 1,133, 1,121 and 1,151 respectively. The 0.56-cent improvement over frozen weights is small, with more walks. This targeted detector stays in the simulator. Blocks are dependent and the switch timing has only three replications.

## Confirmed packages

[Order valuation](../src/engine/packages.py) checks hard delivery, maximum units, goods-price ceiling and cash budget first. Over-budget opening offers are excluded even if negotiation could have reduced their price. It charges the greater of MOQ and required quantity with no resale credit. Cash includes goods plus fixed freight and fees. Funding is simple interest on prepaid goods through receipt, rounded up once per order on ACT/365. Delay is the supplied daily penalty after the target. Economic cost per required unit divides cash, funding and delay by required quantity. The guaranteed emergency quote covers exactly the required quantity, all-in and on time. It must fit the budget. Only the goods price is negotiated. Terms remain fixed, with one confirmed package per supplier, one seller award, no split orders or variable duties.

The planner evaluates package cost on accepted bids, counters, rival fallbacks and terminal purchases. Seller forecasts still use the actual quoted price and original bid history. The [paired terms test](../results/core_v33_terms.json) applied identical constraints and frozen forecasts to 1,000 simulated markets (3304). Of 3,000 offers, 854 failed hard constraints and 21 markets had no eligible seller. The opening action changed in 449 markets. Per required unit, cash fell from 935.65 to 930.02 cents, a 5.63-cent reduction [2.15, 9.11]. Economic cost fell from 951.18 to 942.57 cents, an 8.61-cent reduction [5.23, 11.98]. Exit episodes fell from 200 to 197. Seller behaviour in the simulation does not react to changed non-price terms.

On a shared AMD EPYC 9V74 CPU, Python 3.12.14, [1,000 opening decisions](../results/core_v33_latency.json) with a fitted model and empty per-order caches took 8.00 ms median and 18.95 ms p95. This includes feasibility checks and planner initialization. The CLI fits the model at startup. Fitting, reading the desk, networking and messaging are excluded.

## Opt-in shadow pilot

[The pilot](../src/sim/shadow_pilot.py) reads one snapshot using SQLite read-only mode. It never imports the desk service, changes production results or sends a recommendation to a supplier. Run once per decision. The feature is disabled until invoked. Protect the journal locally. It contains commercial prices and aliases. Use opaque case IDs and do not commit the ignored private directory.

```sh
python -m src.sim.shadow_pilot predict case001 private-pilot/plan.json private-pilot/desk.db
python -m src.sim.shadow_pilot resolve case001 private-pilot/action.json
python -m src.sim.shadow_pilot summary
```

The plan is the `plan` object of the demo file, adapted for a confirmed live deal. Supply one to five eligible seats A–E, mapped privately to desk supplier and accepted event IDs. Each has a price history, timezone-aware received timestamp matching that event, confirmed terms and inclusive expiry in Unix seconds. Clock 0–3 counts consumed bids and slot_seconds is the assumed duration of the next decision. Supply two-decimal currency prices on the desk and integer minor units in the plan, including freight per order and exit cost per required unit. Assumptions, continued validity of terms, available emergency cover and any omitted suppliers require operator review. A blocked or stale quote, conflicting stated terms, pending review, fixture or currency mismatch stops the live pilot. It is advisory research and does not replace the live risk cap or approval checks.

Predict records a new case exclusively and prints only success. Resolve separately using the observed human action with timestamp strictly later than prediction. For example, an observed bid against B may be recorded as follows.

```json
{"at":1798761605,"seller":"B","bid":true,"price":900,"outcome":"counter"}
```

Use an actual later timestamp. Record `purchase` for a direct purchase, with null seller for emergency cover. Outcomes on bids are deal, walk, counter, deadline or null if the result is unknown. Leave the case pending if waiting for a response. Resolutions cannot be overwritten. Agreement includes seller, action kind and price. The binary acceptance error covers only matched bids with observed outcomes. It cannot estimate the benefit of a different action.

For local calibration add `--history private-pilot/closed.private.jsonl --split 1790000000` to predict. Choose the timestamp before evaluation. Each line must contain one anonymous negotiation, recorded in positive integer minor units.

```json
{"episode":"anon001","start":1780000000,"end":1780000300,"opening":1000,"turns":[[800,"counter",940],[900,"deal",null]]}
```

The [turn contract](CORE_V31.md#local-historical-prediction-audit) applies. An explicit walk is different from silence. Duplicate episode keys, records straddling the cutoff and future outcomes are rejected. Training ends strictly before the split. Validation starts at or after it and finishes before prediction. Supply both periods, with separate supplier groups if appropriate. Do not reuse the current negotiation. No history means synthetic frozen weights and no claim of local calibration. Shadow observations alone do not capture full counter prices and should not be treated as training histories.
