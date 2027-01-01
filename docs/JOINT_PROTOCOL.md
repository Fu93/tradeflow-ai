# Reading a market and a returning supplier together

Plan set before running the new streams. The [previous study](DRIFT.md) redrew seller behaviour in its mixed test. A, B and C were quote slots. Testing individual memory requires persistent identities and a control that breaks their predictive value.

## Policy

Use only the response to the actual first bid in a completed order for cross-order learning. Remap stable buyer-provided identifiers to current slots before scoring. Keep 24 orders. Direct purchases, plain refusals and unsupported observations age out older entries without supplying evidence. Use the first counter in the current supplier thread to update its local assessment for later bids. Evaluate the same rule on hypothetical nodes without writing them into memory.

Model switching follows a finite-state Bayesian filter with a reset probability, related to [Bayesian online changepoint detection](https://arxiv.org/abs/0710.3742). It does not estimate a full run-length posterior. The choice to partially pool evidence is motivated by [multilevel modelling](https://doi.org/10.1198/004017005000000661). The numerical cutoffs are design choices. All responses are synthetic.

- Start with 60% on ordinary and 10% each on firm, clearance, near-midpoint and patient. Before each observation mix the previous weights with the starting weights by 6% for the market and 2.5% per order for a supplier. Multiply by observed reply likelihoods, floored at the highest likelihood divided by 30, and normalize. Without a response apply only the reset. A new supplier has the starting local distribution.
- Likelihoods use seed 6400, 60,000 paths per profile and contract. Group by requested discount and delivery. Distinguish acceptance, withdrawal, midpoint, no concession, and eight concession sizes scaled to initial ask. Add one count per bin. Use the existing seed 5900 specialist pricing tables, adding the full patient table from the same training process. RC2 prices ordinary or uncertain cases.
- Give local evidence fraction n/(n+3) and the rest to the population. These sources overlap, so average their weights without multiplying them as independent signals. Cap local weight at 25% if one population weight reaches 90%. Require four usable completed orders and a winning weight of at least 65% for a specialist. These are model weights, not calibrated confidence or known seller identities.

## New paired streams

Two panels of 16 independent streams each, seeds 6501–6516 and 6601–6616. Each stream has 128 three-vendor orders of 100 units. Reuse the same orders separately across conditions and all arms. The market is ordinary for 24 orders, under test for 40 plus 40, then ordinary for 24. Evaluate firm→clearance, clearance→firm, rounded→firm, stable mixed firm/patient, one returning supplier changing from firm to clearance with two unchanged rivals, IID firm/patient, rapid four-order alternation, and unchanged ordinary. Randomly assign stable IDs to seats each order, independently of price, terms and draws. In mixed streams identities keep tactics across stress orders. In IID redraw them independently. Do not give the planner tactic labels, switch dates or future orders.

Compare RC2, pooled EV, previous guarded 24-order market rule, fast population only, fast with current-order reading but no linked identities, and full joint policy. Same two-step ranking, buyer limits, simulator and $75 exit charge for ranking. Identical pricing rules on the same order may reuse a deterministic settlement. Every learning arm updates only from its own chosen path.

Primary endpoint is whole-stream mean realized cost per order including all transitions, freight, financing, delay and emergency cover, excluding the ranking penalty. Positive savings favour joint. Use paired 95% t intervals across 16 stream means per panel. Stable superiority requires positive lower bounds vs both RC2 and EV in both panels for all five structured changes. Report controls separately. Require both unchanged panels below 5% non-RC2 supplier selections before recommending deployment. Secondary comparisons are exploratory, including linked vs unlinked, first eight orders after reversal, exits and failure to find a supplier. For the three common reversals measure delay until the first of three consecutive correct classifications after the reversal. Assign misses 40 orders. Include every stream and report pre-reversal alignment, missed switches and the actual majority supplier selection separately from the market signal. Do not pool dependent orders as independent trials.

## Follow-up after the first panels

The market filter reacted faster in all six reversal comparisons, but the majority of supplier routes sometimes lagged the old detector. In the first firm→clearance panel they needed 27.1 orders versus 24.3 for the old rule. Keep all initial outputs. Add one corroboration rule. If a specialist clears the market threshold and at least two different current suppliers have each given evidence favouring it over ordinary by a factor of 1.25 or more in the last 12 completed orders, use that specialist directly. For any supplier with a contrary first response in the last six orders or in this thread (another likelihood is at least five times as high), keep the local blend without the dominant-market cap. No future or projected reply affects another seller.

Replicate the same eight conditions and cost criteria on fresh panels 6701–6716 and 6801–6816, adding the first joint policy as a seventh arm. Additional speed target is lower mean capped majority delay vs the old rule in every reversal comparison. Report uncertainty, including ties or losses. Also measure the original joint policy in those same streams. Apply the unchanged-market check again. No policy gets the schedule or latent labels.

## Reproduction and interpretation

Use Python 3.12 on Linux from the repository root. The optional training command rebuilds the pinned likelihood and patient pricing artifact. The check replays the full policy on the first stream of each panel independently of the other policies. Its timing includes rebuilding the two filters once per order and ranking each decision with warm tables. It excludes supplier waits, network calls, database reads and rendering.

~~~sh
python -m research.train_joint
python -m research.joint_study
python -m research.joint_study --follow
python -m research.joint_check > results/joint_check.json
python -m research.joint_demo
python -m pytest -q tests/test_joint.py
~~~

| CSV name | Information available |
|---|---|
| rc2 | Incumbent, with same-order concession signals and terminal bidding |
| ev | Average response rates by bid gap, turn and delivery, same lookahead |
| old | Previous guarded market policy with a 24-order window |
| fast | New market filter without individual judgments |
| unlinked | New filter plus current-thread reaction, no stable links |
| first | Initial joint rule evaluated again on the same follow-up orders |
| joint | Initial rule in the first study, corroborated rule in the follow-up |

A, B and C in the CSV are pre-bid pricing models, including indicative reads for all three simulated seats. The majority metric requires two to agree. It measures which pricing models were ready to use before bidding. It does not say which offers were sent. The selected seller's reply may change the route on the next turn. The delay clock starts at order 65, measured from zero, with a penalty of 40 for failure to achieve three consecutive correct decisions. All streams count, including those not on the old profile at order 64. A lower delay can coincide with false switches, so also compare stationary conditions and realized cost. Pairing is by entire stream. Secondary comparisons are not adjusted for multiplicity.

Only the simulator sees the persistent tactics. The observation generator reuses hidden structural assumptions from the pricing simulator. New seeds provide independent orders, not external validation. Static label-to-tactic mappings in the mixed and single-change conditions are synthetic. Unknown identities are never linked by matching low prices, slot names or other heuristics.

[First results](../results/joint.json) · [Follow-up results](../results/joint_follow.json) · [Repricing check](../results/joint_check.json) · [Traditional Chinese explanation](JOINT.md)
