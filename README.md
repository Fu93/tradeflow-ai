# TradeFlow AI

Compare supplier quotes and draft a counteroffer in the supplier’s language. TradeFlow AI shows buyers where each price came from and calculates landed costs once freight, fees and duty are available for every quote.

[Watch the two-minute demo](docs/demo/tradeflow-demo.mp4) · [Open the desk with an API key](https://tradeflow-ai-demo.onrender.com/desk) · [Engineering decisions](docs/ENGINEERING_DECISIONS.md) · [Technical reference](docs/REFERENCE.md)

![A buyer comparing confirmed offers and choosing a counteroffer](docs/screenshots/submission-desk-desktop.png)

## Core v3 negotiation arena

**Core v3.8 RC2** reads confirmed quotes locally, compares a proposed bid with immediate purchase and records outcomes for review. Try `python -m src.pilot demo --html review.html`. [Pilot guide, human data and nine simulated markets](docs/CORE_V38.md) · [Release checks](results/core_v38_release.json). Clearance pricing missed the savings threshold. This pilot has no sending or purchasing path.

**Core v3.7** compares supplier discount claims with formal quotes and awards, then chooses an inquiry policy using past evidence, timing and fees. Run `python -m src.sim.reputation_demo` or `python -m src.sim.reputation_html > reputation.html`. [Replay two orders and review savings, false alarms and delivery risk](docs/CORE_V37.md).

**Core v3.6** prices each question and monitors repeated unverified discount claims. Run `python -m src.sim.inquiry_demo` or `python -m src.sim.inquiry_html > inquiry.html`. [Review fee sensitivity, paired losses and undetected misrepresentation](docs/CORE_V36.md).

**Core v3.5** learns supplier priorities from non-binding comparisons before the bid clock starts. Run `python -m src.sim.intel_demo --answers data/eval/core_v35_answers.json` or `python -m src.sim.intel_html > intel.html`. [See simulated savings, equal-access controls and missed safety gates](docs/CORE_V35.md).

**Core v3.4** negotiates price together with quantity, payment timing and delivery. Run `python -m src.sim.exchange_demo --slack-only` for a constrained example or `python -m src.sim.exchange_html > exchange.html` for the standalone replay. [Read the paired tests and failure cases](docs/CORE_V34.md).

**Core v3.3** evaluates confirmed order terms and can record a separate shadow recommendation from a read-only desk snapshot. Run `python -m src.sim.shadow_pilot demo` or build the interactive report with `python -m src.sim.pilot_html > tradeflow.html`. [Historical and simulated results, limits and pilot guide](docs/CORE_V33.md).

**Core v3.2** adds three competing suppliers, expiring quotes, buyer and seller strategy populations and a new local model pilot. Run `python -m src.sim.market_demo` offline. [Review the results and replay the 40 model cases](docs/CORE_V32.md) or [read the research plan](docs/CORE_V32_RESEARCH.md).

**Core v3.1** — Run `python -m src.sim.arena_demo --adaptive` to fit a synthetic response model and inspect a three-turn negotiation. [See the paired cost, walk and closure results](docs/CORE_V31.md). This is a research tool and sends no messages.

Run `python -m src.sim.arena_demo` for an offline three-round negotiation. Inspect candidate bids, predicted costs and seller responses, then compare policies against the same seller. The experiment runs separately from the live desk. [Benchmark results, model traces and replay instructions](docs/CORE_V3.md).

## From supplier message to counteroffer

Paste a quote, check the suggested amount against the original wording and confirm the unit price. Compare the offers, choose a counter and review the draft. The hosted demo uses fictional suppliers and stops at approval.

An optional Nemotron model identifies which words describe the offer. The parser reads the amount from the message. In one [test message](tests/test_parse_fullwidth_and_forward.py), **31.00** appears only below a forwarding marker. The parser treats that figure as price history and asks the buyer to supply the current price.

```mermaid
flowchart LR
    A[Supplier message] --> B[Rules find prices]
    A --> C[Optional model labels text spans]
    B --> D[Buyer checks the original wording]
    C --> D
    D --> E[Landed cost and counteroffer]
    E --> F[Buyer reviews the draft]
```

## Quote reader evaluation

I tested the reader on [40 multilingual messages](data/eval/quote_reader_holdout.jsonl) I wrote, including 22 current offers and 18 messages that need a buyer’s judgement. The evaluation distinguishes selecting a wrong price from missing an offer. **Held** means the reader correctly left the price open for review.

| Reader | Correct | Wrong | Missed | Held |
|---|---:|---:|---:|---:|
| Original rules | 14 | 2 | 7 | 17 |
| Nemotron Super | 20 | 2 | 2 | 16 |
| Agreement gate | 14 | 1 | 8 | 17 |
| Rules after fixes | 15 | 0 | 7 | 18 |

The first three rows cover [one comparison](results/quote_reader_eval.json). The last row is a [regression check](results/quote_reader_eval_rules_after_fix.json) on the same messages after the parser changes. [See the forwarded-price case and the 38-message sensitivity analysis](docs/QUOTE_READER_EVAL.md).

## Try the offline review

Run four fictional plumbing-supply quotes in a Python 3.12 virtual environment. The script reports aggregate counts and can compare paired review times.

```sh
python -m pip install --require-hashes -r requirements.lock
python scripts/quote_pilot.py data/eval/quote_pilot_examples.jsonl
```

[Plan a private pilot](docs/OFFLINE_PILOT.md) · [Local app setup](docs/REFERENCE.md#quick-start-docker) · [Install the development tools](CONTRIBUTING.md)

After installing `requirements-dev.txt`, run `python -m pytest -q tests/test_quote_pilot.py tests/test_eval_quote_reader.py` to check the scoring.

<details>
<summary>Deployment note for teams keeping an audit log</summary>

Set `TRADEFLOW_CHAIN_ANCHOR` to store the latest audit checkpoint separately from the desk database. For the local log, tail truncation is detectable only with an anchor. See the [configuration and storage options](docs/REFERENCE.md#what-is-proven).

</details>

## About the project

I developed TradeFlow AI solo with AI coding tools. For the Nebius × NVIDIA hackathon, I added the Nemotron quote reader, landed cost comparison and buyer controls for choosing a counteroffer.

[Architecture](ARCHITECTURE.md) · [Operating limits](docs/REFERENCE.md#honest-limits) · [Hackathon submission](docs/DEVPOST_FINAL.md) · [MIT licence](LICENSE)
