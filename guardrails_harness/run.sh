#!/usr/bin/env bash
# Guardrails harness — local only.
# Runs the suites named in GUARDRAILS.md, evaluates the 12
# guardrails from their logs, and writes out/evidence.json.
# It never writes guardrails_report.json: that is the separate,
# explicit write_report.py step, which refuses unless all 12 pass.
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

echo "=== stage 1: room approval ==="
(cd "$ROOT/room" && cargo test --test approval_tests > "$OUT/room_approval.log" 2>&1) || true
grep -E "test result" "$OUT/room_approval.log" | tail -2

echo "=== stage 2: room core + fix ==="
(cd "$ROOT/room" && cargo test --test core_tests --test fix_tests > "$OUT/room_core.log" 2>&1) || true
grep -E "test result" "$OUT/room_core.log" | tail -4

echo "=== stage 3: vault (Foundry, local EVM) ==="
(cd "$ROOT/vault" && forge test > "$OUT/vault.log" 2>&1) || true
tail -3 "$OUT/vault.log"

echo "=== stage 4: workflows approval (Python unittest) ==="
(cd "$ROOT" && python3 -m unittest workflows.test_approval -v > "$OUT/workflows.log" 2>&1) || true
tail -3 "$OUT/workflows.log"

echo "=== stage 5: voice config/health (Python unittest) ==="
(cd "$ROOT" && python3 -m unittest discover -s voice/tests -v > "$OUT/voice.log" 2>&1) || true
tail -3 "$OUT/voice.log"

echo "=== stage 6: rga_state (cargo) ==="
(cd "$ROOT/rga_state" && cargo test > "$OUT/rga_state.log" 2>&1) || true
grep -E "test result" "$OUT/rga_state.log" | tail -2

echo "=== stage 7: static local-only checks (G10) ==="
python3 "$HARNESS_DIR/static_check.py" "$ROOT" "$OUT/static.json" > "$OUT/static.log" 2>&1 || true
cat "$OUT/static.log"

echo "=== evaluate guardrails ==="
python3 "$HARNESS_DIR/evaluate.py" "$OUT" > "$OUT/evaluate.log" 2>&1
EVAL_RC=$?
cat "$OUT/evaluate.log"
exit $EVAL_RC
