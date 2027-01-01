# TradeFlow AI

**Should you take the current quote or risk one more bid?** TradeFlow compares supplier offers, prices delivery concessions and recommends a next move before quotes expire. The buyer makes the purchase decision.

[Play offline](docs/demo/negotiation.html) · [Watch 60 seconds](docs/demo/negotiation-lab.mp4) · [Engineering case study](docs/NEGOTIATION_LAB.md) · [繁體中文](docs/README.zh-TW.md) · [Architecture](ARCHITECTURE.md) · [MIT](LICENSE)

![TradeFlow compares three supplier quotes and previews a $7.12 bid with a seven-day delivery extension](docs/screenshots/negotiation-lab.png)

## Try a negotiation

Download [negotiation.html](docs/demo/negotiation.html) with GitHub’s **Download raw file** button and open it locally. Choose English or Traditional Chinese. You and the agent face the same simulated suppliers.

| Case | Decision |
|---|---|
| Delivery trade | A asks $9.40 and B asks $9.50. Which costs less after freight and delivery? |
| Supplier exit | A leaves. Would you order 110 units from C when you only need 100? |
| Clearance risk | Both quotes expire this turn. Take the current price or try one last bid? |

## Results

**Predicting acceptance.** Adding seller history reduced Brier loss by **8.09%** on 37,363 held-out eBay second bids, from 0.17141 to 0.15755 against a baseline using price gaps and concessions. Most of the gain came from returning sellers. [Data](https://www.nber.org/research/data/best-offer-sequential-bargaining) · [Replication](results/core_v38_replication.json)

**Simulated procurement.** In 27,000 paired simulations across nine markets, Core 3.8 RC2 and the conservative v3.4 policy faced identical starting orders. Each row covers 3,000 orders of 100 units. Positive values favor RC2.

| Market | Mean saved per order (USD) | 95% interval (USD) |
|---|---:|---:|
| Standard | +1.77 | +0.16 to +3.37 |
| Midpoint counters | +2.28 | +0.13 to +4.43 |
| Clearance | -0.23 | -2.32 to +1.85 |

The standard market averaged $1.77 less per order. In clearance, the $0.23 average cost increase missed the release threshold. [See how one expiring quote changed the outcome](docs/NEGOTIATION_LAB.md#the-cost-of-waiting).

[All nine markets](results/core_v38_closing.json) · [Evaluation design](docs/NEGOTIATION_LAB.md#evaluation) · [Release checks](results/core_v38_release.json)

## Run locally

Python 3.12 and its standard library are sufficient. From the repository root, run any of these commands.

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
