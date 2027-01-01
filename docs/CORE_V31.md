# Core v3.1 · Learning from bids and counteroffers

The offline buyer estimates seller responses from public bids and searches the remaining rounds. The live desk and its approval rules are unchanged. No supplier is contacted.

## Run with Python 3.12

```sh
python -m src.sim.arena_demo --adaptive --seed 2027 --index 3
python -m src.sim.arena_demo --adaptive --latency 1000
python -m src.sim.adaptive_report llm
python -m src.sim.adaptive_report holdout
python -m src.sim.adaptive_report stress
python -m src.sim.adaptive_report calibration
python -m src.sim.adaptive_report validation
python -m src.sim.adaptive_report ladder
python -m pytest -q tests/test_core_v3.py tests/test_adaptive.py
```

The demo and reports use only the standard library. Tests use the project development environment. Fit once and reuse the buyer for repeated decisions.

```python
from src.engine.v3 import State
from src.sim.adaptive import adaptive_policy

buyer = adaptive_policy()  # synthetic training
state = State(1000, 1200, (926, 926, 926, 1132))
for plan in buyer.rank(state):
    print(plan.action, plan.cost, plan.walk)
```

## Decision rule

The [planner](../src/engine/adaptive.py) shares the [v3 state, bid grid and backup rules](CORE_V3.md). The [trainer](../src/sim/adaptive.py) explores one random legal trajectory per seller. The buyer sees no seller type, private floor or future draws. Each counter selects a new set of relevant past observations. We freeze the fitted table during evaluation.

The lookup uses rounds remaining, discount from the current ask rounded to one percentage point, total seller concession and last rejected bid. The latter two use three-point buckets relative to the opening price. Below 30 observations the lookup drops the previous bid and then the total concession. It omits bids with insufficient pooled support. Four bins summarize seller concessions as fractions of the bid gap. Search projects each bin's mean, an approximation that loses within-bin variation.

The planner minimizes expected cash cost plus a weight times the opening price times the probability of a seller walk at any point along the planned path. A walk and a rejected final bid both require buying the next backup. Voluntary switches and expiry are counted separately from seller exits. Cash scores exclude the preference weight. The chosen weight 0.075 assigns a 75-cent penalty at a $10 opening. This is a simulation preference, not a measured relationship cost.

## Evidence and limitations

Each comparison uses identical synthetic sellers and random draws indexed by round. All purchases, including backups, enter the mean. The intervals use paired differences across independent episodes and a normal approximation without adjustment for multiple comparisons.

| Split | Seed | Episodes | Purpose |
|---|---:|---:|---|
| [Training](../results/core_v31_ladder.json) | 3101 | 100,000 | Fit responses and score 84 fixed schedules on the same sellers |
| [Development](../results/core_v31_validation.json) | 3102 | 1,000 | Compare six walk penalties. Select 0.075 for the cost and exit trade-off |
| [Forecast check](../results/core_v31_calibration.json) | 3103 | 10,000 | Compare errors on randomized trajectories |
| [Main evaluation](../results/core_v31_holdout.json) | 3104 | 10,000 | Measure cash costs and walks |
| [Stress tests](../results/core_v31_stress.json) | 3105 | 2,000 each | Change seller behaviour without refitting |
| [Model pilot](../results/core_v31_llm.json) | 2027 | 40 | Reuse the first 40 cases from the previous model experiment |

| Main evaluation | Mean cents per item | Walks | Original seller deals | Voluntary switches | Expired |
|---|---:|---:|---:|---:|---:|
| v3.1 | 894.2717 | 1,795 | 7,131 | 979 | 95 |
| Original v3 | 900.8995 | 2,475 | 6,294 | 1,112 | 119 |
| Best fixed ladder | 899.9111 | 2,019 | 7,415 | 566 | 0 |

