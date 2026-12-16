# Logistics Arbitrage — observation + PAPER engine

A cross-venue spread engine where "logistics" is priced in: the
spread that matters is NET of taker fees on both legs **and** the
cost of withdrawing the asset from the buy venue, evaluated at a
standard size, with the transfer-time window reported alongside.

    net = (sell_bid − buy_ask)
          − buy_ask × taker_fee[buy_venue]
          − sell_bid × taker_fee[sell_venue]
          − withdrawal_fee_native[buy_venue] × buy_ask

## PAPER ONLY — read this first

There is no capital, no exchange account, and no API key in this
environment. The engine **observes** real public prices and records
hypothetical PAPER fills at observed prices. Nothing is traded, ever,
by this code — it has no order-placement path at all. An observed
net-positive spread is not a profit promise: prices move during the
transfer window (BTC ≈ 60 min estimated), and the spread may be gone
before the asset arrives.

This engine is fresh code written 2026-10-23. It shares nothing with
the Tier-8 arbitrage daemon pasted into the Rich Gang AI workspace,
which **failed verification** (13 compile errors, self-attested
compliance) and was never integrated. No claim or code from that
daemon is reused here.

## Data — real, keyless, public

`collectors.py` polls public REST endpoints that need no account:

| Venue | Endpoint family | Quote | Status from this sandbox (2026-10-23) |
|---|---|---|---|
| Coinbase | api.exchange.coinbase.com | USD | reached |
| Kraken | api.kraken.com | USD (+ USDT/USD for normalization) | reached |
| Binance.US | api.binance.us | USDT | reached |
| KuCoin | api.kucoin.com | USDT | reached |
| OKX | www.okx.com | USDT | reached |
| Gemini | api.gemini.com | USD | endpoint answers curl, but read-times-out via the engine's HTTP client in the recorded run — see run_report.md |
| Binance.com | — | — | not collected: HTTP 451 (geo-block) |
| Bybit | — | — | not collected: HTTP 403 |
| Bitstamp | — | — | not collected: connection timeout |

USDT quotes are normalized to USD with the **observed** Kraken
USDT/USD mid of the same cycle; the rate is recorded on every quote.

Fees and withdrawal costs are **model inputs** in `venues.json`, each
with its source (the venue's published fee schedule) — prices are
live-observed, fees are published-schedule citations to re-verify
before any real use. Venues whose withdrawal pricing is a variable
network-fee pass-through (Coinbase, OKX) are modelled as
UNQUANTIFIED: routes buying there are costed for gross + fees only
and can never be flagged net-positive.

## Running

    python3 engine.py --cycles 8 --interval 15

Outputs: `observations.jsonl` (per-cycle quotes + route summary),
`opportunities.jsonl` (net-positive routes + PAPER fills, and
workflow PAPER_NO_FILL records), `run_report.md` (full-window report),
`smoke_report.md` (single-cycle smoke runs — the pipeline smoke stage
writes here since 2026-10-30, so it can never overwrite the window report).

## Recorded observation window (2026-10-23, first run)

8 cycles over ~10.6 minutes: **87 quotes** from 5 venues (Coinbase,
Kraken, Binance.US, KuCoin, OKX), 36–60 routes evaluated per healthy
cycle. **Zero net-positive routes.** The best route of the window
(BTC, buy KuCoin → sell OKX) peaked at **−$2.46 net on a $1,000
standard size** — the gross spread did not cover the two taker fees
plus the BTC withdrawal. That is the honest, expected result for
major pairs most of the time; the engine exists to measure it, not
to promise otherwise. The first two cycles recorded all-endpoint
read timeouts (sandbox network stall), and Gemini timed out on every
cycle via the HTTP client — all recorded in `observations.jsonl`,
none hidden.
