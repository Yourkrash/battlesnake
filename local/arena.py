"""Small local Standard 11x11 simulator used for regression testing.

It is intentionally independent from the C++ engine so that bugs in the fast
engine show up as unexpected losses against the baseline bots.

Run a quick tournament:
    python3 local/arena.py --games 40
"""

from __future__ import annotations

import argparse
import copy
import os
import random
import sys
from collections import deque

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import bot  # noqa: E402

DELTAS = {
    "up": (0, 1),
    "down": (0, -1),
    "left": (-1, 0),
    "right": (1, 0),
}


def _state_dict(game, index):
    snakes = []
    for s in game["snakes"]:
        snakes.append(
            {
                "id": s["id"],
                "name": s["name"],
                "health": s["health"],
                "body": [{"x": x, "y": y} for x, y in s["body"]],
                "head": {"x": s["body"][0][0], "y": s["body"][0][1]},
                "length": len(s["body"]),
            }
        )
    food = [{"x": x, "y": y} for x, y in sorted(game["food"])]
    board = {
        "width": game["width"],
        "height": game["height"],
        "food": food,
        "hazards": [],
        "snakes": snakes,
    }
    you = snakes[index]
    return {
        "game": {
            "id": game["id"],
            "turn": game["turn"],
            "timeout": 500,
            "maxTurns": game["max_turns"],
            "ruleset": {"name": "standard"},
        },
        "turn": game["turn"],
        "board": board,
        "you": you,
    }


def _in_bounds(w, h, p):
    return 0 <= p[0] < w and 0 <= p[1] < h


def _flood(start, free, w, h):
    seen = {start}
    q = deque([start])
    while q:
        x, y = q.popleft()
        for dx, dy in DELTAS.values():
            nb = (x + dx, y + dy)
            if nb not in seen and _in_bounds(w, h, nb) and nb in free:
                seen.add(nb)
                q.append(nb)
    return len(seen)


def _nearest_food(head, food):
    if not food:
        return 999
    return min(abs(head[0] - x) + abs(head[1] - y) for x, y in food)


def _safe_candidates(state):
    """Return list of (move, newhead) that are not immediate body/wall hits."""
    board = state["board"]
    w, h = board["width"], board["height"]
    me = state["you"]
    head = (me["body"][0]["x"], me["body"][0]["y"])
    occ = set()
    for s in board["snakes"]:
        body = [(p["x"], p["y"]) for p in s["body"]]
        occ.update(body)
        if len(body) > 1 and body[-1] not in body[:-1]:
            occ.discard(body[-1])
    result = []
    for move, (dx, dy) in DELTAS.items():
        nh = (head[0] + dx, head[1] + dy)
        if _in_bounds(w, h, nh) and nh not in occ:
            result.append((move, nh))
    if not result:
        for move, (dx, dy) in DELTAS.items():
            nh = (head[0] + dx, head[1] + dy)
            if _in_bounds(w, h, nh):
                result.append((move, nh))
    return result


