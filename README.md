# TradeFlow AI

**Why would you pay $9.50 per item when another supplier offers $9.40?**

TradeFlow is a procurement assistant. It compares the full cost of each offer and suggests when to ask for a discount, offer more delivery time or accept the current price. After each reply, it weighs the options again. The buyer decides whether to order.

[繁體中文](docs/README.zh-TW.md) · [One-page case](docs/demo/TradeFlow-EN.pdf) · [Play offline](docs/demo/negotiation.html) · [Watch 60 seconds](docs/demo/negotiation-lab.mp4) · [Architecture](ARCHITECTURE.md) · [MIT](LICENSE)

![You need 100 units. TradeFlow uses simulation, probability, a decision tree and expected value to compare choices. You bid $7.83 and the simulated order costs $827.12.](docs/diagrams/negotiation-en.svg)

## Can I check the recommendation?

**Every round shows what went into the decision.** In the [offline lab](docs/demo/negotiation.html), open **Why this move?** to compare all ranked options, follow the possible replies and see which terms were ruled out. You can revisit a previous turn or download its calculations.

In the first round, bidding $7.12 has an expected cost of $859.32. Allowing $21.80 for the risk of suppliers walking away brings the score to **$881.12**. The next best bid scores $884.62. The exit allowance is a buyer assumption used for ranking. It stays off the invoice. [Recalculate a decision](docs/DECISION_TRACE.md)

## Buying 100 units in 21 days

In the first simulation, three suppliers quote for the same order. Start with two of them. A has the lower unit price. B can deliver sooner but wants payment up front.

| Cost in USD | Supplier A | Supplier B |
|---|---:|---:|
| Price per unit | $9.40 | $9.50 |
| Goods for 100 units | $940.00 | $950.00 |
| Freight | $48.40 | $39.74 |
| Other costs | $17.50 for five days late | $3.13 for paying early |
| **Total if you buy now** | **$1,005.90** | **$992.87** |

**B costs $13.03 less.** If a late delivery cost you nothing, A would be $4.47 cheaper. [Change the cost of a delay](docs/demo/brief.html) to see when the decision flips.

## How the negotiation works

1. **Set the limits.** You need 100 units, want delivery by day 21 and can spend up to $1,320 in cash.
2. **Find a trade.** B can deliver on day 10. Offering delivery on day 17 gives B another week in exchange for a possible discount.
3. **Respond to each offer.** The buyer bids $7.12 and B asks for $8.85. The buyer offers $7.52 and B drops to $7.99. B takes the third bid of $7.83.
4. **Check the bill.** The goods cost $783. Adding $39.74 for freight and $4.38 for paying early brings this simulated order to **$827.12**.

## What does poker have to do with buying?

You see a poker player’s bets but their cards stay hidden. Here you see B move from $9.50 to $8.85 to $7.99. You still have to estimate how likely B is to accept $7.83 and what a failed bid would cost.

1. **Simulation.** Before you start, TradeFlow simulates different suppliers and records how they respond to bids and delivery terms.
2. **Probability.** After each reply, TradeFlow looks up similar price gaps, concessions and delivery terms to estimate the odds of acceptance, a counteroffer or an exit. For the final bid, 72 of 79 comparable simulations ended in a deal, an estimated 91.1% chance of acceptance.
3. **Decision tree.** Trace the possible outcomes of each choice. Buying now costs $843.21. Success costs $827.12, saving $16.09. If B declines, the quotes from B and C expire. Buying from A then costs $1,005.90, an extra $162.69.
4. **Expected value.** Weight each outcome by how often it occurs. The estimated cost of bidding is **(72 × 827.12 + 7 × 1,005.90) ÷ 79 ≈ $842.96**. That beats buying now by just $0.25. At 71 successes instead of 72, the average rises to $845.22 and buying now wins. [Try changing the odds](docs/demo/brief.html).

<details>
<summary>How does the software choose a bid?</summary>

The planner first rules out options that break budget or contract limits. Earlier turns also allow a counteroffer. The [planner](src/engine/exchange.py) looks ahead one more bid, accounts for the risk of losing suppliers and recalculates after each reply. The [response tables](src/engine/response_table.py) and [last-round estimates](src/engine/closing.py) run locally without a language model. The offline demo lets you replay decisions that the Python planner calculated in advance.

</details>

## How does planning ahead change the opening bid?

A supplier asks **$9.20 per unit**. Two versions of TradeFlow negotiate the same simulated order for 100 units.

