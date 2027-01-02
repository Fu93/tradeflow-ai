# TradeFlow project status

Core 3.8 RC2 is available for local buyer review. The buyer decides whether to act on a recommendation.

| Component | Use it to |
|---|---|
| [System architecture](ARCHITECTURE.md) · [繁體中文](docs/ARCHITECTURE.zh-TW.md) | Trace one recommendation from buyer constraints to its ranked alternatives and replay. |
| [Negotiation lab](docs/demo/negotiation.html) | Try three offline simulations in English or Traditional Chinese. |
| [Core pilot](docs/CORE_V38.md) | Review confirmed quotes and record decisions in a separate SQLite journal. |
| [Acceptance study](results/core_v38_replication.json) | Compare second-bid forecasts on historical eBay transactions. |
| [FastAPI desk](docs/REFERENCE.md) | Confirm supplier messages and approve drafts using the v2 decision service. |

## Release criteria

The [simulation protocol](docs/CORE_V38_PROTOCOL.md) requires nonnegative mean savings in every stress market. Clearance missed that threshold on both order cost and risk-adjusted cost. [Paid inquiries](results/core_v38_procurement.json) remain disabled because their incremental benefit was inconclusive.

The next evaluation needs prospective procurement data linking each recommendation to the buyer’s decision, final cost and delivery outcome.

[Release checks](results/core_v38_release.json) · [Case study](docs/NEGOTIATION_LAB.md) · [Research history](docs/CORE_HISTORY.md) · [Desk history](docs/archive/DESK_STATUS_2026.md) · [Contributing](CONTRIBUTING.md)
