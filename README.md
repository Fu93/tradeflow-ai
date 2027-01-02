# TradeFlow AI

TradeFlow helps buyers decide **who to buy from, what to offer in exchange for a discount, and when to stop negotiating**. After each reply, it compares the options again and shows its calculations. The buyer decides whether to order.

[繁體中文](docs/README.zh-TW.md) · [One-page case](docs/demo/TradeFlow-EN.pdf) · [Try the numbers](docs/demo/brief.html#en) · [Play offline](docs/demo/negotiation.html) · [Watch 60 seconds](docs/demo/negotiation-lab.mp4) · [Architecture](ARCHITECTURE.md) · [MIT](LICENSE)

**How a quote becomes a recommendation** · [Follow one order through the system](ARCHITECTURE.md)

The buyer sets the limits. TradeFlow checks which offers remain valid, compares the next moves and shows the buyer the costs behind its recommendation. Each confirmed reply starts a new comparison. The buyer controls sending and purchasing.

## With a 91% chance of a discount, would you bid again?

You need 100 units in 21 days. Three suppliers quote on this simulated order. All costs are in US dollars.

1. **Compare the whole order.** A quotes $9.40 per unit and B quotes $9.50. A would arrive five days late. Counting freight, delay and the cost of paying early, B costs $13.03 less.
2. **Trade time for a discount.** B can deliver on day 10. You offer to wait until day 17, still four days early. After two rounds, B has come down from $9.50 to $7.99.
3. **Decide when to stop.** Buying now costs **$843.21** in total. You have one bid left. What if you offer $7.83 per unit?

| What happens next? | Total cost | Compared with buying now |
|---|---:|---:|
| B accepts your bid | $827.12 | Save $16.09 |
| B declines immediately and honors $7.99 while the quote is valid | $843.21 | No difference |
| B declines after both B and C have expired, so you buy from A | $1,005.90 | Pay $162.69 more |

**Declining a discount and losing a quote are separate events.** Before bidding, ask B, “If we can't agree on a discount, how long will you honor $7.99?” Check the other suppliers' deadlines when the reply arrives.

Sellers accepted 72 of 79 similar simulated bids and none walked away. Keep the bid at $7.83 and treat the seven misses as refusals. If you can still take B’s price, bidding saves **$14.66 on average**. If both quotes expire while you wait, it saves **$0.25**. The original fixed-slot replay assumes the latter. B accepted in that run, so the buyer spent $827.12.

[Change the reply time and price hold](docs/demo/brief.html#en) · [Compare nine scenarios](docs/NEGOTIATION_LAB.md#reply-time-and-price-holds). On GitHub, select **Download raw file** and open the HTML in a browser. Both demos work offline.

## What does poker have to do with buying?

You can see your opponent's bets, even when their cards are hidden. In a negotiation, you can see each price cut while the supplier's lowest acceptable price stays private. **TradeFlow uses those clues to estimate the odds of a deal, then checks who else you can buy from and what it would cost if the deal falls through.**

![You need 100 units. TradeFlow uses simulation, probability, a decision tree and expected value to compare choices. You bid $7.83 and the simulated order costs $827.12.](docs/diagrams/negotiation-en.svg)

<details>
<summary>How do four ideas turn into a $0.25 advantage?</summary>

1. **Simulation.** Model how different suppliers respond to bids and delivery dates. Save the results in tables.
2. **Probability.** Look up bids with similar price gaps, concessions and delivery terms. In this group, 72 of 79 succeeded, giving an estimated 91.1% chance of acceptance.
3. **Decision tree.** List what you can do if the supplier accepts, counters or leaves. The diagram assumes B and C expire while you wait. With an immediate reply, check whether B honors the old price and whether C is still available.
4. **Expected value.** Apply those odds to this order. With 72 deals and seven purchases from A, the average cost is (72 × $827.12 + 7 × $1,005.90) ÷ 79 ≈ **$842.96**. That is about **$0.25** below the current $843.21.

The $827.12 total includes $783 for goods, $39.74 for freight and $4.38 for paying early. If B honors the old price and you can still buy in time, replace $1,005.90 with $843.21 in the formula. The average falls to **$828.55**.

</details>

<details>
<summary>Why open at $7.12? Check all 25 options and their calculations</summary>

Open **Delivery trade** in the [negotiation simulator](docs/demo/negotiation.html) and click **Why this ranking?** See every ranked option, the terms that were ruled out and the sample behind each estimate. You can revisit any turn and download the record.

The opening bid of $7.12 has an expected cost of $859.32, including possible counters and purchases elsewhere. The buyer allows another $21.80 for the risk of suppliers walking away. That brings the score to **$881.12**, below the runner-up at $884.62. The allowance affects the ranking and stays off the invoice.

The [Python planner](src/engine/exchange.py) rules out bids that break budget or contract limits, then uses [response tables](src/engine/response_table.py) and [last-round estimates](src/engine/closing.py). The offline demo replays paths the planner calculated in advance. Bidding runs without a language model. [Check the first turn](docs/DECISION_TRACE.md)

</details>

## Does reading the supplier pay off?

C asks $10. You offer $8. C comes back at $9.60, closing 20% of the gap. The buyer using average response rates stays with C at $8.64. The reader sees that suppliers who moved this little accepted that price less often. It switches to B at $8.78. [Change C’s reply and check both calculations](docs/demo/reading.html) (offline, Traditional Chinese).

**The reader saved $2.17 and $2.55 per order in two standard-market simulations.** The first estimate is uncertain. Against suppliers who rarely moved, the second batch cost $0.42 more. Both agents used expected value and planned ahead. Only one used the pattern of concessions to estimate the next reply. RC2 remains the default. [Study design](docs/READING_PROTOCOL.md) · [Results](results/reading.json) · [Run the Python loop](research/reading_demo.py)

**What happens when the read changes the offer?** In a separate check of the Payoff strategy, the model projected $10.69 in savings per changed decision. Replaying both choices on the same simulated order gave **$0.63 on average** across 3,293 changes. The 95% interval ranged from $2.94 more spent to $4.50 saved. Blending supplier profiles improved the immediate acceptance forecast, but the savings remain uncertain. [Check the arithmetic, two batches and limits](docs/DECISION_AUDIT.md)

**When should the buyer back off?** The calibrated buyer checks gains and losses on similar past decisions. Across five simulated markets it saved $2.79 and $2.48 per order against RC2. The advantage over pooled EV was uncertain in the second panel. Neither panel established an improvement over the earlier Payoff policy. [Compare strategies](docs/CALIBRATION.md) · [Try six exit costs](docs/demo/calibration.html) (Traditional Chinese)

**Where did the forecast go wrong?** After a correct supplier read, the buyer sometimes raised a previous bid on the next step. In 546 such simulated follow-ups it expected 71.8% acceptance and got 36.3%. [Read the independent review and replication](docs/INDEPENDENT_REVIEW.md)

**Does a higher offer really close the deal?** The new buyer separates repeated bids from raises and checks how similar suppliers responded. On 7,885 identical simulated raises, RC2 predicted about 67% acceptance, the revised model about 57%, and suppliers accepted about 54%. In two new panels the buyer saved $3.77 and $2.47 per order against RC2. Against pure expected cost it saved $0.83 in one and spent $0.31 more in the other. RC2 remains the default. [See the paired results](docs/ACCEPTANCE.md) · [Try changing the bid](docs/demo/acceptance.html) (Traditional Chinese)

**How much can we afford to lose?** The experimental buyer checks which quotes will still be available if the supplier takes time to reply. With the same forecasting method, pricing the risk of paying more than buying now reduced average downside by 19.7% and 17.8% across two simulation panels. Average procurement cost barely changed, and more orders arrived late. The buyer cleared 13 of 20 comparisons with RC2 and pure EV. [Read the study](docs/DOWNSIDE.md) · [Try a last bid](docs/demo/downside.html) · [Explore the results](docs/demo/downside_results.html) (Traditional Chinese)

**Would you bid again for a critical part?** On the same $990 order, only the buyer's priority changes. The experimental agent offers $9.27 per unit for routine replenishment and accepts the current $9.76 price for a critical part. It checks delivery slack, which suppliers could still step in, and how much extra the buyer can absorb. Two simulation panels showed lower losses when negotiation went badly, with no clear improvement in average cost over the fixed 25% policy. [Try the decision](docs/demo/appetite.html) · [Compare four strategies](docs/demo/appetite_results.html) · [Study and English summary](docs/APPETITE.md#english-summary)

<details>
<summary>Explore five experiments on supplier behavior, market shifts and risk</summary>

### When should the buyer trust the read?

The experimental agent checks whether past concessions helped predict similar replies in a separate simulation. When the evidence is weak, it uses the market average for that bid. It relied on the read for **45% of bids made after a supplier had replied**.

Across two fresh batches, it saved $7.48 and $6.50 per order against RC2 in clearance markets. In ordinary markets it cost $2.20 and $0.54 more than RC2. **It did not consistently beat both RC2 and the average-rate agent.** [Try seven scenarios](docs/demo/confidence.html) · [See the paired results](docs/CONFIDENCE.md) · [Check the method](docs/CONFIDENCE_PROTOCOL.md)

### What if the market changes?

A small price cut can come from a firm seller or a patient one. An experimental buyer checks the last 24 completed orders for evidence of a change. Testing the patient explanation reduced mistaken switches to the firm-seller model from **401 to 23 across 2,048 simulated orders**.

The updated buyer beat RC2 in both batches when sellers shifted together toward firm pricing, clearance or midpoint bargaining. With firm and patient suppliers mixed together, it spent $1.44 and $1.65 more per order than RC2. RC2 remains the default. [Replay 128 orders](docs/demo/drift.html) · [See the evidence](docs/DRIFT.md) · [Study protocol](docs/DRIFT_PROTOCOL.md)

### Can one supplier buck the trend?

The experimental buyer tracks a market and each returning supplier separately. When multiple suppliers change together, it can switch sooner while keeping a different view of a seller whose replies point the other way. Across 96 simulated reversals, average time to follow the new pattern fell from **22.34 to 13.09 orders** compared with the previous market rule.

It beat RC2 in both batches of all three market-wide reversals. Only the shift from midpoint bargaining to firm pricing consistently beat both RC2 and the average-rate buyer. Linking supplier histories alone did not reliably lower costs. [Replay three suppliers](docs/demo/joint.html) · [Paired results](docs/JOINT.md) · [Method and controls](docs/JOINT_PROTOCOL.md)

### When should the buyer stop relying on history?

The buyer replays earlier orders, predicting each reply before revealing it. A supplier’s own history supported a specialist in **10.72%** of pre-bid assessments when three suppliers kept their tactics and **0.72%** when the same tactics were reshuffled every order. Without support from the supplier or the market, the buyer falls back to RC2.

This check reduced reliance on random patterns but slowed adaptation to market reversals from 14.11 to 27.30 orders on the new simulations. No main scenario consistently beat both baselines in both batches. RC2 remains the default. [Replay a decision](docs/demo/trust.html) · [Results in Chinese](docs/TRUST.md) · [Method and controls](docs/TRUST_PROTOCOL.md)

### Is it worth changing the offer?

In one simulated order the buyer estimated a 58% chance of reading the suppliers correctly. Changing the offer could save $26.62 on average if right and cost $17.43 extra if wrong. After allowing for the extra exit risk, the estimated advantage was **$2.92 per order**. [Change the probability and see when the buyer switches](docs/demo/payoff.html).

Across two new batches, three of five main scenarios consistently beat both RC2 and the average-rate buyer on procurement cost. Only the shift from firm pricing to clearance passed in both batches after also assigning $75 per actual exit. The model sometimes overstated savings. RC2 remains the default. [Paired results](docs/PAYOFF.md) · [Decision rule and evidence](docs/PAYOFF_PROTOCOL.md)

</details>

## Which part actually helps?

We gave different versions of TradeFlow the same simulated orders and changed one part of the decision at a time.

- **Planning ahead helped most.** Both versions used earlier price cuts. One assumed the buyer would buy after a counter. The other also considered bidding again. That option saved **$9.25 per order** across 2,000 standard-market orders and **$8.54** on a fresh batch. With [suppliers who rarely budged](results/poker_styles.json), savings were inconclusive and suppliers walked away more often.
- **Past price cuts could mislead the buyer.** With both versions planning ahead, using previous concessions saved **$4.93 per order** in the first standard market and cost **$3.03 extra** in clearance.

<details>
<summary>How can planning a second bid change the first one?</summary>

A supplier asks **$9.20 per unit**. Two versions of TradeFlow negotiate the same simulated order for 100 units.

| What the buyer considers before bidding | Opening bid | Outcome | Total cost |
|---|---:|---|---:|
| Buying after the supplier counters | $8.28 | Accepted immediately | $926.34 |
| Buying or bidding again after a counter | $7.82 | Accepted immediately | $880.31 |

**Both buyers bid once. The difference was $46.03.** Having another chance to negotiate made a lower opening bid attractive in this case. Freight and delivery terms were identical. The difference includes $0.03 in financing costs.

</details>

<details>
<summary>Do concessions help? How did fixed bids and a language model compare?</summary>

Eight strategies faced the same orders. Each row changes one part of the decision and shows average savings in USD per 100-unit order. The rows have different baselines and cannot be added.

| Change | Standard | Standard repeat | Clearance | Clearance repeat |
|---|---:|---:|---:|---:|
| Consider one more possible bid, using past concessions | +9.25 | +8.54 | +10.19 | +11.54 |
| Use past concessions to estimate replies, keeping planning on | +4.93 | +5.17 | −3.03 | −1.88 |

**Reading concessions backfired in clearance.** In the first 2,000 clearance orders, using concessions saved money 308 times and cost more 176 times. In the worst 100 cases it cost an extra $165.93 on average.

TradeFlow saved an average of $59.29 against a fixed 90% bid on the first standard panel. On a subset of 32 orders, TradeFlow cost less than a local Qwen 7B buyer 25 times, tied four and cost more three times. Qwen had fewer late delivery commitments. [Study design](docs/POKER_PROTOCOL.md) · [Full analysis in Chinese](docs/POKER_STUDY.md) · [Results and replay](results/poker_study.json)

</details>

## Would it pay for itself?

Start with an item a team buys regularly from several suppliers. Record TradeFlow's recommendations alongside the usual process. Check that buyers understand the terms and risks, then run a small comparison using invoices, delivery dates and staff time.

At 100 orders a month and $200 in monthly review, usage and setup costs, the team needs to save **$2 per order** to break even. The $9.25 above compares two simulated strategies. Savings against a company's current process still need to be measured.

[Try the cost calculator and eight buying decisions](docs/demo/buyer-pilot.html) · [Pilot plan in Chinese](docs/BUYER_PILOT.md)

## What do the other studies tell us?

- **Does seller history improve forecasts?** Adding seller history reduced prediction error by **8.09%** when estimating whether an eBay seller would accept a bid.
- **How does TradeFlow compare with its predecessor?** The earlier version could already trade delivery time for a discount. In a separate simulation, the new version saved **$1.77 per order** in the standard market and cost **$0.23 extra** in clearance.

<details>
<summary>How we tested the strategy and the acceptance forecasts</summary>

**Predicting acceptance.** The historical study measured how accurately we could predict a seller’s response. Adding seller history reduced Brier loss by **8.09%** on 37,363 held-out eBay second bids, from 0.17141 to 0.15755 against a baseline using price gaps and concessions. Most of the gain came from returning sellers. [Data](https://www.nber.org/research/data/best-offer-sequential-bargaining) · [Replication](results/core_v38_replication.json)

**Simulated procurement.** In 27,000 paired simulations across nine markets, Core 3.8 RC2 and the conservative v3.4 policy faced identical starting orders. Each row covers 3,000 orders of 100 units. Positive values favor RC2.

| Market | Mean saved per order (USD) | 95% interval (USD) |
|---|---:|---:|
| Standard | +1.77 | +0.16 to +3.37 |
| Midpoint counters | +2.28 | +0.13 to +4.43 |
| Clearance | -0.23 | -2.32 to +1.85 |

In clearance, the interval spans zero, so there was no clear winner. On [one order](docs/NEGOTIATION_LAB.md#the-cost-of-waiting), TradeFlow recommended bidding again instead of accepting a $978.41 offer. Both quotes expired. The buyer spent $1,200 on backup, an extra $221.59. Buyers retain the final decision in the pilot.

[All nine markets](results/core_v38_closing.json) · [Evaluation design](docs/NEGOTIATION_LAB.md#evaluation) · [Release checks](results/core_v38_release.json)

</details>

## Run locally

These four commands use only Python 3.12 and its standard library. Run them from the repository root. For the review card, choose a new filename.

```sh
python -S scripts/check_architecture.py    # Check dependencies and cycles
python -m research.lab --check             # Verify the bundled decision trees
python -m src.pilot demo --html review.html # Create a new review card
python -m research.release_v38             # Check the recorded results
```

## Read the code

| Question | Implementation |
|---|---|
| Where is the decision made? | [Strategy selection and turn ranking](src/engine/policy.py) and [the reply loop](src/pilot/loop.py) |
| Which terms can the buyer offer? | [Package constraints and costs](src/engine/packages.py) and [supplier-specific commitments](src/engine/exchange.py) |
| How does the agent handle changing bids? | [Response tables](src/engine/response_table.py) and [last-round model](src/engine/closing.py) |
| What can the planner observe? | [Simulator boundary](src/sim/exchange.py) and [complete path tests](tests/test_negotiation_lab.py) |
| How does a buyer audit a recommendation? | [Shared views](src/pilot/report.py), [branch costs](src/engine/trace.py) and [independent replay](src/pilot/verify.py) |

[Development setup](CONTRIBUTING.md) · [Earlier experiments](docs/CORE_HISTORY.md) · [Pilot guide in Chinese](docs/CORE_V38.md)

<details>
<summary>Multilingual quote reader and purchasing desk</summary>

The FastAPI desk extracts potential prices from supplier messages for buyer confirmation. [Video](docs/demo/tradeflow-demo.mp4) · [Local setup](docs/REFERENCE.md#quick-start-docker) · [Evaluation](docs/QUOTE_READER_EVAL.md)

The test uses 22 offers and 18 ambiguous messages written for the evaluation. “Held” counts cases correctly deferred to the buyer. The final row reruns the same examples after fixes.

| Reader | Correct | Wrong | Missed | Held |
|---|---:|---:|---:|---:|
| Original rules | 14 | 2 | 7 | 17 |
| Nemotron Super | 20 | 2 | 2 | 16 |
| Agreement gate | 14 | 1 | 8 | 17 |
| Rules after fixes | 15 | 0 | 7 | 18 |

[Original results](results/quote_reader_eval.json) · [Regression results](results/quote_reader_eval_rules_after_fix.json) · [Private quote pilot](docs/OFFLINE_PILOT.md)

For the desk audit log, tail truncation is detectable only with an anchor. Set `TRADEFLOW_CHAIN_ANCHOR` to store the latest checkpoint separately. [Configuration and storage](docs/REFERENCE.md#what-is-proven)

</details>
