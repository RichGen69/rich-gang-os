"""Tests for arbitrage/collectors.py quote validation (round-2).

No network: _get is replaced with canned venue payloads (labelled
test doubles; no live venue is contacted).
Run: python3 -m unittest arbitrage.test_collectors
"""
import math
import unittest
from unittest import mock

from arbitrage import collectors


class TestQuoteValidation(unittest.TestCase):
    def test_nan_and_crossed_and_negative_rejected(self):
        for bid, ask in [(float("nan"), 2.0), (2.0, float("inf")),
                         (0.0, 1.0), (-1.0, 1.0), (3.0, 2.0)]:
            with self.assertRaises(ValueError):
                collectors._quote("v", "BTC", "USD", bid, ask)

    def test_valid_quote_passes(self):
        q = collectors._quote("v", "BTC", "USD", "100.5", "101.5")
        self.assertEqual((q["bid"], q["ask"]), (100.5, 101.5))
        self.assertTrue(math.isfinite(q["observed_at"]))

    def test_unknown_base_refused_before_url_build(self):
        with self.assertRaises(ValueError):
            collectors.coinbase("../../etc")
        with self.assertRaises(ValueError):
            collectors.kraken("DOGE")

    def test_venue_payload_with_nan_bid_becomes_error(self):
        payload = {"bid": "nan", "ask": "101"}
        with mock.patch.object(collectors, "_get", return_value=payload):
            with self.assertRaises(ValueError):
                collectors.coinbase("BTC")

    def test_usdt_rate_crossed_book_rejected(self):
        payload = {"error": [], "result": {"USDTUSD": {
            "b": ["1.02"], "a": ["0.98"]}}}
        with mock.patch.object(collectors, "_get", return_value=payload):
            with self.assertRaises(ValueError):
                collectors.kraken_usdt_usd()


if __name__ == "__main__":
    unittest.main()
