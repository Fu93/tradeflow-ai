"""Run a real, local llama.cpp buyer with a legal-action grammar. No solver or fallback."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from urllib.request import Request, urlopen

from src.engine.v3 import Action, State
from src.sim.arena import play, scenario

SYSTEM = """You are the buyer in a procurement game. Minimize expected final cost per item in cents.
Buy once in at most 3 rounds. Accept pays the current ask. Cover buys from a backup now.
Bid pays your bid if accepted. A low bid risks losing the seller. Sellers vary from flexible to firm,
have a hidden minimum and can strategically reject affordable bids. If they counter you choose again
next round. If they walk or reject on the last round you MUST pay the NEXT backup price.
Backup can expire. Balance savings against risk. Return only the letter of your chosen action."""


def prompt(state: State, mode: str = "letter") -> tuple[str, dict[str, Action]]:
    actions = {chr(ord("A") + i): a for i, a in enumerate(state.actions())}
    if mode == "price":
        actions = {str(a.price) if a.kind == "bid" else a.kind: a for a in state.actions()}
    history = "".join(f" Bid {bid} rejected, new ask {reply}." for bid, reply in state.history)
    menu = ", ".join(f"{key}={a.kind} {a.price}" for key, a in actions.items())
    if mode == "price":
        menu = "bid one of " + ", ".join(k for k in actions if k.isdigit()) + ", or accept, or cover"
    return (
        f"Opening {state.opening}.{history} Current ask {state.ask}. "
        f"Rounds left {state.remaining}. Backup now then after each round: {list(state.cover[state.turn :])}. "
        f"Max price {state.ceiling}. Choose: {menu}",
        actions,
    )


def choose(state: State, model: str, port: int, mode: str = "letter") -> Action:
    content, actions = prompt(state, mode)
    system = SYSTEM
    grammar = "root ::= [" + "".join(actions) + "]"
    if mode == "price":
        system = SYSTEM.replace("the letter of your chosen action", "your bid amount, accept or cover")
        grammar = "root ::= " + " | ".join(json.dumps(k) for k in actions)
    choice = complete(model, port, system, content, grammar, 2 if mode == "letter" else 8)
    if choice not in actions:
        raise ValueError(f"Invalid model choice {choice!r}")
    return actions[choice]


def complete(model: str, port: int, system: str, content: str, grammar: str, max_tokens: int) -> str:
    body = dict(
        model=model,
        temperature=0,
        seed=42,
        max_tokens=max_tokens,
        grammar=grammar,
        messages=[dict(role="system", content=system), dict(role="user", content=content)],
    )
    request = Request(
        f"http://127.0.0.1:{port}/v1/chat/completions", json.dumps(body).encode(), {"Content-Type": "application/json"}
    )
    with urlopen(request, timeout=90) as response:
        result = json.load(response)
    if result["model"] != model:
        raise ValueError("Requested model does not match server alias")
    return result["choices"][0]["message"]["content"].strip()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--model", required=True)
    parser.add_argument("--mode", choices=("letter", "price"), default="letter")
    parser.add_argument("--port", type=int, default=8099)
    parser.add_argument("--seed", type=int, default=2027)
    parser.add_argument("--cases", type=int, default=100)
    args = parser.parse_args()
    if args.cases < 1:
        parser.error("cases must be positive")
    with args.output.open("x") as out:
        for i in range(args.cases):
            state, seller = scenario(args.seed, i)
            result = play(state, seller, lambda s: choose(s, args.model, args.port, args.mode))
            row = dict(mode=args.mode, model=args.model, seed=args.seed, index=i, cover=state.cover, **result)
            print(json.dumps(row, separators=(",", ":")), file=out, flush=True)


if __name__ == "__main__":
    main()
