# RichGen Staking — `richgen_staking`

Anchor 0.31.1 program for the high-value stakes Richard confirmed on
2026-11-15 (design doc `../PAYOUT_RAIL_DESIGN.md`, gap 8 / open
question 5). Localnet only.

## Status (2026-11-15, honest)

- **BUILD: PASSES.** `.so` 447,336 bytes, sha256
  `1d06dbce166953ed7f1314cb159260d958f0495dfc5df98d3c8b593162b21ed5`.
  Built with the cached platform-tools v1.52 cargo 1.89.0 (see
  "Toolchain fix" below). A final incremental rebuild re-verified the
  same hash against the final source.
- **IDL: GENERATED.** `target/idl/richgen_staking.json` (14,515 bytes),
  `target/types/richgen_staking.ts` (14,722 bytes). 8 instructions
  (see below); program address in the IDL is the disposable test ID.
- **TESTS: WRITTEN, TYPECHECK CLEAN, ON-CHAIN BLOCKED-BY-ENVIRONMENT.**
  8 mocha tests in `tests/richgen_staking.ts` pass `tsc --noEmit`
  (exit 0). They were **NOT run on-chain**: this VM blocks UDP, so a
  local validator's transactions never confirm — the v2 vault test
  failed 0/1 in this same VM for exactly that reason, not because of
  its program. No test result is claimed here. Do not present these
  tests as passing until they run on a host where the validator works.
- **NOT AUDITED, NOT DEPLOYED** (localnet only, never mainnet),
  **no real token mint exists** (tests create a fresh local test mint
  and throw it away), **no live rewards**.

## What it does

Generic over one SPL token mint, supplied at initialize. The RICHGEN
token does NOT exist as a deployed mint; no mint address is invented
anywhere here.

| Instruction | Who | What |
|---|---|---|
| `initialize` | anyone (payer becomes authority) | Creates the config, the stake vault token account, and the reward vault token account. Reward rate defaults to **0**. High-value threshold defaults to **UNSET** (`None`). |
| `stake(amount)` | staker | Moves `amount` of the mint from the staker into the vault. Accrues pending rewards first. |
| `unstake(amount)` | staker | Moves `amount` back from the vault. Accrues pending rewards first. **No lockup, no penalty**: any unstake up to the staked balance is allowed at any time. |
| `claim` | staker | Pays out all accrued rewards from the pre-funded reward vault. |
| `set_reward_rate(rate)` | authority only | Sets the reward rate (any `u64`, including 0). |
| `set_high_value_threshold(threshold)` | authority only | Sets the threshold (`Some(u64)`) or unsets it (`None`). |
| `halt` | authority only | Immediate. Blocks `stake`, `unstake`, `claim`. No approval needed to halt, mirroring the vault. |
| `unhalt` | authority only | Restores `stake`, `unstake`, `claim`. |

## Parameters and defaults

- **Reward rate** (`reward_rate: u64`, default **0** — no rewards
  accrue until the authority sets a rate). Units, exact:
  **reward base units earned per 1 staked base unit per second,
  scaled by 1e9**:
  `pending = staked_amount * reward_rate * elapsed_seconds / 1_000_000_000`.
  Example: 1,000,000 staked base units at rate 1,000 for 3 s accrues
  `1,000,000 * 1,000 * 3 / 1e9 = 3,000` reward base units. Rate 0
  accrues exactly 0 whatever the elapsed time. Arithmetic uses u128
  intermediates with checked conversion back to u64; everything else
  is checked arithmetic. Zero/negative amounts are rejected
  (`InvalidAmount`; amounts are `u64`, so "negative" is not
  representable — zero is the rejected case).
- **High-value threshold** (`high_value_threshold: Option<u64>`,
  default **UNSET** (`None`) — no invented number). Once set, a stake
  account is flagged `is_high_value = true` when its **total staked
  balance** is at/above the threshold. Flagging semantics: the flag
  is evaluated only on `stake`/`unstake`, against the threshold in
  effect at that moment. Setting the threshold does **not**
  retroactively re-flag existing stakes, and unsetting it does
  **not** clear flags until the next `stake`/`unstake` on that
  account. What amount counts as high is still undefined — that is
  Richard's decision, not this program's.
- **Reward vault funding.** The program never mints tokens. Rewards
  are paid from the reward vault token account, which the authority
  (or anyone) funds with plain SPL transfers. `claim` pays the full
  accrued amount or fails: if the vault holds fewer tokens than
  accrued, the claim fails with `InsufficientRewardFunds` and state
  is unchanged; the authority must top the vault up.
