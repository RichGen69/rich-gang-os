# Rich Gang OS — standalone build from the 2026-10-23 paste

> **FOR SALE — $10,000 cash flat each, no earnout.** The Rich Gang OS
> tree is for sale (https://vertosmarket.com/project/cmxk0hve80av27rl6jg9dl12b),
> and the Solana programs in this tree are listed separately
> (https://vertosmarket.com/project/cmxk0jt3h0avh7rl631o5gab1).
> What transfers: IP/copyright assignment and repository transfer.
> Public viewing is not a license: no open-source license, no rights to
> use, copy, or commercialise granted by viewing. Contracts are
> unaudited and undeployed — full disclosures in each listing.
> Contact: 33richchosen@gmail.com

## Rights reserved

© Rich Gang AI Productions. All rights reserved. Viewing this repository grants no right to use the code, IP, characters, brand, or artwork. Those rights transfer only through a sale.

Live demo — JEET WICK: https://muse.ai/s/jeet-wick-demo-xnv6xkstuxdjd1/kiRb6hHNRP7lMxIKRUdgkMvN2SY5jv4mPN8aIQK5wCA · RICH GANG: THE ROOM (18+): https://muse.ai/s/rich-gang-the-room-demo-kb6xhudxrxauxyxo/A9lFQj69_DMkAHQ6RWVci3zGCsFVhYMtJkUqEX_5YuU

**What this is.** Richard pasted a NATS JetStream architecture (Danny Rust
daemon + "The Room" Rust control plane + Aquarius voice stack), a subject
schema, a *truncated* Rust Room snippet, Python voice code, three mutually
inconsistent latency tables, a Solidity USDC vault, a D1–D8 defect table,
and an "OMNI-SOVEREIGN" Danny persona. The gap audit of that paste lives at
`rich_gang_ai/docs/GAP_AUDIT_NATS_ROOM_VAULT_2026-10-23.md` (verbatim paste:
`rich_gang_ai/docs/PASTE_NATS_ROOM_VAULT_2026-10-23.md`).

This tree is the completion, built **standalone**: nothing here is merged
into the verified Rich Gang AI app (`rich_gang_ai/`), nothing is deployed,
no live provider was called, no real funds exist anywhere in it, and every
identifier that would be a secret or a provider ID is an env placeholder
marked as such.

```
rich_gang_os/
  room/      Rust — The Room control plane (complete crate, real NATS)
  vault/     Solidity — DannyAISweepVault (completed, Foundry, local EVM)
  voice/     Python — voice stack (one canonical worker) + Flutter view
  persona/   Pasted Danny refusal policy (machine-readable) + mapping doc
  tools/     nats-server v2.10.22 binary (vendored for local runs)
```

## FUNCTIONALITY LEDGER

"100% functional" is claimed ONLY where this table says
RUNNING-DEMONSTRATED. Everything gated is listed with the exact thing it
is gated on.

| Component | State | Evidence / gate |
|---|---|---|
| Room core (registry, capabilities, routing, halt, state, reaping) | **RUNNING-DEMONSTRATED** | `room/tests/core_tests.rs` 10/10 + live demo |
| Room signature layer (Ed25519 envelope, replay + seq watermark) | **RUNNING-DEMONSTRATED** | core/fix tests + demo steps 8–9 |
| Room over real NATS + JetStream shadow persistence | **RUNNING-DEMONSTRATED** | `tests/jetstream_integration.rs` spawns the real vendored nats-server; demo reads the chain back out of JetStream and verifies it (17 events) |
| HumanApproval service (Room) | **RUNNING-DEMONSTRATED** | `tests/approval_tests.rs` 7/7 + demo step 10 over the wire |
| room-server binary | **TESTS-PASS** (boots in-process in demo/integration; the standalone binary shares the same `RoomServer::start` path) | `cargo build` green |
| Vault contract | **TESTS-PASS** (local EVM) | Foundry: **39/39**, incl. two-step proposal suite |
| Voice Python package (config/pipeline/instrumentation/health/orchestrator/bridge/transport/worker modules) | **TESTS-PASS** | unittest **26/26**; all modules import with zero env and zero SDKs |
| Voice worker process | **CODE-COMPLETE-NOT-RUN** | Entry point fails *explicitly* without SDKs (`ImportError: livekit.agents is required…`) and config fails explicitly naming missing env — correct behaviour, demonstrated. **GATED-ON-RICHARD:** LiveKit Cloud account + `LIVEKIT_URL/API_KEY/API_SECRET`, Deepgram key, Cartesia or ElevenLabs key, LiveAvatar key + avatar ID, and real provider voice IDs (the paste's `danny-v1-male-us-mid` / `danny-male-us-mid` are invented — placeholders only) |
| Voice pipeline non-provider stages | **RUNNING-DEMONSTRATED** | Unit tests drive real local audio buffers through STT→LLM→TTS seams with injected test doubles (labelled as doubles, in test code only); barge-in cancel verified |
| LiveAvatar session/bridge | **CODE-COMPLETE-NOT-RUN** | Request shape unit-tested against a local mock transport (labelled double). **GATED-ON-RICHARD:** LiveAvatar API key + avatar ID |
| Flutter LiveAvatarView | **CODE-COMPLETE-NOT-RUN** | Null-safe rewrite; `dart format` parse-verified in-sandbox. Full type-check requires the app's pinned `livekit_client` on adoption. Not merged into flutter_app |
| Persona refusal policy | **CODE-COMPLETE** (data + docs) | `persona/danny_refusal_policy.json`; the pasted pytest spec is preserved **UNEXECUTED** (`persona_behavior_tests.py` — no model wired, no results claimed) |
| Live multi-agent mesh beyond localhost | **PARKED** | No server, TLS, or network exists to build it on; a pretend mesh would be mock infrastructure. Full plan — what a real mesh needs and the step that converts localhost to mesh — is `room/MESH_PLAN.md`. Gated on Richard's infrastructure choice (see open decision 6). |
| Vault deployment | **NOT DEPLOYED — BY DESIGN** | UNAUDITED. Needs a professional security audit + a key-custody decision (the paste's diagram names Privy TEE; no custody code exists) before any real funds |
| Privy TEE / RISC Zero (from the diagram) | **NOT BUILT** | Named in the paste's diagram only; no code existed or was supplied |

## FIX LEDGER — D1–D8 + audit extras

Every defect from the paste's table and the gap audit, accounted for.
Nothing silently vanished; D8 is the only item outside these trees.

| # | Defect | Disposition |
|---|---|---|
| D1 | Vault `_commit` used `abi.encodePacked` with dynamic bytes → hash collisions | **Verified already-fixed in the paste and KEPT**: payload hashed separately, all fields `abi.encode`d. Chain integrity across mixed sequences is test-proven (15-event staged sequence, all hashes distinct). |
| D2 | Dead honeypot key/modifier in the vault | **Fixed/verified absent**: no honeypot remnant, unused role, or dead modifier exists in the delivered contract (checked). |
| D3 | Guardian `address(0)` at deploy, halt-by-guardian silently dead until set | **Fixed**: guardian settable in constructor AND via approved GuardianChange proposal; the unset state is explicit state (`guardianSet()`), and `testFix_d3_guardian_unset_is_visible` proves the guardian halt path is dead while unset and live once set. |
| D4 | Daemon nonce-gap rule false-positives on same-batch sequential txs | **Fixed (Room)**: per-sender monotonic `seq` with a *watermark* rule — sequential same-batch messages and gaps pass; only at-or-below-watermark (true replay) fails. `fix_d4_sequential_same_batch_passes_and_replay_seq_fails`. (The original was in a daemon not present in this tree; the class is fixed where sequence handling lives here.) |
| D5 | Declared cap (`MAX_GAS_GWEI`) read but never enforced | **Fixed (Room)**: the Room declares no gas concept; its declared caps — issued capabilities and a per-agent intent rate cap (default 120/min, operator-configurable) — are enforced on the routing path. `fix_d5_declared_rate_cap_is_enforced_not_just_defined` (4th intent over a cap of 3 is refused and never delivered). The vault's declared caps are likewise enforced at the boundary, incl. split-spend evasion (below). |
| D6 | Event trigger fired on every log event, unfiltered | **Fixed (Room)**: shadow events republish to `room.triggers` ONLY for kinds the operator declared (`trigger_kinds`). Live demo: across registration/state/intent/approval/halt traffic, exactly one trigger fired — the declared `halt.executed`. `fix_d6_trigger_kinds_come_from_operator_declaration` + demo step 12. |
| D7 | HealthScore computed once at build time, shown forever | **Fixed (Voice)**: `voice/health.py` HealthMonitor — statuses are timestamped, reported "stale" (with `last_known`) past a 15s window, "unknown" before first measurement; 5s refresh cadence via injected probes. `test_health.py`: `test_fix_d7_health_goes_stale_after_window`, `test_fix_d7_refresh_updates_status`, `test_fix_d7_health_not_frozen_at_startup_value` + cadence/exception tests. Wired into the worker's avatar-state broadcasts. |
| D8 | `validate_registry.py` date parsing breaks on crt.sh formats | **Handed to the expansion build** — the tool is not part of this tree (it belongs to the paste's separate tooling, absent here). Named here so it cannot vanish; nothing in room/vault/voice depends on it. |
| Audit extra | Capability model unenforced: no signature code at all; registry writable by whoever can publish | **Fixed**: capabilities are ISSUED by the Room from operator config (`requested ∩ granted`); registration requires the operator-pinned Ed25519 key; every envelope is signature-verified; unsigned/forged/replayed messages are refused and shadow-logged. Demo steps 1–2, 8–9. |
| Audit extra | `auditState` conflated paused with halted | **Fixed**: distinct `isPaused` / `isHalted` fields; `testPauseIsDistinctFromHalt`. |
| Audit extra | `unpause()` erased halt history | **Fixed**: halt records are append-only (`haltRecords[]`, `haltCount`, last reason/time never cleared); lifting requires approved proposals and preserves history. `testFix_unpause_preserves_halt_history`. |
| Audit extra | Agent spend: $50/tx cap but NO aggregate cap — hot key drains in increments | **Fixed**: rolling-24h cap (default 200 USDC, hard-bounded 50–1,000) + lifetime counter; `testFix_daily_cap_split_spends_still_hit_cap` (8×25 still hits the wall). Above-cap spends need human approval on-chain. |
| Audit extra | `checkAndSweep` permissionless (anyone can force sweep timing) | **Fixed per Richard's directive**: restricted to owner/agent/guardian; funds still only ever to owner. `testFix_checkAndSweep_restricted_to_owner_agent_guardian`. |
| Audit extra | Agent key could halt as well as spend | **Kept as DELIBERATE, documented policy** (contract + vault README): halting moves no funds, a self-halting compromised agent is a safety feature; lifting the halt needs owner-approved proposals. |

## HUMAN APPROVAL — how it works (both layers)

**Room** (`room/src/approval.rs`): classes `halt_lift`, `cap_change`,
`threshold_change`, `agent_key_rotation`, `guardian_change`,
`sweep_above_cap`, `spend_above_cap`, `capability_grant`. An agent files a
signed request (`room.approval.request`) → PENDING → cannot execute. Only
the **human operator key** (pinned in operator config; held by no agent;
even the Room's own key is rejected) can decide
(`room.approval.decision`). Approvals are hash-bound to the exact
requested action, single-use, and expire (default 15 min; silence =
denied). Execution consumes the approval and runs the STORED parameters.
Requests, decisions, rejected decision attempts, and consumptions are all
in the shadow chain. Capability grants are applied by the Room itself at
consume time.

**Vault** (`vault/contracts/DannyAISweepVault.sol`): the same pattern
on-chain — `propose → approveProposal (owner only) → executeProposal`
(consumes once, executes only stored params, block-based expiry 7200).
Small spends and all halts stay immediate: approval gates *lifting* a
halt, never imposing one.

## Latency: targets vs measured

The paste contained THREE inconsistent end-to-end budgets (~650–850 ms,
~550–750 ms, ≤570 ms). All three are reproduced in
`voice/LATENCY_BUDGETS.md` and labelled **UNVERIFIED TARGETS — never
measured**; their inconsistency is noted there, not smoothed over.

What HAS been measured, locally, in this sandbox (labelled as such):
the live Room demo completes its full 22-check run — two registrations,
heartbeats, state, intent round-trips, approval lifecycle, halt, and a
17-event JetStream read-back + chain verification — in **~1.3 s wall
clock** on localhost. That is a local functional measurement, NOT a
voice-pipeline latency figure; no STT/LLM/TTS stage has ever run here
(no provider keys), so no per-stage voice latency is claimed anywhere.

## How to run everything

```bash
# Room — build + tests (includes a real nats-server integration test)
cd room && cargo build && cargo test

# Room — live end-to-end demo (starts the vendored nats-server itself)
room/scripts/run_demo.sh

# Vault — local EVM tests (Foundry; ~/.foundry/bin on PATH)
cd vault && forge test

# Voice — unit tests (stdlib only)
cd voice && python3 -m unittest discover -s tests
```

## Open decisions for Richard

1. **Persona register**: ~~the paste's calm operator Danny vs the app's
   unfiltered/unhinged Danny~~ — **RESOLVED 2026-10-30 by Richard's
   delegation ("Do it for me"), reversible on his word: DUAL REGISTER.**
   The OS tree's Danny daemon keeps the paste's operator register; the
   app's Danny keeps his unfiltered register, untouched. Both share the
   refusal-code core and human-approval supremacy. Record:
   `persona/PERSONA_MAPPING.md` + `persona/danny_refusal_policy.json`
   (`register_resolution`).
2. **Merge or keep separate**: this OS tree vs the verified app. Built
   standalone on purpose; any merge is a separate, gated decision.
3. **Vault**: professional audit + key-custody answer (Privy TEE is a
   diagram label, not a system) before deployment or real funds are
   even discussable.
4. **Provider keys** for the voice stack (see the ledger's GATED rows) —
   and a real Cartesia/ElevenLabs voice ID for Danny, chosen from an
   actual account; the paste's voice IDs are invented.
5. **Tokio/NATS in the app**: the app's tokio design doc still says
   nothing in the app needs it; this tree proves the server-side design
   works locally, which is evidence for — not a reversal of — that call.
6. **NATS mesh beyond localhost**: **PARKED 2026-11-14, pending
   Richard's infrastructure choice.** No server, TLS, or network exists
   to build it on, and a pretend mesh would be mock infrastructure.
   The plan is written and ready (`room/MESH_PLAN.md`): NATS server
   with TLS + auth, 3-node JetStream cluster topology, subject schema
   v1.0 unchanged, operator-key distribution, firewall/port
   requirements, and the concrete step that turns the current localhost
   setup into a mesh. Reversible / re-openable on his word; parking it
   changes nothing that currently runs.

## Expansion build (2026-10-23, later still) — contracts / pipelines / arbitrage / workflows

Added in a parallel workstream under Richard's "Build smart contracts,
execute pipelines and execute logistics arbitrage, and give an agentic
workflows" + "Fix all that" + "Enable human approval" directives. Full
record: `EXPANSION_REPORT.md`. Nothing here is deployed, no real funds,
no live trading — local execution and PAPER observation only.

- **contracts/** — `AgentEscrow` (milestone escrow: hash-committed
  conditions, dispute lock → owner/guardian resolution, timeout refund)
  and `ArbitrageExecutor` (allowlisted tokens + configured-adapter-only
  execution — with no adapter configured, which is every real venue in
  this environment, execution is REFUSED; per-trade + rolling-24h caps;
  halt latch + append-only halt history mirroring the vault's fixed
  policies, boundary-tested). Foundry **31/31** tests. Both contracts:
  UNAUDITED, NOT DEPLOYED, NOT FOR REAL FUNDS.
- **tools/fix_d8_dateparse/** — **D8 FIXED** (the one D-item the main
  build handed off as open): tolerant ISO-8601 parser for crt.sh's
  subsecond/timezone formats + a validator that reports a bad record
  instead of hard-failing the domain. **19/19** tests incl. a live
  crt.sh fixture fetched from this sandbox.
- **arbitrage/** — logistics-aware spread engine over REAL keyless
  public data (Coinbase, Kraken, Binance.US, KuCoin, OKX reached;
  Gemini timed out via the HTTP client in the recorded run). First
  window: 8 cycles, 87 quotes, **zero net-positive routes** — best
  route −$2.46 net at $1,000 after fees + withdrawal logistics. PAPER
  fills only; no order path exists.
- **workflows/** — YAML workflow defs + runner with the
  RICHARD_APPROVAL_REQUIRED gate as a real mechanism at the workflow
  layer (complements the Room/vault layers above): Ed25519-signed,
  hash-bound, single-use, expiring approval artifacts; the runner
  holds only the public key and cannot sign. Recorded traces: arbitrage
  run DENIED with no artifact; arbitrage run APPROVED via the LOCAL
  DEMO operator key (sandbox stand-in — NOT Richard's key or approval)
  → PAPER_NO_FILL; vault sweep on local anvil passing BOTH gates
  (deploy + sweep) and moving 1000 test tokens; Danny self-upgrade
  applied in-bounds + out-of-bounds proposal REJECTED + rollback;
  voice session stopped GATED at the provider-key gate (8 env vars
  named).
- **pipelines/** — the tree's pipeline as config + a runner that
  executes every stage for real and reports NOT_READY honestly when a
  stage's prerequisites are absent. Run `20261023T222340Z`:
  **8/8 stages PASSED** (contracts, vault, Room tests, Room demo,
  voice, D8, approval-gate, arbitrage smoke) with artifact hashes —
  `pipelines/runs/20261023T222340Z/report.md`.
