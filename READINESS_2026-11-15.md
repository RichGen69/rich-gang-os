# Rich Gang OS — Readiness Report, 2026-11-15

Fix-and-readiness pass ordered by Richard ("Fix issues and problems and ensure
everything is ready for pipeline execution and blockchain and staking
operations"). Work done Sun 2026-11-15, ~15:35–15:50 CST. All work in
`~/workspace/rich_gang_os/`; the verified app tree was not modified. Nothing
deployed, no real funds moved, no live provider calls.

## Fresh re-verification (all run this pass)

| Suite | Standing (2026-11-14) | Fresh (2026-11-15) | Verdict |
|---|---|---|---|
| Room `cargo test` | 24/24 | 24/24 | PASS |
| Vault `forge test` | 41/41 main, 45 total | 45/45 (41 vault + 4 killswitch) | PASS |
| Contracts `forge test` | 43/43 | 43/43 (13 AgentEscrow + 30 ArbitrageExecutor) | PASS |
| Voice unittests | 26/26 | 26/26 | PASS |
| D8 dateparse | 19/19 | 19/19 | PASS |
| Workflow approvals | 13/13 | 13/13 | PASS |
| RichGen operator | 40/40 | 40/40 | PASS |
| Full pipeline | 8/8 | **8/8** (run `20261115T213635Z`, after fix below) | PASS |

Environment notes from the run: `cargo`/`forge` live at `~/.cargo/bin` and
`~/.foundry/bin`, not on the default PATH; `pytest` is not installed, so the
D8 and approval suites were run with stdlib `unittest` and still produced the
exact standing counts.

## Issues found and fixed

### 1. FIXED — Pipeline `room_demo` race (regression vs 2026-11-14)
Run `20261115T213155Z` failed 7/8: `room_demo` panicked at
`room/examples/demo.rs:151` — `no entry found for key` indexing
`snap["room.state.vault"]` after a fixed 250 ms sleep. State publication
travels over NATS and lands asynchronously; the sleep raced the handler.
Danny's own state had not landed when the snapshot was read (aquarius's
forged state was correctly rejected first). The standalone `cargo test`
(24/24) never failed — only the live demo.

Fix (`room/examples/demo.rs`, steps 4 and 5): poll the snapshot / online
status every 50 ms up to a 5 s deadline instead of trusting a fixed sleep; a
missing key now fails the check cleanly (`DEMO FAIL`) instead of panicking.
Verification: demo run standalone — **22/22 checks PASS**; full pipeline
re-run `20261115T213635Z` — **8/8 stages PASSED**.

### 2. FIXED — Solana toolchain clash (`anchor build` failed)
`anchor build` failed because the SBF build resolved cargo 1.79.0, and the
locked `block-buffer 0.12.1` requires `edition2024` (cargo >= 1.85). Full
log: `solana_anchor_devnet/build_test_v2/LOCAL_TEST_2026-11-15.md`.

Fix, verified **twice independently**:
- Main-chat agent, in `build_test_v2/`: `anchor build` PASSES with
  `--tools-version v1.52` (cargo 1.89.0); fresh `.so` 242,736 bytes,
  sha256 `2f09285a…`; test file fixed to call `initialize_vault`.
- This pass, scratch project
  `solana_anchor_devnet/toolchain_fix_verify/` (disposable program ID only,
  `build_test_v2/` untouched): `anchor build` PASSES, exit 0, 14m 57s;
  `.so` 242,736 bytes, ELF arch 0x107, sha256
  `e33ac4a5175f0046955103bd50e0d59ee19effc26ed0d06d4f7364a9d0acb715`;
  separate IDL build exit 0 with all 7 instructions. Full log:
  `toolchain_fix_verify/TOOLCHAIN_FIX_VERIFY_2026-11-15.md`.

Exact replayable sequence:
```bash
export TMPDIR=$HOME/tmp   # mandatory: /tmp is a 512M tmpfs
source ~/workspace/flutter_env.sh
export PATH="$HOME/.local/share/solana/install/active_release/bin:$HOME/.cargo/bin:$PATH"
~/.avm/bin/anchor-0.31.1 build --no-idl -- --tools-version v1.52
~/.avm/bin/anchor-0.31.1 idl build -o idl.json
```
Notes: the AVM `anchor` shim is broken in this VM — use the real binary
`~/.avm/bin/anchor-0.31.1`. `--no-idl` + separate IDL step is required
(passing `--tools-version` through the combined build breaks its internal
IDL step). Verified toolchain: Anchor 0.31.1, Solana CLI 2.1.0 (active
release), host cargo 1.99.1, platform-tools v1.52 (cargo 1.89.0). v1.52 was
already cached — no download needed. v1.58 was deliberately not used (its
sysroot lacks the `sbf-solana-solana` target, per the Nov 1 record).
This proves compilation only — not on-chain behaviour, audit, or readiness.

## Issues left OPEN

### 3. OPEN — VM blocks UDP: no local validator test can pass (HIGH, environmental)
`anchor test` for the v2 vault fails 0/1 — not the program: the VM blocks
UDP, so the local validator's transactions never confirm. Same sandbox
family as the `other_tcp` APK block. **Not fixable from inside the VM.**
Consequence: no Anchor program (v2 vault, staking, payout) can be proven
on-chain in this environment, whatever the build result. Any future
on-chain test needs a host/VM where UDP is allowed. Owner: environment —
no one in this tree can fix it; Richard's call whether to test elsewhere.