- **Rate changes are not snapshotted per staker.** Rewards accrue
  lazily per stake account, at the rate in effect when the staker
  next interacts (`stake`/`unstake`/`claim`), applied to the whole
  period since their last update. If the authority changes the rate,
  the new rate applies to the full elapsed period since each
  staker's last update. A production version should snapshot accrual
  at rate change (e.g. a global reward-per-token accumulator).
- **Stake accounts** are PDAs (`["stake", config, staker]`), created
  on first `stake` via `init_if_needed` (anchor-lang feature
  `init-if-needed`). Re-initialization is not a risk here: the PDA
  seeds bind the account to one config + one staker, and the
  instruction rewrites `staker`/`config` to the same seed-bound
  values every time.
- **Halt** is immediate and authority-only; `unhalt` is
  authority-only. While halted, `stake`/`unstake`/`claim` fail with
  `StakingHalted`. Unauthorized admin calls fail with `Unauthorized`.

## State

- `StakingConfig`: `authority`, `mint`, `reward_rate`,
  `high_value_threshold: Option<u64>`, `total_staked`,
  `is_halted`, `vault_bump`.
- `StakeAccount`: `staker`, `config`, `amount`,
  `rewards_accrued`, `last_update`, `is_high_value`, `bump`.
- Token accounts: vault (`["vault", config]`) holds staked tokens;
  reward vault (`["reward-vault", config]`) holds reward funding.
  Both are owned by the `vault-authority` PDA
  (`["vault-authority", config]`), which signs vault transfers via
  seeds. The config itself is a plain (non-PDA) account created at
  initialize, like the v2 vault.

## What is UNSET / unverified (do not fill in)

- No APY, no tiers. The RichGen landing page's 14.7% APY and
  Bronze/Silver/Gold/Diamond tiers are UNVERIFIED demo numbers and
  are NOT used anywhere in this program.
- No 2%/3% split. This program does NOT implement the locked
  2%/3% net-profit split — that is the separate payout program.
  Staking rewards here are a configurable authority-set rate, not
  the locked deal.
- No earning source, no asset in/out, no conversion, no agent
  wallets. The earning source is still unnamed (design doc Q1).
- No mint. No mainnet program ID. The program ID below is a
  disposable localnet test ID only.

## Program ID (disposable test ID only)

`76pnZAS5AwKHKiaN8AiomndhoGjrFhn5pYAACQryuSU7`

Generated fresh with this project (`solana-keygen`, localnet only)
and set as `declare_id!`, in `Anchor.toml`, and in the IDL. The
deploy keypair at `target/deploy/richgen_staking-keypair.json`
derives to exactly this address — there is no keypair/ID mismatch
for this program (the mismatch noted for the v2 vault, where a
fresh rebuild keypair no longer matched its Nov 1 declared ID,
does not apply here because this ID was generated with the
project). Never present this address as a mainnet ID. A fresh
rebuild with a new keypair would need the ID re-pointed for
localnet; that is expected and harmless for test IDs.

## How to build

Toolchain fix (recorded 2026-11-15 — plain `anchor build` does NOT
work in this VM, see below):

1. Use the real binary, NOT the `anchor` shim. The shim is broken
   here (AVM self-updates mid-run, then cannot canonicalize its own
   path; `anchor --version` fails the same way):
   `~/.avm/bin/anchor-0.31.1`.
