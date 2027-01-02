# Dynamic downside pricing experiment

## Frozen before evaluating the new orders

The question is whether replacing a flat withdrawal penalty with a buyer preference for limiting excess cost improves procurement. No new table fitting. The published acceptance model, price grid, contract eligibility and two-step rolling horizon remain fixed. Smoke checks used 10471 and 10472. Comparison streams start at 11501 and 11601.

For each real decision let B be the cheapest executable purchase now, including backup. In every projected terminal branch with cost C compute L = max(C − B, 0). Carry the same B through the full two-step projection. Compare proposals by E[C] + 0.25 E[L]. Use the existing public quote transitions with separate outcomes for withdrawal, counter, refusal and price retention. Reset B after each real response. The extra 25% is an illustrative preference, not an invoice item, a fitted probability or a claim about corporate risk tolerance. No additional exit fee in this arm. Existing desk and maximum loss limits still apply where configured. No such additional caps are imposed on the benchmark arms.

## Matched controls

- RC2 with the existing 75 US cents per required unit per voluntary exit. Orders have 100 units, so this is $75 per exit.
- Pure pooled expected procurement cost, with no history or exit fee.
- The same acceptance model with the $75 fee.
- The same acceptance model with no fee. This isolates the effect of pricing downside from the effect of changing the forecast.

No one receives another policy's history. Use each policy's own eligible opening responses over the previous 24 closed orders, including empty observations for aging. The target buyer never receives simulator types, future responses, floors or seed IDs.

## Design and decision rule

Use two independent 16-stream panels (11501–11516, 11601–11616) of 128 orders, each crossed with the five published markets (sell, tighten, split, mixed and single). This gives 4,096 base orders and 20,480 matched scenarios. Compare the same seller and timing draws across policies. Shuffle four timing settings within every four orders. Replies are immediate with confirmed or unknown retention, take 600 seconds with confirmed retention, or mix 0 and 600 seconds (60/40) with confirmed retention. Each quote's remaining lifetime is its original through-slot times 300 seconds. Expiry is exclusive. Substitute a plain refusal for 20% of otherwise ordinary counters. A confirmed refusal preserves only an unexpired, held quote. Explicit withdrawal always removes the supplier. A successful binding bid concludes immediately. The experiment does not model late acceptances. Emergency cover is $1,100 or $1,200 per order, drawn independently of timing. Keep orders with no bids. Each strategy gets the same public assumptions and the same per-order timing seed, including across market variants.

The primary endpoint is actual procurement cost (invoice, financing, delay or replacement), without ranking premiums. Within each panel average paired savings by seed first and calculate two-sided 95% paired t intervals (15 degrees of freedom). A stable win requires positive lower bounds against both RC2 and pure EV in every market and panel, all 20 checks. Also show the two same-forecast comparisons and the aggregate by timing setting and replacement price. These are secondary results. Do not use them to change the primary decision rule.

For each arm report frequency of paying more than the original immediate purchase, mean positive excess across all orders, and mean loss in the worst 5% including zeros, with fractional boundary weight if necessary. Also count late deliveries, withdrawals, emergency purchases, refusals, retention and expirations. Compare the dynamic strategy's realized positive excess to the same forecast with no risk fee using the same seed-paired intervals. Do not treat a fall in risk as evidence of lower actual cost. No promotion based on simulator results.
