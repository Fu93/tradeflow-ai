# An offline quote review for a small wholesaler

This is a proposed study and a local scoring tool. The four [example records](../data/eval/quote_pilot_examples.jsonl) are fictional plumbing-supply messages. They demonstrate the file format only.

## Before looking at results

1. Obtain permission from the people responsible for the correspondence. Use a controlled local machine. Remove names, contact details, addresses, order identifiers and signatures. Keep only the text needed to distinguish price, unit, currency, forwarding boundaries and charges. Never upload business messages to the demo or commit them.
2. Fix a selection rule and a code revision. Aim for 50–100 unique historical messages, including 10–20 with old prices and 10–20 with freight or tax. Record sampling and exclusions. If examples are deliberately enriched, report them separately from typical traffic.
3. Ask a buyer to label the current unit offer before seeing parser output. Have a second reviewer resolve uncertain labels. Use null for ambiguous units, tiers, old offers, fees alone or a different currency. Keep disputes in private notes. Freeze each deal's target and ceiling independently of the labelled offer.
4. For a timing exercise, aim for 20 paired comparisons. Use separate reviewers or counterbalance order. Include reading, checking and corrections in both times. Record final human errors separately. Ask 2–3 staff which part of a quote made them hesitate and what evidence they needed to trust a suggestion.

## Local input

Save UTF-8 JSON Lines outside the checkout. Use fictional test data first. A local `private-pilot/` directory and `*.private.jsonl` are also excluded from Git and Docker build contexts.

| Field | Meaning |
|---|---|
| `id`, `text` | Opaque unique string and de-identified message. Preserve line breaks as JSON escapes. |
| `currency` | Deal currency CNY, USD or EUR. Exclude TWD and unsupported units. Never relabel a currency to fit the parser. |
| `target`, `ceiling` | Positive deal amounts in the same unit, with target at most ceiling. |
| `own_offer` | Positive unit price or JSON `null` for required review. |
| `group` | One of `plain`, `history`, `fees`, `history_and_fees`, `other`. |
| `manual_seconds`, `assisted_seconds` | Either both measured positive numbers or neither. |

```sh
python scripts/quote_pilot.py /path/to/quotes.private.jsonl
```

The [script](../scripts/quote_pilot.py) runs the deterministic reader with the same sanity band and scoring categories as the published evaluation. It prints aggregate JSON only. No inbox, model call, supplier message or database is involved. It cannot verify permission, redaction or reviewer independence.

Inspect **wrong / (correct + wrong)** alongside missed offers, correctly held messages and group sizes. A missing denominator produces `null`. The median is computed from each pair's manual seconds minus assisted seconds. Positive values indicate faster assisted reviews on those pairs. No timing pairs means no timing estimate. Keep small groups private and delete source files according to the agreed retention period.
