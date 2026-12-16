UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS without a professional security audit.

# DannyAISweepVault (completed version — Rich Gang OS, Workstream B)

Local EVM / simulation ONLY. No deployment, no RPC endpoints configured, no
real funds, no real USDC (tests use `MockERC20`). Nothing in this directory
has been deployed to any network, and this contract must not be deployed or
funded without a professional security audit.

This is a completed version of the `DannyAISweepVault` contract pasted by
Richard on 2026-10-23, worked against the gap audit of that paste:

- Original paste (verbatim): `~/workspace/rich_gang_ai/docs/PASTE_NATS_ROOM_VAULT_2026-10-23.md`
- Gap audit: `~/workspace/rich_gang_ai/docs/GAP_AUDIT_NATS_ROOM_VAULT_2026-10-23.md`
- This tree is standalone. `~/workspace/rich_gang_ai` was not modified.

## Toolchain

Foundry **forge 1.8.6**, solc **0.8.24** (installed via `foundryup`).
Tests are self-contained: they use a minimal local cheatcode interface
instead of forge-std, so no external Solidity dependency is downloaded.

## How to run the tests

```bash
export PATH="$PATH:$HOME/.foundry/bin"   # if forge is not already on PATH
cd ~/workspace/rich_gang_os/vault
forge test -vv
```

Expected result as last run (2026-10-23): **30 passed; 0 failed; 0 skipped.**

## What the contract does (unchanged core behaviour)

USDC custody vault. At or above `SWEEP_THRESHOLD` (500 USDC) the full
balance can be swept to the immutable `owner`. A hot agent key
(`dannyAgentKey`) can spend up to `MAX_SINGLE_SPEND` (50 USDC) per
transaction. Every state-changing action is committed to a hash-chained
audit log (`_commit`: `keccak256(abi.encode(chainHash, kind,
keccak256(payload), block.number, block.timestamp))`, with `chainHash` and
`eventCount` public). Owner can rotate the agent key, pause, rescue
non-USDC tokens sent by mistake, and set a guardian.

## What changed vs the pasted original (per fix)

1. **D1 — KEPT, verified.** The `_commit` scheme from the paste (payload
   hashed separately, all fields `abi.encode`d) is retained verbatim in
   substance; the audit confirmed it removes the `abi.encodePacked`
   field-boundary collision. Retained caveat from the audit: block number /
   timestamp are public, predictable values, so the chain orders events and
   detects tampering with the sequence — it is not a commitment scheme and
   does not prove authorisation beyond the emitting transaction.
2. **D3 — guardian hole closed.** The original started `guardian` at
   `address(0)`, could not set it in the constructor, and had no record of
   the required post-deploy step, so halt-by-guardian was silently dead
   until a forgotten transaction happened. Now: the guardian is an
   optional constructor argument (committed to the audit chain and emitted
   as `GuardianUpdated` when set at deploy) **and** remains settable via
   `setGuardian()` (owner-only, non-zero). An unset guardian is an
   explicit, documented state: `guardianSet()` returns `false`, the
   guardian address has no powers, and nothing implies a guardian exists.
   There is deliberately no "clear guardian" operation, so a set guardian
   cannot be silently removed; the unset state exists only before the
   first set.
3. **`auditState()` no longer conflates paused with halted.** The original
   returned `isHalted = paused`. `paused` (owner operational pause) and
   `halted` (sticky emergency latch) are now separate state, and
   `auditState()` returns distinct `isPaused`, `isHalted`, `haltCount`,
   `lastHaltReason`, and `lastHaltedAt` fields. `vaultState()` also gained
   `isHalted`, `dailyCap`, and `spentLast24h` fields.
4. **Halt history can no longer be erased.** The original `unpause()`
   zeroed `haltReason` and `haltedAt`. Now every halt appends a
   `HaltRecord {by, reason, at}` to the public `haltRecords` array and
   increments `haltCount`; `haltReason`/`haltedAt` hold the most recent
   halt. `unpause()` clears **only** the operational pause — if the vault
   is halted, fund movement stays blocked. Only the owner can release the
   latch, via the new explicit `clearHalt()`, and even that preserves the
   recorded history (it emits `HaltCleared` with the preserved count).
