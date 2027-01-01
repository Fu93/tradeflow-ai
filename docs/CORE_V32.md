# TradeFlow Core v3.2 · One order, three suppliers

This is an offline experiment. The live desk, approval flow and supplier communications are unchanged. Read the [research questions and sources](CORE_V32_RESEARCH.md) for the design and the changes made after the first evaluation.

## Reproduce with Python 3.12

From the repository root, the simulation and replay use the standard library. The HTML generator uses the saved simulation reports and the actual 7B decisions. It validates the pilot prices and builds a self-contained report in Traditional Chinese.

```sh
python -m src.sim.market_demo --seed 3207 --index 0
python -m src.sim.market_demo --regime midpoint --seed 3208 --index 3
python -m src.sim.market_demo --latency 1000
python -m src.sim.market_html > tradeflow.html
python -m src.sim.market_llm results/core_v32_7b.jsonl --replay
python -m src.sim.market_report select
python -m src.sim.market_report identify
for mode in standard shared short midpoint; do python -m src.sim.market_report "$mode"; done
for mode in standard midpoint rounded; do python -m src.sim.market_followup "$mode"; done
python -m src.sim.market_tail
python -m src.sim.league
python -m pytest -q tests/test_market.py tests/test_adaptive.py tests/test_core_v3.py
```

## How a decision works

[Market](../src/engine/market.py) holds immutable public states for three standing quotes. Each supplier starts at 910–1090 cents with an inclusive expiry at slot 1, 2 or 3. Emergency purchase and ceiling are 1200 cents. The buyer can buy outright or issue one binding bid per slot at times 0, 1 and 2. A deal ends play. Otherwise all deadlines advance together. A walk removes that seller. A counter replaces the ask if still live. Time 3 forces the cheapest live purchase or emergency. Only a seller's own contact count advances its local response process. Asynchronous commitments, delivery terms, multiple lots and a no-purchase option are outside this model.

The [trainer](../src/sim/market.py) reuses the randomized single-seller trajectories from v3.1 (100,000 cases, seed 3101). It adds training-only synthetic labels to estimate four type-specific response models. Each starts at 25% probability. A counter updates only that supplier via Bayes' rule using the observed fraction of the gap conceded, binned in quarters with additive smoothing. Sparse type cells fall back to a pooled forecast. Buyers see neither labels nor floors nor future random draws. The simulator uses the same supplier draws indexed by contact count across strategies.

The coordinator forecasts acceptance, exit and counter branches for each supported bid. Each branch can switch to any remaining supplier. It searches two steps, values the leaf at the cheapest remaining purchase, and searches again after a response. Candidate costs include the expected number of exits times a planning penalty. The reported common score always uses 75 cents per actual exit, even for policies that plan at another penalty. This penalty expresses a preference, without an empirical estimate of relationship damage. Cash excludes it. Exit rate counts episodes with at least one walk, excluding expiries and final refusals.

## What contributed to savings

On 2,000 separate development markets, seed 3201, the [best of 84 fixed ladders](../results/core_v32_select.json) targeted 80%, 95%, then bought outright. It reselects the cheapest live quote each slot. The v3.1 adapter replans on the cheapest quote and treats rivals as static until expiry. It retains a local horizon, which can overestimate the time available. The one-step and frozen-prior comparisons isolate design changes more closely.

| [First evaluation](../results/core_v32_standard.json) · seed 3202 · 4,000 markets | Paid in cents | Any walk | Emergency orders |
|---|---:|---:|---:|
| Buy immediately | 952.46 | 0% | 0 |
| Fixed ladder | 866.48 | 20.53% | 58 |
| Local v3.1 adapter | 861.47 | 19.43% | 253 |
| Joint, one step | 856.64 | 16.15% | 32 |
| Joint, two steps, frozen type probabilities | 848.88 | 21.75% | 34 |
| Joint, two steps, updated probabilities | 846.20 | 22.50% | 34 |

Joint planning saved 20.28 cents against the ladder (paired 95% interval 18.19–22.37) but increased exit risk by 1.98 percentage points. It bid to multiple suppliers in 1,444 markets. Looking ahead a second step saved 10.44 cents compared with looking one step ahead. Updating type probabilities saved 2.68 cents compared with fixed weights. These comparisons overlap. The frozen model still uses bid and price history in the response lookup.

On the [recognition probe](../results/core_v32_identify.json), 4,104 of 10,000 random first bids received a counter. In this subset the most likely type was correct 61.38% of the time, compared with 36.04% for always predicting the most common type. Multiclass Brier error was 0.483 against 0.750 for uniform probabilities. Only 298 of 1,002 balanced sellers were classified correctly. Simulator type recognition alone is a poor decision criterion.

In three stress tests (seed 3203, 1,000 markets each) the same joint buyer saved [14.80 cents with earlier expiry](../results/core_v32_short.json), [3.77 with shared behaviours and floor ratios](../results/core_v32_shared.json) (interval −0.45 to 7.98), and [lost 9.95 against midpoint counters](../results/core_v32_midpoint.json). Updating types in that last test cost 29.42 cents compared with holding probabilities fixed.

## Follow-up on new cases

