# When should a buyer stop negotiating?

[Open the lab](demo/negotiation.html) · [Watch the walkthrough](demo/negotiation-lab.mp4) · [Source](../research/lab.py) · [Back to the project](../README.md)

A buyer has three chances to make a binding offer. Spending one turn negotiating with a supplier can let a rival quote expire. The agent needs to price the risk of losing a good alternative.

## A decision you can check by hand

In **Delivery trade**, the lowest sticker price is $9.40. For the 100-unit order, A adds $48.40 freight and five late days at $3.50 each. That makes **$1,005.90**. B quotes $9.50, charges $39.74 freight and requires payment ten days before delivery. At 12% annual simple interest, rounded up to the cent, the funding charge is $3.13. B costs **$992.87**.

The agent evaluates 25 choices. Its preferred bid gives B seven extra delivery days, still inside the 21-day target. The three figures in the preview answer different questions.

| Amount | What it means |
|---|---|
| $755.72 | If accepted immediately, 100 × $7.12 plus $39.74 freight and $3.98 funding |
| $859.32 | Expected final cost across possible responses, including later purchases or backup |
| $881.12 | The planning score after adding the expected cost of supplier exits at $75 each |

B counters at $8.85, then $7.99 and accepts $7.83. This particular path costs $827.12. The buyer paid at order time, so financing is included. A different first bid produces a different path.

## Reply time and price holds

A bid always uses one of the three chances. The pilot counts elapsed seconds separately. Set each offer's optional `reply_seconds` to zero for an immediate reply or omit it to assume `slot_seconds`. For a plain refusal, `hold` can be `confirmed`, `released` or `unknown` (default). Only a confirmed hold allows a return to the original price before `expires_at`. Withdrawals remove that supplier. A counter replaces the quote and requires a fresh hold confirmation. Other quotes expire independently. A binding bid accepted by the supplier closes the order.