### 4. OPEN — Program-ID mismatch after rebuild (MEDIUM, latent)
The successful rebuild generated a fresh deploy keypair
(`FMrFRedBZyCfq3tTu6WbXiq2h6t5JrFAaf8hM6NXPSbx`); the Nov 1 keypair for
the declared program ID `5JTN6jdMG4cuwFXRFj6YxH34w8M4vdTt5anxCcfC3nSL`
is gone (searched, not found). Even with UDP fixed, the v2 test would fail
on the ID mismatch unless re-pointed at the fresh address for localnet
only. Owner: decision pending — re-pointing is a per-build localnet action,
not taken here.

### 5. OPEN — EVM contracts unaudited (MEDIUM, standing)
Vault + AgentEscrow + ArbitrageExecutor are hardened and green locally
(45/45, 43/43) and `AUDIT_READINESS.md` marks the in-tree fixes done —
but this is **NOT a professional audit**. No mainnet deployment until a
firm is engaged and custody is proven. Owner: Richard (engage + pay auditor).

## (a) PIPELINE EXECUTION — GREEN

The OS pipelines run end to end right now. Evidence: fresh full pipeline
run `20261115T213635Z`, 8/8 stages PASSED (contracts, vault, room tests,
room demo, voice, D8, approvals, arbitrage smoke), after the one
regression found this pass was fixed and re-proven. All 7 unit suites match
standing exactly. Biggest blocker: none outstanding — the only defect found
was the demo timing race, fixed with poll-based waits.

## (b) BLOCKCHAIN — AMBER

**EVM — green locally, unaudited.** Vault 45/45, contracts 43/43 fresh.
Executor admin is proposal-gated like the vault; rolling-window storage
pruned in both contracts. No deployment, no audit — see open issue 5.

**Solana — builds pass, nothing proven on-chain.** v2 vault: `anchor build`
PASSES with `--tools-version v1.52` (two independent confirmations, same
242,736-byte `.so` size); `anchor test` 0/1, blocked by the VM UDP limit
(open issue 3); program-ID mismatch latent (open issue 4). Staking and
payout programs (elite build, still running at report time — status IN
PROGRESS, verified on disk by this pass, not from the builder's report):
- `richgen_staking`: `.so` 447,336 bytes, sha256
  `1d06dbce166953ed7f1314cb159260d958f0495dfc5df98d3c8b593162b21ed5`,
  IDL present, 8 instruction handlers, tests exist, not run.
- `richgen_payout`: `.so` 305,904 bytes, sha256
  `7e7b78b9b94e004e45a022e3ddf937e53cd1e809843fd1c42996f84de498fc2a`,
  10 instruction handlers, tests exist, not run.
  (`anchor test` cannot pass in this VM for either — open issue 3.)

Biggest blocker: the VM UDP block — no Solana program can be tested
on-chain here. After that: professional audit, deploy signer (payer plan
cancelled — genuinely open), funded fee budget, Richard's explicit approval
for the exact audited build.

## (c) STAKING OPERATIONS — AMBER

What exists: staking program compiled (above, untested on-chain); payout
program compiled (above, untested on-chain); payout-rail design doc;
RichGen operator agent 40/40 in PAPER mode (ledger empty, 0 events);
six earning sources designed, all `not_earning`; wallet watch cron running
every 30 minutes.

Blockers — one line each:
- Wallet at **0 SOL** (re-checked this pass, read-only) — owner: Richard;
  unblocked by him sending seed SOL to
  `6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca`.
- No deployed token — owner: Richard/program; unblocked by token mint +
  liquidity + his per-sale approval (no sale authorized).
- No deployed staking program — owner: build (done, compiled) → audit →
  deploy; unblocked by audit + deploy signer + his approval.
- No audit (any Solana program or EVM contract) — owner: Richard; unblocked
  by engaging/paying a firm; self-funding chicken-and-egg stands (audit
  costs real money before earnings exist).
- No deploy signer — owner: Richard; payer plan cancelled 2026-11-05;
  unblocked by him controlling a signer + fee budget.
- Earning source still unnamed — owner: Richard; unblocked by him naming
  what the agents earn from, in what asset, converted into what.
- High-value stake threshold unset — owner: Richard; unblocked by him
  naming the amount.
- No agent wallets on record — owner: Richard; unblocked by him supplying
  agent payout addresses (none invented).
- Per-source vs pooled netting — owner: Richard; unblocked by his call.

Biggest blocker: wallet at 0 SOL and no deployed token or program — there
is nothing to stake, nothing to pay gas with, and no earnings to split.
The machinery is built and tested; the operation cannot start until the
funding and deployment gates clear.

## READY NOW vs STILL NEEDS RICHARD

**Ready now:** full OS pipeline end to end (8/8); all local suites green;
Solana builds reproducible with `--tools-version v1.52`; Room demo
deterministic; operator agent running in paper mode; payout-rail design,
six earning sources, and the wallet watch all in place.

**Still needs Richard:** seed SOL to the wallet; naming the earning source,
conversion, payout destinations, high-value threshold, and netting rule;
provider accounts/keys + Danny's real voice ID; engaging/paying a
professional auditor; generating/holding the real operator key; any
deployment or real-trading decision through the approval gate; the mesh
infrastructure choice; a host where UDP works if on-chain Solana tests are
wanted; the new Texas ID and the APK unblock (standing app blockers).
