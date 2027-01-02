# Calibrating the cost of acting on a supplier read

## Decisions fixed before looking at the new panel outcomes

Keep RC2 as the default. Fit on prior Payoff streams 7101–7116 and 7201–7216 plus the diagnostic streams 8101–8108 and 8201–8208. The latter informed the design and count as development data. The frozen table contains 18,491 Payoff switches in 48 seed histories. No current supplier response, true style, market identifier or future decision enters the buyer. The new simulator panels use seeds 9101–9116 and 9201–9216. The three comparator runs can be computed separately and joined by market, seed and order. Keep the same public positions and supplier draws in every arm.

### Decision

- Keep Payoff's two candidate actions, five possible styles, two-step planning, fresh-history checks and original requirement of strictly positive expected savings both before and after charging for exits.
- When Payoff would switch, match its public signal to a group. Split opening and subsequent decisions. Separate buying now, opening negotiations instead of buying, switching supplier, lowering or raising the price with the same supplier, or changing terms alone. For two bids condition on the distinct predicted styles involved, including both if they differ. Pool styles for bid versus purchase. Do not use whether the prediction turned out right.
- Training follows Payoff's own order history. At each eligible state play both alternatives out with RC2 from the next turn. Divide their realized cost difference by that state's cheapest immediate purchase. Record the mean positive and negative parts separately, including zeros. Also save the fraction worse, the average of the worst 5% of downside including zeros, and the mean difference in exits. All outcomes on counterfactual branches stay out of buyer history.
- Scale the two rates to today's immediate purchase. Their difference is the calibrated saving. Deduct the buyer's exit charge times the historical excess exits exactly once. For each of the two estimates require a positive margin after subtracting one cluster standard error. With n paired rows and k distinct seeds, variance of a mean is k/(k−1) times the sum of squared within-seed residual sums divided by n². Keep the covariance of savings and exits. One standard error is a decision buffer, not a 95% confidence bound. Require 60 cases and 16 seed histories. Otherwise fall back to the current RC2 proposal. Recompute after each reply. Do not turn off the buyer's price, delivery, deadline or risk constraints.
- The paired estimate judges a change. Absolute action costs and response forecasts retain the original scenario calculations. The resulting policy is opt-in. Its transfer to real prices, timing assumptions, currencies and order sizes remains unverified.

### Evaluation

Use the previous eleven markets, randomized identities, 128 sequential orders per seed and independent histories for RC2, pooled EV (ReadingMenus with history disabled), Payoff and the calibrated agent. All use the same exit penalty ($75 per 100-unit order). The primary metric is realized purchase cost per order with freight, funding, delay and cover. Report exit-adjusted savings separately. For each panel, use paired 95% t intervals over 16 seed-level means. The original stable-win criterion requires positive lower bounds against both RC2 and EV in both panels for every primary market (sell, tighten, split, mixed, single). Other markets are diagnostics. Treat the eleven versions of a seed as a cluster in combined results. Do not count 45,056 scenarios as independent orders.

At the first proposed Payoff switch on each calibrated path, record its raw estimate and the gate's choice. Force each candidate with common RC2 continuation. Compare estimated savings and realized losses among supported cases, and compare the decision to always continuing or always declining. This diagnostic holds later decisions fixed and is distinct from the four complete policy runs. Keep losses, missed gains, ties and unsupported observations visible.

## Reproduction

On Linux with Python 3.12, run from the project root. The training step and two simulations use four worker processes. The old data are regenerable, and the compressed pair records support an exact refit in the tests. The training file contains only cases for which the old rule would change the proposal, including subsequent rounds. The diagnosis filters to the first priced disagreement per order on the earlier audit seeds. The new panels use their first eligible switch on the calibrated agent's path, which can occur later in the order.

```bash
python -S -m research.train_calibration
python -S -m research.calibration_study
python -S -m research.calibration_ablation
python -S -m research.calibration_demo
python -m pytest -q tests/test_calibration.py tests/test_turn_contract.py
```

The table hash is checked by the runtime. The original rule, fitting code, seed ranges and evaluation criteria were frozen at commit `f68c5dd`. The additional full-stream ablation was designed after inspecting the local comparison. It keeps the fitted rates and every original requirement except the one-standard-error buffer. Tail figures are descriptive. Each policy's adverse differences from RC2 are clipped at zero and the largest ceil(n/20) are averaged. Wins elsewhere do not cancel those losses.

The method uses the [paired simulation design](PAYOFF_PROTOCOL.md) and a seed-clustered variance calculation. For background on dependent observations see [Cameron and Miller, 2015](https://doi.org/10.3368/jhr.50.2.317). Selecting an action from noisy estimated costs can also make its forecast too optimistic, as discussed by [Smith and Winkler, 2006](https://doi.org/10.1287/mnsc.1050.0451). The cost decomposition does not identify how much optimism selection itself causes.
