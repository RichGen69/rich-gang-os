# richgen_payout — RichGen Payout Rail

**Status: SOURCE ONLY — NOT AUDITED, NOT DEPLOYED. Localnet test build only.**
Implements `PAYOUT_RAIL_DESIGN.md` section (c), Option A (off-chain
computation, on-chain attestation). This program is one of two parallel
builds; the staking program is a separate build and is not touched here.

Program ID (Anchor.toml / `declare_id!`):
`B45gWgZrhtgVPBZDvabaEgv6dYqiQrsJb6ZXHCpDG2VU`
— a DISPOSABLE test ID from a freshly generated local keypair.
Never present it as a mainnet ID.

## Locked deal (Richard, 2026-11-15)

- Solana is the payout rail. Agents get **2% of NET PROFIT actually made
  and converted** (not gross volume), rising to **3% if money is made
  within the first hour after deployment**. Richard keeps 98% (97% at
  the 3% tier).
- Agents work 10–12 hours a day with time off. Self-funding rule: no
  outside money; the system's own earnings must cover its costs.
- Richard's receiving wallet (public only):
  `6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca` — receiving ONLY,
  never a deploy payer (payer plan cancelled 2026-11-05). No private
  key exists here. No agent wallet addresses exist on record anywhere
  — none are invented here; the registry starts EMPTY.

## How net profit is defined and recorded

Net profit for one earning event =
**realized proceeds − cost basis − direct costs**
(direct costs = fees and spreads actually paid to make that profit:
venue taker fees, program fee if any, conversion spread). Rent, compute,
and other operating costs are NOT included unless Richard says they are
(design doc open question 7).

The earning engine computes net profit OFF-CHAIN from its own trade
records. The authority attests it on-chain with
`record_settled_profit(net_profit, gross_volume, converted,
asset_mint, evidence_ref)`:

- `net_profit` (i64, smallest units of the converted asset): ≤ 0 is a
  loss/zero event — recorded, pays nothing, never locks the tier.
- `gross_volume` is recorded for accounting only and NEVER enters the
  split, however large it is.
- `converted` MUST be true. Unconverted profit is rejected with
  `UnconvertedProfit` and never split.
- `asset_mint` identifies the asset the profit was converted into;
  `evidence_ref` is a 32-byte off-chain conversion-evidence reference
  (e.g. a hash of the settlement record). Neither is verified on-chain:
  the chain trusts the authority's signature, not the arithmetic
  (Option A). There is NO on-chain conversion mechanism — none exists
  in the design, and none was invented here.
- Each accepted event emits a `ProfitRecorded` event (amount, asset,
  evidence ref, bps applied, agent/owner shares, timestamp, tier
  state). Per-event history lives in transaction logs; the chain
  stores totals.

The split is computed ONLY from recorded settled + converted net
profit. Never from gross volume, never from `fees_accrued`, never from
unconverted profit. Losses pay nothing.

## First-hour trigger rule (as implemented)

- `deployed_at` is set once at `initialize_payout` and never changed.
- Window = `deployed_at` to `deployed_at + 3600` seconds, **inclusive**
  (`now <= deployed_at + 3600` locks).
- The tier locks at 3% (300 bps) on the first settled, converted profit
  event with amount > 0 recorded inside the window; otherwise it stays
  2% (200 bps). The lock persists for the life of the vault.
- **Window measured from first vault initialization**, and the trigger
  counts by **RECORDING time** (what the chain can see) — the design
  doc's recommendation, adopted here. Both choices are Richard's call
  to confirm; they are stated here, not hidden.
- A losing trade, or a profitable trade not yet converted, does not
  trigger the tier.

Test-only path: `initialize_payout` takes a `deployed_at_override`
(i64). `0` = use the chain clock (the production path). A non-zero
value must not be in the future and exists ONLY so tests can place the
first-hour window deterministically on a wall-clock validator (no warp
RPC exists). It must never be used to backdate a real deployment.

## Instructions

