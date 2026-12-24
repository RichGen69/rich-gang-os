"""Collectors for REAL public market data from keyless venue endpoints.

Every function hits a public REST endpoint that needs no account and
no API key, and returns the venue's live best bid/ask. Failures are
returned as structured errors, never substituted with stale or
invented data.

Venues (all verified reachable from this sandbox on 2026-10-23):
  coinbase    api.exchange.coinbase.com   (USD pairs)
  kraken      api.kraken.com              (USD pairs + USDT/USD)
  binance_us  api.binance.us              (USDT pairs)
  kucoin      api.kucoin.com              (USDT pairs)
  okx         www.okx.com                 (USDT pairs)
  gemini      api.gemini.com              (USD pairs)

Not collected: binance.com (HTTP 451 geo-block from this sandbox),
bybit (HTTP 403), bitstamp (connection timeout) — recorded as
unreachable in the run report, not silently dropped.
"""
from __future__ import annotations

import math
import time
from typing import Callable

import requests

TIMEOUT = 8
_UA = {"User-Agent": "rich-gang-os-arbitrage-observer/1.0 (paper, read-only)"}

BASES = ("BTC", "ETH", "SOL")


def _get(url: str) -> dict:
    r = requests.get(url, timeout=TIMEOUT, headers=_UA)
    r.raise_for_status()
    return r.json()


def _valid_price(value, field: str) -> float:
    """A quote price must be a finite positive number. NaN/inf/
    zero/negative/crossed books from a broken venue payload must
    become a structured error, never a fake arbitrage signal."""
    price = float(value)
    if not math.isfinite(price) or price <= 0:
        raise ValueError(f"invalid {field} price from venue: {value!r}")
    return price


def _check_base(base: str) -> str:
    if base not in BASES:
        raise ValueError(f"unsupported base {base!r}; expected one of {BASES}")
    return base


def _quote(venue: str, base: str, quote_ccy: str, bid: float, ask: float) -> dict:
    bid = _valid_price(bid, "bid")
    ask = _valid_price(ask, "ask")
    if ask < bid:
        raise ValueError(f"crossed book from {venue}: bid {bid} > ask {ask}")
    return {
        "venue": venue,
        "base": base,
        "quote_ccy": quote_ccy,
        "bid": bid,
        "ask": ask,
        "observed_at": time.time(),
    }


def coinbase(base: str) -> dict:
    _check_base(base)
    d = _get(f"https://api.exchange.coinbase.com/products/{base}-USD/ticker")
    return _quote("coinbase", base, "USD", d["bid"], d["ask"])


def kraken(base: str) -> dict:
    _check_base(base)
    pair = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD"}[base]
    d = _get(f"https://api.kraken.com/0/public/Ticker?pair={pair}")
    if d.get("error"):
        raise RuntimeError(f"kraken error: {d['error']}")
    book = next(iter(d["result"].values()))
    return _quote("kraken", base, "USD", book["b"][0], book["a"][0])


def kraken_usdt_usd() -> float:
    """Observed USDT/USD mid from Kraken — the real conversion rate used
    to normalize USDT-quoted venues into USD terms."""
    d = _get("https://api.kraken.com/0/public/Ticker?pair=USDTUSD")
    if d.get("error"):
        raise RuntimeError(f"kraken error: {d['error']}")
    book = next(iter(d["result"].values()))
    bid = _valid_price(book["b"][0], "bid")
    ask = _valid_price(book["a"][0], "ask")
    if ask < bid:
        raise ValueError(f"crossed USDT/USD book: bid {bid} > ask {ask}")
    return (bid + ask) / 2.0


def binance_us(base: str) -> dict:
    _check_base(base)
    d = _get(f"https://api.binance.us/api/v3/ticker/bookTicker?symbol={base}USDT")
    return _quote("binance_us", base, "USDT", d["bidPrice"], d["askPrice"])


def kucoin(base: str) -> dict:
    _check_base(base)
    d = _get(f"https://api.kucoin.com/api/v1/market/orderbook/level1?symbol={base}-USDT")
    if d.get("code") != "200000":
        raise RuntimeError(f"kucoin error: {d}")
    return _quote("kucoin", base, "USDT", d["data"]["bestBid"], d["data"]["bestAsk"])


def okx(base: str) -> dict:
    _check_base(base)
    d = _get(f"https://www.okx.com/api/v5/market/ticker?instId={base}-USDT")
    if d.get("code") != "0" or not d.get("data"):
        raise RuntimeError(f"okx error: {d}")
    t = d["data"][0]
    return _quote("okx", base, "USDT", t["bidPx"], t["askPx"])


def gemini(base: str) -> dict:
    _check_base(base)
    d = _get(f"https://api.gemini.com/v1/pubticker/{base.lower()}usd")
    return _quote("gemini", base, "USD", d["bid"], d["ask"])


COLLECTORS: dict[str, Callable[[str], dict]] = {
    "coinbase": coinbase,
    "kraken": kraken,
    "binance_us": binance_us,
    "kucoin": kucoin,
    "okx": okx,
    "gemini": gemini,
}


def collect_cycle(bases=BASES) -> dict:
    """One polling cycle across all venues.

    Returns {"quotes": [...], "errors": [...], "usdt_usd": float|None}.
    Quotes carry USD-normalized bid/ask alongside the native values:
    USDT quotes are multiplied by the observed USDT/USD mid; the rate
    used is recorded on every quote so the math is auditable.
    """
    quotes, errors = [], []
    usdt_usd = None
    try:
        usdt_usd = kraken_usdt_usd()
    except Exception as exc:  # noqa: BLE001 — recorded, not hidden
        errors.append({"venue": "kraken", "pair": "USDT/USD", "error": str(exc)})

    for venue, fn in COLLECTORS.items():
        for base in bases:
            try:
                q = fn(base)
            except Exception as exc:  # noqa: BLE001 — recorded, not hidden
                errors.append({"venue": venue, "pair": base, "error": str(exc)})
                continue
            q["bid_native"], q["ask_native"] = q["bid"], q["ask"]
            if q["quote_ccy"] == "USDT":
                if usdt_usd is None:
                    errors.append({
                        "venue": venue, "pair": base,
                        "error": "USDT/USD rate unavailable; quote not normalized",
                    })
                    continue
                q["usdt_usd_rate"] = usdt_usd
                q["bid"] = q["bid_native"] * usdt_usd
                q["ask"] = q["ask_native"] * usdt_usd
            quotes.append(q)
    return {"quotes": quotes, "errors": errors, "usdt_usd": usdt_usd}
