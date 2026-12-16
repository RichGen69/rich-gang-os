# Audit readiness — internal second-pass review (NOT a professional audit)

**Read this first.** This document is the strongest honest substitute
this build can produce for a professional audit. It is NOT a
professional audit, it does NOT make these contracts safe for real
funds, and it must never be presented as one. The contracts remain
**UNAUDITED — NOT DEPLOYED — NOT FOR REAL FUNDS** until a professional
firm audits them. What this pass did: a second, independent read of
every external function in both contract sets against a fixed
checklist, re-verified by running the suites, fixing one real issue
found, and listing everything else found as OPEN with severity.

Suites as run for this pass (2026-11-14, local Foundry, no live chain):
- `vault/` — **41/41** in the main suite (39/39 before this pass + 2 new
  pruning tests below; 45 total across its 2 suites including the 4
  killswitch-exercise tests, unchanged)
- `contracts/` — **43/43** (32/32 before this pass + 11 new executor
  tests below: 9 proposal-gating + 2 pruning; escrow suite unchanged
  at 13)

Contracts covered: `vault/contracts/DannyAISweepVault.sol`,
`contracts/contracts/AgentEscrow.sol`,
`contracts/contracts/ArbitrageExecutor.sol`. Test-only fixtures
(`LocalTestAdapter.sol`, `TestERC20.sol`, `MockERC20.sol`) are NOT
production code and must never be deployed.

## 1. Reentrancy — PASS (with one fix, see §7)

Check: every external function that moves funds or calls an untrusted
contract must be guarded and follow checks-effects-interactions.

- Vault: `checkAndSweep`, `agentSpend`, `executeProposal`,
  `rescueToken` are all `nonReentrant`; state updates (totals,
  `_recordSpend`, `_commit`, `executed = true`) precede the token
  transfer. `executeProposal` marks the proposal consumed BEFORE
  effects (a revert rolls the whole tx back, so a successful execution
  can never repeat).
- Escrow: `deposit`, `releaseMilestone`, `resolveDispute`,
  `refundAfterTimeout` are `nonReentrant` with effects before
  transfers. `approveMilestone`, `dispute`, `cancelUnfunded`,
  `setGuardian` make no external calls.
- Executor: `executeTrade` is `nonReentrant`; preflight gates run
  before any token moves; counters and the audit commit precede the
  adapter call; output is verified by balance delta, not by the
  adapter's word alone.
- Evidence: `testSlippageRevertsAndRollsBack`,
  `testAdapterFailureReverts`, `testLocalTradeThroughTestAdapter`,
  plus the full suites above.

## 2. Access control — PASS, with one structural difference flagged OPEN

Every external function and its authorized caller:

| Contract / function | Caller |
|---|---|
| Vault `checkAndSweep` | owner / agent / guardian |
| Vault `agentSpend` | agent / owner |
| Vault `propose` | agent / owner |
| Vault `approveProposal`, `rejectProposal` | owner ONLY (the human) |
| Vault `executeProposal` | proposer / owner, approved + unexpired + unexecuted only |
| Vault `pause` | owner only |
| Vault `emergencyHalt` | owner / agent / set guardian |
| Vault `rescueToken` | owner only (never the vault's own USDC) |
| Escrow `createEscrow` | anyone (caller becomes payer) |
| Escrow `deposit`, `approveMilestone`, `refundAfterTimeout`, `cancelUnfunded` | payer only |
| Escrow `releaseMilestone` | payer / payee / resolver (approval is the gate, not the caller) |
| Escrow `dispute` | payer / payee |
| Escrow `resolveDispute` | resolver only (owner / guardian) |
| Escrow `setGuardian` | owner only |
| Executor `executeTrade` | agent / owner |
| Executor `setTokenAllowed`, `setVenueAdapter`, `setDailyTradeCap`, `updateAgentKey`, `setGuardian`, `unpause`, `clearHalt` | via approved proposal only (propose → owner approves → proposer/owner executes); NO direct path — see FIXED item below |
| Executor `pause` | owner only, direct (immediate, as in the vault) |
| Executor `pruneTradeWindow` | agent / owner (housekeeping only; moves no funds) |
| Vault `pruneSpendWindow` | agent / owner (housekeeping only; moves no funds) |
| Executor `emergencyHalt` | owner / agent / set guardian |

Evidence: `testUnauthorizedCallersRejected`, `testStrangerCannotExecute`,
`testStrangerCannotRelease`, `testResolveByStrangerReverts`,
`testHaltByStrangerReverts`, `testAdminGuards`, `testDepositGuards`,
`testFix_checkAndSweep_restricted_to_owner_agent_guardian`.

**FIXED 2026-11-14 — executor admin is now proposal-gated, like the
vault.** The direct owner-only admin functions (`setTokenAllowed`,
`setVenueAdapter`, `setDailyTradeCap`, `updateAgentKey`, `setGuardian`,
`unpause`, `clearHalt`) were REMOVED and replaced by internal
`_apply*` steps reachable only through an approved proposal
(`propose` → owner-only `approveProposal` → `executeProposal`,
hash-bound parameters, 7200-block expiry, single-use, agent can never
approve) — the vault's exact pattern, including its
`ProposalKind`/`Proposal`/`proposalState` naming. `pause()` stays a
direct owner call and `emergencyHalt` stays immediate, because the
vault keeps both immediate: imposing a stop never waits for approval;
lifting one always does. This change was a Richard-delegated decision
and is reversible on his word. A compromised owner key can therefore
no longer act instantly on the executor (including lifting a halt);
the attacker would need a proposal the owner approves. Evidence:
`testProposalGating_removedDirectAdminSelectorsRevert` (low-level
calls to all seven removed selectors fail),
`testProposalTokenAllowlistLifecycleAndSingleUse`,
`testProposalCapChangeKeyRotationGuardianChangeViaProposals`,
`testProposalAgentCannotApprove`, `testProposalRejectionIsFinal`,
`testProposalExpiryDeniesApprovalAndExecution`,
`testProposalParamBinding`, `testProposalHaltLiftRequiresApproval`,
`testPauseStaysImmediateNoProposalNeeded`. The old direct calls in
the executor test suite were updated to the proposal path (see §7a);
no assertion was weakened.

## 3. Cap enforcement at boundaries — PASS

- Vault: per-tx cap 50 USDC (`MAX_SINGLE_SPEND`) + rolling-24h cap
  (default 200, hard bounds 50–1,000) enforced on `agentSpend`.
  Split-spend evasion is test-proven, not just asserted:
  `testFix_daily_cap_split_spends_still_hit_cap` (8×25 hits the wall),
  `testDailyCapExactBoundary` (in the executor; 600+400 lands exactly
  on cap, +1 unit refused), `testDailyCapAndWindowRollOff`,
  `testDailyCapIsRollingNotCalendar`,
  `testDailyCapSucceedsAfterWarpPastWindow`,
  `testAgentSpendPerTxCapReverts`, `testSetDailySpendCapOutOfBoundsReverts`.
- Executor: per-trade cap + rolling-24h cap, same boundary tests
  (`testPerTradeCap`, `testTradeExactlyAtSingleCapPasses`,
  `testDailyCapExactBoundary`).
- Deliberate design, flagged for the auditor to confirm:
  vault `SpendAboveCap` / `SweepAboveCap` proposals, once human-approved,
  bypass the per-tx and daily caps, and approved spends are NOT
  recorded in the rolling window. The approval is the cap for that
  class by design; the auditor should confirm that intent, because a
  reader who assumes the daily cap is absolute will misread it.

## 4. Halt / pause semantics — PASS

- Vault: `paused` (operational) and `halted` (sticky latch) are
  distinct fields (`testPauseIsDistinctFromHalt`); halts are
  append-only (`haltRecords[]`, `haltCount`) and survive both
  `Unpause` and `ClearHalt` (`testFix_unpause_preserves_halt_history`,
  `testHaltLatchSurvivesUnpause`,
  `testHaltHistoryAppendOnlyAcrossTwoHalts`); lifting either stop
  requires an approved proposal; imposing a stop never does
  (`testSmallSpendAndHaltStayImmediate`,
  `testProposalHaltLiftRequiresApproval`).
- Executor mirrors the vault's halt model, including proposal-gated
  lifts (fixed 2026-11-14, see §2/§7a).
- Agent-key halt is deliberate, documented policy in both contracts:
  halting moves no funds; a compromised agent that can stop itself is
  a safety feature, and only the owner can release the latch.

## 5. Proposal expiry and consumption — PASS

- Vault proposals: hash-bound to exact parameters
  (`keccak256(abi.encode(kind, payload))`); approval binds to that
  hash; execution uses ONLY the stored payload (callers supply no
  parameters); single-use (`executed` set before effects);
  7200-block expiry; expiry or rejection is final and means DENIED,
  never auto-approved. Payloads are validated at propose time so an
  approval can never attach to parameters invalid at execution.
- Evidence: `testProposalSpendAboveCapLifecycleAndSingleUse`,
  `testProposalParamBinding`, `testProposalRejectionIsFinal`,
  `testProposalExpiryDeniesApprovalAndExecution`,
  `testSweepAboveCapViaProposal`, `testStrangerCannotExecute`.
  The executor's proposal flow (same TTL, hash binding, single-use,
  owner-only approval) is proven by its mirror tests:
  `testProposalTokenAllowlistLifecycleAndSingleUse`,
  `testProposalCapChangeKeyRotationGuardianChangeViaProposals`,
  `testProposalAgentCannotApprove`, `testProposalRejectionIsFinal`,
  `testProposalExpiryDeniesApprovalAndExecution`,
  `testProposalParamBinding`, `testProposalHaltLiftRequiresApproval`.