The conservative variant ignores type evidence within two percentage points of a half-gap split, allowing for integer rounding, and plans at 150 cents per exit. It retains the counter price. Filter-only uses the same rule at 75 cents. All policies are scored on identical markets within each split.

| Market | Cases | Ladder | Joint | Frozen | Filter only | Conservative | Conservative savings, 95% interval | Exit rate, ladder → conservative |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [Standard 3207](../results/core_v32_follow_standard.json) | 3,000 | 866.02 | 845.41 | 847.56 | 845.46 | 855.34 | 10.68 [8.12, 13.24] | 20.33% → 15.83% |
| [Midpoint 3208](../results/core_v32_follow_midpoint.json) | 1,000 | 863.21 | 863.17 | 841.55 | 849.51 | 858.10 | 5.11 [−0.32, 10.54] | 22.80% → 15.70% |
| [Midpoint ±2 cents 3209](../results/core_v32_follow_rounded.json) | 1,000 | 868.40 | 879.00 | 844.96 | 857.27 | 864.41 | 3.99 [−2.01, 9.98] | 21.40% → 16.50% |

Amounts are cents per item. All intervals here use paired episode differences and a normal approximation, with no adjustment for multiple comparisons. Stress results share simulator assumptions. Both midpoint intervals include zero. The frozen model was cheapest on both. Against the standard ladder, exit risk fell 4.50 points [3.43, 5.57]. Emergency purchases fell from 53 to 19. The conservative buyer paid 9.93 cents more than ordinary joint planning to reduce exit risk by 5.50 points.

The conservative policy beat the ladder on cash 1,198 times, tied 549 and lost 1,253. [Mean win size was 76.65 cents versus mean loss size 47.71](../results/core_v32_tail.json). Median paired savings were zero. Mean price in the most expensive 5% of orders fell from 1112.13 to 1054.85 cents. This is a comparison of two separate cost tails. When the cheapest opening quote came from an inventory seller, the conservative buyer paid 29.97 cents extra on average. The simulator can identify that subgroup retrospectively. A live buyer cannot observe it.

## Two-sided strategic play

The [league](../src/sim/league.py) measures all 40 combinations of eight buyer and five seller policies. One rotating seller changes tactic against two original rivals. That seller earns the price minus its private floor if it wins and zero otherwise. Both sides start with one count per policy. For 50 epochs, each adds one count for its best response to the other's previous mixture on the fixed 300-market training table (3204). The held-out table uses 600 new markets (3205). This changes policy weights only.

The [held-out results](../results/core_v32_league.json) show that the buyer mixture put 26/58 on joint planning and 15/58 on frozen priors. The seller mixture put 51/55 on patience. The resulting expected buyer score was 865.56. Against that seller mixture the frozen model scored 862.49 and joint planning 862.95. Either player could still improve unilaterally within the pool, by 3.08 buyer score units or 0.99 cents of seller margin. This limited game establishes no equilibrium.

## Direct Qwen pilot

On 40 new standard markets (3210), [63 local model decisions](../results/core_v32_7b.jsonl) were made by Qwen2.5-7B-Instruct Q4_K_M with llama.cpp b13880. The [prompt and action grammar](../src/sim/market_llm.py) present public quotes, inclusive expiry, bids and prior counters. There is no injected planner, private state or fallback in the raw model. Each new prompt reconstructs current live quotes, omitting closed threads. Temperature is zero. Replay checks legality and final outcomes.

| [Buyer](../results/core_v32_llm.json) | Mean paid | Episodes with a walk | Emergency orders | Conservative wins / ties / losses on cash |
|---|---:|---:|---:|---:|
| Conservative | 855.075 | 6 | 0 | — |
| Direct model | 1003.875 | 4 | 12 | 33 / 3 / 4 |
| Model with cheapest outright purchase | 938.475 | 4 | 1 | 32 / 3 / 5 |
| Fixed ladder | 865.150 | 7 | 0 | 16 / 7 / 17 |

The direct comparison saved 148.80 cents [106.08, 191.52] with two more episodes involving a walk. After seeing expensive emergency purchases, we added a diagnostic that keeps every actual model bid and substitutes the cheapest available purchase only when buying outright. That reduced the advantage to 83.40 cents [60.89, 105.91]. This is post-processing of the same actions. The sample is too small to resolve the fixed-ladder difference here. A single prompt and quantized model do not establish an advantage over other language models, Dot or Muse.

To repeat inference, use the verified weights and local server command in the [v3.1 pilot](CORE_V31.md#local-language-model-pilot), then run the following with a new output file.

```sh
python -m src.sim.market_llm new-market.jsonl
python -m src.sim.market_llm new-market.jsonl --replay
```

## Latency and recommended use

On a shared AMD EPYC 9V74 with Python 3.12.14, 1,000 conservative opening decisions on seed 3207 took 7.875 ms median and 12.203 ms p95. We cleared cached menus before each decision. Fitting, networking, parsing and message generation were excluded.

Use the conservative policy as an offline comparison for buyers who value supplier retention. Keep the fixed-prior planner as a challenger. Before recommending live bids, evaluate on time-separated supplier histories with explicit deadlines, lost offers, alternative prices and actual orders. A historical transcript can test prediction at an observed bid. It cannot reveal the result of a bid never made.
