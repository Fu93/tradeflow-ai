# TradeFlow AI

A supplier negotiation desk for small importers. It helps a buyer distinguish a current unit offer from a deposit, freight charge or old quote, compare landed costs and review a counteroffer.

[Try the desk](https://tradeflow-ai-demo.onrender.com/desk) · [Watch the two-minute demo](docs/demo/tradeflow-demo.mp4) · [Read the case study](docs/ENGINEERING_DECISIONS.md) · [Technical reference](docs/REFERENCE.md)

![Local desk with fictional offers and a counteroffer selected by a person](docs/screenshots/submission-desk-desktop.png)

## A price needs a source

A forwarded message contained **31.00**. Both the rules and the model selected it, but it was last month's price. Requiring agreement still let it through. The [parser change](tests/test_parse_fullwidth_and_forward.py) treats the forwarding marker as the start of history. A buyer still confirms each figure.

```mermaid
flowchart LR
    A[Supplier message] --> B[Rules find prices]
    A --> C[Optional model labels text spans]
    B --> D[Buyer checks the original wording]
    C --> D
    D --> E[Landed cost and counteroffer]
    E --> F[Human reviews the draft]
```

## How often did the reader make a costly mistake?

The [40 author-written messages](data/eval/quote_reader_holdout.jsonl) include 22 offers and 18 cases for human review. A wrong price is counted separately from a missed offer. Held means the reader correctly declined to select a price.

| Reader | Correct | Wrong | Missed | Held |
|---|---:|---:|---:|---:|
| Original rules | 14 | 2 | 7 | 17 |
| Nemotron Super | 20 | 2 | 2 | 16 |
| Agreement gate | 14 | 1 | 8 | 17 |
| Rules after fixes | 15 | 0 | 7 | 18 |

The first three rows come from [one recorded comparison](results/quote_reader_eval.json). Two examples resembled a prompt-development case. The last row is a [regression run](results/quote_reader_eval_rules_after_fix.json) on examples already seen during debugging. [Full methodology and the 38-item subset](docs/QUOTE_READER_EVAL.md)

## Try the offline review

From a Python 3.12 virtual environment at the repository root, run the fictional examples. No mailbox or API key is needed.

```sh
python -m pip install --require-hashes -r requirements.lock
python scripts/quote_pilot.py data/eval/quote_pilot_examples.jsonl
```

For the regression tests, install `requirements-dev.txt` in a separate environment and run `python -m pytest -q tests/test_quote_pilot.py tests/test_eval_quote_reader.py`. [Installation choices](CONTRIBUTING.md)

[Local app setup](docs/REFERENCE.md#quick-start-docker) · [Private offline pilot](docs/OFFLINE_PILOT.md) · [Architecture](ARCHITECTURE.md) · [Hackathon submission](docs/DEVPOST_FINAL.md)

## Ownership and limits

Hao En Fu built this solo Nebius × NVIDIA hackathon entry with AI coding assistance. The [decision notes](docs/ENGINEERING_DECISIONS.md) cover price extraction, review and send controls. The hosted walkthrough uses fictional suppliers and has email delivery disabled. No realised savings or supplier adoption are claimed. For the local audit log, tail truncation is detectable only with an anchor. See the [operating limits](docs/REFERENCE.md#honest-limits) and [MIT licence](LICENSE).