## 6. Event completeness — PASS

Every state-changing path in all three contracts emits a committed
audit event through the `_commit` hash chain (vault chain integrity
across a 15-event mixed sequence is test-proven:
`testChainHashIntegrityAcrossMixedSequence`,
`testAuditChainCommitsEveryEvent`). No silent state changes were
found. Note for the auditor: the chain orders events and detects
tampering with the recorded sequence; `block.number`/`block.timestamp`
are public values, so the chain is not a commitment scheme and does
not by itself prove who authorized an event beyond the emitting
transaction (stated in the vault's own comments).

## 7. Issue found and FIXED in this pass

**Residual adapter allowance (ArbitrageExecutor) — fixed, test added.**
`executeTrade` approved the adapter for `amountIn` and never cleared
it. A swap that spent less than `amountIn` left the remainder approved
to the adapter indefinitely — spend authority surviving the trade it
was approved for — and a non-zero leftover also breaks USDT-style
tokens that require `approve(0)` before a new approval. Fix:
after the balance-delta verification and slippage check pass, the
executor now resets the adapter's allowance to zero
(`approve(adapter, 0)`, reverting on failure). Regression test
`testAllowanceResetAfterTrade` proves allowance is zero after a
trade AND that a second trade still works (re-approval from zero).
Contracts suite moved 31/31 → 32/32. Severity if unpatched: low-medium
(the adapter is owner-configured, so exploitation requires a
compromised or malicious adapter — but that is exactly the party an
allowance should never outlive).

## 7a. Issues found and FIXED in this pass (2026-11-14)

Both fixes below were Richard-delegated decisions and are reversible
on his word. Nothing was deployed; local Foundry tests only.

**Executor admin aligned with the vault's proposal pattern — fixed,
tests added.** See §2 (FIXED item). The seven direct admin functions
were removed, not merely wrapped: there is no direct execution path
left for allowlist, venue-adapter, cap, key-rotation, guardian, or
halt-lift changes. `pause()` and `emergencyHalt` stay immediate, as
in the vault. Executor suite moved 19 → 30 tests (contracts suite
32/32 → 43/43). New tests: `testProposalGating_removedDirectAdminSelectorsRevert`,
`testProposalTokenAllowlistLifecycleAndSingleUse`,
`testProposalCapChangeKeyRotationGuardianChangeViaProposals`,
`testProposalAgentCannotApprove`, `testProposalRejectionIsFinal`,
`testProposalExpiryDeniesApprovalAndExecution`,
`testProposalParamBinding`, `testProposalHaltLiftRequiresApproval`,
`testPauseStaysImmediateNoProposalNeeded`.

Existing executor tests changed to the proposal path (no assertion
weakened — every changed test keeps its original assertion and only
the setup/action call changes):
- `_configure()` helper — allowlist + adapter setup now runs three
  proposals instead of three direct calls. This flows into every
  test that configures the executor.
- `testDefaultStateRefusesEverything` — token allowlisting via
  proposals.
- `testRemovingAdapterRefusesAgain` — adapter removal via a
  `VenueAdapter` proposal (address(0)).
- `testDailyCapAndWindowRollOff`, `testDailyCapExactBoundary` — cap
  set via a `CapChange` proposal.
- `testDailyCapBoundsEnforced` — bounds now enforced at propose time
  (out-of-bounds `propose` reverts `DailyCapOutOfBounds`, cap
  unchanged, zero proposals created), mirroring the vault's
  `testSetDailySpendCapOutOfBoundsReverts`.
- `testInsufficientBalanceRefused` — fresh-executor configuration via
  proposals on that instance.
- `testHaltLatchSurvivesUnpause`, `testHaltHistoryAppendOnlyAcrossTwoHalts`
  — `unpause`/`clearHalt` via `Unpause`/`ClearHalt` proposals.
- `testPauseBlocksAndUnpauseReleases` — `pause()` still direct;
  `unpause` via proposal.
- `testAgentKeyRotation` — rotation via a `KeyRotation` proposal.
- `testAdminGuards` — rewritten: stranger cannot propose/approve/
  reject/pause, agent can propose but never approve, stranger cannot
  execute even after owner approval. (The old body called the removed
  direct functions, so it could not be kept as-is.)

**Rolling-window storage growth — fixed in both contracts, tests
added.** `_spendTimes` / `_tradeTimes` entries that have aged out of
the 24h window are now `delete`d from storage, not just skipped by
the head pointer. Design (same in both contracts, documented in a
code comment on `_pruneSpendWindow` / `_pruneTradeWindow`): pruning
runs (a) automatically inside `_recordSpend` / `_recordTrade` on each
new spend/trade and (b) explicitly via `pruneSpendWindow()` /
`pruneTradeWindow()` (agent/owner), so a stale backlog can be cleared
in its own transaction instead of being charged to the next
spend/trade. Safety argument: a pruned entry is already outside the
window and therefore already excluded from `spentInLast24h()` /
`tradedInLast24h()` (both sum only entries with time > cutoff, from
the head onward), so pruning cannot change cap accounting — it frees
storage only; it adds no new unbounded loop (the head-advance scan
already visited every expired entry on each record; pruning only adds
`delete` of those same slots); it cannot be griefed into skipping a
cap check (cap checks read the live window before recording, and
pruning touches no live entry); it is callable while paused/halted
(it moves no funds and changes no gate) and commits nothing to the
audit chain (housekeeping, not an economic state change). New
observables: `spendWindowStats()` / `tradeWindowStats()` (stored
length, head, live count) and `spendWindowEntry(i)` /
`tradeWindowEntry(i)` (a pruned entry reads (0, 0)). Vault suite
moved 39/39 → 41/41 (45 total incl. killswitch tests); executor
pruning tests are 2 of its 11 new tests above. New tests:
vault `testPruneSpendWindowFreesExpiredEntriesAfterWarpAndExplicitPrune`,
vault `testPruneOnSpendFreesExpiredEntriesWithoutExplicitPrune`,
executor `testPruneTradeWindowFreesExpiredEntriesAfterWarpAndExplicitPrune`,
executor `testPruneOnTradeFreesExpiredEntriesWithoutExplicitPrune`.
Each proves the freed-slot observable (entry reads (0, 0), head
advanced, live 0) AND that cap accounting is unchanged (window total
0 after warp, a new spend/trade after pruning counts alone, lifetime
totals unaffected).

## 8. OPEN items for the professional audit (not fixed here)

- **FIXED 2026-11-14 — rolling-window storage growth.** See §7a:
  expired `_spendTimes` / `_tradeTimes` entries are now deleted from
  storage (on each new spend/trade and via an explicit prune
  function), with tests proving freed slots and unchanged cap
  accounting in both suites.
- **OPEN (informational) — token assumptions.** The escrow assumes
  standard ERC20 behaviour: `deposit` pulls exactly `totalAmount`
  and releases assume exact balances. Fee-on-transfer, rebasing, or
  non-standard tokens (including tokens whose `transfer` returns
  nothing) are NOT supported and could strand or short releases.
  Only standard ERC20s may be used; the auditor should confirm the
  token-integration assumptions, including the vault's baked-in
  6-decimal USDC units (`SWEEP_THRESHOLD`, caps) — a token with
  different decimals silently changes every threshold.
- **OPEN (trivial) — redundant check in `ArbitrageExecutor.emergencyHalt`.**
  A second authorization check repeats the first; `guardian == 0`
  can never equal `msg.sender`, so it is dead logic, not a
  vulnerability. Left as-is (harmless); the auditor may suggest
  removing it for clarity.
- **OPEN (structural) — contracts are non-upgradeable.** There is no
  proxy and no migration path. Deployment is final: a bug found after
  deployment cannot be patched in place, only worked around with
  owner admin functions or a new deployment + fund migration. This
  is the single strongest reason the professional audit must precede
  any deployment.

## 9. What a professional audit must still cover

This internal pass cannot substitute for any of the following, and
none of it is claimed here:

1. **Real adapter review.** No real venue adapter exists in this
   tree — the only adapter is a local test fixture. Every real
   adapter (DEX router, bridge, venue integration) needs its own
   review: slippage/MEV/sandwich exposure, reentrancy through the
   adapter, callback surfaces, and the exact token-flow accounting.
2. **Economic attacks.** Oracle/price manipulation, venue
   manipulation, front-running of sweeps/spends, and griefing
   economics (e.g. forcing sweep timing) under real market
   conditions — none of which a local test suite can simulate.
3. **Key custody.** Who holds the owner key, the agent key, and the
   guardian key; how they are generated, stored, backed up, and
   revoked; what happens on compromise of each. See
   `workflows/OPERATOR_KEY_PLAN.md` for the plan — the plan is not
   the custody itself.
4. **Upgrade and migration.** Because the contracts are
   non-upgradeable, the audit must bless the deployment procedure
   itself (constructor arguments, guardian set-or-unset decision,
   cap defaults, token allowlists) as well as the code.
5. **Formal verification and fuzzing.** Invariant fuzzing (e.g.
   "total out never exceeds total in + approved amounts",
   "halt history length never decreases") and, ideally, machine-checked
   proofs of the cap and proposal invariants.
6. **Chain-specific behaviour.** Reorgs, L2 sequencer behaviour,
   gas-price extremes, and USDC contract behaviour on the target
   chain (including a USDC blacklist/pause, which would freeze
   vault funds through no fault of this code).

**Bottom line:** the internal review found the contracts in good
shape for locally-tested code — one real issue found and fixed,
several deliberate designs documented for an auditor to confirm, and
a short list of genuine opens. None of that is a deployment
clearance. Deployment clearance requires items 1–6 above, a named
auditing firm, and Richard's explicit deployment decision.
