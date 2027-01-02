# How TradeFlow makes a buying decision

[繁體中文](docs/ARCHITECTURE.zh-TW.md) · [Buyer example](README.md) · [Inspect the sample record](results/core_v38_demo.json)

**Each confirmed reply creates a new decision.** The short recommendation and its full explanation use the same ranking. A reviewer can independently reproduce the calculation from the recorded inputs.

## Follow an order

In the [pilot example](data/eval/core_v38_demo.json), you need 100 units by day 18 with a $1,250 budget. Buying from B today costs $990.00. Would you try $8.50 per unit with C?

| What the buyer sees | How the number was obtained |
|---|---|
| $851.96 if C accepts | $850 for goods plus $1.96 for paying seven days before delivery |
| 43.5% estimated acceptance | 34,764 acceptances in 80,000 comparable simulated responses |
| $930.01 expected spend | Weight acceptance, counters and fallback purchases by their probabilities |
| $939.26 ranking score | Add the buyer's charge for the risk of losing a supplier. The engine rounds after summing. |
| Bid with C, subject to review | The score is below the $990.00 immediate purchase. Confirm early payment and quote validity first. |

The $59.99 difference in expected spend is a forecast. The actual saving becomes measurable after the buyer records the outcome. The [interactive lab](docs/demo/negotiation.html) uses a different example with a 21-day target.

```mermaid
flowchart TD
    B["Buyer specifies volume, budget, deadlines and permitted trades"] --> I["Validate confirmed quotes, fees and expiry times"]
    I --> C["List affordable purchases, bids and fallback options"]
    S["Offline simulation of supplier responses"] --> T["Frozen response tables"]
    T --> P["Estimate probabilities for each bid"]
    C --> P
    P --> D["Decision tree for acceptance, counter, refusal and exit"]
    D --> E["Expected cost plus the buyer's risk charge"]
    E --> R["One ranking for this turn"]
    R --> Q["Quick recommendation"]
    R --> A["Cost breakdown and decision record"]
    A -.-> V["Recompute from public inputs"]
    Q --> H{"Buyer decides"}
    A --> H
    H -->|Bid| F["Record the actual bid, reply and elapsed time"]
    F -->|Still negotiating| C
    H -->|Buy or stop| O["Record the outcome separately"]
    F -->|Deal| O
```

A counter consumes a turn even when the supplier replies immediately. After a refusal, the old price remains available only with a confirmed hold and time left. An exit removes that supplier. A changed mandate, supplier list or validity agreement requires a fresh snapshot. The recommendation itself can expire **before** a quote if waiting would change the available alternatives.

## Where the system boundaries are

| Area | Owns | Boundary |
|---|---|---|
| [Purchasing desk v2](src/desk/) | Message intake, confirmation, live state, approval and dispatch checks | Its own [offer calculation](src/engine/decision.py) and [send gate](src/desk/verify.py) remain separate from Core v3. |
| [Core v3 pilot](src/pilot/) | Single reviews and the in-memory negotiation loop | Reads confirmed desk snapshots in SQLite read-only mode. The CLI saves reviews and outcomes in a separate [journal](src/pilot/journal.py). A recommendation grants no authority to send or buy. |
| [Core v3 engine](src/engine/policy.py) | Allowed actions, forecasts, ranking and branch costs | Consumes public terms, permitted history and [model files](models/). The planner cannot see a simulated supplier's private limits. |
| [Offline lab](research/lab.py) and [studies](research/) | Hidden seller behavior, scenario design and evaluation | The simulator resolves actions. The lab runs the RC2 planner before observing the response and exports precomputed branches for the browser. |
| [Legacy v1](src/legacy/) | Earlier solvers and compatibility imports | Existing callers keep their import paths. The [web app](src/app/main.py) hosts desk and legacy routes. |

## Follow the code

1. **Check the buyer's authority.** [Snapshot reader](src/pilot/confirmed.py) → [quote reconciliation](src/pilot/mandate.py) → [timing and authorization](src/pilot/intake.py). [Position construction](src/engine/position.py) restores the same contract catalog for live review and replay.
2. **Rank one turn.** [One-off review](src/pilot/review.py), [QuoteLoop](src/pilot/loop.py) and the lab use [TurnPlanner](src/engine/policy.py). It selects the forecast source and produces a `RankedTurn`. The [search](src/engine/exchange.py) compares legal actions and looks ahead one further buyer decision. The [clock](src/engine/timing.py) tracks elapsed seconds separately from the turn count.
3. **Show the evidence.** [Report views](src/pilot/report.py) use that ranking. The [trace](src/engine/trace.py) reconstructs hypothetical continuations, checks branch totals and records excluded bids. [Replay](src/pilot/verify.py) starts a fresh calculation from the public record. It checks the math. Source authenticity and real-world calibration need separate evidence.
4. **Take the next step.** The caller supplies the authorized bid and confirmed reply to `receive()`. An active order gets a new ranking. Optional sessions update their bounded history only after a closed order is finalized with `finish()`. A buyer must keep unrelated markets in separate sessions.

