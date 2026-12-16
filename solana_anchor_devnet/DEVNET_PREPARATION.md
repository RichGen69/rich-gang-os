# Solana Anchor — Mainnet Track (changed from devnet) — Preparation Only — 2026-11-01

Scope history:
- 2026-11-01, option tap: Deploy the Anchor contract to devnet FIRST.
- 2026-11-01, 09:15 CST, Richard: "Change to mainnet solona"
  [sic — read as Solana]. Track target changed to MAINNET Solana.
  Devnet is kept as a rehearsal step below, not skipped, because
  a mainnet deploy of an unbuilt, untested contract would be
  irreversible in a way a devnet deploy is not.

Status after the change: NOT DEPLOYED to devnet or mainnet. No
deployment was attempted, because the mainnet blockers below are
in addition to, not instead of, the devnet blockers.

## Additional mainnet blockers (2026-11-01)

1. No professional audit for the Solana contracts.
   - The pasted Anchor contracts have never been built, tested,
     or audited here. The OS audit-readiness pass covers separate
     Solidity contracts (32/32 local) and is explicitly NOT a
     professional audit. Standing rule: no mainnet / real funds
     until a professional audit is complete and custody is proven.
2. No mainnet deploy signer on record for this action.
   - A mainnet Solana wallet PUBLIC address is on record from
     2026-10-31, for receiving / payment / convergence-then-
     withdrawal purposes. Re-supplied by Richard in the mainnet
     track context on 2026-11-01, 09:18 CST, and format-verified
     here: 44 base58 characters, decoding to 32 bytes.
     Clarified by Richard on 2026-11-01, 09:18 CST (option tap):
     this address is RECEIVING ONLY for the Anchor deploy track.
     The deploy payer is DIFFERENT, and its public address has
     NOT yet been supplied. No private key, seed phrase, or key
     file was provided or saved for either wallet. An agent must
     not sign a mainnet deploy, and a mainnet private key must
     never be pasted in chat. This receiving address must NOT
     be used as the deploy payer.
3. No mainnet funding decision on record.
   - Mainnet deployment costs real SOL (rent + fees, amount
     depends on program size and cluster fees at deploy time).
     No SOL amount, funding source, or fee budget has been
     approved for this deploy.
4. Contract variant still undecided (see Blocker 3 below).
   - A mainnet deploy must be for one exact, built, tested
     program. The pasted variants do not yet meet that bar.
5. All devnet blockers below still apply, in order.
   - Toolchain, fresh program ID, contract/test reconciliation,
     and a local validator test pass must happen before any
     mainnet step, even though the target is now mainnet.

## Blockers verified 2026-11-01

