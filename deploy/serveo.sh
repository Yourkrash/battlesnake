#!/usr/bin/env bash
# Keep an HTTPS tunnel to the local Battlesnake server alive.
#
# Anonymous tunnels get a random URL that changes on every reconnect.  To get a
# stable URL, register this machine's SSH key at https://console.serveo.net and
# set SERVEO_NAME to the subdomain you want:
#
#   SERVEO_NAME=vamn-duels-2026 ./deploy/serveo.sh
#
# Then point the arena snake at https://vamn-duels-2026.serveo.net
set -u

PORT="${PORT:-8000}"
NAME="${SERVEO_NAME:-}"
if [ -n "$NAME" ]; then
    REMOTE="$NAME:80"
else
    REMOTE="80"
fi

while true; do
    echo "[serveo] $(date -Is) remote=$REMOTE local=localhost:$PORT"
    ssh -o StrictHostKeyChecking=no \
        -o ServerAliveInterval=20 \
        -o ServerAliveCountMax=3 \
        -o ExitOnForwardFailure=yes \
        -R "$REMOTE:localhost:$PORT" serveo.net
    echo "[serveo] $(date -Is) disconnected, reconnecting in 2s"
    sleep 2
done
