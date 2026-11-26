"""Simple hill-climbing over the evaluation weights.

This is deliberately small: candidate weights play the current champion in the
local simulator, sides are swapped, and a candidate is accepted when its score
improves.  Use a small number of games first; the local simulator is Python and
matches are long.

    python3 local/tune.py --iterations 20 --games 8 --think 60
    # best weights are written to params.best.json
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import random
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot  # noqa: E402
from local.arena import simulate  # noqa: E402

BASE = dict(bot.DEFAULT_PARAMS)


def play(params_a, params_b, games, think_ms, seed0, max_turns):
    score = 0.0
    for g in range(games):
        seed = seed0 + g
        a = lambda s, p=params_a: bot.choose_move(s, think_ms=think_ms, params=p)
        b = lambda s, p=params_b: bot.choose_move(s, think_ms=think_ms, params=p)
        if g % 2 == 0:
            result, _, _ = simulate(a, b, seed=seed, max_turns=max_turns)
            if result == 0:
                score += 1.0
            elif result is None:
                score += 0.5
        else:
            result, _, _ = simulate(b, a, seed=seed, max_turns=max_turns)
            if result == 1:
                score += 1.0
            elif result is None:
                score += 0.5
    return score / max(1, games)


def mutate(params, rng, scale):
    out = copy.deepcopy(params)
    for key in out:
        if rng.random() < 0.45:
            factor = 1.0 + rng.uniform(-scale, scale)
            out[key] = max(0.0, out[key] * factor)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--iterations", type=int, default=20)
    ap.add_argument("--games", type=int, default=8)
    ap.add_argument("--think", type=int, default=60)
    ap.add_argument("--max-turns", type=int, default=800)
    ap.add_argument("--scale", type=float, default=0.25)
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--out", default=os.path.join(ROOT, "params.best.json"))
    args = ap.parse_args()

    rng = random.Random(args.seed)
    best = dict(BASE)
    best_score = play(best, BEST_OPPONENT, args.games, args.think, args.seed, args.max_turns)
    print(f"start score={best_score:.3f} {best}", flush=True)

    for it in range(1, args.iterations + 1):
        cand = mutate(best, rng, args.scale)
        score = play(
            cand, BEST_OPPONENT, args.games, args.think, args.seed, args.max_turns
        )
        improved = score >= best_score
        if improved:
            best, best_score = cand, score
        print(
            f"iter {it}: score={score:.3f} {'ACCEPT' if improved else 'reject'} "
            f"best={best_score:.3f}",
            flush=True,
        )
        if improved:
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(best, fh, indent=2)
                fh.write("\n")

    print(f"best={best_score:.3f}")
    print(json.dumps(best, indent=2))


# The champion opponent stays fixed during one run so the comparison is fair.
BEST_OPPONENT = dict(BASE)


if __name__ == "__main__":
    main()