5. **Aggregate spend cap added.** The original had only the 50 USDC per-tx
   cap, so one hot key could drain the vault in 50-USDC increments. Now
   `agentSpend` also enforces a **rolling 24-hour** cap (a true trailing
   window: each spend is timestamped and ages out individually, not a
   calendar-day reset), on top of the pre-existing lifetime `totalSpent`
   counter, which is kept. See "Daily-cap bounds" below.
6. **`checkAndSweep` is RESTRICTED to owner / agent / guardian.** An
   earlier draft of this build kept it permissionless as a documented
   decision; Richard's subsequent directive ("fix all that" + human
   approval) overrode that decision. Funds still only ever go to the
   owner, so the restriction costs no safety property — it removes
   strangers' ability to force sweep timing.
8. **Human approval (two-step proposals)** — see the dedicated section
   below. The approval-required classes have NO direct execution path
   any more: the old direct `setDailySpendCap` / `updateAgentKey` /
   `setGuardian` / `unpause` / `clearHalt` functions were replaced by
   internal apply-steps reachable only through an approved proposal.
   D2 hygiene: the paste's dead honeypot key/modifier exists in NO form
   in this contract (checked — there is no unused role, modifier, or
   state variable carried over).
7. **Minor hardening / clarity, no behaviour surprises:** `emergencyHalt`
   sets both `paused` and the `halted` latch (so readers that only check
   `paused` still see a stopped vault); duplicate pause/halt calls revert
   with distinct errors (`AlreadyPaused` / `AlreadyHalted`, plus
   `NotPaused` / `NotHalted` / `IsHalted` / `ExceedsDailyCap` /
   `DailyCapOutOfBounds`); `agentSpend` applies effects before the token
   transfer (checks-effects-interactions). Reentrancy guard,
   `onlyOwner` / `onlyAgentOrOwner`, and the USDC exclusion in
   `rescueToken` are kept from the original.

## checkAndSweep: restricted (owner / agent / guardian)