2. Set `TMPDIR=~/tmp` before building. `/tmp` is a 512M tmpfs and
   the 463 MB platform-tools tarball fills it ("No space left on
   device"). `~/tmp` has ~127 GB free.
3. The SBF build's cargo must be >= 1.85. `anchor build` resolves
   at best cargo 1.84 (platform-tools v1.51.1), but the locked deps
   (block-buffer 0.12.1 via digest 0.11.3, in the solana-program
   2.3.0 tree) require edition2024, i.e. cargo >= 1.85. Empirically
   checked 2026-11-15: v1.46.1 (cargo 1.79.0) FAILS, v1.51.1
   (cargo 1.84.0) FAILS, v1.52 (cargo 1.89.0) OK, v1.58 (cargo
   1.95.0) OK. The v1.52/v1.58 toolchains are cached in
   `~/.cache/solana/` but anchor's resolution does not select them.
4. Build the `.so` directly with the cached v1.52 cargo (this is
   what was done for the shipped artifact):
   ```sh
   export TMPDIR=~/tmp
   export PATH="$HOME/.cache/solana/v1.52/platform-tools/rust/bin:$HOME/.cargo/bin:$HOME/.local/share/solana/install/active_release/bin:$PATH"
   cargo build --target sbf-solana-solana --release
   cp target/sbf-solana-solana/release/richgen_staking.so target/deploy/richgen_staking.so
   ```
   (The parallel payout build used the equivalent
   `cargo-build-sbf build-sbf --tools-version v1.52`.)
5. Generate the IDL + TS types separately (the combined
   `anchor build` also fails at its IDL step with a
   `--tools-version` flag-passing error; the separate step is the
   known-good path):
   ```sh
   export TMPDIR=~/tmp
   ~/.avm/bin/anchor-0.31.1 idl build \
     -o target/idl/richgen_staking.json \
     -t target/types/richgen_staking.ts
   ```
   Two fixes were needed for the IDL step to succeed: the program
   `Cargo.toml` needs `anchor-lang` with the `init-if-needed`
   feature (the `stake` instruction uses `init_if_needed`), and its
   `idl-build` feature must include `anchor-spl/idl-build` (without
   it the host IDL compile fails with `DISCRIMINATOR` /
   `create_type` / `insert_types` not found for
   `anchor_spl::token::Mint` / `TokenAccount`).

Build evidence (2026-11-15): `cargo build --target
sbf-solana-solana --release` with cargo 1.89.0 succeeded after two
source fixes (the `init-if-needed` feature and two signer-seed
temporaries); final incremental rebuild re-verified the same
sha256. `.so` 447,336 bytes. No `anchor build` invocation in this
VM can reproduce that without the v1.52 step above.

## How to test

```sh
# Typecheck only — no validator needed:
./node_modules/.bin/tsc --noEmit -p tsconfig.json   # exit 0 (2026-11-15)

# On-chain (BLOCKED in this VM — see Status):
~/.avm/bin/anchor-0.31.1 test --skip-build
```

`anchor test --skip-build` is required (not plain `anchor test`)
because plain `anchor test` runs `anchor build` first, which hits
the toolchain clash above. `--skip-build` uses the prebuilt `.so`
in `target/deploy/`. Note the first attempt in this VM failed
fast because the validator had not finished starting
("Unable to get latest blockhash"); `[test] startup_wait = 60000`
was added to `Anchor.toml` for that. The second attempt was
interrupted by a runtime restart with no confirmed result, and per
the 2026-11-15 readiness update no further validator attempts are
made here: the VM blocks UDP, so local validator transactions
never confirm. Run the suite on a host where the validator works.

Tests (8, `tests/richgen_staking.ts`; all call the exact
instruction names from the IDL — verified against
`target/idl/richgen_staking.json`):

1. initialize defaults: rate 0, threshold unset, not halted, empty vaults.
2. stake/unstake round-trip with exact token balances.
3. claim accrues zero at the default rate 0 (after a 2 s wait).
4. claim accrues exactly at the configured rate (expected value
   computed from the claim transaction's on-chain block time).
5. unstake rules: zero and over-balance rejected, full unstake
   allowed (no lockup).
6. threshold flagging once set: below not flagged, at/above flagged,
   flag clears 1 below; unset threshold does not flag.
7. halt blocks stake/unstake/claim and unhalt restores them;
   unauthorized halt rejected.
8. unauthorized `set_reward_rate` / `set_high_value_threshold`
   rejected; rate unchanged afterwards.

Test keypairs are disposable: the mint is created fresh per run,
stakers are freshly generated keypairs funded with a localnet
airdrop, and everything is thrown away with the validator. The
provider wallet is the pre-existing localnet-only throwaway at
`~/.config/solana/id.json` (never funded, never used for mainnet).

## Honest limits

- Not deployed anywhere (localnet only). Not audited. No real
  token mint, no live rewards, no earnings.
- On-chain behavior is UNPROVEN until the suite runs on a host
  where the local validator works. The program compiles and its
  IDL is generated; that is the whole of the evidence here.
- The rate-change simplification and the all-or-nothing claim on
  an underfunded reward vault (see "Parameters") are known
  limitations to revisit before any real use.
- `anchor test` in this VM cannot pass for environmental reasons
  (UDP blocked); that says nothing about the program either way.

## What still blocks going live

- On-chain test pass on a host where the validator works.
- Devnet rehearsal with test tokens only.
- Professional audit of the exact built program.
- A deploy signer Richard controls and a funded fee budget (the
  deploy-payer plan was cancelled 2026-11-05; there is currently
  no payer), plus Richard's explicit approval for that exact
  audited build.
- The design doc's open questions: earning source, asset in,
  convert-into, payout destinations, and what counts as a
  high-value stake (threshold still UNSET by default).
