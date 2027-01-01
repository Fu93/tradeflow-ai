# Core negotiation experiments

[Current lab](NEGOTIATION_LAB.md) · [Home](../README.md)

Each experiment adds a decision or a control to the previous design. Replaying older policies helps separate the effect of new information from the effect of changing a bid rule.

| Version | Research question | Local demo |
|---|---|---|
| [3.0](CORE_V3.md) | Can a range of plausible seller types inform the next bid? | `python -m src.sim.arena_demo` |
| [3.1](CORE_V31.md) | Can public outcomes improve response forecasts? | `python -m src.sim.arena_demo --adaptive` |
| [3.2](CORE_V32.md) | When should a buyer switch suppliers before quotes expire? | `python -m src.sim.market_demo` |
| [3.3](CORE_V33.md) | What changes when the buyer pays for freight, funding and delay? | `python -m src.sim.shadow_pilot demo` |
| [3.4](CORE_V34.md) | Can trading quantity, payment and delivery improve the contract? | `python -m src.sim.exchange_demo --slack-only` |
| [3.5](CORE_V35.md) | Do nonbinding comparisons reveal supplier priorities? | `python -m src.sim.intel_demo --answers data/eval/core_v35_answers.json` |
| [3.6](CORE_V36.md) | What is a question worth after fees and misleading replies? | `python -m src.sim.inquiry_demo` |
| [3.7](CORE_V37.md) | When do prior claims and actual awards help? | `python -m src.sim.reputation_demo` |
| [3.8 RC2](CORE_V38.md) | When is it safer to take the standing offer? | `python -m src.pilot demo` |

The [external validation of 3.7](CORE_V37_VALIDATION.md) motivated separate acceptance calibration and last-round planning. The [3.8 protocol](CORE_V38_PROTOCOL.md) records the assumptions and release criteria for each stage.
