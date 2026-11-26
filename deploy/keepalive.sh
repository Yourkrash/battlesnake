#!/usr/bin/env bash
# Prevent free tunnel relays from expiring during idle periods.
#
#   ./deploy/keepalive.sh https://your-snake.example.com
#
# Ping the public URL every INTERVAL seconds (default 120).  Point it at the
# tunnel URL, not at localhost, so the request actually travels through the
# relay and counts as tunnel traffic.
set -u

URL="${1:?usage: keepalive.sh https://your-public-snake-url}"
INTERVAL="${INTERVAL:-120}"

while true; do
    if ! curl -fsS --max-time 10 "$URL/health" >/dev/null 2>&1; then
        echo "[keepalive] $(date -Is) miss $URL"
    fi
    sleep "$INTERVAL"
done