[Try the comparison](demo/brief.html#en). Give A three hours, B and C one hour. With a prompt refusal and a confirmed hold, the same $7.83 bid has an estimated cost of $828.55. If B and C expire, it rises to $842.96. Letting the planner choose a fresh bid gives $7.52 and $7.83 respectively. Without a confirmed hold, even an immediate refusal leaves only A and C as reliable alternatives.

Run `python -S -m research.reply_timing` to reproduce [nine combinations](../results/reply_timing.json) in cents. Waits and holds are scenario inputs. The existing terminal model treats non-acceptances without a walkout as refusals here. Earlier tables model counters and exits without an independent refusal rate. The three original lab replays and historical benchmarks retain their fixed slots.

## Check any turn

Open **Why this move?** before bidding or after the order closes. Choose a turn, inspect the ranked options and open a continuation to see how another bid was priced. Selecting a row for inspection leaves your move unchanged. **Save record** downloads the rounds you have seen, including any pending choice. [How to replay a record](DECISION_TRACE.md)

## Implementation

1. **Limit what the planner sees.** A [public position](../src/engine/exchange.py) contains live asks, prior bid/counter pairs, deadlines, term commitments and the buyer's mandate. The [arena](../src/sim/exchange.py) owns hidden floors and response draws. A supplier's draw is indexed by its local round to keep comparisons paired.
2. **Check feasibility first.** The [cost model](../src/engine/packages.py) uses integer minor units, enforces quantity and cash limits and charges for financing and delay. A counter locks that supplier's terms. An extension must fit the delivery target. An existing offer beyond target can remain eligible through the hard deadline.
3. **Rank discrete proposals.** [Synthetic tables](../src/engine/response_table.py) estimate the probability of a deal, exit or counter. When a detailed cell has too few samples, the model tries coarser groups. After two counters a [separate table](../src/engine/closing.py) accounts for stalled and midpoint responses. The planner looks ahead up to one further bid and replans on each response.
4. **Separate ranking from scoring.** The policy minimizes expected economic cost plus a per-exit penalty. The lab displays realized cost without this preference penalty. The evaluation separately reports both metrics.
5. **Deliver offline.** The [compiler](../research/lab.py) builds the three trees from RC2. Its shortlist keeps the best immediate purchase, top bid per supplier and an optional variation on the leading bid. All 72 positions and 189 actions are embedded in one HTML file. The browser follows the selected branch locally.

The [tests](../tests/test_negotiation_lab.py) expand each complete path and replay it in the simulator. They also exercise both languages in Chromium with networking disabled. The [CI job](../.github/workflows/ci.yml) checks that a standard-library rebuild produces identical HTML, a fixed review card JSON and the recorded release decision.

## The cost of waiting

The third case uses seed 3911, order 215, the largest dollar loss against v3.4 in the clearance group. At turn three the buyer can accept B's $9.64 quote. The agent repeats $9.27, loses both standing offers and must pay $1,200 for backup. Taking B would cost $978.41. The conservative v3.4 policy took a different path and paid $844.08. The **$221.59** and **$355.92** differences use different baselines.

Across the 150 most costly differences in that regime, 60 orders used backup when v3.4 did not. A follow-up experiment could compare the current policy with a rule that accepts the best standing offer before it expires. [Order-level audit summary](../results/core_v38_verified.json)

## Evaluation

**Procurement.** The [protocol](CORE_V38_PROTOCOL.md) uses separate training, development and test seeds. Each of nine market conditions has 12 streams of 250 paired orders. Within each stream, subtract the candidate cost from the baseline on the same order, then average. Report a two-sided t interval over the 12 stream means with 11 degrees of freedom. Conditions share draws and the intervals have no multiple-comparison correction. In the standard market, 2,322 of 3,000 orders tied. The mean reduction was 0.19% of baseline cost, while the worst 5% of differences averaged $78.45 in extra cost. Clearance had a negative mean and an interval spanning zero. The release rule uses the mean for stress markets, so this result kept RC2 in buyer review.

**Acceptance forecasting.** [Backus, Blake, Larsen and Tadelis](https://doi.org/10.1093/qje/qjaa003) provide [anonymized eBay Best Offer data](https://www.nber.org/research/data/best-offer-sequential-bargaining). The target is immediate acceptance of the buyer's observed second bid. The baseline uses price gap and buyer concessions. A seller-specific logistic effect shrinks toward that population estimate. Training bids precede 30 December 2012. Test threads start on or after 1 January 2013. Reused listings and unsupported price groups are excluded. Among 37,363 held-out bids, the absolute reduction in Brier loss was 0.01386, with a seller-clustered 95% interval of 0.01045 to 0.01727. For the 7,645 bids from unseen sellers, the interval included zero. The archive is observational and contains no outcomes for the alternative prices an agent could have chosen.

**Scope.** The historical model and procurement simulation are separate. The pilot can show a same-market historical estimate beside a synthetic forecast, without changing the selected bid. Its local [journal](../src/pilot/journal.py) only scores timely, matching actions with known outcomes. Human selection affects which cases are scored. Measuring procurement savings would require a prospective comparison with actual purchasing outcomes.

## Reproduction

Quick checks from the project root use Python 3.12. The first command verifies all precomputed demo branches. The second checks the stored [results](../results/core_v38_closing.json) against the promotion criteria.

```sh
python -S -m research.lab --check
python -S -m research.release_v38
```

To rerun the 27,000 simulated pairs on Linux, use an unused output path. This is CPU-intensive and uses four worker processes. The second command compares the parsed reports, including stream-level metrics.

```sh
python -m research.stress_v38 --closing --save /tmp/tradeflow-closing > /tmp/tradeflow-closing.json
python -c "import json; assert json.load(open('/tmp/tradeflow-closing.json')) == json.load(open('results/core_v38_closing.json'))"
```

For the historical replication, obtain the [compressed archive](https://back.nber.org/appendix/w24306/bargaining/anon_bo_threads.csv.gz) subject to its original terms. Split the first 256 MiB of compressed bytes into four consecutive 64 MiB blocks without recompressing. The [audit](../research/calibration_v38.py) checks each digest, drops previously encountered threads and evaluates the fourth block. Only aggregates are distributed.

```sh
python -m research.calibration_v38 part1.gz part2.gz part3.gz part4.gz
```

[Study history](CORE_HISTORY.md) · [Detailed Chinese report](CORE_V38.md) · [Raw aggregate output](../results/core_v38_replication.json)