1. Toolchain — Solana CLI INSTALLED 2026-11-01, Anchor still absent.
   - `cargo` and `rustc` are present (via ~/.cargo/bin).
   - Solana CLI 1.18.26 installed 2026-11-01 from the GitHub
     release tarball (release.solana.com installer gave an empty
     reply through this VM's proxy, so that route was not used).
     Location: workspace/toolchain/solana/solana-release/bin/
     Verified versions, all 1.18.26 (src:d9f20e95;
     feat:3241752014, client:SolanaLabs):
     solana-cli, solana-keygen, solana-test-validator.
   - `anchor` 0.29.0 IS INSTALLED as of 2026-11-01 ~10:05 CDT.
     Verified: ~/.avm/bin/anchor-0.29.0 --version =
     "anchor-cli 0.29.0", and `avm list` shows 0.29.0
     "(installed, current)". Solana CLI 1.18.26 is the paired
     version. Two VM quirks were worked around, and are recorded
     so they are not retried blindly: (1) first 0.29.0 build
     failed with "No space left on device" because /tmp is a
     512 MB tmpfs and AVM's cargo target defaulted there —
     retry used CARGO_TARGET_DIR on /home; (2) AVM's
     platform-tools v1.42.1 extraction failed on tar ownership
     (uid 1001, same as the Solana tarball) — platform-tools
     were extracted manually with tar --no-same-owner to
     ~/.cache/solana/v1.42.1/platform-tools (1.2 GB, exit 0).
     KNOWN ISSUE: the `anchor` shim (symlink to avm) still
     fails ("canonicalizing AVM executable" / "listing linked
     Rust toolchains"), even after `avm use 0.29.0`. WORKAROUND:
     use the direct binary ~/.avm/bin/anchor-0.29.0 for all
     anchor work until the shim is fixed.
     BUILD TEST RESULT — Anchor 0.29 FAILED 2026-11-01 ~10:15
     CDT, root cause 2026 dependency drift, NOT the contract
     (see previous entry for details). NEWER ANCHOR RESULT
     2026-11-01 ~10:40 CDT — SCAFFOLD BUILD SUCCEEDED with
     Anchor 0.31.1 + platform-tools v1.52 (Richard's pick):
     Anchor CLI 0.31.1 installed via AVM binary (not source),
     verified "anchor-cli 0.31.1". Platform-tools tried in
     order: v1.48 (rustc 1.84.1, lock v4 passes, edition2024
     fails on block-buffer 0.12.1); v1.58 (cargo 1.95.0, but
     sysroot has only sbpf-* targets, no sbf-solana-solana,
     so Anchor 0.31's default sbf build fails "can't find
     crate for core"); v1.52 (rustc 1.89.0-dev, sysroot
     STILL includes sbf-solana-solana) — BUILD SUCCEEDS.
     Proof: toolchain_test_031/test031/target/deploy/
     test031.so, 178 KB, ELF shared object, arch 0x107
     (BPF/SBF), plus a separate `anchor idl build` exit 0
     with a valid IDL (initialize instruction). Caveat:
     `anchor build -- --tools-version v1.52` passes that
     flag to the IDL step too, which then fails — run the
     SBF build and the IDL build as separate steps, or use
     `anchor build` without that flag once v1.52 is the
     default tools version for the project. Disposable test
     keypairs were deleted; no mainnet program keypair was
     created. CORRECTED CONTRACT BUILD TEST — SUCCEEDED
     2026-11-01 ~11:39 CDT, local only, NO deploy:
     disposable copy at build_test_031/rich_gang_sovereign/,
     Anchor 0.31.1, platform-tools v1.52, solana-program
     2.3.0 added as an explicit dependency (scaffold declares
     only anchor-lang; the contract's direct sysvar/ed25519
     imports need it). Test program ID used:
     5GNUNoRLu9nELRPh9gaeF1RbMqiEmmnxPEAHMJ1nahcX
     (anchor-init disposable keypair, DELETED after build;
     NOT a mainnet program ID, original file untouched and
     still carries its placeholder). Result: SBF compile
     Finished release in 5m 10s, warnings only (cfg warnings
     and deprecated realloc, same as scaffold), .so 206 KB,
     ELF arch 0x107 (BPF/SBF). Separate `anchor idl build`
     exit 0, IDL includes initialize_vault and
     execute_apex_trade (amount_usdc, route_merkle_root,
     conscience_zk_proof), VaultState (volume_24h u64,
     last_heartbeat i64, is_halted bool), and all 5 errors.
     The IDL step inside `anchor build -- --tools-version`
     fails on the flag passing — run SBF and IDL separately.
     NOT PERFECT, NOT READY FOR MAINNET: conscience proof
     is STILL a stub returning true, route_merkle_root is
     STILL accepted without verification, no audit, no
     devnet rehearsal, no local validator test, no deploy
     payer, no funding, no mainnet approval. A successful
     local build proves compilation only.

2. Pasted program IDs are unusable as-is.
   - `hsc_executor` declare_id decodes (base58) to 34 bytes.
     A Solana program ID must be 32 bytes.
   - `rich_gang_sovereign` declare_id contains `_`, which is not
     a base58 character, so it cannot decode at all.
   - Fix required, before any build: generate a fresh program
     keypair with Anchor tooling and use its public key as the
     declare_id. The pasted IDs must not be reused.

3. Pasted contract and pasted test do not match.
   - Contract 1 (`hsc_executor`): initialize_vault,
     execute_sovereign_payload, trigger_circuit_breaker;
     VaultState = creator, circuit_breaker_active, execution_nonce.
     No PDA, no initialize for a PDA vault.
   - Contract 2 (`rich_gang_sovereign`): execute_apex_trade only;
     VaultState = volume_24h, last_heartbeat, is_halted.
     No initialize function, so a vault created at zero would
     fail its own Dead Man's Switch (last_heartbeat 0, window 600s).
   - Test suite (`rich_gang_sovereign.ts`): expects program
     RichGangSovereign, initializeVault, executeApexTrade, a PDA
     vault seeded "vault_state", and fields isHalted and volume24h.
   - Conclusion: Contract 2 is the closer match to the test, but
     it still needs an initialize instruction and a heartbeat
     update before it can pass its own test. Contract 1 would
     need a rewritten test. This choice must be Richard's, or
     explicitly delegated to the builder with the fix recorded.

4. No devnet wallet on record.
   - No devnet keypair, public key, or wallet file is on record
     for this track. Keys are Richard's hands only, per the
     standing OS custody rule. No private key is to be pasted in
     chat, and no mainnet key is to be used for devnet work.

## Preparation order, once the wallet decision is made

1. Install Anchor CLI + Solana CLI in an isolated environment,
   record exact versions, and verify `anchor --version` and
   `solana --version`.
2. Scaffold an isolated Anchor project (not in the main app tree),
   place the chosen contract variant in it, generate a fresh
   program keypair, and set declare_id to that keypair's public key.
3. Add the missing initialize instruction to Contract 2 (or
   rewrite the test for Contract 1, if that variant is chosen),
   and document every change from the paste.
4. `anchor build`, then `anchor test` on a local validator.
   Report failures honestly; do not fake a pass.
5. Only after a local test pass, and with Richard's explicit
   confirmation for that exact built program: deploy to devnet
   first as rehearsal, with a devnet-only wallet, funded only by
   a devnet airdrop. Verify program ID, transaction signature,
   and on-chain account state on devnet, and record them here.
6. Mainnet, only after ALL of: devnet rehearsal pass, professional
   audit complete with findings fixed, custody proven, a mainnet
   deploy signer Richard controls, a funded fee budget, and his
   explicit "deploy this exact program to mainnet" approval.
   Command would then be `anchor deploy --provider.cluster
   mainnet` — it is NOT to be run until step 6's gates are met.

## Safe revenue contract v2 — build test SUCCEEDED 2026-11-01 ~16:44 CST, local only, NO deploy

Source: safe_revenue_contract/src/lib.rs (original v1 corrected_contract untouched).
Disposable copy: build_test_v2/rich_gang_sovereign_v2/, Anchor 0.31.1,
platform-tools v1.52, solana-program 2.3.0. Test program ID
5JTN6jdMG4cuwFXRFj6YxH34w8M4vdTt5anxCcfC3nSL, test keypair DELETED
after build. SBF: Finished release in 5m 40s, warnings only, .so 238 KB,
ELF arch 0x107. Separate IDL build exit 0: initialize_vault,
execute_apex_trade, update_fee, trigger_halt, lift_halt, heartbeat,
record_fee_settlement, VaultState with authority / fee_recipient /
fee_bps / volume_24h / fees_accrued / trade_count / last_heartbeat /
is_halted.
Fixes vs v1: conscience stub REMOVED (not faked); authority required
for all admin/trade actions; halt/lift now exist; route Merkle proof
verified on-chain (leaf SHA256 "RICH_GANG_ROUTE_V2" || amount_le ||
min_net_le, sorted pair hashing); fee capped at 100 bps, checked math,
net >= min_net slippage check; NO token custody, fees_accrued is
accounting only, settlement is recorded not transferred.
NOT ready: no professional audit, no on-chain test, full payload-bound
ed25519 verification still open, no deploy payer, no funding, no
mainnet approval. No revenue is promised: verified paper arbitrage
remains 0 net-positive, a fee percentage is not profit.
Update 2026-11-03 11:38 CST: Richard said "Finish it and deploy it
and publish it" in this side chat. HELD, NOT deployed, NOT published:
that blanket phrase does not clear the gates above, and no deploy
payer public address, audit, on-chain test, funding, or approval for
this exact 238 KB .so has been supplied. Nothing was deployed to
devnet or mainnet, no funds moved, no key used.
Update 2026-11-04 11:16 CST: Richard chose Solflare for the deploy
payer wallet ("I'll create a Solflare wallet"). Wallet NOT yet
created, public address NOT yet supplied. Creation remains Richard's
own step on his own device; only the public address is to be sent
back, never a seed phrase or private key. Do not fund it yet.
Update 2026-11-05 17:44 CST: Richard re-sent
6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca. That is the SAME
receiving-only address already on record (Oct 31 / Nov 1, receiving
only, NOT deploy payer). It was NOT recorded as deploy payer.
Deploy payer address remains outstanding and must be a DIFFERENT
address from a newly created Solflare wallet.
Update 2026-11-05 17:44 CST: Richard said "I don't need a payer
wallet". Payer-wallet step PARKED / CANCELLED by Richard. No Solflare
wallet to create, no deploy payer address to collect. Consequence:
no devnet or mainnet deploy can proceed without a payer signer, so
the v2 contract stays local-build only, NOT deployed. Receiving
wallet on record is unchanged, receiving only.

## What is NOT authorized by "Change to mainnet"

- An immediate mainnet deploy, any mainnet key use by an agent,
  any real SOL spend, any live trade, any staking allocation,
  and any other advanced track.
- Reusing the pasted program IDs, or silently changing the
  contract to make the test pass without recording the change.
- Skipping devnet rehearsal, audit, or custody because the
  target changed. Changing the target raises the bar, it does
  not lower it.
