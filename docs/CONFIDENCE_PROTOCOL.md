# When should TradeFlow rely on a concession?

Fixed before scoring. Keep the [reader and EV models](READING_PROTOCOL.md) trained on seed 5100 unchanged. Use selective prediction to abstain where the extra information has weak evidence. Evaluate cost separately because a good probability forecast can still lead to an expensive bid.

## Validation only

Seed 5500 with 180,000 simulated paths replayed under price and delivery contracts. Random legal exploration. Three eighths original, one eighth each clearance, hold, midpoint, rounded and patient, sampled independently of the buyer. For each visited state after a counter, score the same reply for both models on the first legal price per cell. A cell records contract, local round, latest concession group, first requested discount rounded to 5 points, current gap rounded to 1 point, and repeated price flag. Store only aggregates. Multiple cells may use the same path, at most once per cell.

- Loss is the sum of squared probability errors across deal, walk, counter and deadline. Gain is EV loss minus reader loss. Use the sample standard error of paired differences.
- Use pooled EV for no history, an explicit refusal, no local match or fewer than 150 validation cases. With enough cases, exclude a bid when both models overstate mean acceptance by more than 10 percentage points. Otherwise require mean gain strictly above twice its standard error and absolute mean reader biases no greater than 10 points for deals and 5 for exits. Fall back to EV on failure. Repeat for each bid and lookahead node. Keep purchase available. This does not certify individual bids. Thresholds are policy choices and the two-error margin is a screening heuristic across many cells.
- Compare EV, reader, RC2, switch (gate without exclusion) and adaptive (full gate). Identical buyer constraints, horizon, $75 exit charge for ranking, and seller random draws by local round. No access to hidden types. Retain RC2 as the operational default.

## Independent evaluation

Use the paired [order protocol](READING_PROTOCOL.md) with seeds 5601–5616 and 5701–5716, each 64 orders of 100 units in each of standard, clearance, hold, midpoint, rounded and short. Never combine markets as independent samples. Primary outcome is baseline minus adaptive final cost in USD including failed negotiations. Require the lower end of two-sided 95% paired t intervals over 16 seed means above zero versus both EV and RC2 in every market and both panels to claim stable superiority. Reader and switch comparisons, worst 5% paired added cost, exits, cover, late deliveries, exit-adjusted savings and warm local ranking time are descriptive. Count only executed bids for adoption. A future branch can change the opening even when its own forecast uses EV. Slot-based simulations exclude network and human delays.

Independent diagnostic on seeds 5801–5816 with 500 single sellers per seed and tactic. Offer 800 on 1000 then nearest legal price to 90% of the reply. For those reaching the second bid, compare paired errors by gate choice, including rejected bids. Use this probe to diagnose transfer, never to refit the gate.

## Interpretation and references

The question follows [Baarslag et al. on opponent modelling](https://doi.org/10.1007/s10458-015-9309-1). The decision to withhold a forecast draws on [selective prediction](https://arxiv.org/abs/1705.08500). The fixed-price diagnostic addresses [uncertainty under distribution shift](https://arxiv.org/abs/1906.02530). The specific cutoffs and simulator are TradeFlow design choices. A pooled fallback can still be wrong in a particular market.

For each reply D is EV Brier loss minus reader loss. The screening margin is twice the sample standard deviation of D divided by the square root of the number of paired observations. Each cell stores n, sum of reader losses, sum of EV losses, sum of squared differences, observed deals, observed exits, sum of predicted reader deals, sum of predicted reader exits and sum of predicted EV deals. This checks average bias, which can hide errors in opposite directions. It does not score the size of counteroffers.

## Reproduction

[Results and examples](CONFIDENCE.md) · [Raw paired outcomes](../results/confidence.csv.gz) · [Estimates](../results/confidence.json)

Run from the repository root with Python 3.12 on Linux. The optional first command rebuilds the validation table. The study and audit use three local workers. Only switch and adaptive record trust counts in the CSV. Other arms use zero placeholders. The audit replays adaptive decisions after scoring and compares the 51 largest cost overruns against EV in each 1,024-order group.

~~~sh
python -m research.validate_confidence
python -m research.confidence_study
python -m research.confidence_probe > results/confidence_probe.json
python -m research.confidence_audit > results/confidence_audit.json
python -m research.confidence_demo
python -m research.reading_demo --play adaptive
~~~
