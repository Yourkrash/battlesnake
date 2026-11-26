"""Parallel local benchmark for evaluation weights.

Runs a candidate parameter set against a fixed pool of opponents (baseline
bots and self-play at different think times) over identical seeds, swapping
sides every game.  This is much faster than local/tune.py because games are
spread across CPU cores.

Examples:
    python3 local/bench.py --games 12 --think 100 --workers 32
    python3 local/bench.py --params params.best.json --games 20 --workers 48
    python3 local/bench.py --pool strong --games 8 --think 150
"""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot  # noqa: E402
from local.arena import make_baseline, simulate  # noqa: E402


def load_params(path):
    if not path:
        return dict(bot.DEFAULT_PARAMS)
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    merged = dict(bot.DEFAULT_PARAMS)
    merged.update({k: float(v) for k, v in data.items()})
    return merged


def build_pool(name, base_params, think):
    base = dict(base_params)
    space = dict(base, voro=4.0, mob=40.0, trap=45.0, food=4.0)
    food = dict(base, food=12.0, eat=55.0, voro=1.8, mob=20.0)
    if name == "fast":
        return [
            ("base2", {"kind": "baseline", "level": 2}),
            ("self70", {"kind": "bot", "think": max(40, think // 2), "params": base}),
        ]
    if name == "strong":
        return [
            ("base2", {"kind": "baseline", "level": 2}),
            ("self120", {"kind": "bot", "think": 120, "params": base}),
            ("self220", {"kind": "bot", "think": 220, "params": base}),
            ("self_space", {"kind": "bot", "think": 140, "params": space}),
            ("self_food", {"kind": "bot", "think": 140, "params": food}),
        ]
    return [
        ("base0", {"kind": "baseline", "level": 0}),
        ("base1", {"kind": "baseline", "level": 1}),
        ("base2", {"kind": "baseline", "level": 2}),
        ("self80", {"kind": "bot", "think": 80, "params": base}),
        ("self160", {"kind": "bot", "think": 160, "params": base}),
        ("self_space", {"kind": "bot", "think": 120, "params": space}),
    ]


def make_fn(spec):
    if spec["kind"] == "baseline":
        return make_baseline(int(spec["level"]))
    think = spec.get("think")
    params = spec.get("params")

    def fn(state):
        return bot.choose_move(state, think_ms=think, params=params)

    return fn


def _play(job):
    cand, opp, seed, swap, max_turns = job
    a = make_fn(cand)
    b = make_fn(opp)
    if swap:
        result, turns, reason = simulate(b, a, seed=seed, max_turns=max_turns)
        if result is None:
            score = 0.5
        else:
            score = 1.0 if result == 1 else 0.0
    else:
        result, turns, reason = simulate(a, b, seed=seed, max_turns=max_turns)
        if result is None:
            score = 0.5
        else:
            score = 1.0 if result == 0 else 0.0
    return score, turns, reason


def evaluate(cand_params, games, think, pool_name, workers, seed0, max_turns):
    cand = {"kind": "bot", "think": think, "params": cand_params}
    pool = build_pool(pool_name, cand_params, think)
    jobs = []
    labels = []
    for oi, (oname, ospec) in enumerate(pool):
        for g in range(games):
            seed = seed0 + oi * 1000003 + g
            jobs.append((cand, ospec, seed, g % 2 == 1, max_turns))
            labels.append(oname)
    with mp.Pool(processes=workers) as pool_proc:
        results = pool_proc.map(_play, jobs, chunksize=1)
    agg = {}
    for label, (score, turns, reason) in zip(labels, results):
        a = agg.setdefault(label, {"score": 0.0, "games": 0, "wins": 0, "losses": 0, "draws": 0, "turns": 0})
        a["score"] += score
        a["games"] += 1
        a["turns"] += turns
        if score == 1.0:
            a["wins"] += 1
        elif score == 0.0:
            a["losses"] += 1
        else:
            a["draws"] += 1
    total_score = sum(a["score"] for a in agg.values())
    total_games = sum(a["games"] for a in agg.values())
    return agg, total_score / max(1, total_games), total_games


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--params", default=None, help="candidate params JSON (default params.json)")
    ap.add_argument("--games", type=int, default=10, help="games per opponent")
    ap.add_argument("--think", type=int, default=100, help="candidate think time (ms)")
    ap.add_argument("--pool", default="default", choices=["fast", "default", "strong"])
    ap.add_argument("--workers", type=int, default=max(1, min(64, os.cpu_count() or 1)))
    ap.add_argument("--seed", type=int, default=12345)
    ap.add_argument("--max-turns", type=int, default=600)
    args = ap.parse_args()

    cand = load_params(args.params or os.path.join(ROOT, "params.json"))
    agg, total, games = evaluate(
        cand, args.games, args.think, args.pool, args.workers, args.seed, args.max_turns
    )
    for name, a in agg.items():
        wr = a["wins"] / max(1, a["games"])
        print(
            f"  {name:10s} score={a['score'] / a['games']:.3f} "
            f"W{a['wins']} L{a['losses']} D{a['draws']} "
            f"winrate={wr:.3f} avg_turns={a['turns'] / a['games']:.0f}",
            flush=True,
        )
    print(
        json.dumps(
            {"total_score": round(total, 5), "games": games, "think": args.think,
             "pool": args.pool, "params": cand},
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
