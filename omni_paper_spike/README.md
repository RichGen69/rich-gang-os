# Omni Paper Spike — 2026-10-31

Built from Richard's 2026-10-31 paste, in a bounded, honest form only.

## What this IS

- A paper-only simulation calculator (`simulation.py`) for the pasted
  $10,000 / 50-opportunities / 60%-win / 0.15%-spread / 8.5%-APY math.
  It labels every input as an ASSUMPTION, not a measurement.
- A corrected Rust reflex check (`reflex/`) that actually hashes the
  supplied axiom text with a no-dependency SHA-256 implementation and
  compares it to the verified hash, instead of returning `true`
  unconditionally. Timing is reported in nanoseconds, not picoseconds.
- A supplied-material record (`SUPPLIED_MATERIAL.md`) summarizing the
  paste without integrating it into the app or the OS.

## What this is NOT

- NOT live trading. No exchange account, no API key, no wallet, no
  Jito bundle, no Solana transaction, no capital was used or moved.
- NOT deployed. No contract was deployed to devnet or mainnet, no
  service was started, no provider was provisioned.
- NOT a profit promise. The pasted $13,570.83/month figure is the
  arithmetic result of unverified assumptions.
- NOT integrated into Rich Gang AI or Rich Gang OS. This spike lives
  in its own directory and touches no production code.

## Contrast with the real paper engine

The real Rich Gang OS arbitrage engine, which observes real public
quotes and applies taker fees plus withdrawal logistics, found:

- 2026-10-23 full window: 87 quotes, 0 net-positive routes,
  best route -$2.46 at $1,000 standard size.
- 2026-10-31 smoke run: 14 quotes, 0 net-positive routes.

See `../arbitrage/run_report.md` and `../arbitrage/smoke_report.md`.
Those are measurements. The simulation in this spike is not.

## Double-count warning

The paste uses the same $10,000 as both trading capital and staked
treasury capital, then adds both yields. That double-counts the
capital. `simulation.py` reports the naive combined total for
comparison, flags it, and also reports a split-capital version where
capital is allocated once, not twice.

## How to run

```sh
python3 simulation.py --capital 10000 --opps 50 --win-rate 0.6 \
  --spread 0.0015 --apy 0.085
python3 -m unittest discover -s tests -v
export PATH="$HOME/.cargo/bin:$PATH"
cargo test --manifest-path reflex/Cargo.toml
```

## Gates still required before anything live

1. Richard's explicit, specific approval for a live action, with his
   real key — a blanket "build it" is not that approval.
2. Exchange accounts, keys, and capital supplied by Richard himself.
3. A professional audit for any vault/contract, and proven key custody.
4. A measured, paper-verified edge — the current real engine has
   found none in its windows so far.
5. UE5 / GPU host / provider / budget decisions for any streaming
   or frontier-model route. None are provisioned here.
