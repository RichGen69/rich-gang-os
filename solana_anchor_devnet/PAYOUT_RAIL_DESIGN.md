# Solana Payout Rail — Design (read-only gap analysis)

Status: **DESIGN ONLY — NOT BUILT, NOT DEPLOYED.** Written 2026-11-15.
Read against the actual program source. No code in this document. No invented
economics, no mock numbers. Every figure is either Richard's locked deal
terms or labelled UNVERIFIED / OPEN.

Related: the local validator test for the v2 program is running separately
in the main chat (project `build_test_v2/rich_gang_sovereign_v2`). This
document does not touch that project, does not run any validator/build
commands, and does not duplicate that test. Its result is still pending
at the time of writing and is NOT assumed here.

## Locked deal terms (Richard, 2026-11-15 — treat as fact)

- Solana is the payout rail: Richard's payouts, conversion of whatever
  the agents earn, and the agents' own withdrawals all run through Solana.
- Agents get **2% of NET PROFIT actually made and converted** (not gross
  volume), rising to **3% if they make money within the first hour after
  deployment**. Richard keeps 98% (97% at the 3% tier).
- Agents work **10–12 hours a day with time off**. The 24/7
  continuous-earning requirement was retracted ("just kidding").
- Staking handles **HIGH-VALUE stakes**. What amount counts as high is
  still undefined.
- **Self-funding rule:** the system has to pay for itself — no outside
  funding; its own earnings must cover its costs.
- The earning source itself is still **UNNAMED**.
- Richard's receiving wallet (public address only):
  `6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca` — receiving ONLY,
  never a deploy payer (payer plan cancelled 2026-11-05). No private
  key exists here.

## (a) What the existing program actually does

Two program sources exist. The one under test is **v2**. The older
v1 (`corrected_contract/src/lib.rs`) is described second because it is
NOT the program being tested.

### v2 — `build_test_v2/rich_gang_sovereign_v2` (program under test)

Source status per its own header: SOURCE ONLY, NOT AUDITED, NOT
DEPLOYED, NOT TESTED ON-CHAIN (as of writing; the local validator
test is in progress elsewhere). Its `declare_id!` value is labelled
in-source as a placeholder for a disposable build-test copy only.

`VaultState` fields (as read from source):
`authority`, `fee_recipient`, `fee_bps`, `volume_24h`,
`fees_accrued`, `trade_count`, `last_heartbeat`, `is_halted`.

Instructions, as read from source:

1. **`initialize_vault(fee_bps, fee_recipient)`** — Sets
   `authority` = the payer's key (set once at init, cannot be
   changed by this program), `fee_recipient`, `fee_bps` (rejected
   if above the 100 bps / 1.00% hard cap), `volume_24h = 0`,
   `fees_accrued = 0`, `trade_count = 0`, `last_heartbeat` = current
   clock time, `is_halted = false`. Richard sets `fee_bps` at init
   within the cap; no default is chosen by the program.
2. **`execute_apex_trade(amount_usdc, min_net_usdc, route_merkle_root, route_proof)`** —
   All checks run before any mutation: amount > 0; vault not
   halted; heartbeat within the 600-second window; caller is the
   stored authority; an ed25519-program instruction immediately
   preceded this one (a presence check — see the honest limit
   below); the Merkle proof verifies against the root for the
   leaf `SHA256("RICH_GANG_ROUTE_V2" || amount_le || min_net_le)`
   with sorted pair hashing. Fee = `amount * fee_bps / 10000`
   (checked arithmetic, hard-capped at 100 bps). Net =
   `amount - fee`; the trade is rejected if net < `min_net_usdc`
   (caller-supplied slippage protection). On success it adds the
   gross amount to `volume_24h`, adds the fee to `fees_accrued`,
   increments `trade_count`, and refreshes `last_heartbeat`.
   It moves no tokens and holds no funds.
3. **`update_fee(fee_bps, fee_recipient)`** — Authority only.
   Changes the fee rate (still capped at 100 bps) and the stored
   fee recipient. Accounting only; it pays nobody.
4. **`trigger_halt()`** — Authority only. Sets `is_halted = true`.
   Blocks all trades.
5. **`lift_halt()`** — Authority only. Clears the halt AND refreshes
   `last_heartbeat` at lift, so a vault halted past its window
   cannot resume stale.