def make_baseline(level: int):
    """0=greedy food, 1=space greedy, 2=one-turn safety."""

    def choose(state):
        board = state["board"]
        w, h = board["width"], board["height"]
        me = state["you"]
        opp = next(
            (s for s in board["snakes"] if s["id"] != me["id"]), None
        )
        food = {(p["x"], p["y"]) for p in board["food"]}
        head = (me["body"][0]["x"], me["body"][0]["y"])
        my_len = len(me["body"])
        opp_len = len(opp["body"]) if opp else 0
        opp_head = (
            (opp["body"][0]["x"], opp["body"][0]["y"]) if opp else (-9, -9)
        )

        occ = set()
        for s in board["snakes"]:
            body = [(p["x"], p["y"]) for p in s["body"]]
            occ.update(body)
            if len(body) > 1 and body[-1] not in body[:-1]:
                occ.discard(body[-1])

        cands = _safe_candidates(state)
        best_move, best_score = cands[0][0], -10**9
        free = {(x, y) for y in range(h) for x in range(w)} - occ
        for move, nh in cands:
            score = 0.0
            if nh in food:
                score += 4000.0
            if level >= 1:
                score += _flood(nh, free, w, h) * 6.0
            else:
                score -= _nearest_food(nh, food) * 10.0
            if level >= 2:
                score -= _nearest_food(nh, food) * (
                    25.0 if me["health"] < 45 else 3.0
                )
                od = abs(nh[0] - opp_head[0]) + abs(nh[1] - opp_head[1])
                if od == 1:
                    score += 150.0 if my_len > opp_len else -350.0
                score -= (abs(nh[0] - w // 2) + abs(nh[1] - h // 2)) * 1.5
            if score > best_score:
                best_score, best_move = score, move
        return best_move

    return choose


def _spawn(rng, w, h, used):
    for _ in range(1000):
        p = (rng.randrange(1, w - 1), rng.randrange(1, h - 1))
        if p not in used:
            return p
    return (0, 0)


def _spawn_food(rng, game):
    occupied = set()
    for s in game["snakes"]:
        occupied.update(s["body"])
    occupied.update(game["food"])
    free = [
        (x, y)
        for y in range(game["height"])
        for x in range(game["width"])
        if (x, y) not in occupied
    ]
    if not free:
        return
    game["food"].add(rng.choice(free))


def simulate(fn0, fn1, seed=0, max_turns=5000, verbose=False):
    rng = random.Random(seed)
    w = h = 11
    spawns = [
        (1, 1), (1, 5), (1, 9),
        (5, 1), (5, 5), (5, 9),
        (9, 1), (9, 5), (9, 9),
    ]
    starts = rng.sample(spawns, 2)

    game = {
        "id": f"local-{seed}",
        "width": w,
        "height": h,
        "turn": 0,
        "max_turns": max_turns,
        "food": set(),
        "snakes": [
            {
                "id": "s0",
                "name": "s0",
                "health": 100,
                "body": [starts[0]] * 3,
            },
            {
                "id": "s1",
                "name": "s1",
                "health": 100,
                "body": [starts[1]] * 3,
            },
        ],
    }
    for _ in range(3):
        _spawn_food(rng, game)

    last_move = ["up", "down"]
    while game["turn"] < max_turns and len(game["snakes"]) == 2:
        moves = []
        for idx, fn in enumerate((fn0, fn1)):
            state = _state_dict(game, idx)
            try:
                mv = fn(state)
            except Exception as exc:  # pragma: no cover
                if verbose:
                    print("bot error", exc)
                mv = last_move[idx]
            if mv not in DELTAS:
                mv = last_move[idx]
            moves.append(mv)
            last_move[idx] = mv

        snakes = game["snakes"]
        new_heads = []
        eats = []
        for s, mv in zip(snakes, moves):
            dx, dy = DELTAS[mv]
            nh = (s["body"][0][0] + dx, s["body"][0][1] + dy)
            new_heads.append(nh)
            eats.append(nh in game["food"])

        # Movement: remove tail, add head.  Length stays the same here.
        for s, nh in zip(snakes, new_heads):
            s["body"] = [nh] + s["body"][:-1]
            s["health"] -= 1

        dead = [False, False]
        for i, nh in enumerate(new_heads):
            if not _in_bounds(w, h, nh):
                dead[i] = True
                continue
            own = set(snakes[i]["body"][1:])
            other = set(snakes[1 - i]["body"][1:])
            if nh in own or nh in other:
                dead[i] = True

        if new_heads[0] == new_heads[1]:
            cell_occupied = False
            for i in range(2):
                if new_heads[i] in set(snakes[i]["body"][1:]):
                    cell_occupied = True
            if cell_occupied:
                dead[0] = dead[1] = True
            else:
                l0 = len(snakes[0]["body"])
                l1 = len(snakes[1]["body"])
                if l0 > l1:
                    dead[1] = True
                elif l1 > l0:
                    dead[0] = True
                else:
                    dead[0] = dead[1] = True

        for i, s in enumerate(snakes):
            if dead[i]:
                continue
            if eats[i]:
                s["health"] = 100
            elif s["health"] <= 0:
                dead[i] = True

        for i, nh in enumerate(new_heads):
            if eats[i]:
                game["food"].discard(nh)
                if not dead[i]:
                    snakes[i]["body"].append(snakes[i]["body"][-1])

        if verbose:
            print(
                game["turn"],
                moves,
                [s["health"] for s in snakes],
                [len(s["body"]) for s in snakes],
                dead,
            )

        if dead[0] or dead[1]:
            if dead[0] and dead[1]:
                return None, game["turn"], "draw"
            return (1 if dead[0] else 0), game["turn"], "collision"

        game["turn"] += 1
        if len(game["food"]) < 1:
            _spawn_food(rng, game)
        if rng.random() < 0.15:
            _spawn_food(rng, game)

    if len(game["snakes"]) == 1:
        return (1 if game["snakes"][0]["id"] == "s1" else 0), game["turn"], "dead"
    # max turns: longest snake wins
    l0 = len(game["snakes"][0]["body"])
    l1 = len(game["snakes"][1]["body"])
    if l0 == l1:
        return None, game["turn"], "timeout-draw"
    return (0 if l0 > l1 else 1), game["turn"], "timeout"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--games", type=int, default=40)
    ap.add_argument("--level", type=int, default=2, choices=[0, 1, 2])
    ap.add_argument("--think", type=int, default=120)
    ap.add_argument("--seed", type=int, default=1)
    args = ap.parse_args()

    opp = make_baseline(args.level)

    def ours(state):
        return bot.choose_move(state, think_ms=args.think)

    wins = losses = draws = 0
    turns = 0
    for g in range(args.games):
        seed = args.seed * 100000 + g
        # swap sides every game
        if g % 2 == 0:
            result, t, reason = simulate(ours, opp, seed=seed)
            win = result == 0
        else:
            result, t, reason = simulate(opp, ours, seed=seed)
            win = result == 1
        turns += t
        if result is None:
            draws += 1
        elif win:
            wins += 1
        else:
            losses += 1
        print(
            f"game {g + 1}: {'WIN' if win else ('DRAW' if result is None else 'LOSS')}"
            f" turns={t} reason={reason}",
            flush=True,
        )
    print(
        f"\nresult vs level {args.level}: {wins}W {losses}L {draws}D "
        f"avg_turns={turns / max(1, args.games):.1f}"
    )


if __name__ == "__main__":
    main()
