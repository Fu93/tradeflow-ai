# TradeFlow project status

| Component | Available today | Boundary |
|---|---|---|
| [Negotiation lab](docs/demo/negotiation.html) | Three offline, bilingual simulations generated from the Core 3.8 RC2 policy | Selected illustrations with a limited action menu |
| [Core 3.8 pilot](docs/CORE_V38.md) | Reads confirmed quotes, ranks alternatives and records human actions | No bid submission or autonomous purchase |
| [Historical research](results/core_v38_replication.json) | Temporal evaluation on eBay second bids | No inference of real procurement savings |
| [Purchasing desk](docs/REFERENCE.md) | Separate FastAPI application with quote intake, comparison and human controls | Existing v2 decision path, separate from the v3 experiments |

The [release check](results/core_v38_release.json) failed the clearance cost criteria. Paid questions remain off in the pilot. A prospective comparison on authorized procurement data, including final costs and delivery outcomes, is still needed.

[Case study](docs/NEGOTIATION_LAB.md) · [Research history](docs/CORE_HISTORY.md) · [Historical desk engineering log](docs/archive/DESK_STATUS_2026.md) · [Contributing](CONTRIBUTING.md)
