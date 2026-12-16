#!/usr/bin/env bash
# Killswitch exercise harness — local only.
# Runs all five stages, collects out/evidence.json, and exits
# non-zero if any stage fails. It never writes killswitch_report.json:
# a passing harness is evidence for a future report, not the report.
# The report itself is written only by a separate, explicit step
# (see write_report.py), never by this runner.
# Usage: bash run.sh   (from anywhere; paths are resolved from this file)
set -u
cd "$(dirname "$0")"
HARNESS_DIR="$PWD"
ROOT="$(dirname "$HARNESS_DIR")"
OUT="$HARNESS_DIR/out"
mkdir -p "$OUT"

export PATH="$HOME/.cargo/bin:$HOME/.foundry/bin:$PATH"
if [ -f "$HOME/workspace/flutter_env.sh" ]; then
  # shellcheck disable=SC1091
  source "$HOME/workspace/flutter_env.sh" 2>/dev/null || true
fi

VAULT_PASS=fail
ROOM_PASS=fail
DAEMON_PASS=fail
NATS_PASS=fail
PERSISTENT_PASS=fail

echo "=== stage 1: vault (Foundry, local EVM) ==="
if (cd "$ROOT/vault" && forge test --match-contract KillswitchExerciseTest > "$OUT/vault.log" 2>&1); then
  VAULT_PASS=pass
fi
tail -5 "$OUT/vault.log"

echo "=== stage 2: room (cargo, in-memory transport) ==="
if (cd "$ROOT/room" && cargo test --test killswitch_exercise > "$OUT/room.log" 2>&1); then
  ROOM_PASS=pass
fi
tail -8 "$OUT/room.log"

echo "=== stage 3: daemon (rga_state SIGTERM / restart) ==="
if (cd "$ROOT/rga_state" && cargo build > "$OUT/daemon-build.log" 2>&1); then
  if python3 "$HARNESS_DIR/daemon_check.py" "$ROOT/rga_state/target/debug/rga_state" "$ROOT/rga_state" "$OUT/daemon.json" > "$OUT/daemon.log" 2>&1; then
    DAEMON_PASS=pass
  fi
else
  echo "rga_state build failed; see $OUT/daemon-build.log" >> "$OUT/daemon.log"
fi
cat "$OUT/daemon.log" 2>/dev/null | head -40

echo "=== stage 4: room over real NATS JetStream ==="
# The jetstream test SKIPS (and exits 0) if the vendored nats-server
# binary is missing — a skip is NOT a pass, so check for it explicitly.
if (cd "$ROOT/room" && cargo test --test jetstream_integration > "$OUT/nats.log" 2>&1); then
  if grep -q "SKIP" "$OUT/nats.log"; then
    echo "nats stage SKIPPED (binary missing) — marking fail, not pass" | tee -a "$OUT/nats.log"
  elif grep -q "1 passed" "$OUT/nats.log"; then
    NATS_PASS=pass
  fi
fi
tail -8 "$OUT/nats.log"

echo "=== stage 5: persistent halt survives daemon restart (anvil) ==="
if python3 "$HARNESS_DIR/persistent_halt_check.py" "$ROOT/vault" "$ROOT/rga_state" "$ROOT/rga_state/target/debug/rga_state" "$OUT/persistent.json" > "$OUT/persistent.log" 2>&1; then
  PERSISTENT_PASS=pass
fi
tail -20 "$OUT/persistent.log"

echo "=== evidence bundle ==="
python3 "$HARNESS_DIR/collect.py" "$OUT" "$VAULT_PASS" "$ROOM_PASS" "$DAEMON_PASS" "$NATS_PASS" "$PERSISTENT_PASS" > "$OUT/collect.log" 2>&1
COLLECT_RC=$?
cat "$OUT/collect.log"
echo "vault=$VAULT_PASS room=$ROOM_PASS daemon=$DAEMON_PASS nats=$NATS_PASS persistent=$PERSISTENT_PASS"
exit $COLLECT_RC