The best ladder bid 80%, then 95% of the latest ask, then bought at the best executable price. Against this rule v3.1 saved 5.6394 cents (95% interval 4.6838 to 6.5950) and reduced walks by 2.24 percentage points (1.84 to 2.64). Original-supplier closure fell 2.84 points. The buyer cost 17.05 cents more against inventory sellers. It saved 6.21 cents against balanced, 15.06 against firm and 17.89 against strategic sellers.

Halving patience and flexibility yielded savings of 11.508 cents over the ladder and 4.85 points fewer walks. Moving patience halfway to one and halving strategic refusal yielded 4.1745 cents and 1.40 points fewer walks. Both tests perturb the same simulator. Real factory results are unknown.

Of 15,982 evaluation bids, 15,980 had sufficient support. On this common subset agreement Brier error fell from 0.249881 to 0.182437 and immediate exit error from 0.074944 to 0.073543. Lower values mean lower mean squared probability error.

On the shared AMD EPYC 9V74 CPU with Python 3.12.14, 1,000 uncached opening decisions took 2.579 ms median and 3.098 ms p95. This excludes fitting, quote parsing, messaging and language generation.

## Local language model pilot

The [7B log](../results/core_v31_7b.jsonl) contains 59 new llama.cpp calls. The [1.5B log](../results/core_v3_price.jsonl) contributes 73 previously recorded calls for these cases. Both models used the direct-price prompt and legal-action grammar in [arena_llm.py](../src/sim/arena_llm.py). Each opened at 850 cents in 39 of 40 episodes. This constrained-output pilot does not establish performance against other prompts, reasoning models, Dot or Muse.

| Buyer | Mean cents | Walks | v3.1 wins / ties / losses |
|---|---:|---:|---|
| v3.1 | 904.825 | 7 | — |
| Qwen2.5-7B-Instruct Q4_K_M | 956.600 | 7 | 26 / 9 / 5 |
| Qwen2.5-1.5B-Instruct Q4_K_M | 969.225 | 11 | 27 / 8 / 5 |

For fresh inference, use [the two Q4_K_M shards](https://huggingface.co/Qwen/Qwen2.5-7B-Instruct-GGUF/tree/bb5d59e06d9551d752d08b292a50eb208b07ab1f) and llama.cpp b13880. The verified SHA-256 values in order were `dfce12e3862a5283ccfb88221b48480e58745165de856439950d0f22590580db` and `539cf93f78e887edea1c04e2d7d8cdaca9d01dae9c9025bcb8accbe29df3d72a`. Run the server and recorder in separate terminals.

```sh
llama-server -m qwen2.5-7b-instruct-q4_k_m-00001-of-00002.gguf --alias Qwen2.5-7B-Instruct-Q4_K_M --host 127.0.0.1 --port 8099 -t 4 -np 1 -c 2048
python -m src.sim.arena_llm fresh.jsonl --mode price --model Qwen2.5-7B-Instruct-Q4_K_M --cases 40 --seed 2027
```

## Local historical prediction audit

The [audit CLI](../src/sim/observed.py) fits on the first N episodes and evaluates only later episodes. It uses no synthetic training and emits aggregate metrics. Supply de-identified chronological JSONL from an authorized source with one episode per line. Keep it under the ignored `private-pilot/` directory. This example is fictional.

```json
{"opening":1000,"turns":[[810,"counter",960],[900,"deal",null]]}
```

Use positive integer minor units. Each turn contains buyer bid, observed outcome and seller counter or null. Outcomes are `counter`, `deal`, `walk` and `deadline`. Only the third bid may expire. Record explicit exits as walks. Omit bids with unknown responses. A final observed counter can end the record. Avoid duplicate negotiations across the split. The model assumes nondecreasing buyer bids, nonincreasing seller asks and a three-round protocol.

```sh
python -m src.sim.observed private-pilot/quotes.private.jsonl --fit-cases 500
```

Choose a split appropriate to the file size. The output reports supported observations and forecast errors. Historical replies reveal outcomes only for bids actually made. This audit cannot establish how much an unplayed alternative strategy would have saved.