6. **`heartbeat()`** — Authority only. Refreshes `last_heartbeat`
   to the current clock time.
7. **`record_fee_settlement(amount)`** — Authority only. Reduces
   `fees_accrued` by `amount` (rejected if `amount` exceeds
   accrued). This is bookkeeping only: it records that a
   settlement was paid off-chain or by a separate token program.
   It transfers nothing.

Deliberate design facts of v2 (from its own header):
- **NO CUSTODY.** The program holds no SOL and no USDC and moves no
  tokens. `fees_accrued` is accounting only. A program that cannot
  hold funds cannot be drained of funds. Adding token transfers
  needs a separate audit.
- The conscience-proof stub from v1 was REMOVED, not fixed: no TEE
  attestation verifier was supplied, so v2 makes no conscience claim.
  Binding approval is the authority signature plus the ed25519
  presence check.
- Honest limit, stated in-source: the ed25519 check proves an
  ed25519 instruction immediately preceded this one. It does NOT
  by itself prove that signature covered this trade's exact
  payload. Full payload-bound ed25519 verification is still open.

### v1 — `corrected_contract/src/lib.rs` (older, NOT the program under test)

Two instructions only: `initialize_vault` (sets `volume_24h = 0`,
`last_heartbeat` = now, `is_halted = false`) and
`execute_apex_trade` (adds gross amount to `volume_24h`, refreshes
heartbeat). Its `VaultState` has only `volume_24h`,
`last_heartbeat`, `is_halted`. It has NO authority, NO fee, NO
halt/lift, NO heartbeat instruction, NO settlement instruction.
Its conscience-proof function returns `true` unconditionally (a
stub, not verification), and it accepts `route_merkle_root`
without verifying it. Its `declare_id!` is a placeholder. v1 is
superseded by v2 for any payout-rail work; nothing in this design
is built on v1.

### What neither program has

- No stake / unstake / claim instruction. There is **no staking
  program** in this tree. The vault is a trade vault, not a
  staking contract. Staking (for the high-value stakes Richard
  confirmed) would be a separate program or a separate
  instruction set, designed and audited on its own.
- No token transfer of any kind. No SOL, USDC, or other token
  ever moves through either program.
- No record of cost, buy price, sell price, or conversion. The
  only money-like numbers are gross volume and accrued fees.

## (b) Gap list — what the payout rail needs that does not exist

Every item below is **NEW** and **NOT BUILT**. Nothing here is
implemented, and no item below is implied to exist by the
presence of a similarly-named field.

1. **Net-profit recording — NEW, NOT BUILT.** The program records
   gross volume (`volume_24h`) and its own fee (`fees_accrued`).
   Neither is profit. A fee percentage is not profit. Net profit
   requires, per earning event: what went in (cost basis), what
   came out (realized proceeds), and the costs paid along the way
   (venue fees, program fees, conversion spread, rent/compute if
   counted). No field and no instruction records any of these.
   Until net profit is recorded somewhere trustworthy, the 2%/3%
   split has no input to compute from.
2. **Split computation (2% / 3%) — NEW, NOT BUILT.** No
   instruction computes an agent share. No field stores a share
   rate, a tier, or an accumulated agent balance.
3. **First-hour trigger — NEW, NOT BUILT.** There is no
   deployment-timestamp field. `last_heartbeat` is a liveness
   timestamp that refreshes on every trade/heartbeat/lift; it is
   NOT a deployment time and cannot be used as one. No field
   records when the program was deployed, when the first profit
   was made, or whether the 3% tier is locked in.
4. **Distribution to Richard vs agents — NEW, NOT BUILT.** The
   program moves no tokens. `fee_recipient` is a stored pubkey
   that is never paid on-chain. There is no instruction that
   sends funds to Richard's wallet, to any agent wallet, or to
   anyone.
5. **Agent wallet registry — NEW, NOT BUILT.** No agent wallet
   addresses exist on record anywhere in this workspace. None
   are invented here. Registration (which agent, which address,
   who may change it, and how a compromised agent address is
   revoked) is an unbuilt design item, not a data-entry item.
6. **Conversion hook — NEW, NOT BUILT.** Nothing in either
   program converts one asset into another, records a
   conversion, or verifies a conversion happened. The deal says
   the split is on profit "actually made and converted" — the
   conversion step has no on-chain representation at all today.
