# Devnet Rehearsal — 2026-11-22

Deploy of `richgen_staking` and `richgen_payout` to Solana **DEVNET** only.
Test tokens only. Nothing here touches mainnet. Nothing here is real money.

## Keypairs in this directory — DEVNET-ONLY, disposable

- `devnet-payer-devnet-only.json` — the deploy payer.
  Public key: `7u1Tgj4WrVJv1uGWDj4t3uzpzbQr5jgXX4CGiYZVwF5k`
- `devnet-payer-2-devnet-only.json` — spare fresh address tried for the faucet
  (rate limit is per-IP, so it did not help).
  Public key: `EaEXrsbrx1hZYgDyFreANwCjkTGSoxSQbHcPDB3jNn8q`

These files contain private key material. They are devnet-only test keys,
never to be reused for mainnet, and never to hold real funds. Delete them
when the rehearsal is done. No seed phrase is recorded anywhere in this
repository.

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
