# Independent review follow-up

This is a new simulation following inspection of the old development and evaluation data. The archived [calibration protocol](CALIBRATION_PROTOCOL.md) and its results stay unchanged.

**Question.** When moving a bid between suppliers, the existing table groups by the set of explicit style predictions. It treats a fallback to RC2 as missing. Does separating one explicit read from two reduce the final purchase cost?

**One change.** Use the same 18,491 past decisions, with a separate indicator for one unclassified supplier when comparing bids to different suppliers. Pool the two directions of a one-sided read. Leave all other groups, the estimator, thresholds, constraints, response models and exit fee unchanged. The indicator follows the public ranking at the time of the choice. No actual supplier type enters the lookup.

**Fresh comparison.** Run 10101–10116 and 10201–10216, 128 orders per seed, in each of sell, tighten, split, mixed and single. Compare the split policy to the existing calibrated policy, RC2 and pooled EV. All agents use the same transaction terms, common supplier draws and a $75 decision charge per exit for 100 units. Each adaptive agent receives only its own observed history. Re-evaluate at every turn. Use realized purchase cost including cover, freight, funding and delay as the primary metric. Report exits and exit-adjusted costs separately.

**Decision rule.** Pair all orders and variants within a seed. Use the 16 paired seed means for a two-sided 95% t interval per panel. The split needs a positive lower bound on savings versus existing calibration in both pooled panels to claim improvement. The stronger stability test still requires positive lower bounds against both RC2 and EV in each of the five markets in both panels. Report ties and regressions. Keep RC2 as the default. No tuning after inspecting these panels.