7. **Withdrawal / claim — NEW, NOT BUILT.** There is no claim
   instruction for agents and no withdrawal instruction for
   Richard. `record_fee_settlement` only decrements an
   accounting counter; it does not release funds, because the
   program holds none.
8. **Staking — NEW, NOT BUILT.** No staking program exists. The
   high-value-stake handling Richard confirmed has no contract,
   no threshold definition, and no reward accounting.

## (c) Design for the split

### How net profit is defined (proposed — needs Richard's confirmation)

Net profit for one earning event =
**realized proceeds − cost basis − direct costs**,
where direct costs are the fees and spreads actually paid to
make that profit (venue taker fees, program fee if any,
conversion spread). Rent, compute, and other operating costs
are NOT included in this definition unless Richard says they
are — that is an open question, because it changes the split.

Rules that follow from the locked deal:
- The split is computed on net profit **actually made and
  converted**. Profit that is only on paper (an open position,
  an unconverted token balance) does not count. Profit that has
  been realized but not yet converted does not count yet.
- The split is computed per settled event (or per settlement
  period, if Richard prefers periodic settlement — OPEN), not
  on gross volume. `volume_24h` must never be used as the
  split basis; it is gross throughput, and using it would pay
  agents on money that was never profit.
- `fees_accrued` must never be used as the profit basis
  either: it is the program's own fee (capped at 1%), not
  realized profit, and it is accounting only.

### How net profit is measured on-chain (the honest problem)

The current program cannot measure net profit, because it
never sees a buy price, a sell price, a cost, or a conversion.
Two honest options, in order of increasing trust:

- **Option A — off-chain computation, on-chain attestation
  (simplest, weakest).** The earning engine computes net profit
  off-chain from its own trade records, and an authority-signed
  instruction records the settled net profit for a period
  (amount, asset, conversion evidence reference). The chain
  trusts the authority's signature, not the arithmetic. This
  matches the existing program's shape: it is already
  accounting-only, and `record_fee_settlement` is already the
  pattern for "paid elsewhere, recorded here." The split is
  then computed from the recorded settled-profit figure.
- **Option B — on-chain P&L account (stronger, more work).**
  A new account records, per earning event, cost basis,
  proceeds, and costs, each posted by the authority with the
  trade that produced them, and net profit is derived on-chain
  by checked arithmetic. This removes the need to trust an
  off-chain spreadsheet, but it requires the earning engine to
  post every leg on-chain, and it still trusts the authority
  to post true legs. It is a v3 program change plus audit.

Neither option is chosen here. Option A is the only one
compatible with the program as it stands; Option B is the
only one that makes the chain itself the source of truth.
Richard's answer to "what do the agents earn FROM" decides
which is even possible — if the earning source never touches
this program, Option B cannot be built on this program at all.

### The first-hour trigger rule (exact, as designed)

- `deployed_at` (NEW field, does not exist today) is set once
  at vault initialization to the clock time of the deploy
  transaction. It is never changed afterward.
- The first-hour window is `deployed_at` to `deployed_at + 3600`
  seconds.
- The tier locks the first time a settled net-profit event
  with amount > 0 is recorded with a timestamp inside that
  window: tier becomes 3% (300 bps of net profit) and stays
  locked for the life of the vault. If no settled profit lands
  inside the window, the tier stays 2% (200 bps).
- The trigger is "money made within the first hour," per the
  deal — not "first trade within the first hour" and not
  "deployment happened." A trade that loses money, or a
  profitable trade that is not yet converted, does not trigger
  the tier. The recording event that locks the tier must be a
  settled, converted profit.
- Edge cases to be nailed down in the build (OPEN, not decided
  here): whether the window is measured from program deploy or
  from first vault initialization (they can differ if the
  program is deployed before any vault is initialized); and
  whether a profit recorded late (settlement posted after the
  window for a trade that happened inside it) counts by trade
  time or by recording time. The design recommendation is
  recording time, because that is what the chain can see — but
  it is Richard's call.

### Agent wallet registration (design, no addresses)

- No agent wallet addresses exist on record. None are invented
  in this document. Registration cannot happen until Richard
  supplies (or the agents generate, under his approval) real
  addresses.
