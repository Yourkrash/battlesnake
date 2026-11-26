"""Sanity-check the bot on real arena frames.

It downloads a few replays from the public arena API, reconstructs the move
request for each sampled frame, and verifies that the returned move is legal.
Also reports latency.

    python3 local/replay_check.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import bot  # noqa: E402

DELTAS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}

GAMES = [
    "a8a47f0c-1cb1-4f32-92b4-15f7fce5b50f",
    "905b332d-f0ef-44f1-bac8-ef9892e6cbc8",
    "3e1d36d8-e380-4bac-a69e-d82667f5b3f0",
    "b0d0a03c-3ad1-4153-9ed8-86bcbc0b5ab7",
    "f72e3123-09ae-4f35-b039-f179fd3a7e23",
    "0a5050ba-a7d1-45bd-a188-5d350c050f22",
]


def fetch(game_id):
    cache = f"/tmp/bs_frames_{game_id}.json"
    if os.path.exists(cache):
        with open(cache, "r", encoding="utf-8") as fh:
            return json.load(fh)
    frames = []
    offset = 0
    while offset < 2000:
        url = (
            f"https://arena.battlesnake.com/api/games/{game_id}/frames"
            f"?offset={offset}"
        )
        with urllib.request.urlopen(url, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        batch = data.get("Frames") or []
        frames.extend(batch)
        if len(batch) < 100:
            break
        offset += 100
    result = {"Count": len(frames), "Frames": frames}
    with open(cache, "w", encoding="utf-8") as fh:
        json.dump(result, fh)
    return result


def frame_state(frame, snake_index, game_id):
    snakes = []
    for s in frame["Snakes"]:
        snakes.append(
            {
                "id": s["ID"],
                "name": s["Name"],
                "health": s["Health"],
                "body": [{"x": p["X"], "y": p["Y"]} for p in s["Body"]],
                "head": {"x": s["Body"][0]["X"], "y": s["Body"][0]["Y"]},
                "length": len(s["Body"]),
            }
        )
    food = [{"x": p["X"], "y": p["Y"]} for p in frame["Food"]]
    board = {
        "width": 11,
        "height": 11,
        "food": food,
        "hazards": [],
        "snakes": snakes,
    }
    return {
        "game": {"id": game_id, "turn": frame["Turn"], "timeout": 500},
        "turn": frame["Turn"],
        "board": board,
        "you": snakes[snake_index],
    }


def legal(state, move):
    board = state["board"]
    w, h = board["width"], board["height"]
    me = state["you"]
    head = (me["body"][0]["x"], me["body"][0]["y"])
    dx, dy = DELTAS[move]
    nh = (head[0] + dx, head[1] + dy)
    if not (0 <= nh[0] < w and 0 <= nh[1] < h):
        return False
    counts = {}
    for s in board["snakes"]:
        body = [(p["x"], p["y"]) for p in s["body"]]
        for c in body:
            counts[c] = counts.get(c, 0) + 1
    # movement removes one tail segment before collisions are checked
    for s in board["snakes"]:
        body = [(p["x"], p["y"]) for p in s["body"]]
        t = body[-1]
        counts[t] -= 1
        if counts[t] == 0:
            del counts[t]
    return counts.get(nh, 0) == 0


def main():
    total = illegal = 0
    worst = 0.0
    for game_id in GAMES:
        try:
            data = fetch(game_id)
        except Exception as exc:
            print("skip", game_id, exc)
            continue
        frames = data["Frames"]
        for fi in range(0, len(frames) - 1, max(1, len(frames) // 18)):
            frame = frames[fi]
            for si, snake in enumerate(frame["Snakes"]):
                if not snake["Body"]:
                    continue
                state = frame_state(frame, si, game_id)
                import time

                t0 = time.perf_counter()
                move = bot.choose_move(state, think_ms=60)
                dt = (time.perf_counter() - t0) * 1000
                worst = max(worst, dt)
                ok = legal(state, move)
                total += 1
                if not ok:
                    illegal += 1
                    print(
                        f"ILLEGAL game={game_id[:8]} turn={frame['Turn']} "
                        f"snake={snake['Name']} move={move}"
                    )
        print("checked", game_id[:8], "frames", len(frames))
    print(f"\nchecked={total} illegal={illegal} worst_latency={worst:.1f}ms")
    return 1 if illegal else 0


if __name__ == "__main__":
    raise SystemExit(main())
