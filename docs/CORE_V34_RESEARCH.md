# Core v3.4 research design

## Question

Can a buyer reduce economic cost per required unit by negotiating package terms, given the same three expiring quotes and a binding single award? The incumbent already values fixed terms in every decision. The earlier legacy logrolling module proposes clauses with assumed discounts. Neither provides causal evidence of realised gains from new terms. The v3.3 public eBay extract has price histories but lacks linked term changes, supplier cost sheets and receipts. This study uses paired simulations and makes no claim of measured factory savings.

## Evidence informing the experiment

- [Faratin, Sierra and Jennings (2002)](https://www.sciencedirect.com/science/article/pii/S0004370202002904) explore multi-issue offers when the other party's preferences are uncertain. This motivates comparing different bundles at each supplier. Our small authorized menu can be enumerated. We use response frequencies rather than their fuzzy-similarity heuristic.
- [Monahan (1984)](https://courses.ie.bilkent.edu.tr/ie460/wp-content/uploads/sites/12/2019/02/Monahan-1984-MS.pdf) models lot size and supplier discount incentives. A larger lot changes both parties' economics. Charge the buyer for every extra piece, with no assumed resale. A five-unit increase from 100 needs more than 4.76% unit savings just to lower the goods bill.
- [Klapper, Laeven and Rajan, Trade Credit Contracts](https://www.nber.org/papers/w17146) document heterogeneity in credit terms and early-payment discounts. A supplier may value accelerated settlement very differently from the buyer. Charge the buyer for losing credit, including the portion after delivery. Test higher capital cost.
- [Easton and Moodie (1999)](https://www.sciencedirect.com/science/article/pii/S0377221798001015) study contingent orders, production capacity and lead time. Value delivery slack only when the seller responds. Keep a hard latest date and a separate charge after the target. Report delivery exposure separately, since the charge is an assumption.

These sources motivate mechanisms. None supplies the simulator's exchange rates.

## Choices fixed before running the comparisons

- Keep the v3.3 order distribution, feasibility checks, bid grid, three global slots, common emergency cover and 75-cent planning cost per seller walk. A buyer can propose five additional units, move full payment 14 days earlier, allow seven additional days for delivery, or combine these changes. Never change freight or bypass the mandate. Only one binding proposal can be active. On first contact with each supplier, select the terms. Any counter is a new executable quote on the proposed bundle. Further price negotiation with that seller retains those terms. A counter never extends expiry or changes another seller's package.
- Train public response tables for each exchange on separate synthetic sellers (3401). Hidden supplier benefits differ across suppliers. The buyer has no access to floors, benefit coefficients or future draws. Keep the established v3.3 model for unchanged offers. Compare the identical two-step buyer with swaps disabled, all enabled, and each individual term enabled alone. Verify no-swap parity against v3.3.
- Use paired markets (3402) for the primary test and a separate ablation split (3403). Preserve the same supplier draws by contact index. Stress the normal model with zero supplier benefit, half benefit, costly buyer finance and delay, and restricted flexibility (3404). Do not refit on test data. Separate the evaluation of alternate assumptions from the primary result.
- Primary endpoint is economic savings per required unit (cash plus funding and delay). Secondary measures include full-order cash, goods price, excess units, prepayments, beyond-target delivery, supplier walks, cover and wins/ties/losses. Include every market. Use paired differences with two-sided 95% intervals. A unit-price win or a higher acceptance rate alone does not count. The no-benefit case measures the cost of believing an exchange helps when it does not.

## Follow-up after the first test

The primary test lowered cash and total economic cost, but raised delivery after the target by 15.10 percentage points and prepayment by 17.57 points. In the separate ablation, volume was never chosen and payment alone was inconclusive. Before running new cases, define a slack-only policy. It permits only delivery extensions still within the target date. Keep all original eligible quotes, including those already beyond target. Compare the baseline, slack-only, delivery-only and all terms on 2,000 new markets (3405). Test slack-only against the baseline with no and half supplier benefits on the first 1,000 markets of seed 3406. Compare full exchange directly to delivery alone. Do not select cases based on an accepted swap.

## Out-of-model check

The main environment draws the value of each concession independently of the current terms. This can overstate the value of extending a relaxed schedule. On 2,000 fresh cases (3407) replace that assumption with a supplier cost calculation, without retraining the buyer. Spread the fixed setup portion of the floor over five more units. Apply 14 days of seller financing to the floor and remove only actually avoided days of expediting. Simulate a fixed setup share of 5–25%, seller annual financing at 6–24%, normal production in 14–28 days and an expedite premium of 0–5 cents per unit per rushed day. These are sensitivity assumptions, not estimates. Compare all terms, slack-only and price-only. Keep every outcome even if the ranking reverses.