- Design shape: a registry account mapping agent identity to
  a payout address, writable only by the vault authority, with
  one address per agent and a recorded change history. An
  address change must not redirect already-accrued balances
  without an explicit, authority-signed instruction — otherwise
  a compromised registry entry steals accrued payouts.
- Whether each agent has its own wallet or shares one agent
  pool wallet is OPEN. A pool wallet is simpler but means the
  split between agents is off-chain; individual wallets make
  each agent's share auditable on-chain.
- Richard's receiving wallet (`6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca`)
  is the owner payout address. It is receiving-only and is
  never a deploy payer.

## (d) Self-funding order of operations

1. **Local validator test** (in progress separately in the main
   chat, for the existing v2 program only) — proves the program
   builds and its instructions behave on a local chain. Free.
2. **Devnet rehearsal with test tokens only** — the same built
   program, deployed to devnet, exercised end-to-end (init,
   trade, halt, lift, settlement) with worthless test tokens.
   Free in money terms; still requires a deploy signer Richard
   controls, which is a standing gate (see blockers).
3. **Professional audit** of the exact built program — costs
   real money. Under the self-funding rule this is the
   chicken-and-egg problem, stated plainly: the audit is
   required before mainnet, but the system has no earnings yet
   to pay for the audit, and no outside funding is allowed.
   Honest options are (i) the audit waits until the system has
   earned enough through some other channel Richard names,
   (ii) Richard funds the audit himself as an explicit
   exception to the self-funding rule (his call, not assumed),
   or (iii) mainnet stays out of reach until earnings exist.
   None of these is chosen here. What is NOT an option is
   deploying unaudited and calling the earnings "self-funding"
   after the fact.
4. **Mainnet deploy — only on explicit approval for that exact
   audited build.** Program ID, deploy signer, fee budget, and
   the approval itself are all Richard's, per step, per build.
   A new build re-opens the audit question; approval does not
   carry across builds.
5. **Earning, then payout.** Only once the system has actually
   made and converted net profit does the split in section (c)
   have anything to compute. The payout rail is built after
   the earning source is named, not before — building a payout
   for an unnamed income is building a pipe with no water.

Note on scope: steps 1–2 validate the *trade vault*. The
payout rail (section b) is a separate build on top of it, and
it re-enters this same order: local test → devnet rehearsal →
audit → mainnet on explicit approval. The vault passing its
tests does not make the payout rail audited.

## (e) Open questions (stay open until Richard answers)

1. **What do the agents earn FROM?** Trading? Staking
   rewards? Something else? The earning source is still
   unnamed, and it decides what can be measured, what program
   is involved, and whether this vault is even in the path.
2. **What asset do the earnings arrive in?** (e.g. USDC, SOL,
   some other token — UNVERIFIED, do not assume.)
3. **What do they convert INTO?** The deal says profit must be
   "actually made and converted" — converted into what, and on
   which venue or mechanism?
4. **Where do payouts land?** Richard's wallet is known
   (above). Agent payout addresses do not exist on record.
   Pool wallet or individual wallets?
5. **What counts as a high-value stake?** The threshold that
   routes a stake to the staking path is undefined.
6. **Is the split settled per event or per period?** Per-trade
   settlement vs daily/weekly settlement changes the
   accounting and the trigger rule's edge cases.
7. **Do operating costs (rent, compute) reduce net profit
   before the split, or only direct trading/conversion costs?**
8. **Is the first-hour window measured from program deploy or
   from first vault initialization?** And does a late-recorded
   settlement count by trade time or recording time?
9. **Who is the deploy signer, and who funds the deploy?**
   Standing gates (see blockers in the report) — the payer
   plan was cancelled, so this is genuinely undecided, not
   merely unexecuted.
10. **Does the audit get funded as an exception to the
    self-funding rule, or does it wait for earnings?** (See
    section d, step 3.)

## What is NOT in this document

- No RichGen landing-page figures. Those figures (TVL, RICH
  price, APY, staker/member counts, creator revenue) remain
  UNVERIFIED demo numbers and are not used here as real.
- No staking design beyond naming it as unbuilt — there is no
  staking program to read, so there is nothing honest to
  design against yet.
- No program code, no new instructions written, no economics
  invented. The gap list is a build list, not a build.