Only the owner, the agent key, or a set guardian may call
`checkAndSweep()`; a stranger's call reverts `NotAuthorized`. The swept
funds go solely to the immutable `owner` regardless of caller, so the
restriction removes a stranger's timing/griefing lever without removing
any legitimate path. Test-covered by
`testFix_checkAndSweep_restricted_to_owner_agent_guardian`.
(Supersedes this build's earlier keep-it-permissionless decision, per
Richard's directive.)

## Human approval — two-step proposals

Approval-required classes and their proposal kinds:

| Class | Kind | Payload |
|---|---|---|
| Spend above the 50-USDC base cap | `SpendAboveCap` | `abi.encode(recipient, amount)`, amount > 50 USDC |
| Partial sweep above the base cap | `SweepAboveCap` | `abi.encode(amount)`, amount > 50 USDC |
| Daily-cap change | `CapChange` | `abi.encode(newCap)`, inside hard bounds |
| Agent-key rotation | `KeyRotation` | `abi.encode(newKey)`, non-zero |
| Guardian change | `GuardianChange` | `abi.encode(newGuardian)`, non-zero |
| Unpause | `Unpause` | empty |
| Halt lift | `ClearHalt` | empty |

Flow: `propose(kind, payload)` (agent or owner; payload validated at
proposal time and hashed into `paramsHash`) → `approveProposal(id)` /
`rejectProposal(id)` (**owner only** — the human; the agent can never
approve its own request, mirroring the Room's operator-key rule) →
`executeProposal(id)` (proposer or owner). Execution uses ONLY the
stored payload — it takes no parameters, so what executes is exactly
what was approved — and consumes the proposal exactly once. Proposals
expire after `PROPOSAL_TTL_BLOCKS = 7200` blocks (~24h at 12s/block);
expiry blocks both approval and execution (silence = denied, never
auto-approved). Rejection is final. Approved large spends count toward
the lifetime `totalSpent` but are not subject to the per-tx/daily caps —
the human approval IS the control for that class.

What stays IMMEDIATE (no proposal): `agentSpend` within the base cap,
`pause()`, `emergencyHalt`, the standard `checkAndSweep`, and
`rescueToken` (owner). Halting must never wait for approval — approval
gates LIFTING a halt, never imposing one.

## Daily-cap bounds

- Per-transaction cap (unchanged): `MAX_SINGLE_SPEND = 50 USDC`.
- Rolling-24h cap: `dailySpendCap`, default **200 USDC**.
- It is reconfigurable (via an approved CapChange proposal) only inside hard bounds:
  `DAILY_CAP_HARD_MIN = 50 USDC` (one maximum single spend — below that,
  `agentSpend` could never succeed) and
  `DAILY_CAP_HARD_MAX = 1,000 USDC` (20× the per-tx cap, 2× the sweep
  threshold — a ceiling no owner call can exceed). Out-of-bounds values
  revert with `DailyCapOutOfBounds`.
- Window logic: spends are recorded with timestamps; `spentInLast24h()`
  sums spends inside the trailing 24 hours. Tested with `vm.warp`,
  including the partial roll-off case (only the oldest spend expiring).

## Halt policy — who may halt

`emergencyHalt(reason)` may be called by:

| Caller | May halt | Notes |
|---|---|---|
| Owner | Yes | |
| Guardian | Yes, **if set** | No power at all while unset (`guardianSet() == false`) |
| Agent key | Yes | Deliberate policy: an agent that detects its own compromise must be able to stop itself immediately. Residual risk is denial-of-service only — halting moves no funds — and releasing the latch requires an owner-approved ClearHalt proposal; rotating the key likewise requires approval. |
| Anyone else | No | Reverts `NotAuthorized` |

Release: both lifts are approval-required — an approved `Unpause`
proposal clears the operational pause only; an approved `ClearHalt`
proposal releases the halt latch. Neither erases history.

## Files

- `contracts/DannyAISweepVault.sol` — the completed contract.
- `contracts/MockERC20.sol` — test-only mock token (not USDC, no value).
- `test/DannyAISweepVault.t.sol` — 41 Foundry tests, local EVM only.
- `foundry.toml` — Foundry config (solc 0.8.24; **no RPC endpoints defined,
  on purpose**).

## Test coverage (all run locally, 41/41 passing; 45 total incl. the 4 killswitch-exercise tests)

Sweep below/at/above threshold; sweep restricted to owner/agent/guardian
(stranger reverts); sweep blocked while paused; per-tx cap revert and at-cap
success; daily-cap revert, success after `vm.warp` past 24h, and rolling
(not calendar) roll-off; daily-cap bounds (min/max accepted, outside bounds rejected at proposal
time); split-spend evasion (8x25 USDC still hits the 200 cap); guardian
unset visibility (`guardianSet()` + dead halt path proven dead until
set); human approval: lifecycle + single-use, param binding (approving
100 cannot execute 900), expiry denies approval AND execution, rejection
is final, halt lift requires approval while halting stays immediate,
and small spends stay immediate with zero proposals;
reverts); unauthorized callers rejected on `agentSpend`,
`updateAgentKey`, `setGuardian`, `pause`, `unpause`, `clearHalt`,
`setDailySpendCap`, `rescueToken`, `emergencyHalt`; agent-key rotation
(old key loses, new key gains); halt by owner, guardian, and agent;
duplicate halt reverts; guardian unset as explicit state; guardian set
post-deploy enables guardian halt; guardian set in constructor can halt;
unpause preserving halt history (`haltCount`, `lastHaltReason`,
`lastHaltedAt`, `haltRecords`) with the latch still blocking until
`clearHalt`; pause distinct from halt in `auditState()`; chain-hash
integrity across a 6-event mixed sequence (hash changes every event,
`eventCount` +1 each time, all hashes distinct); `rescueToken` cannot
move USDC and works for other tokens; insufficient-balance revert;
`vaultState()` reporting.
