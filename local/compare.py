"""Compare several evaluation-weight sets on identical games.

All candidates play the same opponent pool on the same seeds, so differences
are paired and much less noisy than separate runs.

    python3 local/compare.py --games 8 --think 110 --workers 96 \
        --candidates params.json,space.json,moderate_space.json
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
from local.bench import build_pool, load_params  # noqa: E402


def _play(job):
    label, cand_params, think, opp, seed, swap, max_turns = job
    if opp["kind"] == "baseline":
        b = make_baseline(int(opp["level"]))
    else:
        op = opp.get("params")
        ot = opp.get("think")

        def b(state, p=op, t=ot):
            return bot.choose_move(state, think_ms=t, params=p)

    ct = think
    cp = cand_params

    def a(state, p=cp, t=ct):
        return bot.choose_move(state, think_ms=t, params=p)

    if swap:
        result, turns, reason = simulate(b, a, seed=seed, max_turns=max_turns)
        score = 0.5 if result is None else (1.0 if result == 1 else 0.0)
    else:
        result, turns, reason = simulate(a, b, seed=seed, max_turns=max_turns)
        score = 0.5 if result is None else (1.0 if result == 0 else 0.0)
    return label, opp.get("name", "?"), score, turns


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--candidates", required=True)
    ap.add_argument("--games", type=int, default=8)
    ap.add_argument("--think", type=int, default=110)
    ap.add_argument("--pool", default="default", choices=["fast", "default", "strong"])
    ap.add_argument("--workers", type=int, default=max(1, min(96, os.cpu_count() or 1)))
    ap.add_argument("--seed", type=int, default=777)
    ap.add_argument("--max-turns", type=int, default=700)
    args = ap.parse_args()

    base = load_params(os.path.join(ROOT, "params.json"))
    pool = build_pool(args.pool, base, args.think)
    named_opps = []
    for name, spec in pool:
        spec = dict(spec)
        spec["name"] = name
        named_opps.append(spec)

    candidates = []
    for item in args.candidates.split(","):
        item = item.strip()
        if not item:
            continue
        label, _, path = item.partition("=")
        if not path:
            label, path = os.path.basename(item), item
        candidates.append((label, load_params(path)))

    jobs = []
    for label, params in candidates:
        for oi, opp in enumerate(named_opps):
            for g in range(args.games):
                seed = args.seed + oi * 1000003 + g
                jobs.append((label, params, args.think, opp, seed, g % 2 == 1, args.max_turns))

    with mp.Pool(processes=args.workers) as proc:
        results = proc.map(_play, jobs, chunksize=1)

    table = {}
    for label, oppname, score, turns in results:
        t = table.setdefault(label, {})
        a = t.setdefault(oppname, {"score": 0.0, "games": 0, "turns": 0})
        a["score"] += score
        a["games"] += 1
        a["turns"] += turns

    opp_names = [o["name"] for o in named_opps]
    print("candidate".ljust(18), "total", *[n[:9].rjust(9) for n in opp_names])
    totals = {}
    for label, _ in candidates:
        t = table[label]
        total = sum(v["score"] for v in t.values()) / sum(v["games"] for v in t.values())
        totals[label] = total
        row = [f"{t[n]['score'] / t[n]['games']:.3f}".rjust(9) for n in opp_names]
        print(label.ljust(18), f"{total:.4f}", *row)
    print(json.dumps({"totals": totals, "think": args.think, "games": args.games,
                      "pool": args.pool, "seed": args.seed}, sort_keys=True))


if __name__ == "__main__":
    main()
