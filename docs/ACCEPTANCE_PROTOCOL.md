# Acceptance calibration experiment

## Frozen before scoring the new panels

The development exercise used the earlier audit, including the 813 fixed follow-up raises, and a four-stream smoke test (10301–10304). No outcome from either new panel is used for fitting, selecting features, tuning or choosing the decision charge. The legacy threshold checks and pilot default stay in place.

## Intervention

Use RC2's exact contracts, price grid, eligibility rules, two-step planning, rolling horizon and tie resolution. Change only the response probabilities, both at the current decision and on projected boards. The standalone strategy uses the same public history mechanism as Joint, with soft weighting instead of selecting one expert. It does not stack the old Payoff gate over a new model, since those historical gains were measured for different proposals.

- Generate 80,000 independent seller episodes for each of two delivery settings and five supplier response laws. Use synthetic seeds 10801–10810. Enumerate bids under the same seller draws within each state. Follow one uniformly drawn legal bid to reach later states. Store aggregate counts by public characteristics. These are simulated alternatives, not independent observations of actual buyers.
- Use the 24 most recent completed orders in that buyer's own stream. Only the first eligible observation on the opening turn supplies evidence. Keep empty events for aging. Map identifiers to this order's aliases. Compute Joint's combined market and supplier weights **before** this order's counteroffers. The lookup uses this order's public history exactly once. True style, supplier floor, market label, future changes and unchosen responses are unavailable to the decision maker.
- Match delivery, local round, remaining percentage gap and repeated versus raised bid. For follow-ups also match concession shape, initial discount, raise progress and RC2 probability decile. Broaden the key in the order specified in `src/engine/acceptance_rates.py`. Normalize the largest prior component to one. Let S and D be the weighted numbers of simulated opportunities and deals. At the first group with S ≥ 60 set p = (D + 20 × p₀)/(S + 20), where p₀ is the RC2 rate. S is a weighted support score, not a confidence interval or an independent sample count.
- Preserve RC2 following an explicit refusal, inadequate support or a certain deal. For other bids multiply every non-deal probability by (1 − p)/(1 − p₀). Preserve relative probabilities of exits, counters and terminal refusals as well as the counter price distribution. Enforce the same expiry, hold, exposure and desk rules. An unavailable action stays unavailable.

## Fresh evaluation

Use 11101–11116 and 11201–11216. Cross 128 consecutive orders per seed with sell, tighten, split, mixed and single. This gives 4,096 base orders and 20,480 paired scenarios. Each order needs 100 units. Reuse the same public facts and latent response draws across arms. Maintain separate histories by arm, seed and market. Do not update any history from a shadow forecast.

**Procurement.** The primary candidate uses the original $75 decision charge per supplier exit. Compare to RC2 ($75) and pure pooled expected purchase cost (ReadingMenus without history, $0). A stable win requires the lower bounds of two-sided paired 95% t intervals on realized savings to exceed zero for both controls in every market in each panel, all 20 comparisons. A pooled result alone is insufficient. For each panel aggregate within a seed first, including reused market variants in pooled comparisons. Use 16 paired seed means and t with 15 degrees of freedom. Purchase cost includes invoice, financing, late delivery and cover. Report exits and cost with $75 added per observed exit separately.

**Controls.** Show the original pooled EV at $75, previous calibrated Payoff at $75, and the new method with empty cross-order history at $75. For identical preferences report both new versus RC2 and pooled EV at $75, and the separate zero-charge candidate versus zero-charge RC2 and pure EV. Apply the same 20-comparison stability rule per setting. Neither secondary setting replaces the primary test.

**Probabilities.** Use all actually submitted RC2 bids, excluding instant purchases and cover. Record the original, pooled EV and new rates on each identical bid before the reply. A supplier accepting this bid scores 1. All other immediate replies score 0. Retain fallbacks. Report the same diagnostics separately for the bids selected by the new policies. The main fixed-bid diagnostic is a drop in mean squared probability error (Brier score) for raises with positive paired 95% lower bounds in both panels. Also report the signed average forecast minus observed rate, ten fixed equal-width reliability bins and weighted absolute bin gap. Examine repeat bids and first bids separately. Resample 16 whole seed histories with replacement 4,096 times within each panel for paired Brier differences. Accuracy on selected actions does not establish accuracy for all possible actions.

Keep negative and inconclusive comparisons. All outcomes are simulations. No live purchases or automatic strategy promotion.
