# Choice 3 — Institutional Fortress: audit-ready package, NOT an audit

Status: **AUDIT PREPARATION ONLY. No firm engaged, no audit
performed, no TEE deployed, no mainnet deployment authorised.**

This is the most consequential tier in "all the above": it is the
gate for any real funds, not a feature to ship alongside them.

## Scope for a professional auditor (when Richard engages one)

Contracts in scope, with hashes in `contract_hashes.txt`
(generated 2026-10-30 from the files as they stand; re-hash on
any edit — a hash from an edited file is a different scope):

- `vault/contracts/DannyAISweepVault.sol` — USDC sweep vault,
  two-step owner-approved proposals, rolling-24h + lifetime caps,
  append-only halt history, restricted checkAndSweep.
- `contracts/contracts/AgentEscrow.sol` — milestone escrow.
- `contracts/contracts/ArbitrageExecutor.sol` — allowlisted
  tokens, configured-adapter-only execution (refused when no
  adapter is configured), per-trade + rolling caps, halt latch.
- Test-only files (`MockERC20.sol`, `TestERC20.sol`,
  `LocalTestAdapter.sol`) are out of production scope and are
  labelled as such to the auditor.

## Already-fixed items to show the auditor (with tests)

From the verified OS record: D1 kept (separate payload hash,
abi.encode), D2 absent, D3 guardian-set explicit, D4 seq
watermark, D5 declared caps enforced, D6 triggers only for
operator-declared kinds, D7 health staleness, plus audit extras
(paused vs halted distinct, halt history preserved, daily cap
defeats split-spend, checkAndSweep restricted to
owner/agent/guardian). Local suites: vault 39/39, contracts
31/31 (2026-10-30 re-verification, zero regressions).

## Still open — these are why "audited" cannot be claimed yet

1. **Professional audit itself** — paste estimate $15,000–$40,000
   one-time, 4–6 weeks, firms named Spearbit / Trail of Bits.
   Estimate only; no firm was contacted, quoted, or engaged here.
2. **Key custody / TEE** — paste names Privy TEE; in this tree it
   is still a diagram label, not a system. Custody decision +
   TEE service ($1,000/mo in the paste, estimate only) are
   Richard's, with his own accounts.
3. **ZK-proofs** — named in the paste menu, no code exists here.
   Status: NOT_BUILT, not part of audit scope until specified.
4. **Multi-sig ownership** (paste go-live: Gnosis Safe 2-of-3)
   — not created, not authorised here.
5. **Human approval** — already real in Room + vault (operator
   key only, hash-bound, single-use, expiring; silence = denied).
   That mechanism is in scope for the auditor to review, and it
   does not substitute for the audit.

## Hard rule carried forward

**No mainnet deployment, no real USDC, no $100 soak, no
"first real sweep" until (a) a professional audit is complete
and its findings are addressed, and (b) custody is proven.**
"All the above" builds this package; it does not waive that rule.
