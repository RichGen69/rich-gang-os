# Deploy Payer Wallets — Phantom AND Solflare — Both as Options — 2026-11-01

Status: BOTH are options, NEITHER has been created yet, and NEITHER
can be created by an agent for Richard.

Why an agent cannot "get it for you":
- A wallet is created by its owner, on the owner's device, with a
  seed phrase only the owner holds. If an agent generated it and
  sent the seed, the wallet would already be compromised.
- Seed phrases and private keys must NEVER be sent in chat, to
  Muse, or to any website. Only a PUBLIC address is ever shared.
- Richard's receiving wallet stays receiving only. The deploy
  payer must be a different wallet, created by Richard himself.

At deploy time only ONE payer will be used. The other option can
stay unfunded as a backup, or be discarded. Do not fund both with
large amounts.

## Option A — Phantom, new wallet

Best for: phone-first creation, familiar Solana wallet.
Limitation for Anchor: Phantom alone does not run `anchor deploy`.
At deploy time, the payer must be usable by Anchor tooling — see
"From phone wallet to Anchor payer" below.

Steps, on Richard's phone only:
1. Install Phantom from the official Play Store listing only.
   Check the developer name; do not use a link from a message,
   ad, or search result you have not verified.
2. Open Phantom, choose Create New Wallet (not Import, not Restore).
   If Phantom already holds the receiving wallet, use Add Wallet /
   Create New Wallet inside Phantom, and name it clearly, for
   example "Deploy Payer".
3. Write the seed phrase on paper, offline, in a secure place.
   Do NOT screenshot it, do NOT copy it into chat, email, or notes,
   and do NOT enter it on any website.
4. Set the app password / biometric lock as Phantom asks.
5. Confirm the network is Solana Mainnet (for a mainnet payer;
   use Devnet only for a devnet rehearsal wallet, and keep the
   two separate).
6. Copy ONLY the public address (Receive / wallet address) and
   send that back, when ready. That is the only wallet detail
   Muse needs.
7. Do NOT fund it yet. Funding comes only after the contract is
   built, tested locally, rehearsed on devnet, and audited —
   and then only with deploy fees plus a small buffer.

## Option B — Solflare, new wallet

Best for: phone or browser creation, also supports Ledger later.
Same Anchor limitation as Phantom (see below).

Steps, on Richard's device only:
1. Install Solflare from the official Play Store / official
   Solflare site only, verifying the developer / domain first.
2. Choose Create New Wallet (not Import, not Restore), and name
   it clearly, for example "Deploy Payer".
3. Write the seed phrase on paper, offline, in a secure place.
   Same rules as Phantom: no screenshot, no chat, no website.
4. Set the app password / biometric lock as Solflare asks.
5. Confirm the network is Solana Mainnet (Devnet only for a
   rehearsal wallet, kept separate).
6. Copy ONLY the public address and send that back, when ready.
7. Do NOT fund it yet, for the same reason as Phantom above.

## From phone wallet to Anchor payer — the honest limitation

`anchor deploy` normally takes a keypair file or a hardware
wallet, not a phone app directly. So a Phantom or Solflare wallet
created on a phone is a payer CANDIDATE, not yet a ready Anchor
payer, until one of these happens on Richard's own secure machine:
- Convert the phone wallet's private key into a CLI keypair file
  on that machine, in private, and delete any export afterwards
  (high-risk step, do it only when deploy is actually next, and
  never share the export), OR
- Switch the deploy payer to a Solana CLI keypair or a Ledger
  hardware wallet for the actual deploy, and keep the phone
  wallet as a backup / funding wallet only.

If Richard prefers a direct Anchor payer with no conversion step,
the cleaner choice is Solana CLI keypair or Ledger, even though
he picked Phantom and Solflare as options here. That choice can
be made at deploy time; it does not have to be made today.

## What to send back, when ready

- Phantom public address only, OR Solflare public address only,
  OR both public addresses, labelled clearly, with which one is
  preferred for the deploy.
- Nothing else: no seed, no private key, no keypair file, no
  screenshot of a seed phrase.
