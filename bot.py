"""Battlesnake move selection.

The fast engine is a C++ shared library (engine/libsnake.so).  If it cannot be
loaded (for example while developing on a machine without g++), a pure Python
fallback is used so the server still works.
"""

from __future__ import annotations

import ctypes
import json
import os
from typing import Any

HERE = os.path.dirname(os.path.abspath(__file__))
LIB_PATH = os.path.join(HERE, "engine", "libsnake.so")

PARAM_NAMES = [
    "len",
    "health",
    "voro",
    "food",
    "mob",
    "trap",
    "starve",
    "head",
    "center",
    "urgency",
    "eat",
]
DEFAULT_PARAMS = {
    "len": 5.0,
    "health": 0.25,
    "voro": 1.8,
    "food": 9.0,
    "mob": 32.0,
    "trap": 30.0,
    "starve": 60.0,
    "head": 0.5,
    "center": 0.5,
    "urgency": 1.5,
    "eat": 45.0,
}

DIRS = {0: "up", 1: "down", 2: "left", 3: "right"}
MOVE_DELTAS = {"up": (0, 1), "down": (0, -1), "left": (-1, 0), "right": (1, 0)}

_lib = None
_lib_error = None


def _load_library() -> None:
    global _lib, _lib_error
    try:
        lib = ctypes.CDLL(LIB_PATH)
        lib.bs_decide.restype = ctypes.c_int
        lib.bs_decide.argtypes = [
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int,
        ]
        lib.bs_set_params.restype = None
        lib.bs_set_params.argtypes = [
            ctypes.POINTER(ctypes.c_double),
            ctypes.c_int,
        ]
        for name, restype in (
            ("bs_last_depth", ctypes.c_int),
            ("bs_last_nodes", ctypes.c_ulonglong),
            ("bs_last_value", ctypes.c_double),
        ):
            fn = getattr(lib, name, None)
            if fn is not None:
                fn.restype = restype
        _lib = lib
        _lib_error = None
    except OSError as exc:  # pragma: no cover - depends on build environment
        _lib = None
        _lib_error = str(exc)


_load_library()


def set_params(params: dict[str, float]) -> None:
    merged = dict(DEFAULT_PARAMS)
    merged.update(params)
    if _lib is not None:
        arr = (ctypes.c_double * len(PARAM_NAMES))(
            *[float(merged[name]) for name in PARAM_NAMES]
        )
        _lib.bs_set_params(arr, len(PARAM_NAMES))


def _load_params_file() -> None:
    path = os.environ.get("SNAKE_PARAMS", os.path.join(HERE, "params.json"))
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if isinstance(data, dict):
            set_params(data)
    except Exception:
        pass


_load_params_file()


def _state_arrays(state: dict[str, Any]):
    board = state["board"]
    width = int(board["width"])
    height = int(board["height"])
    snakes = board.get("snakes") or []
    if not snakes:
        return None

    you = state.get("you")
    if not you:
        you = snakes[0]
    my_id = you.get("id")

    mine = None
    opp = None
    for snake in snakes:
        if snake.get("id") == my_id:
            mine = snake
        elif opp is None:
            opp = snake
    if mine is None:
        mine = snakes[0]
    if opp is None:
        return None

    def cells(snake):
        return [int(p["y"]) * width + int(p["x"]) for p in snake.get("body", [])]

    my_body = cells(mine)
    opp_body = cells(opp)
    food = [int(p["y"]) * width + int(p["x"]) for p in board.get("food", [])]
    if not my_body or not opp_body:
        return None
    return {
        "width": width,
        "height": height,
        "my_health": int(mine.get("health", 100)),
        "my_body": my_body,
        "my_len": len(my_body),
        "opp_health": int(opp.get("health", 100)),
        "opp_body": opp_body,
        "opp_len": len(opp_body),
        "food": food,
        "turn": int(state.get("turn", 0)),
    }


def _move_safe(arr: dict[str, Any], move: str) -> bool:
    """Cheap guard against returning an immediately suicidal move."""
    width = arr["width"]
    height = arr["height"]
    head = arr["my_body"][0]
    dx, dy = MOVE_DELTAS[move]
    x, y = head % width + dx, head // width + dy
    if not (0 <= x < width and 0 <= y < height):
        return False
    target = y * width + x

    counts: dict[int, int] = {}
    for body in (arr["my_body"], arr["opp_body"]):
        for cell in body:
            counts[cell] = counts.get(cell, 0) + 1
    # movement removes one tail segment from every snake before collisions
    for body in (arr["my_body"], arr["opp_body"]):
        tail = body[-1]
        counts[tail] -= 1
        if counts[tail] == 0:
            del counts[tail]
    return counts.get(target, 0) == 0


def choose_move(
    state: dict[str, Any],
    think_ms: int | None = None,
    params: dict[str, float] | None = None,
) -> str:
    arr = _state_arrays(state)
    if arr is None:
        return "up"

    if _lib is None or arr["width"] * arr["height"] > 126:
        import fallback

        return fallback.choose_move(state)

    if think_ms is None:
        base = int(os.environ.get("SNAKE_THINK_MS", "280"))
        timeout = int((state.get("game") or {}).get("timeout", 500) or 500)
        think_ms = max(40, min(base, timeout - 120))
    max_turns = int((state.get("game") or {}).get("maxTurns", 5000) or 5000)

    IntArray = ctypes.c_int * arr["my_len"]
    OppArray = ctypes.c_int * arr["opp_len"]
    FoodArray = ctypes.c_int * max(1, len(arr["food"]))
    my_arr = IntArray(*arr["my_body"])
    opp_arr = OppArray(*arr["opp_body"])
    food_vals = arr["food"] or [0]
    food_arr = FoodArray(*food_vals)

    param_arr = None
    if params is not None:
        merged = dict(DEFAULT_PARAMS)
        merged.update(params)
        param_arr = (ctypes.c_double * len(PARAM_NAMES))(
            *[float(merged[name]) for name in PARAM_NAMES]
        )

    move = _lib.bs_decide(
        arr["width"],
        arr["height"],
        arr["my_health"],
        my_arr,
        arr["my_len"],
        arr["opp_health"],
        opp_arr,
        arr["opp_len"],
        food_arr,
        len(arr["food"]),
        arr["turn"],
        think_ms,
        max_turns,
        param_arr,
        len(PARAM_NAMES) if param_arr is not None else 0,
    )
    result = DIRS.get(move)
    if result is None or not _move_safe(arr, result):
        import fallback

        return fallback.choose_move(state)
    return result


def get_last_search() -> dict[str, Any]:
    if _lib is None or not hasattr(_lib, "bs_last_depth"):
        return {}
    return {
        "depth": int(_lib.bs_last_depth()),
        "nodes": int(_lib.bs_last_nodes()),
        "value": float(_lib.bs_last_value()),
    }


def get_lib_status() -> dict[str, Any]:
    return {
        "engine": "cpp" if _lib is not None else "python-fallback",
        "error": _lib_error,
    }
