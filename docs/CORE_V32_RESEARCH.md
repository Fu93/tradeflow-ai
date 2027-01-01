# Research and evaluation plan for Core v3.2

## Decision to test

V3.1 negotiates with a single seller. The backup schedule is known and does not respond. In the [last test](../results/core_v31_holdout.json), the buyer reduced supplier walks but switched to the backup more often. The inventory subgroup lost to the fixed ladder. A useful next experiment should let the buyer improve another quote and measure whether competing offers compensate for lost suppliers. The old [auction self-play fixture](../src/sim/self_play.py) contains scripted opponents. It never trains a seller against a changing buyer.

## Findings behind the design

1. [Nguyen and Jennings, Coordinating Multiple Concurrent Negotiations](https://jmvidal.cse.sc.edu/library/nguyen04a.pdf) treat the outcomes of the other negotiations as part of the decision. [SCML OneShot rules](https://anac.cs.brown.edu/files/scml/y2025/scml2025oneshot.pdf) make negotiated quantities and penalties consequential. Our simplification is one indivisible order, simultaneous standing quotes, and one outstanding binding bid at a time. Every call consumes one shared time slot. Two sellers cannot both win.
2. [Albrecht and Ramamoorthy, AAMAS 2013](https://rad.inf.ed.ac.uk/data/publications/2013/aamas13_salbrecht.pdf) use a distribution over policy types to reason about responses. We estimate observable concession likelihoods from labelled simulator training cases. At evaluation only public counters update the buyer's beliefs. The labels are synthetic behaviours and may be wrong or incomplete. Evaluate both classification against a prior and the economic effect of turning updating off.
3. [Baarslag et al., ECAI 2014](https://homepages.cwi.nl/~baarslag/pub/The_significance_of_bidding_accepting_and_opponent_modeling_in_automated_negotiation.pdf) found that bid selection and acceptance mattered more than the opponent model in their experiments. Compare the same action menu with one-step and multi-step planning, and with and without belief updates. Keep the previous adaptive buyer as a separate control.
4. [Backus et al., Sequential Bargaining in the Field](https://www.nber.org/papers/w24306) document frequent midpoint offers on eBay. Hold out a seller who counters near the midpoint. This test borrows a behavioural pattern. No eBay acceptance or walk rate is assumed for factory purchases.
5. [Lanctot et al., NeurIPS 2017](https://proceedings.neurips.cc/paper_files/paper/2017/hash/3323fe11e9595c09af38fe67567a9394-Abstract.html) describe overfitting to training partners and responses to a policy population. Use two-sided fictitious play over finite buyer and seller policies, train and evaluate on separate market draws, and keep every cross-play score. A seller only earns margin on winning the order. This is a restricted general-sum experiment. No claim of a poker equilibrium, unrestricted best response or convergence follows.

## Pre-evaluation choices

- Reuse the split of 100,000 synthetic sellers (3101) and the 7.5% walk penalty from v3.1. Labelled training is an extra assumption. No holdout behaviour informs fitting.
- Market has three competing suppliers, three decision slots, and guaranteed emergency cover. Expiry is public. One counterparty can change per slot. All buyers face the same cost ceiling, initial offers, random draws and deadlines per case. Only one purchase is scored. No messages leave the simulator.
- Choose the strongest fixed percentage ladder from all 84 nondecreasing schedules on seed 3201. Evaluate on seed 3202. Use seed 3203 for stress markets with shared seller behaviour, shortened validity and an unfamiliar midpoint response. Keep 3204 and 3205 for training and testing buyer versus seller populations. Use 3206 for a separate type recognition probe on randomized bids.
- Primary metrics are total paid per item and the probability of at least one seller walk. Also report emergency cover, total walks and per-episode paired differences with uncertainty. A cost win alone cannot establish simultaneous improvement. Separately compare cash plus the explicit preference for avoiding walks. Include losses. New market scores cannot be compared directly to single-seller results. These tests do not measure real procurement savings.

## Follow-up after the first evaluation

On seed 3202, joint planning saved cash but increased the chance of at least one walk. On the midpoint stress test, type updates hurt relative to keeping a flat prior. Keep these reports. Before running fresh cases, define a second policy that ignores the type evidence of a concession within two percentage points of half the gap, while retaining its price. Compare it at the original planning penalty and at twice that penalty. Score all policies at the original penalty. Use new standard cases (3207), new midpoint cases (3208) and a perturbed midpoint counter up to two cents in either direction (3209). The latter checks sensitivity to rounding. This is a targeted follow-up, not a general solution to unknown sellers.

## Direct language model pilot

Do not reuse single-seller actions in a different market. Run the first 40 standard markets of a new seed (3210) with the same local Qwen2.5 7B model as v3.1. Give it public quotes, prior bids, expiry, the same legal menu and the common 75-cent exit objective. Restrict output to a legal supplier and price with no planning helper, retries or fallback. Compare cash, exit events and the common score against the fixed ladder and both joint buyers. Treat this small prompt-specific comparison as exploratory.
