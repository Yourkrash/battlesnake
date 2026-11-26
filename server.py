"""Battlesnake HTTP API server.

Endpoints used by arena.battlesnake.com:
    GET  /        -> snake metadata
    POST /start   -> 200
    POST /move    -> {"move": "up|down|left|right"}
    POST /end     -> 200
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import bot

HERE = os.path.dirname(os.path.abspath(__file__))
LIB_PATH = os.path.join(HERE, "engine", "libsnake.so")
ENGINE_CPP = os.path.join(HERE, "engine", "engine.cpp")

METADATA = {
    "apiversion": "1",
    "author": os.environ.get("SNAKE_AUTHOR", "vamn"),
    "color": os.environ.get("SNAKE_COLOR", "#4f9d69"),
    "head": "default",
    "tail": "default",
    "version": "1.0.0",
}


def ensure_engine() -> None:
    if os.path.exists(LIB_PATH):
        return
    if not os.path.exists(ENGINE_CPP):
        return
    compiler = os.environ.get("CXX", "g++")
    try:
        subprocess.run(
            [
                compiler,
                "-O3",
                "-std=c++17",
                "-shared",
                "-fPIC",
                ENGINE_CPP,
                "-o",
                LIB_PATH,
            ],
            check=True,
            timeout=60,
        )
        bot._load_library()
        print("built C++ engine", file=sys.stderr)
    except Exception as exc:  # pragma: no cover
        print(f"engine build failed, using Python fallback: {exc}", file=sys.stderr)


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "battlesnake/1.0"

    def _send(self, code: int, payload=None) -> None:
        if payload is None:
            body = b""
        else:
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        self.send_response(code)
        if body:
            self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            self.wfile.write(body)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return {}

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        if path in ("/", "/health", "/ping"):
            self._send(200, METADATA)
        else:
            self._send(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        data = self._read_json()
        if path in ("/start", "/end"):
            self._send(200, {})
            return
        if path in ("/move", "/"):
            started = time.perf_counter()
            try:
                move = bot.choose_move(data)
            except Exception as exc:  # pragma: no cover - defensive
                print(f"move error: {exc}", file=sys.stderr)
                move = "up"
            elapsed = (time.perf_counter() - started) * 1000.0
            if os.environ.get("SNAKE_LOG"):
                print(
                    f"turn={data.get('turn')} move={move} engine={elapsed:.1f}ms",
                    file=sys.stderr,
                )
            self._send(200, {"move": move})
            return
        self._send(404, {"error": "not found"})

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        if os.environ.get("SNAKE_LOG"):
            super().log_message(fmt, *args)


class SnakeHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128
    allow_reuse_address = True


def main() -> None:
    ensure_engine()
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "0.0.0.0")
    status = bot.get_lib_status()
    print(f"starting battlesnake on {host}:{port} engine={status['engine']}", file=sys.stderr)
    if status.get("error"):
        print(f"engine note: {status['error']}", file=sys.stderr)
    server = SnakeHTTPServer((host, port), Handler)
    server.serve_forever()


if __name__ == "__main__":
    main()
