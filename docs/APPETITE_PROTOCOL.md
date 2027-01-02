# Buyer risk appetite study

## Frozen before running the new panels

Does varying the downside weight by order and current alternatives lower economic procurement cost relative to RC2 and pure expected cost? Does this change help relative to the same calibrated planner at a fixed 25%? The smoke sequence is 11921. No panel will be used to select a weight or change the pass rule.

At each observed turn stress the supplier of the cheapest feasible immediate purchase. Wait for that supplier's longest modeled reply, remove that supplier, and find the cheapest surviving purchase including emergency. G is the nonnegative increase in total cost. N counts surviving rival suppliers meeting the delivery target and costing at most the lower of emergency and immediate plus the buyer's reference loss T. The calculation uses locked terms and exclusive expiries. An emergency purchase is never a rival. If emergency is already cheapest, G and the weight are zero.

Use exposure X = G × (2 for critical supply, 1 otherwise). Use buffer Y = T × (1 + N) × (1 if delivery slack is from zero up to but excluding the seven-day concession, 2 otherwise). An already late purchase has no on-time promise to protect. Use X / (X + Y), rounded half up to basis points, or zero at G = 0. These multipliers are declared policy choices. This is a soft preference. Existing hard buyer limits remain separate.

Use this weight to rank by expected cost plus weighted expected positive excess above buying now. Keep weight and benchmark fixed across one two-bid projection. Update both on the next real reply. The stress test describes the entire position. Actual terminal costs and response probabilities are still specific to the proposed bid. Do not stack an exit fee.

## Paired design

Two panels of 16 independent streams starting at seeds 12101 and 12201, each 128 orders long. Cross each stream with sell, tighten, split, mixed and single markets. Keep every order. Use the timing and supplier assumptions from [the previous experiment](DOWNSIDE_PROTOCOL.md), including immediate binding deals, four reply regimes, 20% refusal substitution and on-time emergency cover at $1,100 or $1,200.

Independently shuffle eight buyer profiles in each block of eight orders. Cross ordinary or critical supply with 14 or 28 target days and $50 or $200 reference loss. The target changes both invoice delay cost and authorized concessions for every strategy. Latest delivery is 35 days. Criticality and reference loss only express buyer preferences. No additional hard caps. Every arm sees the same order and seller draws. Maintain separate 24-order histories for each learning arm. Evaluate RC2 ($75 per withdrawal in ranking), pure pooled expected cost, fixed 25% and the contextual buyer. The last two share the forecast method. They never share observations.

## Outcomes

Primary outcome is actual economic cost in dollars including delay and financing and excluding score premiums. Compute savings as control minus contextual cost. Average paired differences within each stream first. Use two-sided 95% t intervals for 16 stream means within each panel. Preserve all five market variants together in pooled comparisons. Stable superiority requires positive lower bounds in all 20 market × panel × primary control comparisons. Separately report the two panel intervals against fixed 25%. Do not promote the policy using simulation alone.

Secondary measures include positive excess over opening immediate cost (zeros retained), worst 5% average excess, orders exceeding the initial reference loss, emergency orders, late counts, days late, late or emergency, withdrawals and bids. Count emergency separately because it is on time by assumption. Use buyer profile, supply count, delivery pressure and timing splits descriptively. Do not treat differences across these groups as causal or use them to redefine the pass rule.
