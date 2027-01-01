# Core v3 negotiation arena

Core v3 evaluates buying one item from one negotiating seller with a guaranteed backup. It runs offline. The hosted desk, supplier messaging, approvals and production v2 solver are unchanged.

## Run a negotiation

From the repository root on Python 3.12, the demo and replay need only the standard library.

```sh
python -m src.sim.arena_demo --seed 2027 --index 3
python -m src.sim.arena_demo --seed 2027 --index 3 --max-walk 0.15
python -m src.sim.arena_demo --latency 1000
```

The star marks the chosen action. In episode 3 the ask moves from 1,000 to 876 to 855 cents after bids of 750 and 788. The backup costs 926 now and 1,132 after the last bid. The planner takes 855. The trained ladder gets 832 from that same seller. The simulator reveals the seller's floor only after play.

```python
from src.engine.v3 import State, rank

state = State(opening=1000, ceiling=1200, cover=(926, 926, 926, 1132))
print(rank(state)[0])
state = state.after(bid=750, reply=876)
print(rank(state)[0])
```

Use comparable per-item costs in integer minor units, including all known landed costs. Each entry in `cover` is an executable backup at that decision time. Its last entry is the cost after the deadline. The first bid consumes one interval even if the seller walks. A negotiation with no guaranteed backup falls outside this model. The interface returns a proposal and cannot send a message.

## What the planner knows

The public [state and search](../src/engine/v3.py) contain opening ask, mandate, backup schedule and pairs of rejected bids and counteroffers. Legal actions are to buy from the backup, accept the ask within budget, or bid from a shared price grid. Buyer bids cannot decrease and seller asks cannot increase. A bid may repeat. The [registered policy assumptions](../src/config/heuristics.py) have the prefix `V3_`.

The poker analogy is a weighted range of possible opponents. Twelve equally weighted hypotheses combine six floor ratios with two tendencies to hold out. Sellers can reject a profitable price. A counter shifts weights according to the likelihood of continuing and the size of the concession. The nearest of two projected concession sizes supplies the likelihood. Coincident prices merge, and a new ask caps each hypothetical floor. This last step approximates a moving feasible price.

For every bid, the planner adds the following costs weighted by their respective probabilities.

- Acceptance pays the bid.
- A walk pays the next backup price.
- A counter leads to the minimum expected cost of the next decision under the updated range.
- At the last round all non-acceptance paths pay the terminal backup.

The default expectimax horizon is three bids. At a shorter search cutoff the leaf uses the cheaper executable purchase, and the policy replans on the next real counter. `depth_1` uses this same model with one bid of lookahead. `max_walk` filters bids by predicted immediate walk probability. It has no guarantee on observed or cumulative exits. The default comparison minimizes cost without an additional risk cap. These are heuristic probabilities. No equilibrium or supplier calibration is claimed.

## Evidence from paired simulations

Every policy gets its own copy of the same situation. The [simulator](../src/sim/arena.py) generates an opening of 1,000 cents, a ceiling of 1,200 and a backup that can expire. Four synthetic styles have different continuous floor distributions, patience, strategic rejection and concession behaviour. Seller responses use independent rules from the planner. Random draws are shared across policies by episode and turn. Scores include every episode, including failed deals. Savings use the cheapest immediately executable purchase as reference.

### Fixed strategies

The [10,000-case validation](../results/core_v3_holdout.json) used seed 49017 after an [initial 2,000-case run](../results/core_v3_fixed.json) on seed 913. The table shows cents per item. Positive differences favour v3. Intervals use the paired sample standard error times 1.96, with no adjustment for multiple comparisons.

| Buyer | Mean cost | Seller walks | Cost minus v3 | Approx. 95% interval |
|---|---:|---:|---:|---:|
| Immediate best | 968.135 | 0.00% | 68.045 | 66.285 to 69.806 |
| 15% off current ask | 947.597 | 24.37% | 47.507 | 45.734 to 49.281 |
| 10% off | 944.141 | 11.87% | 44.052 | 42.467 to 45.637 |
| 5% off | 950.193 | 2.30% | 50.103 | 48.497 to 51.709 |
| 80%, 90%, 95% of ask | 914.776 | 24.64% | 14.686 | 13.026 to 16.347 |
| Trained ladder | 900.131 | 20.77% | 0.042 | −0.884 to 0.967 |
| One-step planner | 901.009 | 22.79% | 0.919 | 0.441 to 1.397 |
| v3 with 15% per-bid walk cap | 907.554 | 17.00% | 7.464 | 6.639 to 8.289 |
| v3 | 900.090 | 24.64% | — | — |

