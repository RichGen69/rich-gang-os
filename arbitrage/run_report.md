# Arbitrage Observation Run — PAPER ONLY

No capital, no exchange accounts, no API keys exist in this environment. Nothing was traded. Routes below are observed spreads with hypothetical PAPER fills at observed prices — not profit promises.

## Full observation window (regenerated 2026-10-30 from stored data)

- Window: 2026-10-23T21:39:14+00:00 → 2026-10-23T21:47:19+00:00 (8 cycles, ~8 minutes; cycles 1–2 collected nothing — every venue request timed out)
- Quotes observed: 87 (cycles 1–2: 0; cycle 3: 12; cycles 4–8: 15 each)
- Venues reached (at least one quote): binance_us, coinbase, kraken, kucoin, okx
- Venue never quoted: gemini — its requests timed out in every cycle (recorded as errors, never hidden)
- Not collected by design (collectors.py): binance.com (HTTP 451 geo-block from this sandbox), bybit (HTTP 403), bitstamp (connection timeout)
- Collection errors in window: 59 (dominated by the two fully-failed opening cycles: 19 each; cycle 3 had 6, cycles 4–8 had 3 each)
- Standard size for net math: $1,000; USDT normalized by the same cycle's observed Kraken USDT/USD mid
- Net-positive routes observed: **0**

## Per-cycle summary (recomputed from observations.jsonl with the engine's own route math)

| Cycle | Quotes | Routes evaluated | Best net at $1,000 | Net-positive |
|---|---|---|---|---|
| 1 | 0 | 0 | n/a | 0 |
| 2 | 0 | 0 | n/a | 0 |
| 3 | 12 | 36 | $-3.66 | 0 |
| 4 | 15 | 60 | $-2.63 | 0 |
| 5 | 15 | 60 | $-2.63 | 0 |
| 6 | 15 | 60 | $-2.58 | 0 |
| 7 | 15 | 60 | $-2.58 | 0 |
| 8 | 15 | 60 | $-2.46 | 0 |

## Best route of the window

- **BTC** buy kucoin @ $81270.67 → sell okx @ $81274.26 | gross 0.44 bps ($3.5957/unit), buy fee $81.2707/unit, sell fee $81.2743/unit, logistics $40.6353/unit (withdraw 0.0005 BTC, ~60 min est.) | **net $-2.46** at $1,000 standard size (cycle 8)

## Opportunities

None. No route was net-positive after taker fees and withdrawal logistics at the standard size during this window. That is the honest result for this window — cross-venue spreads on major pairs are usually thinner than the fee + logistics stack, which is exactly what this engine exists to measure.

## Fee/logistics inputs

Fee and withdrawal figures come from venues.json — published-schedule citations recorded 2026-10-23, flagged there as re-verify-before-real-use. Pass-through venues (coinbase, okx withdrawals) are UNQUANTIFIED in the model and can never be flagged net-positive. Transfer time is reported as an exposure window only; it is never converted into a money figure.

## Note on this file

This report covers ONLY the 2026-10-23 full window. Single-cycle runs (pipeline smoke runs, workflow demos) write to smoke_report.md instead — a previous overwrite bug (the smoke run replacing this window report) was fixed 2026-10-30 by giving the engine a --report flag and pointing the pipeline's smoke stage at smoke_report.md. observations.jsonl also contains two later single cycles (2026-10-23 22:24 workflow demo; 2026-10-30 pipeline smoke) — they are not part of this window.
