# Devnet Rehearsal — 2026-11-22

Deploy of `richgen_staking` and `richgen_payout` to Solana **DEVNET** only.
Test tokens only. Nothing here touches mainnet. Nothing here is real money.

## Keypairs — REMOVED 2026-12-24 (were DEVNET-ONLY, disposable)

The rehearsal is done, so per the original instruction on this page
("delete them when the rehearsal is done") the two keypair files were
removed from the repository HEAD on 2026-12-24:

- `devnet-payer-devnet-only.json` — was the deploy payer.
  Public key: `7u1Tgj4WrVJv1uGWDj4t3uzpzbQr5jgXX4CGiYZVwF5k`
- `devnet-payer-2-devnet-only.json` — was the spare faucet address.
  Public key: `EaEXrsbrx1hZYgDyFreANwCjkTGSoxSQbHcPDB3jNn8q`

Honest limit: removal from HEAD does not erase git history, so treat
both keys as permanently public. They were devnet-only test keys;
never reuse them for mainnet or real funds, on any network, ever.
`.gitignore` now blocks `*payer*.json` / `devnet-payer*.json`, and
`tools/credential_guard.py` (with tests) guards tracked files against
key material coming back. No seed phrase is recorded anywhere in
this repository.

## What must never happen here

- The mainnet receiving wallet `6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca`
  is receiving-only and is NOT the payer. Nothing is sent to or from it.
- No mainnet deploy. No real SOL. No real SPL mint.

## Programs (hashes verified before deploy)

- `richgen_staking.so` — 447,336 bytes,
  sha256 `1d06dbce166953ed7f1314cb159260d958f0495dfc5df98d3c8b593162b21ed5`
- `richgen_payout.so` — 305,904 bytes,
  sha256 `7e7b78b9b94e004e45a022e3ddf937e53cd1e809843fd1c42996f84de498fc2a`

Full record: `../DEVNET_REHEARSAL_2026-11-22.md`
