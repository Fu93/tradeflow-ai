# When does history earn a say?

## Design frozen before running the new orders

The earlier joint policy mostly picked the right model in a synchronized shift, but also chose specialists when tactics were redrawn independently. On the old follow-up traces we explored fixed-profile likelihood ratios and sequential forecast comparisons. Some mixtures of patient and firm replies look much like a single consistent seller. This motivated a demanding comparison against the best random pair, even at the cost of skipping profitable switches. The earlier orders are development data only.

The approach combines [prequential assessment](https://doi.org/10.2307/2981683) with [logarithmic scoring](https://doi.org/10.1198/016214506000001437). Each step forecasts a reply **before** updating the filter with it. With positive probabilities, multiplying observed probabilities and comparing the products gives the same ordering as summing log scores. We use a short rolling replay, initialized afresh at the oldest of 24 orders. These are simulated forecasts under a fixed replay rule. They need not equal the forecasts originally made using older orders.

1. Keep the previous [joint policy](JOINT_PROTOCOL.md) as the candidate. Use the same likelihood table conditional on the actual bid gap and delivery option. Score only eligible real first replies from closed orders. Missing orders age the filters. Changing seats never changes supplier identity.
2. For the market and each supplier separately, forecast with the filter weights after reset but before seeing that reply. Compare against ordinary opening behaviour and all ten unordered pairs of the five profiles. Each pair redraws one of its profiles independently with equal probability each time. Compare entire sequences against the **best single comparator** in hindsight. This is a conservative score hurdle, not a probability of a pattern or a statistical test. The ordinary opening table is a reference distribution, distinct from the RC2 buying policy.
3. Give the market four warm-up observations and score up to its last twelve subsequent replies, requiring at least four scores. Give each seller two warm-ups and score up to four subsequent replies, requiring at least three scores. A score must include a reply in the last six orders. Accept a specialist only when that source's leading profile matches the proposed specialist and the product beats the strongest comparator strictly. The market may support a seller without sufficient individual evidence.
4. A strong conflicting latest individual response (within six orders) or first counter in the current thread vetoes the proposed specialist if another profile gives that response at least five times its probability. A hypothetical counter can affect only that branch. No new specialist is introduced. Otherwise keep RC2, continuing to score future observations even while abstaining.

## Paired evaluation

Fresh seed panels 6901–6916 and 7001–7016. Reuse the order generator, shuffled stable IDs, timing, cost accounting, exit penalty, eligibility and eight regimes of the previous follow-up. Three additional diagnostics use the same 80-order stress period. In fixed and shuffled markets, one seller each is firm, patient and near-midpoint. The first keeps roles fixed, the second reshuffles them independently on each order. In the loss-of-pattern market, all sellers start firm, then each independently redraws firm or patient from order 65. Include ordinary orders before and after stress.

Primary outcome is realized USD saved per 100-unit order over all 128 orders. Compute paired 95% t intervals over 16 independent stream differences in each panel. Success requires a strictly positive lower bound against **both RC2 and pooled EV** in both panels of all five original structured markets. Never combine reused streams across scenarios. Compare to the previous joint strategy on its own history as well. All policies face the same hidden draws and see only the consequences of their own choices. No hidden labels enter a decision.

Secondary diagnostics include exits, emergency cover, delay, missed switches, activation in the ordinary and randomized controls, and retention of specialist calls when identities help. Compare fixed vs shuffled per stream. Show how often the gate says yes to the actual supplier's own evidence as distinct from market evidence. For the loss-of-pattern intervention compare the last 16 firm orders to the first and last 16 random orders. Count pre-bid routes for all three seats, including those never contacted. Separately replay the ungated candidate from the **same** recent history as the gated arm on each order. Measure both forgone savings and avoided losses from this one-order intervention. It cannot measure the long-run effect of different later histories. Secondary comparisons are descriptive, without multiplicity adjustment.

## Audit and reproduction

The local quote loop also handles explicit refusals with a held price. That event has no validated response model in this study. For live review a refusal in that supplier thread keeps the pricing on RC2 even when a prior counter existed. This safeguard was added during implementation for the timed loop only. The untimed simulation never generates a retained quote with a refusal in its history.

For each observation the forecast probability is the dot product of the reset profile weights and the five conditional response frequencies. The denominator is the largest of eleven products of probabilities. Each random pair uses the arithmetic mean of two frequencies at each step. The score uses raw smoothed frequencies. The subsequent filter update retains the joint model's likelihood floor. Recent conflict checks use raw frequencies. All comparisons use unrounded values. A score above one supports the leading profile of the replayed filter, without certifying that a particular bid will be profitable.

Run from the project root with the repository's Python 3.12 environment on Linux.

~~~sh
python -m research.trust_study
python -m research.trust_check > results/trust_check.json
python -m research.trust_labels > results/trust_labels.json
python -m research.trust_demo
python -m pytest -q tests/test_trust.py
~~~

The last test uses local Playwright Chromium. The [CSV](../results/trust.csv.gz) contains both chronological histories, first contacted identities with eligible observations, anonymous seats, route reasons and realized outcomes in cents. The [paired report](../results/trust.json) includes the individual intervals, transitions and risk totals. The [timing check](../results/trust_check.json) replays the first seed of each panel and all conditions without shared settlement results. It includes building filters once per order plus local ranking, excludes loading, networking, response time and rendering. The [offline timeline](demo/trust.html) always shows the first seed of panel one. Each intervention is shown regardless of whether it helped.

| Field | Interpretation |
|---|---|
| rc2 | Default buyer with current-order response signals and specialized closing bids |
| ev | Pooled response rates without concession signals, same search depth |
| joint | Previous joint policy on its own stream |
| shadow | Previous policy using the gated policy's history for this order only |
| trust | Selective use of the joint policy, separate history |
| base | Candidate itself chose RC2 |
| market, supplier, both | Which sources support the specialist |
| abstain, recent | Failed the history check or vetoed by recent evidence |
| counter | Live or projected counter veto, never present before a bid |

Pre-bid counts do not track every turn of a negotiation. A current-order reply may change a route after the first bid. The exit penalty of USD 75 influences ranking only. Cover and delay are included in realized costs. The scoring check evaluates prediction on selected actions. It cannot infer how an uncontacted supplier would have replied. The two simulated panels share structural assumptions with training. They test generalization to different orders within that simulator.

The [post-hoc label check](../results/trust_labels.json) counts matches to the simulated tactic when a specialist was selected. The denominator excludes RC2 abstentions. Report coverage alongside precision and distinguish cases with individual support from those with only market support. Scores are never trained on these labels.
