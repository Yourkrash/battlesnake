"""Pure Python fallback used only when the C++ engine is unavailable."""

from __future__ import annotations

from collections import deque
from typing import Any

DELTAS = {
    "up": (0, 1),
    "down": (0, -1),
    "left": (-1, 0),
    "right": (1, 0),
}


def _parse(state: dict[str, Any]):
    board = state["board"]
    w, h = int(board["width"]), int(board["height"])
    snakes = board.get("snakes") or []
    you = state.get("you") or snakes[0]
    opp = next((s for s in snakes if s.get("id") != you.get("id")), None)
    if opp is None:
        return None
    food = {(int(p["x"]), int(p["y"])) for p in board.get("food", [])}
    my_body = [(int(p["x"]), int(p["y"])) for p in you.get("body", [])]
    opp_body = [(int(p["x"]), int(p["y"])) for p in opp.get("body", [])]
    return w, h, you, opp, food, my_body, opp_body


def _flood(start, free, w, h, limit=200):
    seen = {start}
    q = deque([start])
    while q and len(seen) < limit:
        x, y = q.popleft()
        for dx, dy in DELTAS.values():
            nx, ny = x + dx, y + dy
            if 0 <= nx < w and 0 <= ny < h and (nx, ny) not in seen and (
                nx,
                ny,
            ) in free:
                seen.add((nx, ny))
                q.append((nx, ny))
    return len(seen)


def _dist_to_food(start, food):
    if not food:
        return 999
    x, y = start
    return min(abs(x - fx) + abs(y - fy) for fx, fy in food)


def choose_move(state: dict[str, Any]) -> str:
    parsed = _parse(state)
    if parsed is None:
        return "up"
    w, h, you, opp, food, my_body, opp_body = parsed

    head = my_body[0]
    my_len = len(my_body)
    opp_len = len(opp_body)

    own = set(my_body)
    other = set(opp_body)
    occ = own | other
    if my_len > 1 and my_body[-1] not in my_body[:-1]:
        occ.discard(my_body[-1])
    if opp_len > 1 and opp_body[-1] not in opp_body[:-1]:
        occ.discard(opp_body[-1])

    best_move = None
    best_score = -10**9
    for move, (dx, dy) in DELTAS.items():
        nh = (head[0] + dx, head[1] + dy)
        if not (0 <= nh[0] < w and 0 <= nh[1] < h):
            continue
        if nh in occ:
            continue

        score = 0.0
        if nh in food:
            score += 5000.0
        free = {(x, y) for y in range(h) for x in range(w)} - occ
        area = _flood(nh, free, w, h)
        score += area * 3.0
        dist = _dist_to_food(nh, food)
        score -= dist * (18.0 if int(you.get("health", 100)) < 45 else 4.0)

        oh = opp_body[0]
        if abs(nh[0] - oh[0]) + abs(nh[1] - oh[1]) == 1:
            score += 100.0 if my_len > opp_len else -300.0

        score -= (
            abs(nh[0] - w // 2) + abs(nh[1] - h // 2)
        ) * 0.5

        if score > best_score:
            best_score = score
            best_move = move

    if best_move is not None:
        return best_move

    for move, (dx, dy) in DELTAS.items():
        nh = (head[0] + dx, head[1] + dy)
        if 0 <= nh[0] < w and 0 <= nh[1] < h:
            return move
    return "up"