| Instruction | Who | What |
|---|---|---|
| `initialize_payout(owner_payout, deployed_at_override)` | payer | Creates the payout vault PDA. Sets authority, owner payout, `deployed_at`, agent bps 200, tier unlocked, totals 0, halted false. |
| `initialize_registry()` | authority | Creates the agent registry PDA. Starts EMPTY. |
| `record_settled_profit(net_profit, gross_volume, converted, asset_mint, evidence_ref)` | authority | Attests a settled, converted net-profit event; computes the split; accrues agent/owner shares. Rejects unconverted profit; halted vaults refuse. |
| `register_agent(agent_id, payout_address)` | authority | Adds an agent (identity + payout address). Duplicate active registration rejected. Max 16 agents. |
| `remove_agent(agent_id)` | authority | Deactivates an agent (tombstone kept). Stops FUTURE accrual only — already-accrued balances stay recorded and remain payable to the accrued address. |
| `update_agent_payout(agent_id, new_payout_address)` | authority | Changes the payout address for FUTURE accruals/distributions ONLY. Already-accrued balances are NOT redirected. |
| `redirect_accrued_balance(agent_id, new_payout_address)` | authority | The ONLY instruction that changes where already-accrued funds go. Explicit, authority-signed. Exists so an address change can never silently steal accrued payouts. |
| `distribute()` | authority | Moves accrued payouts in SPL tokens from the vault token account (owned by the program PDA) to the owner and each due agent. Agent destination token accounts are passed as remaining accounts in registry order; each is verified (owner == the entry's `accrued_payout_address`, mint == vault mint). Refuses when the caller is not authority, when no agents are registered, when nothing is accrued, and while halted. |
| `trigger_halt()` | authority | Halts immediately; no approval needed to halt. Blocks recording and distribution. |
| `lift_halt()` | authority | Lifts the halt. Authority only. |

Agent-share allocation: at recording time the agent share is split
equally among agents active THEN (remainder dust to the first active
agent, registry order). Agent share recorded while NO agent is active
is held as `unallocated_agent_accrued` and split equally among the
agents active at distribution time (same dust rule). Agents earn only
on profit recorded while they are active, except for that unallocated
remainder — a documented rule, not a silent redirect.

Checked arithmetic everywhere. Named errors: `Unauthorized`,
`InvalidAmount`, `UnconvertedProfit`, `VaultHalted`,
`NoRegisteredAgents`, `AgentAlreadyRegistered`, `AgentNotFound`,
`RegistryFull`, `Overflow`, `NothingToDistribute`,
`InvalidDeployedAt`, `DistributionAccountsMismatch`,
`InsufficientVaultBalance`, `InvalidTokenAccount`.

## Parameters and defaults

- Base agent share: 200 bps (2%). First-hour agent share: 300 bps (3%).
- First-hour window: 3600 seconds from `deployed_at`, inclusive.
- Max agents in registry: 8.
- Owner payout address: supplied at init (Richard's wallet above).
  No default is chosen by the program.

## What is UNSET / unverified

- Earning source: still UNNAMED (design doc open question 1).
- Asset earnings arrive in, and what profit is converted into: unspecified.
- Payout asset: the real one is an open question. Tests use a fresh
  local SPL test mint as an explicitly labelled STAND-IN.
- Agent wallet addresses: none exist on record; registry starts empty.
  Pool wallet vs individual wallets is still open.
- Per-event vs per-period settlement: open (this program settles per
  recorded event; distribution can be run at any time over accrued
  totals).
- Whether operating costs (rent, compute) reduce net profit: open.
- High-value stake threshold: undefined; staking is the separate
  program, not this one.
- RichGen landing-page figures (TVL, RICH price, APY, counts) are
  UNVERIFIED demo numbers and are never used here as parameters or
  in tests.

## Build & test

Toolchain (verified 2026-11-15):

- Anchor 0.31.1 — invoke the real binary directly,
  `~/.avm/bin/anchor-0.31.1`. The `anchor` AVM shim is BROKEN in
  this VM (it self-updates mid-run and then cannot canonicalize its
  own path; `anchor --version` fails identically).
- Solana binaries:
  `~/.local/share/solana/install/active_release/bin/`
  (solana, solana-test-validator, solana-keygen, spl-token).
- Set `TMPDIR=~/tmp` before building: `/tmp` is a 512M tmpfs and
  the 463 MB platform-tools tarball fills it ("No space left on
  device"). `~/tmp` has ~127 GB free.
- `~/.config/solana/install/config.yml` pins `explicit_release:
  2.1.0`, and anchor recreates the rustup toolchain named `solana`
  on every build — it points at 2.1.0's tools (platform-tools
  v1.46.1, cargo 1.79.0) unless forced otherwise.

### Toolchain fix (the edition2024 clash)

The SBF build's cargo must be >= 1.85: the locked dependencies
(block-buffer 0.12.1 via digest 0.11.3, in the solana-program 2.3.0
tree) require edition2024. Empirically checked 2026-11-15
(full log:
`../build_test_v2/LOCAL_TEST_2026-11-15.md`): platform-tools
v1.46.1 (cargo 1.79.0) FAILS, v1.51.1 (cargo 1.84.0) FAILS,
v1.52 (cargo 1.89.0) OK, v1.58 (cargo 1.95.0) OK. The v1.52/v1.58
toolchains are cached in `~/.cache/solana/` but anchor's resolution
does not select them — the newest cargo any anchor-resolved
toolchain provides here is 1.84.0, still below the floor.

Fix used (option 1 — force the newer platform-tools):

```
export TMPDIR=~/tmp
export PATH="$HOME/.local/share/solana/install/active_release/bin:$HOME/.cargo/bin:$PATH"
cargo build-sbf --tools-version v1.52 --manifest-path programs/richgen_payout/Cargo.toml
```

`cargo-build-sbf --tools-version v1.52` selects the cached
`~/.cache/solana/v1.52/platform-tools` (cargo 1.89.0). The same
flag is forwarded through anchor with
`anchor-0.31.1 build -- --tools-version v1.52`.
`cargo build-sbf` is also what `anchor build` invokes; the direct
call above is the mechanism, verified in this project (see build
result below).

No dependency pinning was needed: `Cargo.lock` is the v2 lock
copied unchanged (same anchor-lang 0.31.1 / solana-program 2.3.0
tree). The program deliberately avoids the `anchor-spl` /
`spl-token` Rust crates: token transfers are hand-rolled CPIs
(Token program id hard-coded as bytes, transfer instruction built
by hand, token accounts parsed from raw data), which keeps the
dependency set identical to the working v2 program.

### Build result — PASSED 2026-11-15

- `cargo build-sbf --tools-version v1.52 --manifest-path
  programs/richgen_payout/Cargo.toml` — EXIT 0, 0 errors.
  (16 warnings, all Anchor-macro-generated cfg/deprecation noise,
  none from this program's code.)
- `anchor-0.31.1 build -- --tools-version v1.52` — program compiled
  OK; its IDL step failed ONLY on the known flag-passing quirk
  (`--tools-version` forwarded to the IDL step's `cargo test`:
  "unexpected argument '--tools-version'"). The IDL was then built
  with the separate step `anchor-0.31.1 idl build` (EXIT 0), and
  TS types with `anchor-0.31.1 idl type -o
  target/types/richgen_payout.ts target/idl/richgen_payout.json`
  (EXIT 0). This is the same two-step workaround the v2 build
  used — it is not a compile failure.
- Artifacts:
  - `target/deploy/richgen_payout.so` — **305,904 bytes**,
    sha256 `7e7b78b9b94e004e45a022e3ddf937e53cd1e809843fd1c42996f84de498fc2a`
  - `target/sbf-solana-solana/release/richgen_payout.so` — 394,080 bytes,
    sha256 `af733379f60fe002a76e0f03ea695f619d50517ba1c3cbec209634000c2452c2`
  - `target/idl/richgen_payout.json` (17,704 bytes),
    `target/types/richgen_payout.ts` (17,847 bytes)
- IDL instruction list (10): `initialize_payout`,
  `initialize_registry`, `record_settled_profit`, `register_agent`,
  `remove_agent`, `update_agent_payout`, `redirect_accrued_balance`,
  `distribute`, `trigger_halt`, `lift_halt`. Accounts (2):
  `PayoutState`, `AgentRegistry`. Errors (14): `Unauthorized`,
  `InvalidAmount`, `UnconvertedProfit`, `VaultHalted`,
  `NoRegisteredAgents`, `AgentAlreadyRegistered`, `AgentNotFound`,
  `RegistryFull`, `Overflow`, `NothingToDistribute`,
  `InvalidDeployedAt`, `DistributionAccountsMismatch`,
  `InsufficientVaultBalance`, `InvalidTokenAccount`. Event (1):
  `ProfitRecorded`.
- Program address: `B45gWgZrhtgVPBZDvabaEgv6dYqiQrsJb6ZXHCpDG2VU`
  — DISPOSABLE localnet-only test ID. The deploy keypair in
  `target/deploy/richgen_payout-keypair.json` was generated fresh
  for this program and its pubkey MATCHES the declared ID
  (verified). It is not a mainnet ID and must never be presented
  as one. (Contrast with the v2 program, whose fresh rebuild
  keypair did not match its declared ID.)
- Build fixes made in this project (not in the design): the
  `distribute` handler's borrow/lifetime shape (Anchor 0.31's
  `#[program]` macro cannot take a fully lifetime-annotated
  handler, so the 4th `Context` lifetime alone is named — it is
  the one shared by the accounts struct and the remaining-accounts
  elements — and the token-transfer CPI is inlined at each call
  site); `MAX_AGENTS` 16 → 8 (the 16-entry registry tripped an
  SBF stack-offset warning: 4192 > 4096 max — with 8 entries the
  warning is gone); token transfers are hand-rolled CPIs so the
  dependency set stays identical to v2 (no anchor-spl/spl-token
  Rust crates).

### Tests

Tests are in `tests/richgen_payout.ts` (Anchor TS mocha, localnet).
They call the EXACT instruction names defined in
`programs/richgen_payout/src/lib.rs` — verified against the IDL:
`initializePayout`, `initializeRegistry`, `recordSettledProfit`,
`registerAgent`, `removeAgent`, `updateAgentPayout`,
`redirectAccruedBalance`, `distribute`, `triggerHalt`, `liftHalt`.
(The v2 test file's `initialize()` vs `initialize_vault` mismatch
is NOT repeated here.)

Coverage: (1) split boundaries — 2% base, 3% in-window, +3600s
inclusive edge locks, +3601s does not lock, tier lock persists;
(2) loss/zero profit pays nothing and never locks; (3) unconverted
profit rejected; (4) gross volume never split; (5) registry rules —
starts empty, add/remove authority-only, duplicate rejected;
(6) halt blocks recording/distribution, lift restores;
(7) unauthorized distribution rejected, no-agent distribution
rejected; plus token distribution (owner 98% / agents split 2%
equally, in test tokens) and the accrued-address rules (plain
update does not redirect accrued; explicit redirect does).

Test keypairs are DISPOSABLE (freshly generated per test run).
The test SPL mint is a stand-in only.

### Test result

- **Written and compiled: YES.** `tests/richgen_payout.ts` — 15
  tests in 1 describe block — typechecks clean:
  `./node_modules/.bin/tsc --noEmit -p tsconfig.json` exits 0
  with no errors (verified 2026-11-15). The tests call the exact
  instruction names in the IDL (verified against
  `target/idl/richgen_payout.json`). Three compile fixes were
  needed and made: PDA accounts (`payoutState`, `registry`),
  the address-constrained `tokenProgram`, and `systemProgram`
  are auto-resolved by Anchor's TS client and must NOT be passed
  in `.accounts()`.
- **On-chain tests: BLOCKED-BY-ENVIRONMENT — not run, not
  passing, not failing.** `anchor test` cannot pass in this VM:
  the VM blocks UDP, so the local validator's transactions never
  confirm. Evidence: the v2 vault test failed 0/1 for exactly
  this reason, not because of the program. No validator was
  started for this program and no test results are claimed.
  Per the readiness-pass instruction, no further `anchor test`
  retries were attempted against a local validator.
- To run the on-chain tests outside this VM (where UDP works):
  probe port 8899 first (never start a second validator on it,
  never kill another agent's validator), then with `TMPDIR=~/tmp`
  set: `~/.avm/bin/anchor-0.31.1 test -- --tools-version v1.52`.

## Honest limits

- NOT deployed anywhere (localnet only), NOT audited, NOT tested
  on-chain beyond the local validator tests above.
- Option A attestation: the chain trusts the authority's signature
  that the recorded net profit is true. A wrong off-chain computation
  is recorded as-is; this program cannot detect it.
- Distribution moves test tokens on localnet only. Real payouts
  need the real payout asset, funded vault, and Richard's explicit
  approval for the exact audited build.
- No staking, no conversion, no withdrawal/claim beyond
  `distribute()`; no custody beyond the test token vault.
- The `deployed_at_override` test path (see above) must never be
  used to backdate a real deployment.

## What still blocks going live

1. Professional audit of the exact built program.
2. Deploy signer — the payer plan was cancelled 2026-11-05, so
   there is currently NO deploy payer; Richard must supply/control
   one, plus a funded fee budget.
3. Earning source named, plus conversion answers (asset in,
   convert-into, payout asset, agent payout addresses).
4. Devnet rehearsal with test tokens only, after the local test.
5. Richard's explicit approval for the exact audited build
   (approval does not carry across builds).
6. The open questions in `PAYOUT_RAIL_DESIGN.md` section (e) that
   Richard has not answered — they stay open; nothing here answers
   them by inventing facts.
