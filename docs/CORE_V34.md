# Core v3.4 · Trading contract terms for price

**Recommendation for an offline pilot** — Start with price-only negotiation and allow a seven-day extension only where it still meets the target and a supplier has a reason to value it. Keep earlier payment and extra inventory behind explicit permission. With uncertain supplier incentives, compare the proposed order to the price-only alternative before making any commitment.

This experiment implements multi-issue offers, binding counters and automated replanning. It has no connection to sending, approvals or live orders. [Research notes](CORE_V34_RESEARCH.md) describe the sources, assumptions, original question and later tests. No observed factory exchange transactions were available. All monetary comparisons below come from the simulator.

## Try it offline

Python 3.12 and its standard library suffice for the experiments. The CLI fits the synthetic tables at startup. Applications can retain one fitted Responses instance in memory.

```sh
python -m src.sim.exchange_demo --slack-only
python -m src.sim.exchange_demo
python -m src.sim.exchange_demo private-pilot/order.json --slack-only
python -m src.sim.exchange_html > tradeflow.html
```

The [example input](../data/eval/core_v34_demo.json) is market 9 of the primary test. The first proposed bid to A is $7.95 per unit, for 100 units with delivery moved from day 13 to day 20, inside the day 21 target. A counters at $8.75. The next bid of $8.31 and A's $8.59 counter retain day 20. The buyer then purchases at $8.59. Including $4 freight and $5.65 funding gives $868.65. The alternative price-only buyer spends $1,009.76 including delay. This example illustrates a win. The HTML includes all first 80 markets including ties, losses and cases where the lower unit price cost more overall. The aggregate tests use every market in their respective samples.

The [demo CLI](../src/sim/exchange_demo.py) accepts anonymous JSON with one to five supplier aliases A–E. Use a single currency and integer minor units. The published benchmark matches a 100-unit requirement, three suppliers and opening prices near 1,000 cents. Treat other scales as uncalibrated. Input fields have the following meanings.

- The order contains required quantity, maximum total units, cash budget, target and latest delivery in days, annual funding in basis points and delay cost per order per day. Ceiling and emergency are per unit. Emergency covers exactly the required quantity, all-in and on time. Freight is fixed for the full order. Payment day is measured from order date.
- Allowed issues form a subset in the order `volume`, `payment`, `delivery`. An empty list disables exchange. Earliest payment is the floor on newly accelerated dates. The protect_target flag prevents any extension that would exceed target. The CLI's `--slack-only` restricts the existing authorization to delivery within target. It cannot grant permissions.
- Each quote's through field is the last usable slot, inclusive. History is a chronological array of unsuccessful binding bids. To replay the first counter above, insert `{"seller":"A","bid":795,"bundle":["delivery"],"reply":875}` into the history array. A null reply explicitly removes the thread. Do not encode unanswered messages as refusals. An accepted bid ends play. A different seller-proposed package requires fresh confirmation outside this protocol.
- The [full](../results/core_v34_demo.json) and [restricted](../results/core_v34_slack_demo.json) output show expected economic cost per required item, expected seller exits, score, immediate purchase and the best supported bid for each bundle. The amount due if accepted is for the entire order. Each candidate assumes the remaining permitted menu on later slots. To compare fully price-only planning use an empty authorization list from the beginning.

## Decision and contract model

[The engine](../src/engine/exchange.py) sees public quotes and terms only. On first contact with a seller, it considers up to eight contracts including the unchanged one. The quantity change is five units above the larger of required quantity and original MOQ. The payment change is 14 days earlier, and the delivery change is seven days later. These increments match the trained menu. All applicable combinations are legal. A candidate needs room in the mandate at the current ask, so even the highest possible counter fits. Direct purchases use the actual standing terms. A counter locks its package on that supplier alone. A walk or expiry removes that quote. Only one order can be awarded.

Every order is charged for all units with zero surplus resale credit. Funding uses simple ACT/365 interest on the goods amount, rounded up once. The charged duration is the positive part of the later of receipt and the original payment date minus the new payment date. This charges lost credit even when taking a discount after delivery. Freight and payment timing are separate. The delivery penalty applies only to days beyond target. Scoring adds 75 cents per required unit per expected seller exit. The main economic outcome excludes that preference. Delivery figures describe agreed dates, not realised late shipments or breaches of the hard deadline.

The buyer searches two decisions ahead and replans across three shared bid slots. The fourth time point forces purchase. Supplier actions are sampled by seller and contact index, so price-only and exchange face common draws even when their paths diverge. Turning off exchanges preserves the v3.3 frozen-prior buyer's cost and decision rules. The [tests](../tests/test_exchange.py) compare price-only trajectories to the original coordinator and check all 720 saved replays against legal actions, responses and settlement prices.

## Supplier uncertainty and fairness

The [simulator](../src/sim/exchange.py) keeps seller floors, behaviour and random draws private. To isolate contract flexibility, the incumbent sees all order costs, the same bids and the same deadlines. Only its power to change terms is removed. Both buyers use the v3.3 fixed-type-probability response model on unmodified terms. For each changed bundle the learner uses 25,000 synthetic training sellers (3401), one randomized trajectory per bundle and seller. It uses observed acceptance, exit and binned counter frequencies, with v3.1 backoff and at least 30 observations per cell. Unsupported actions are skipped. The learner has no access to a test supplier's actual values.

