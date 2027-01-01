"""Observed human preference proxies. No trading terms or third-round discounts invented."""

import argparse
import hashlib
import json
import re
from collections import Counter
from itertools import permutations
from pathlib import Path
from statistics import fmean

from src.engine.exchange import ISSUES
from src.engine.intel import Observation
from src.sim.intel import MODEL
from src.sim.intel_report import interval

HASH = "4f2c4560a0070906ed018c3f0766e35f8f8f31b36274ebf35b608621915744ab"
LABELS = ("Food", "Water", "Firewood")
TOKEN = re.compile(r"\b(food|water|firewood)\b", re.I)


def mentions(texts):
    scores = dict.fromkeys(LABELS, 0)
    for word in reversed(TOKEN.findall(" ".join(texts))):
        label = word.title()
        scores[label] = max(scores.values()) + 1
    return scores


def credit(values, key):
    best = max(values.values())
    return int(values[key] == best) / sum(v == best for v in values.values())


def replay(values, permutation):
    weights = dict(zip(ISSUES, (values[k] for k in permutation), strict=True))
    history = ()
    forecasts = []
    winners = dict.fromkeys(permutation, 1)
    for turn in range(3):
        belief = MODEL.infer(ISSUES, history)
        forecasts.append(dict(zip(permutation, belief.top, strict=True)))
        q = belief.question
        if turn == 2 or q is None or not q.right:
            continue
        gap = weights[q.left] - weights[q.right]
        if gap:
            selected = q.left if gap > 0 else q.right
            winners = {key: int(issue == selected) for key, issue in zip(permutation, ISSUES, strict=True)}
        elif turn == 1:
            winners = {key: int(issue in (q.left, q.right)) for key, issue in zip(permutation, ISSUES, strict=True)}
        history += (Observation(q, "left" if gap > 0 else "right" if gap < 0 else "silent"),)
    return forecasts + [winners]


def score(values, truth):
    predictions = [replay(values, p) for p in permutations(LABELS)]
    metrics = {"simple": credit(values, truth), "knockout": fmean(credit(x[3], truth) for x in predictions)}
    for i, label in enumerate(("prior", "one", "two")):
        metrics[label] = fmean(credit(x[i], truth) for x in predictions)
        metrics[label + "_brier"] = fmean(sum((p - (k == truth)) ** 2 for k, p in x[i].items()) for x in predictions)
    return metrics


def summarize(groups):
    rows = [x for group in groups for x in group]

    def delta(a, b):
        return interval([fmean(r[a] - r[b] for r in g) for g in groups])

    return dict(
        dialogues=len(groups),
        n=len(rows),
        accuracy_and_error={k: fmean(r[k] for r in rows) for k in rows[0]},
        two_vs_one=delta("two", "one"),
        two_vs_simple=delta("two", "simple"),
        two_vs_knockout=delta("two", "knockout"),
    )


def report(path):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != HASH:
        raise ValueError("Unexpected CaSiNo file")
    dialogues = json.loads(data)
    early = []
    offers = []
    counts = Counter()
    for d in dialogues:
        people = d["participant_info"]
        texts = {k: [] for k in people}
        for msg in d["chat_logs"]:
            agent = msg["id"]
            if msg["text"] == "Submit-Deal":
                own = {k: int(v) for k, v in msg["task_data"]["issue2youget"].items()}
                offers.append([score(own, people[agent]["value2issue"]["High"])])
                if list(own.values()).count(max(own.values())) > 1:
                    counts["offer_ties"] += 1
                break
            if not msg["task_data"] and len(texts[agent]) < 2:
                texts[agent].append(msg["text"])
        group = []
        for name, lines in texts.items():
            values = mentions(lines)
            counts[f"issues_named_{sum(v > 0 for v in values.values())}"] += 1
            group.append(score(values, people[name]["value2issue"]["High"]))
        early.append(group)
        # Validate the orientation of issue2youget separately from scoring.
        logs = d["chat_logs"]
        if logs[-1]["text"] == "Accept-Deal":
            offer = logs[-2]
            info = people[offer["id"]]
            allocation = offer["task_data"]["issue2youget"]
            points = sum(
                int(allocation[info["value2issue"][k]]) * v for k, v in (("High", 5), ("Medium", 4), ("Low", 3))
            )
            assert points == info["outcomes"]["points_scored"]
            counts["verified_allocations"] += 1
    return dict(sha256=HASH, counts=counts, early=summarize(early), first_offer=summarize(offers))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("path", type=Path)
    print(json.dumps(report(p.parse_args().path), indent=2))
