# Is changing the offer worth the risk?

## Design fixed before new streams

[Trust](TRUST_PROTOCOL.md) filtered unreliable reads but missed many profitable adaptations. Replace its binary cutoff with a conditional cost comparison. Only simulated outcomes from the previous study are used for calibration. Lock all features, rules, and the artifact before evaluating new orders.

- [Elkan (IJCAI 2001), §1, eq. 1](https://cseweb.ucsd.edu/~elkan/rescale.pdf) motivates minimizing conditional expected cost. The two alternatives here are actual proposed actions with different consequences, including a change of supplier.
- [Guo et al. (ICML 2017), §2](https://proceedings.mlr.press/v70/guo17a.html) motivates checking confidence against empirical frequency on separate data. We use frequency bins and report out-of-sample agreement. This is a simulation lookup table. There is no neural network, and the raw filter weights are not calibrated probabilities.

Use the prior 45,056 Trust order scenarios (6901–6916 and 7001–7016) in chronological order within each stream. Before each opening, group each seat by its leading joint profile, peak weight below 65%, 65% to below 90%, or at least 90%, and the prior Trust decision. Count actual synthetic profiles, adding one per class when predicting. Counts are dependent seat observations, not independent trials. A group needs 60 observations, four available prior replies, and evidence in the last six orders. Skip an ordinary leader or a Trust recent veto. A current first counter updates the distribution once by the joint likelihood rule without reset. Reject a refusal, a fivefold contrary signal, or a displaced leader. No simulator labels enter the live planner.

Compute RC2's preferred action and an alternative under the proposed profiles. In both rankings the projected next decision uses the same RC2 continuation. Reconsider on each real turn. If proposals differ, cross-price the same two actions under all five possible behaviours of each supplier with a read involved in either bid. Use one draw for two bids to the same supplier. Use product weights for two different suppliers, at most 25 scenarios. A supplier without an eligible read stays on RC2. Report missing support and keep RC2 if either action cannot be valued throughout. Purchases are deterministic. No random supplier labels are revealed to the continuation.

For each world let D be expected RC2-action cost minus alternative cost in order cents, X the alternative's expected exits minus RC2's, and F the exit penalty per order. Report mean D given a correct read and mean −D given any mistaken read. The latter is signed because some mistakes save money. Also report expected positive loss on mistakes, greatest model-mean loss, expected forgone positive D and expected downside. The difference of those last two quantities already equals E[D]. Take the alternative only if both E[D] and E[D − FX] are strictly positive beyond numerical tolerance. For positive conditional net gain G and conditional net loss L, report the risk-adjusted break-even probability L/(G+L), holding the conditional mix fixed. The separate cash test still applies. These are model expectations, not bounds on realized losses.

## Paired evaluation

Fresh 7101–7116 and 7201–7216 panels. Keep the previous eleven markets, randomized identities, 128-order schedules, controls and 100-unit contracts. Compare to RC2, pooled EV, Joint and Trust, each with its own trajectory. Primary measure is whole-stream realized cost including freight, delay, financing and emergency cover. The USD 75 exit penalty affects decisions only. Paired 95% t intervals use 16 independent stream differences per panel. To claim stable superiority require positive lower bounds over both RC2 and EV in both batches of all five original structured scenarios. Never pool the eleven replays of the same orders into an independent sample.

Secondary checks include exits, fallback use, delays, decision coverage, calibration against hidden labels after the action, and one-turn interventions. At the first comparable disagreement of each order, simulate both actions at that identical position followed by RC2 on both paths. Only the actual policy updates its own history. Compare the gate to always accepting the read or always declining it on these decisions. This diagnostic differs from the whole-policy cost because the latter reconsiders every turn. Report gross missed wins as well as losses avoided. Secondary intervals are exploratory.

## Reproduce and inspect

From the repository root on Linux with Python 3.12, run the following commands. The first command regenerates the calibration data, which is already included. Allow the paired study to complete before replay. The browser test requires Playwright Chromium.

~~~sh
python -m research.train_payoff
python -m research.payoff_study
python -m research.payoff_risk > results/payoff_risk.json
python -m research.payoff_replay
python -m pytest -q tests/test_payoff.py
~~~

- [Observed frequencies](../models/core_payoff.json) are ordered ordinary, firm, clearance, midpoint, patient. The keys combine joint leader, weight band and Trust result. An old abstention can still become a candidate. The new check is conditional on supplier and market history, never on a future reply. The simulator can label a training example only after its group has been set.
- [Order log](../results/payoff.csv.gz) uses cents for order amounts. Each order has zero-based index, seed, regime, shuffled identities, outcomes per arm and the learning arms' first observations. The turns field records each choice. A clock of −1 means no disagreement with complete price support. Trial columns are meaningful only for nonnegative clocks. A hit requires matching the latent profiles of all affected suppliers. The estimates are conditional on behaviour, not guarantees about which supplier accepts.
- [Primary results](../results/payoff.json) report intervals, raw costs, event counts and first-disagreement diagnostics. The five calibration bins cover successive 20 percentage point ranges. For that intervention, read minus safe **savings** are safe spend minus read spend. Gross upside and downside use realized matched paths, whereas the decision uses differences in model means. The simulator can expose both responses to the researcher after selection. A real buyer usually observes only one.
- [Exit sensitivity](../results/payoff_risk.json) was added after seeing the first results. It applies the same USD 75 to each actual exit in every arm with decisions held fixed. This hypothetical score is separate from the planned cost comparison above. Exits are counts, potentially multiple per order. Emergency cover and late delivery are order indicators.
- [Replay](demo/payoff.html) takes the first non-tied example of each take/skip and gain/loss combination per scenario in seed 7101. Moving the slider only changes the assumed probability of a correct read, preserving weights within the correct and mistaken groups. [Timing](../results/payoff_check.json) covers the first seed of both panels across all conditions. Measure warm filter setup and actual local ranking, excluding report generation, intervention replay, network time, supplier waits and human input.

The design uses the same simulator family and scenario mix for estimation and evaluation. Separate seeds limit order reuse. The score can be miscalibrated in a specific market, especially when tactics change at random. The independence assumption affects the probability of a fully correct multi-supplier read and the gross opportunity and downside. The linear expected cost difference depends only on marginal distributions because each candidate contacts at most one supplier. Only the two nominated actions are compared under uncertainty, so an intermediate offer might outperform both. The next real decision can change the model used for the continuation.

[Plain-language findings in Traditional Chinese](PAYOFF.md)