| What the buyer considers before bidding | Opening bid | Outcome | Total cost |
|---|---:|---|---:|
| Buying after the supplier counters | $8.28 | Accepted immediately | $926.34 |
| Buying or bidding again after a counter | $7.82 | Accepted immediately | $880.31 |

**Both buyers bid once. The difference was $46.03.** Having another chance to negotiate made a lower opening bid attractive in this case. Freight and delivery terms were identical. The difference includes $0.03 in financing costs.

Across 2,000 standard simulated orders, planning ahead saved **$9.25 per order** on average. On a fresh set, it saved **$8.54**. Against suppliers who rarely budged, savings were inconclusive and suppliers walked away more often. [Compare supplier responses](results/poker_styles.json)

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

## Would a buyer adopt it?

Start with repeat purchases where several suppliers can deliver the same product. A buyer checks the quote, compares buying now with the cost of losing the offer, and approves or declines the bid. Finance checks the final invoice, delivery and staff time against the existing process.

**A worked example.** At 100 orders per month, an extra minute of review at $24/hour costs $40. Add $10 in usage, $100 in fixed fees and $50 in setup allocation. The tool needs to save **$2 per order** to break even. Actual buyer time and savings still need to be measured.

[Try the bilingual cost model and eight buyer decisions](docs/demo/buyer-pilot.html) · [Pilot plan in Chinese](docs/BUYER_PILOT.md)

## When is it worth stopping?

On a different clearance order, taking the last offer would have cost **$978.41**. TradeFlow tried one more bid. Both offers expired and the buyer paid **$1,200** for backup. Stopping one turn earlier would have saved **$221.59**.

We compared two ways of negotiating on the same orders in **27,000 paired simulations across nine markets**. Compared with a conservative strategy, TradeFlow cost $1.77 less per order on average in the standard market and $0.23 more in clearance. [See the case and the full comparison](docs/NEGOTIATION_LAB.md#the-cost-of-waiting).

## Try a negotiation

Open the [cost comparison](docs/demo/brief.html) or [negotiation simulator](docs/demo/negotiation.html) on GitHub, select **Download raw file** and open the downloaded file in your browser. Use the top-right button to switch languages.

- **Cost comparison** — Move the slider from 72 to 71 successful bids and see why the recommendation changes.
- **Negotiation simulator** — Follow the suggested bids once, then replay the same order and pick a different time to buy.

![Compare three offers and try a different delivery date](docs/screenshots/negotiation-lab.png)

## Results

<details>
<summary>How we tested the strategy and the acceptance forecasts</summary>

**Predicting acceptance.** The historical study measured how accurately we could predict a seller’s response. Adding seller history reduced Brier loss by **8.09%** on 37,363 held-out eBay second bids, from 0.17141 to 0.15755 against a baseline using price gaps and concessions. Most of the gain came from returning sellers. [Data](https://www.nber.org/research/data/best-offer-sequential-bargaining) · [Replication](results/core_v38_replication.json)

**Simulated procurement.** In 27,000 paired simulations across nine markets, Core 3.8 RC2 and the conservative v3.4 policy faced identical starting orders. Each row covers 3,000 orders of 100 units. Positive values favor RC2.

| Market | Mean saved per order (USD) | 95% interval (USD) |
|---|---:|---:|
| Standard | +1.77 | +0.16 to +3.37 |
| Midpoint counters | +2.28 | +0.13 to +4.43 |
| Clearance | -0.23 | -2.32 to +1.85 |

The average cost increase in clearance missed the release threshold. The pilot keeps purchase decisions with the buyer.

[All nine markets](results/core_v38_closing.json) · [Evaluation design](docs/NEGOTIATION_LAB.md#evaluation) · [Release checks](results/core_v38_release.json)

</details>

## Run locally

These three commands use only Python 3.12 and its standard library. Run them from the repository root. For the review card, choose a new filename.

```sh
python -m research.lab --check             # Verify the bundled decision trees
python -m src.pilot demo --html review.html # Create a new review card
python -m research.release_v38             # Check the recorded results
```

## Read the code

| Question | Implementation |
|---|---|
| Which terms can the buyer offer? | [Package constraints and costs](src/engine/packages.py) and [supplier-specific commitments](src/engine/exchange.py) |
| How does the agent handle changing bids? | [Response tables](src/engine/response_table.py) and [last-round model](src/engine/closing.py) |
| What can the planner observe? | [Simulator boundary](src/sim/exchange.py) and [complete path tests](tests/test_negotiation_lab.py) |
| How does a buyer audit a recommendation? | [Read-only adapter](src/pilot/confirmed.py), [decision logic](src/pilot/review.py) and [SQLite journal](src/pilot/journal.py) |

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