### What the poker analogy changes

The agent can observe concessions but cannot see a supplier's minimum price. Each [strategy](src/engine/policy.py) specifies which observations it can use. The default is **RC2**. The other modes are opt-in comparisons.

| Mode | Evidence used | Entry point |
|---|---|---|
| `rc2` | Baseline response tables with a specialized closing forecast | Single review or loop |
| `ev` / `reader` | Compare broad response rates with rates conditioned on concessions | Single review or loop |
| `adaptive` | Check whether the concession forecast has supporting validation data | Single review or loop |
| `stream` | Recent responses in one comparable market | `MarketSession` |
| `joint` | Market response patterns and a returning supplier's own history | `SupplierSession` |
| `trust` | Whether past forecasts for that supplier held up | `TrustSession` |
| `payoff` | Cost of following a read or staying conservative across possible supplier profiles | `PayoffSession` |
| `calibrated` | Historical gains and losses from following a read | `CalibratedSession` |
| `acceptance` | Observed deals after similar bids, with separate estimates for repeats and raises | Single review or `AcceptanceSession` |
| `dynamic` | A calibrated forecast plus the risk of paying more than buying now | Single review or `DynamicSession` |

The optional [buyer preference](src/engine/appetite.py) for `dynamic` uses a confirmed order's importance and reference loss, delivery slack, and affordable suppliers still available after a wait. The [planner](src/engine/downside.py) holds one weight and one immediate purchase cost through the two-bid projection. A confirmed reply triggers a fresh assessment. The [record](src/engine/trace.py) saves the buyer's inputs so [replay](src/pilot/verify.py) can recompute the weight. An optional per-bid fallback limit is checked separately. [See the calculation and paired results](docs/APPETITE.md).