The first supplier model independently samples willingness to lower the reservation price in basis points of opening. Volume draws from [0, 0, 100, 250, 500, 800], payment from [0, 0, 40, 80, 140, 220] and delivery from [0, 0, 120, 300, 550, 750], each with equal probability per entry. Combined relief is capped at 1,000 basis points. Lowering a floor does not guarantee a discount. The original acceptance, strategic refusal, counter and walk process still applies. These synthetic assumptions can favour flexibility. The no-value and cost-based checks address that concern. A supplier can walk or refuse a price but cannot return a different non-price package. No cancellation, quality, supplier default or inventory resale model is included.

## Results per 100-unit order

Positive savings mean price-only costs more. Dollar values below equal the JSON's cents per required unit because each benchmark order requires exactly 100 units. The 95% intervals use normal approximations on paired differences, without multiplicity adjustment. They represent sampling variation within a simulator and exclude uncertainty in the assumptions. Do not combine the reused stress cases into one sample.

| [Primary test](../results/core_v34_standard.json) · 3,000 markets · 3402 | Price only | All terms |
|---|---:|---:|
| Cash paid | $926.91 | $918.04 |
| Funding | $1.87 | $3.57 |
| Delay charge | $11.05 | $12.98 |
| Economic total | $939.84 | $934.58 |
| Promised beyond day 21 | 45.13% | 60.23% |
| Payment before receipt | 42.70% | 60.27% |
| At least one seller walk | 17.33% | 19.20% |
| Emergency cover | 7.60% | 8.17% |

Mean economic savings were $5.25 [3.73, 6.78] per order. Cash savings were $8.88 [7.29, 10.46]. Deltas use unrounded numbers. Including the exit preference reduced the advantage to $3.55 [1.63, 5.47]. There were 772 wins, 1,522 ties and 706 losses. Median savings were zero. The buyer proposed a swap in 1,727 markets and bought on changed terms in 1,350. In 128 markets the unit price fell but the economic total increased.

The [single-issue test](../results/core_v34_ablation.json) used 1,000 separate markets (3403). Extra quantity was never selected, so measured savings were zero. Buying 105 instead of 100 units requires at least a 4.76% reduction just to keep goods spend flat. Earlier payment alone saved $0.23 [−0.50, 0.95]. Delivery alone saved $6.95 [4.37, 9.54] and the full menu saved $8.96 [6.31, 11.61]. These effects overlap. Their sum is not a decomposition.

| Stress check · 1,000 cases each · 3404 | Savings with full menu | 95% interval |
|---|---:|---:|
| [Half seller incentives](../results/core_v34_half.json) | −$1.28 | −3.88 to 1.33 |
| [No seller incentives](../results/core_v34_indifferent.json) | −$6.75 | −9.51 to −4.00 |
| [36% funding and $12 daily delay](../results/core_v34_expensive.json) | $4.08 | 2.12 to 6.05 |
| [100-unit cap and latest day 23](../results/core_v34_tight.json) | $5.51 | 3.40 to 7.61 |

## Follow-ups

The [fresh 2,000-case test](../results/core_v34_follow_standard.json) used seed 3405. Full exchange saved $6.54 [4.47, 8.60], $1.72 [0.42, 3.02] more than delivery-only. Restricting exchanges to delivery inside target saved $4.45 [3.04, 5.86] with 43.55% beyond target versus 44.00% for price only. Walk incidence was 18.25% versus 18.20%. Existing late quotes remained available. Even without directly offering faster payment, payment before receipt rose from 42.80% to 48.45% as delivery moved. With [half](../results/core_v34_follow_half.json) or [no](../results/core_v34_follow_indifferent.json) seller benefit on seed 3406, the restricted strategy had inconclusive savings and increased walks.

In the [second supplier model](../results/core_v34_costs.json) (2,000 markets, seed 3407) the original buyer encounters a different mechanism. The [supplier calculation](../src/sim/exchange_costs.py) spreads setup costs, values accelerated settlement and removes only actually avoidable days of expediting. The full menu saved $2.47 cash but cost $1.05 more economically, with economic savings in [−3.04, 0.94]. The restricted strategy saved $1.88 [0.53, 3.23] economically. Its walk incidence increased 0.85 percentage points and its exit-adjusted advantage of $1.02 [−0.74, 2.77] was inconclusive. There is no general guarantee that flexible terms beat a well-planned price-only bid.

## Reproduction

```sh
for mode in standard ablation half indifferent expensive tight replay latency; do python -m src.sim.exchange_report "$mode"; done
for mode in standard half indifferent; do python -m src.sim.exchange_followup "$mode"; done
python -m src.sim.exchange_costs
python -m pytest -q tests/test_exchange.py tests/test_pilot.py tests/test_market.py
```

[Latency](../results/core_v34_latency.json) on 500 first decisions with empty forecast caches was 15.22 ms median and 50.84 ms p95 on the shared CPU. This includes contract feasibility and planning, excluding training, reading JSON, communication and language generation. No live API, database or supplier account is required.
