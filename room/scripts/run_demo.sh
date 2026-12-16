#!/usr/bin/env bash
# Live Room demo: starts a REAL local nats-server (JetStream on), runs the
# demo example against it, and stops the server. Nothing is simulated.
set -euo pipefail
cd "$(dirname "$0")/.."

NATS_BIN="${ROOM_NATS_BIN:-../tools/nats-server/nats-server}"
PORT="${DEMO_PORT:-4223}"
STORE="$(mktemp -d /tmp/room-demo-js.XXXXXX)"

"$NATS_BIN" -a 127.0.0.1 -p "$PORT" -js -sd "$STORE" &
NATS_PID=$!
trap 'kill $NATS_PID 2>/dev/null || true; rm -rf "$STORE"' EXIT

for i in $(seq 1 50); do
  if (exec 3<>"/dev/tcp/127.0.0.1/$PORT") 2>/dev/null; then break; fi
  sleep 0.2
done

export PATH="$HOME/.cargo/bin:$PATH"
NATS_URL="nats://127.0.0.1:$PORT" cargo run --quiet --example demo
