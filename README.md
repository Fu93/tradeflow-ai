# TradeFlow AI

**An offline negotiation agent for procurement.** Given competing quotes, TradeFlow decides whether to bid, trade delivery time for a discount, accept a standing offer or use a backup. The buyer retains control of every purchase.

[Play offline](docs/demo/negotiation.html) · [Watch 60 seconds](docs/demo/negotiation-lab.mp4) · [Engineering case study](docs/NEGOTIATION_LAB.md) · [繁體中文](docs/README.zh-TW.md) · [Architecture](ARCHITECTURE.md) · [MIT](LICENSE)

![TradeFlow compares three supplier quotes and previews a $7.12 bid with a seven-day delivery extension](docs/screenshots/negotiation-lab.png)

## Play one order in 60 seconds

Download [negotiation.html](docs/demo/negotiation.html) using GitHub’s **Download raw file** button and open it locally. The file contains three branching simulations computed by the Python engine. It works offline in English and Traditional Chinese. No account, server or model key is required.

1. **Delivery trade** · Supplier A quotes $9.40. B quotes $9.50, yet buying from B costs less once freight and delivery are included. Try B with and without a seven-day extension.
2. **Supplier exit** · Follow the first recommendation. When A leaves, decide whether to buy more units than you need from C.
3. **Clearance risk** · Try accepting a quote before the final bid. The agent waits too long and loses both offers.

Both players face the same simulated suppliers. These cases were selected to illustrate decisions and failure modes. The evaluation below uses the complete test groups.

## Reproduce the demo

From the repository root with Python 3.12, run the following commands. All three work with the standard library alone.

```sh
python -m research.lab --check
python -m src.pilot demo --html review.html
python -m research.release_v38
```

The first command rebuilds every branch and checks the bundled HTML. The second writes a separate, read-only purchasing recommendation to a **new** file. The third checks recorded results against the [evaluation protocol](docs/CORE_V38_PROTOCOL.md). To regenerate the interactive file, run `python -m research.lab`.

## What the evidence supports

**Historical prediction.** On 37,363 held-out eBay second bids, adding seller history reduced Brier loss from 0.17141 to 0.15755, an **8.09% relative reduction** versus a price-gap and concession baseline. The gain was concentrated among returning sellers. This metric measures acceptance forecasts. It does not estimate purchasing savings. [Source data](https://www.nber.org/research/data/best-offer-sequential-bargaining) · [Replication](results/core_v38_replication.json)

**Simulated purchasing.** Core 3.8 RC2 and the conservative 3.4 policy faced the same orders in 27,000 paired simulations across nine regimes. Each row below covers 3,000 orders of 100 required units. Positive differences favor RC2. Regimes reuse initial draws, so they are reported separately.

| Market | Mean saved per order (USD) | 95% interval (USD) |
|---|---:|---:|
| Standard | +1.77 | +0.16 to +3.37 |
| Midpoint counters | +2.28 | +0.13 to +4.43 |
| Clearance | -0.23 | -2.32 to +1.85 |

**Release decision.** The clearance mean missed the prespecified nonnegative threshold. In the standard market, 2,322 of 3,000 outcomes tied and the worst 5% averaged $78.45 in extra cost. The pilot remains review-only. No live procurement savings have been verified.

[All nine markets](results/core_v38_closing.json) · [Release checks](results/core_v38_release.json) · [Methods and limitations](docs/NEGOTIATION_LAB.md#evaluation)

## Read the code

| Question | Implementation |
|---|---|
| Which contract terms are legal? | [Package constraints and costs](src/engine/packages.py) and [supplier-specific commitments](src/engine/exchange.py) |
| How does the agent handle changing bids? | [Response tables](src/engine/response_table.py) and [last-round model](src/engine/closing.py) |
| How is look-ahead bias avoided? | [Simulator boundary](src/sim/exchange.py) and [complete path tests](tests/test_negotiation_lab.py) |
| How does a buyer audit a recommendation? | [Read-only adapter](src/pilot/confirmed.py), [decision logic](src/pilot/review.py) and [SQLite journal](src/pilot/journal.py) |

[Development setup](CONTRIBUTING.md) · [Earlier experiments](docs/CORE_HISTORY.md) · [Pilot guide in Chinese](docs/CORE_V38.md)

<details>
<summary>Earlier work · Multilingual quote reader and purchasing desk</summary>

The FastAPI desk ingests supplier messages and lets buyers confirm price evidence. Its optional language model identifies candidate text spans. The negotiation lab and RC2 pilot run independently of that model. [Desk video](docs/demo/tradeflow-demo.mp4) · [Local setup](docs/REFERENCE.md#quick-start-docker) · [Quote reader evaluation](docs/QUOTE_READER_EVAL.md)

The 40-message evaluation covers 22 author-written offers and 18 ambiguous messages. “Held” means correctly deferred to a buyer. The last row reuses the same messages after fixes.

| Reader | Correct | Wrong | Missed | Held |
|---|---:|---:|---:|---:|
| Original rules | 14 | 2 | 7 | 17 |
| Nemotron Super | 20 | 2 | 2 | 16 |
| Agreement gate | 14 | 1 | 8 | 17 |
| Rules after fixes | 15 | 0 | 7 | 18 |

[Original results](results/quote_reader_eval.json) · [Regression results](results/quote_reader_eval_rules_after_fix.json) · [Private quote pilot](docs/OFFLINE_PILOT.md) · [Hackathon materials](docs/DEVPOST_FINAL.md)

For the desk audit log, tail truncation is detectable only with an anchor. Set `TRADEFLOW_CHAIN_ANCHOR` to store the latest checkpoint separately. [Configuration and storage](docs/REFERENCE.md#what-is-proven)

</details>

I developed TradeFlow AI as a solo project with AI coding tools. The procurement research grew out of the quotation desk built for the Nebius × NVIDIA hackathon.