Sessions use up to 24 recent closed orders. They retain only the eligible opening response, with an empty observation for ineligible orders. Supplier-aware sessions require stable buyer-managed aliases. The [pilot's historical estimate](src/pilot/evidence.py) is a separate comparison and cannot change a bid.

## Check an implementation change

Run from the repository root with Python 3.12. The first four commands use the standard library.

```sh
python -S scripts/check_architecture.py
python -S -m src.pilot demo > decision.json
python -S -m src.pilot.verify decision.json
python -S -m research.lab --check
python -m pytest -q tests/test_architecture.py tests/test_turn_contract.py
```

[CI](.github/workflows/ci.yml) checks static imports across `src/`, including relative and function-local imports, and detects cycles reachable from the decision paths. The [boundary tests](tests/test_architecture.py) also start a fresh interpreter. The [turn tests](tests/test_turn_contract.py) cover both views and replay for every registered strategy. For a strategy change, add a registry entry, a replay case and a comparison against the unchanged baseline before considering a new default.

<details>
<summary>Module reference for maintainers</summary>

## Legacy import compatibility

The v1 engines live in `src/legacy/`. Ten modules in `src/engine/` preserve existing import paths for external callers. Internal v1 modules import their siblings directly. They also use the shared decision, hazard, reserve, backend and landed-cost modules in `src/engine/`.

## What lives where

| Path | Role |
|---|---|
| `src/legacy/` | v1 negotiation engines (bayesian belief, hazard, coupled solver, multi-supplier auction, logrolling, robustness). |
| `src/app/state.py` | Shared app-layer process state: `session_mgr`, the legacy-engine conditional load, `SafeJSONResponse`, the retired solve cache, `_legacy_route`, the session-id path validator, shared turn helpers. Route modules import this, never `main`. |
| `src/app/routes_meta.py` … `routes_auction.py` | The former `main.py` handlers, verbatim, grouped per surface (meta probes / v1 negotiate+webhook / supervisor commands / sessions+approve / round / analysis / auction). Each exposes `register_x_routes(...)`; `main.py` calls them in the original order and re-exports the historical names, so `from src.app.main import …` keeps working. `tests/test_app_structure.py` proves the route modules cannot import `main` back. |
| `src/engine/<name>.py` (10 files) | Compatibility shims → `src/legacy/` |
| `src/engine/decision.py`, `reserve.py`, `hazard_fit.py` | v2 phase-1 verified decision core |
| `src/desk/` | v2 phase-1 persistent live desk: quote intake (IMAP/Gmail/chat import) → SQLite → belief update → coupled solver; drafts approved by a human; HMAC-SHA256 keyed audit chain (`audit_chain.py`) |
| `src/desk/ingest.py` | Quote intake: parse → provenance → chain event → extractor scheduling, the IMAP/Gmail pollers, and the per-deal lock table. Extracted verbatim from `service.py` (1,782 → 1,102 lines); `service.py` re-exports every moved name. Imports `store`/`mailbox`/`snapshot`; never `service` (one lazy call-site import for Gmail reply drafting, documented in place). |
| `src/desk/verify.py` | The send gate: every predicate a draft must pass before mail leaves. Imports `errors`, `snapshot`, `store`, `record`, `recompute`, `decide`; never `service`. |
| `src/desk/migrations.py` | Numbered schema migrations + `PRAGMA user_version`. The only place DDL lives. |
| `src/desk/errors.py` | `SendRefused`, `DraftStale`. Below everything, so a caller can catch them without the service layer. |
| `src/desk/bus.py` | In-process snapshot fan-out for the event stream. |
| `src/desk/snapshot.py` | `publish()` — recompute + store + fan out. |
| `src/desk/money.py` | The single money-quantisation choke point (`quantise`, `quantise_offer`, `to_minor`). Nothing else rounds a price. |
| `src/engine/numerics.py` | The shared incomplete-beta continued fraction. One implementation, precision passed explicitly. |
| `src/app/security.py` | Authentication gate primitives (API key, webhook token). |
| `src/app/limits.py` | Request-body size limit, enforced before the body is buffered. |
| `src/app/observability.py` | Request id, context variable, access log. |
| `src/app/rate_limit.py` | AMD cost limiter + the write-path sliding window. |
| `src/app/heuristics_view.py` | The documented-constants view. Above both config and engine. |
| `src/app/round/` | Extracted pure stages of the round handler. Currently `circuit_breaker`. |
| `src/web/`, `extension/` | Dashboard and Chrome extension (v1 demo surface) |
| `src/engine/v3.py` | Experimental public state, range updates and multi-round search. No I/O or simulator imports. See [Core v3](docs/CORE_V3.md). |
| `src/engine/adaptive.py` | Public bid observations, response forecasts and risk-adjusted search. Shares the v3 state and legal actions. |
| `src/pilot/` | [Core v3.8 RC2](docs/CORE_V38.md) local, read-only desk adapter, per-case SQLite journal, outcome scoring and offline HTML. No simulator, live messaging or purchase integration. |
| `src/engine/acceptance.py`, `response_table.py`, `closing.py`, `selective.py` | Same-market calibration kept separate from digest-verified synthetic response tables. Optional volume questions run only in research. |
| `src/engine/reputation.py` | [Core v3.7](docs/CORE_V37.md) offline supplier histories, price reconciliation and selection among the v3.4–3.6 policies. |
| `src/engine/inquiry.py`, `inquiry_monitor.py` | [Core v3.6](docs/CORE_V36.md) offline comparison costs, conditional opening bids and an optional per-channel pause. |
| `src/engine/intel.py` | [Core v3.5](docs/CORE_V35.md) public comparison histories, Bayesian preferences and scoped response forecasts. Offline only. |
| `src/engine/exchange.py` | [Core v3.4](docs/CORE_V34.md) authorized contract menu, per-seller package commitments and lookahead. Public inputs only. |
| `src/sim/exchange*.py` | Offline synthetic sellers, response training, multi-term scenario CLI, paired evaluations and replay. |
| `src/engine/packages.py` | Order feasibility and economic cost per required unit. No desk dependencies. |
| `src/sim/shadow_pilot.py`, `response_selection.py`, `field_audit.py`, `drift.py`, `pilot*.py` | [Core v3.3](docs/CORE_V33.md) offline evaluations and optional read-only desk adapter. Separate from the live quote reader in `src/desk/shadow.py`. |
| `src/engine/market.py` | Single-award market, public beliefs and joint planning. No private simulator data or I/O. |
| `src/sim/market*.py`, `league.py` | Offline multi-supplier world, model pilot, reports and population experiments. See [Core v3.2](docs/CORE_V32.md). |
| `src/sim/adaptive*.py`, `observed.py` | Offline synthetic experiments and an isolated historical prediction audit. The audit fits and scores separate episodes, without synthetic training rows. |
| `src/sim/arena*.py` | Synthetic sellers, fixed policies, local LLM recording, paired replay and CLI demo. These modules may import the pure v3 engine. |
| `src/sim/` | Labelled simulator (never imported by production decision paths) |

</details>
