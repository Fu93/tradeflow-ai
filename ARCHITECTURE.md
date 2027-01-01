# How TradeFlow makes a recommendation

A buyer asks for 100 units by day 21. One supplier can deliver on day 10. Could the buyer give that supplier an extra week to get a lower price?

```mermaid
flowchart TD
    Needs["Buyer sets quantity, budget and delivery target"] --> Compare["Compare the full cost of each offer"]
    Compare --> Trade["Check possible bids and changes to delivery"]
    Trade --> Review["Show the buyer the cost and risk of each choice"]
    Review -->|Buy now| Buy["Buyer approves the purchase separately"]
    Review -->|Keep negotiating| Reply["Supplier replies or a quote expires"]
    Reply --> Compare
```

The buyer can try this flow with [simulated suppliers](docs/demo/negotiation.html). In the [review pilot](docs/CORE_V38.md), TradeFlow reads confirmed quotes and prepares a recommendation. The buyer handles supplier contact and purchasing separately.

## Start with Core v3

The [negotiation lab](docs/NEGOTIATION_LAB.md) and [review pilot](docs/CORE_V38.md) share a constrained policy. Each buyer decision depends on a public position. The simulator keeps seller floors and future replies private.

```mermaid
flowchart LR
    Desk[Confirmed desk snapshot] -->|read only| Pilot[Local review adapter]
    Pilot --> Position[Public quotes and mandates]
    Arena[Simulated market] -->|public data| Position
    Position --> Policy[Contract checks and bid ranking]
    Policy -->|proposal| Arena
    Policy -->|recommendation| Review[Buyer review and local journal]
    Arena -->|resolved branches| Lab[Offline negotiation lab]
```

- The offline lab bundles selected branches computed by [research/lab.py](research/lab.py). The browser selects a route through the tree.
- The [pilot](src/pilot/) opens a SQLite snapshot read-only and records predictions in its own database. The [v2 desk](src/desk/) retains its own approval and delivery flow.
- The [engine](src/engine/exchange.py) evaluates discrete bids with a short look-ahead. [Synthetic response models](src/engine/response_table.py) drive planning. [Historical acceptance estimates](src/engine/acceptance.py) remain a separate reference for evaluation.

### Checking the decision

The [round trace](src/engine/trace.py) uses the public position, the same frozen response tables and the selected policy. It reconstructs each candidate’s continuation through public state transitions before the simulated seller acts. A mismatch in branch weights, expected costs or exit charges blocks the record. The [offline verifier](src/pilot/verify.py) rebuilds the rankings and checks observed transitions using the saved inputs. [Worked example and data boundaries](docs/DECISION_TRACE.md)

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

## Dependency rules

- The desk uses the v2 decision core. Keep the Core v3 planner independent of `src/sim/` so it can also serve the local review pilot.
- Apply v1 behavior changes in `src/legacy/` and preserve the compatibility modules for external callers.
- [CI](.github/workflows/ci.yml) runs the full test suite. The 90% coverage threshold applies to the desk and the specified v2 modules. Separate checks verify Core v3 demo reproducibility, lint and types.
