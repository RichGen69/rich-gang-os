# Rich Gang OS — Smart Contracts (expansion set)

**UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS without a professional
security audit.** Local EVM / Foundry simulation only. `foundry.toml`
defines no RPC endpoints on purpose: nothing here can talk to a live
network.

These contracts complement `DannyAISweepVault` (in `../vault/`) and reuse
its conventions: owner + agent-key roles, an optional guardian, an
append-only halt history where applicable, and the D1 hash-chained audit
log (`_commit`: payload hashed separately, all fields `abi.encode`d).
They were written fresh for this tree on 2026-10-23; they do not copy the
Tier-8 arbitrage daemon (which failed verification in the Rich Gang AI
workspace and was never integrated).

## Contracts

### `AgentEscrow.sol` — agent-to-agent / operator-to-agent escrow

- A payer creates an escrow for a payee, split into **milestones**, each
  with an amount and a **condition hash** (the hash of the off-chain
  condition document, committed on-chain at creation).
- Funding is a single `deposit` (transferFrom of the full total).
- A milestone pays out only after the payer **approves** it;
  `releaseMilestone` can then be triggered by payer, payee, or a resolver.
- Either party can **dispute** a funded escrow. Disputed escrows are
  locked — no approvals, releases, or timeout refunds move funds — until
  the **resolver** (owner or guardian) settles with `resolveDispute`,
  splitting the remaining funds between payee and payer.
- After the deadline, the payer reclaims unreleased funds via
  `refundAfterTimeout` (not available while disputed, by design).
- Unfunded escrows can be cancelled. Every state change is committed to
  the hash-chained audit log.
- **UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS.**

### `ArbitrageExecutor.sol` — trade executor with hard risk limits

- Roles mirror the vault: immutable owner, rotatable agent key, optional
  guardian (halt authority).
- A trade can execute **only** between **allowlisted tokens** and **only**
  through a venue with a **configured adapter contract**. There is no
  fallback: with no adapter configured, `executeTrade` reverts with
  `NoAdapterConfigured` and `preflight` reports
  `NO_ADAPTER_CONFIGURED`. **No real venue adapter exists in this
  environment** — the only adapter in this tree is the test fixture
  below — so real execution is impossible here by construction.
- **Caps**: hard per-trade cap (`MAX_SINGLE_TRADE`, not raisable by any
  call) plus a rolling-24h daily cap, changeable only via an approved
  `CapChange` proposal and only inside hard bounds. Caps are in raw
  units of tokenIn (see the header comment in the contract for the
  decimals caveat).
- **Admin is proposal-gated, like the vault**: token allowlist, venue
  adapter, daily cap, agent-key rotation, guardian change, and halt
  lifts (`unpause`, `clearHalt`) have NO direct execution path. They
  go `propose` (agent or owner) → `approveProposal` (owner only — the
  agent can never approve) → `executeProposal` (proposer or owner,
  exactly once, of the stored parameters, before a 7200-block
  expiry). `pause()` and `emergencyHalt` stay immediate: imposing a
  stop never waits for approval; lifting one always does.
- **Rolling-window pruning**: trade entries that age out of the 24h
  window are deleted from storage on each new trade and via
  `pruneTradeWindow()` (agent/owner) — see `_pruneTradeWindow` in the
  contract for the safety argument (pruned entries are already
  excluded from cap accounting, so pruning cannot change it).
- **Preflight before any transfer**: halt/pause state, zero checks, token
  allowlists, adapter presence, cap headroom, executor balance.
  `preflight()` exposes the same gates as a view with a named reason.
  Allowance is handled atomically inside `executeTrade` (the executor
  approves the adapter for exactly `amountIn` in the same transaction).
- **Halt**: `paused` (operational) and `halted` (sticky emergency latch)
  are separate. `unpause()` never clears the latch and never erases halt
  history; only an owner-approved `ClearHalt` proposal releases the
  latch, and history survives that too. Trades verify results by
  **balance delta**, not by the adapter's reported number alone, and revert on slippage beyond
  `minOut` (full rollback).
- **UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS.**

### `LocalTestAdapter.sol` — TEST FIXTURE ONLY

A stand-in venue adapter that swaps two test tokens at a test-set rate so
the executor's execution path can be exercised on a local EVM. It
implements no real venue protocol, connects to nothing, holds only test
tokens, and must never be deployed to any live network.

### `TestERC20.sol` — TEST FIXTURE ONLY

Minimal ERC-20 for local tests (same role as `MockERC20` in `../vault/`).
Not a real asset, no value, never deploy to a live network.

## Tests

Foundry, no external dependencies (tests use a minimal cheatcode
interface, same pattern as `../vault/test`):

```
forge test          # from this directory; forge is in ~/.foundry/bin
```

Coverage: escrow lifecycle (create → deposit → approve → release),
release-without-approval rejected, dispute lock (approval / release /
timeout refund all refused while disputed), guardian + owner dispute
resolution with split, timeout refund after partial release, creation
validation, audit-chain growth; executor default-state refusals
(token gate, then `NO_ADAPTER_CONFIGURED`), local trade through the test
adapter, slippage rollback, adapter-failure rollback, adapter removal
re-refusal, per-trade cap, daily cap + 24h window roll-off, daily-cap
hard bounds, insufficient-balance preflight, halt latch surviving
`unpause`, halt history surviving `clearHalt`, pause/unpause, admin
guards, agent-key rotation, proposal gating (direct admin selectors
revert, full propose → approve → execute lifecycle, single-use, param
binding, expiry denies, agent can never approve, halt lift requires
approval while halting and pausing stay immediate), and rolling-window
pruning (expired entries freed, cap accounting unchanged).