Fixed buyers use the nearest legal bid to each scheduled percentage of the current ask, taking a cheaper or equal sure purchase when available. The trained ladder came from all 84 nondecreasing three-step schedules on the six bid percentages plus 100% (take the best executable price). A separate 1,000-case training split on seed 701 selected 80%, 95%, then buy. This calibration targets this simulator and may fail under a different distribution.

The trained ladder beat v3 by 2.723 cents in the initial run. The validation run left the cost difference unresolved. V3 won 1,733 cases, tied 5,850 and lost 2,417 against that ladder. In particular, v3 saved 7.020 cents against strategic sellers but cost 7.010 cents more against inventory sellers. V3 closed 63.13% with the original supplier versus 73.61% for the trained ladder. A backup is always available here. Poor backup quality or a relationship penalty could change the ranking.

### Local language model

Two prompt formats ran against the same [100 episodes](../results/core_v3_paired.json), seed 2027. A local Qwen2.5-1.5B-Instruct Q4_K_M made every model choice from public state, without solver advice. Decoding allowed legal actions only, with no free-form reasoning tokens. A failed request or illegal response stops recording. There is no substitution policy.

| Buyer | Model calls | Mean cost | v3 wins / ties / losses | Cost minus v3, approx. 95% interval |
|---|---:|---:|---:|---:|
| [Letter menu](../results/core_v3_llm.jsonl) | 100 | 988.05 | 65 / 27 / 8 | 84.16 [64.34, 103.98] |
| [Direct bid](../results/core_v3_price.jsonl) | 171 | 948.02 | 52 / 30 / 18 | 44.13 [27.07, 61.19] |
| v3 | 0 | 903.89 | — | — |

The letter menu chose the first listed backup 93 times. The direct-bid variant was added after seeing this behaviour. It opened at 850 cents in 99 cases. This sensitivity limits generalization. The experiment covers a small quantized model with constrained output, synthetic suppliers and a single price dimension. Real negotiations, frontier models, Dot and Muse remain untested.

Opening latency on one shared AMD EPYC 9V74 CPU environment using Python 3.12.14 was 4.653 ms median and 7.325 ms p95 over 1,000 calls to `decide`. This measures search only. Messaging, model inference and quote parsing are outside that timer.

## Reproduce

```sh
python -c 'from src.sim.arena import train_ladder; print(train_ladder())'
python -m src.sim.arena_report --seed 913 --cases 2000
python -m src.sim.arena_report --seed 49017 --cases 10000
python -m src.sim.arena_report --replay results/core_v3_llm.jsonl --replay results/core_v3_price.jsonl
python -m pytest -q tests/test_core_v3.py
```

Replay checks case identity, public alternatives, legal actions, seller transitions, episode length and final cost against the regenerated world. The recorded timings are historical. Replaying a trace checks consistency and cannot attest which model generated it.

To run new inference, use [Qwen's GGUF](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/91cad51170dc346986eccefdc2dd33a9da36ead9/qwen2.5-1.5b-instruct-q4_k_m.gguf) and [llama.cpp b13880](https://github.com/ggml-org/llama.cpp/releases/tag/b13880). The model SHA-256 was `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`. Run the server in one terminal and record into new files in another. The [prompt and decoding settings](../src/sim/arena_llm.py) are versioned. Hardware and runtime differences can change greedy outputs.

```sh
llama-server -m qwen2.5-1.5b-instruct-q4_k_m.gguf --alias Qwen2.5-1.5B-Instruct-Q4_K_M --host 127.0.0.1 --port 8099 -t 4 -np 1 -c 2048
```

```sh
python -m src.sim.arena_llm letter.jsonl --model Qwen2.5-1.5B-Instruct-Q4_K_M --mode letter
python -m src.sim.arena_llm price.jsonl --model Qwen2.5-1.5B-Instruct-Q4_K_M --mode price
python -m src.sim.arena_report --replay letter.jsonl --replay price.jsonl
```
