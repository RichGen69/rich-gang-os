# Agentic Workflows — with a real human-approval gate

Machine-readable workflow definitions (`defs/*.yaml`) executed by
`run_workflow.py`. Every run writes a full JSON trace to
`traces/<workflow>/<run_id>.json`. Step outcomes are honest by
construction: a step that cannot run says NOT_READY, a designed stop
says GATED / REJECTED / DENIED — never a dressed-up pass.

## The human approval gate (RICHARD_APPROVAL_REQUIRED)

This is a mechanism, not a placeholder state:

1. A step prepares a gated action and puts `{action, params}` in the
   run context.
2. The gate step builds an **approval request** — including
   `params_hash`, the SHA-256 of the canonical JSON of the exact
   action + parameters — writes it to `state/requests/`, and **halts
   the run** in state `AWAITING_HUMAN_APPROVAL` (runner exit code 3).
3. A human, out-of-band, reviews the request and signs it with
   `human_approve.py`, producing an **approval artifact**. The
   signature is Ed25519 (RFC 8032) over a canonical string binding
   action, params hash, workflow, run, gate step, nonce, and expiry.
4. `run_workflow.py --resume <run_id> --artifact <file>` verifies:
   signature under the configured operator public key; signer
   fingerprint; action/params/run/nonce match this gate exactly;
   not expired; **nonce never consumed before** (single-use — the
   nonce is burned on pass, so a replayed artifact is DENIED).
   Any failure, or no artifact at all, ends the run **DENIED** with
   the reason in the trace.

The runner holds **only the public key**. It cannot sign and
therefore cannot pass its own gate. The only signing key in this
environment is a **LOCAL DEMO operator key** generated in the sandbox
(`state/demo_keys/`, with its own custody README): a stand-in that
lets the flow be exercised end-to-end. It is **not** the real
operator's key, and an approval signed with it is **not** the real
operator's approval of any real action. Every trace records the key
fingerprint and this custody label. Crypto is pinned by the RFC 8032
known-answer vectors (`test_approval.py`, 13 tests: both RFC vectors
byte-exact + the full denial matrix — missing / tampered params /
wrong key / wrong run / expired / replayed nonce / forged signature).

The same gate pattern guards, in these workflows: the arbitrage
paper-execution step, the vault contract-deployment step, and the
vault sweep (an above-threshold funds movement, even in test tokens).

## The workflows

| Def | What it does | Recorded runs (traces/) |
|---|---|---|
| `arbitrage_execution.yaml` | Live detect (real public data) → independent math re-verification → plan → **HUMAN GATE** → paper execute → report | `arb-denied-1` — halted at gate, resumed with no artifact → **DENIED**. `arb-approved-1` — halted, signed by demo key, resumed → **APPROVED**, paper step recorded PAPER_NO_FILL (approved plan was net-negative; approval authorizes, it does not compel) → COMPLETED |
| `vault_sweep.yaml` | Local anvil → prepare vault deployment → **HUMAN GATE** → deploy + seed → read state → policy gate (threshold/pause/halt) → **HUMAN GATE** → sweep → audit record | `vault-demo-1` — both gates approved via demo key; real local deployment; sweep moved 1,000,000,000 raw mUSDC (1000 test tokens) to the owner; audit chain advanced; anvil stopped |
| `danny_self_upgrade.yaml` | Allowlist-bounded self-upgrade (mirrors the app Danny design): propose → bounds check → snapshot → apply → append-only log; a second, out-of-bounds proposal is exercised and must be refused | `danny-demo-1` — curiosity 0.6 → 0.75 applied, snapshotted, logged; risk_appetite → 0.95 **REJECTED** (bound 0.5), profile untouched |
| `danny_rollback.yaml` | Restore a snapshot; the rollback itself is appended to the same log (history never rewritten) | `danny-rollback-1` — profile restored to v0, rollback on record |
| `voice_session.yaml` | Load the voice stack's real config → session plan | `voice-demo-1` — stopped **GATED** at the provider-key gate, naming all 8 missing env vars (LIVEKIT_URL … OPENAI_API_KEY). The session-plan step never ran. No agent can pass this gate; the keys are the operator's |

## Running

    python3 operator_keygen.py state/demo_keys     # demo key (once)
    python3 run_workflow.py defs/arbitrage_execution.yaml
    # -> halts at the gate (exit 3), request in state/requests/
    python3 human_approve.py --request state/requests/<req>.json \
        --secret state/demo_keys/operator_secret.hex \
        --out state/artifacts/<req>.approval.json
    python3 run_workflow.py defs/arbitrage_execution.yaml \
        --resume <run_id> --artifact state/artifacts/<req>.approval.json

    python3 -m unittest test_approval              # gate + crypto tests
