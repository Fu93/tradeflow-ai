# Can an agent detect a changing market from completed orders?

Fixed before scoring. [Earlier blocks](CORE_V33.md) reacted slowly. [Within-order validation](CONFIDENCE.md) still trusted poor forecasts against firm sellers. Here a rolling window compares the likelihood of actual opening replies under competing population models. This is a bounded, finite-memory variant of sequential likelihood monitoring. It has no guaranteed false-alarm rate. Its design draws on [Page's continuous inspection schemes](https://doi.org/10.1093/biomet/41.1-2.100) and [Gama et al. on concept drift](https://doi.org/10.1145/2523813). The specific rule and cutoffs are experimental choices.

## Rules

- Seed 5900. Train ordinary, hold, clearance and rounded-midpoint reference profiles on the same 60,000 synthetic paths per profile, replayed for price and delivery. Reuse the reader’s random exploration, public feature hierarchy, minimum 60 observations and shrinkage. Group opening replies into deal, walk and five counter sizes. Count within three percentage points of half the gap as a split, in addition to ordinary rounding. Only the opening distribution is needed from the ordinary profile.
- Start with RC2. For each of the last 24 **completed** comparable orders, count only the confirmed response to the opening bid. A purchase, plain refusal, missing or unsupported observation consumes one window slot without contributing evidence. No unsent bids, hidden seller types or speculative branches enter the detector. For each alternative sum the natural log of the event probability divided by its ordinary probability conditional on the same discount bucket and contract. Add one count per outcome and clip each contribution to [−2, 2].
- Use the leading specialist only with at least eight observations, a score strictly above four, and a lead of at least two over the runner-up. Otherwise use RC2. Freeze that selection for this order. The selected model still reprices every turn from public history. A fresh stream starts with no evidence.
- Four policies with identical authorization, two-step planning and $75 exit charge for ranking. Compare the stream policy against RC2 (also the no-switch ablation), pooled EV and the previous adaptive reader. Reuse paired supplier draws by local turn. Score realized order cost including funding, delay and backup, excluding the ranking charge. No external execution.

## Prospective evaluation

Independent panels 6001–6016 and 6101–6116. A seed defines a stream of 128 three-seller orders of 100 units. First 32 ordinary, next 64 under stress, final 32 ordinary. Six separate streams per seed with shared underlying orders. Three sustained conditions are hold, clearance and rounded. Controls are unchanged standard, unseen patient sellers and rapid alternation between hold and clearance every four orders. Never tell the agent the schedule or scenario. No warm history from another stream.

Primary contrast is mean baseline minus stream cost per order across the **whole stream**, with paired 95% t intervals over 16 independent stream means per panel. Require positive lower bounds against RC2 and EV on all three sustained changes in both panels for stable superiority. Also require at most 5% non-RC2 selections on the unchanged control in each panel. Keep onset and recovery losses, misses and false alarms. All other results are descriptive, including phase costs, exits, cover, late orders, prior adaptive, rapid shifts, unseen tactics and first sustained detection (first of three consecutive correct selections, delay measured in orders since change, misses separate). For recovery count only streams ending stress on a specialist. No pooling dependent orders as independent evidence.

## Follow-up after observing confusion with patient sellers

The first patient panel triggered the hold model on 221 of 1,024 stress orders and lost $3.33 per order over the full stream versus RC2. Freeze the original rule and results. Fit only a competing **explanation** from seed 5900 for patient opening replies, using the same bids, seller paths and smoothing. Never deploy a patient price table. When the old rule would select hold, require its score to lead the patient explanation by at least two units as well. Otherwise revert to RC2. No other choice changes directly.

Use fresh panels 6201–6216 and 6301–6316 with the same schedule and chronological rules. Compare guarded versus original stream, RC2 and EV on patient, hold and a new mixed condition where the stress sellers independently follow patient or hold with equal probability. Primary follow-up check is fewer false hold activations and positive lower bounds for whole-stream savings versus the original rule on patient in both panels. Also report lost hold coverage and harm on the other streams. Patient is now a known alternative. This follow-up cannot establish robustness to arbitrary unseen behaviour.

Also replay the remaining sustained markets, unchanged control and rapid alternation on the follow-up seeds as secondary safety checks of the guarded rule. Retain the original rule and EV and RC2 baselines. Identical policy selections on an identical order can share a deterministic outcome, with separate observation windows. No additional threshold search.

## Reading the results

In the original study, five of six comparisons with RC2 and all six with pooled EV cleared the lower-bound requirement across the three sustained changes. The second hold panel fell just short against RC2, with an interval of [−0.0094, 3.8893] USD. The unchanged market had 1 and 15 switches away from RC2 per 2,048 orders. Overall superiority was not established.

In the follow-up, on the same patient orders the number of incorrect hold selections fell from 171 to 9 and from 230 to 14 per 1,024 stress orders. The guarded version saved $2.79 [0.15, 5.43] and $3.57 [1.16, 5.98] per order over the unguarded version across full streams. The extra check passed its narrow test. On mixed suppliers it still lost $1.44 and $1.65 per order against RC2. On the three sustained changes, six of six intervals favored the guarded version over RC2 and three of six favored it over EV. This comparison is exploratory following the design change.

The simulator shares structural assumptions with the training data. Changing seeds protects against reusing orders but does not establish real-world validity. Selecting the right simulated table is easier when all sellers change together. Use one in-memory session per comparable buying segment. A buyer must define which orders belong together. The system does not infer segment membership or send bids.

## Reproduce

Run from the repository root with Python 3.12 on Linux. The two training commands are optional. Artifacts are pinned by digest. Scores compare market profiles using the first response only. The ordinary reference likelihood is trained on the same trajectories as the specialists. Actual fallback pricing always uses the incumbent RC2 tables. Output records are sorted by panel, condition, seed and order. Identical policies may share deterministic paths within an order. Each arm still advances only its own history.

~~~sh
python -m research.train_drift
python -m research.train_patience
python -m research.drift_study
python -m research.drift_study --follow
python -m research.drift_study --controls
python -m research.drift_demo
python -m pytest -q tests/test_drift.py
~~~

[Study](../results/drift.json) · [Follow-up](../results/drift_follow.json) · [Secondary controls](../results/drift_controls.json) · [Traditional Chinese report](DRIFT.md)
