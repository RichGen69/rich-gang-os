import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulation import compute


class TestSimulation(unittest.TestCase):
    def test_pasted_numbers_reproduce(self):
        r = compute(10000, 50, 0.6, 0.0015, 0.085, 30)
        self.assertAlmostEqual(r["per_winning_trade"], 15.0)
        self.assertAlmostEqual(r["winning_trades_per_day"], 30.0)
        self.assertAlmostEqual(r["daily_trading"], 450.0)
        self.assertAlmostEqual(r["monthly_trading"], 13500.0)
        self.assertAlmostEqual(r["monthly_staking_simple"], 70.83333333333333)
        self.assertAlmostEqual(r["naive_combined_monthly"], 13570.833333333334)

    def test_split_capital_is_less_than_naive(self):
        r = compute(10000, 50, 0.6, 0.0015, 0.085, 30)
        self.assertLess(
            r["split_capital_50_50"]["combined_monthly"],
            r["naive_combined_monthly"],
        )
        self.assertAlmostEqual(
            r["split_capital_50_50"]["combined_monthly"], 6785.416666666667
        )

    def test_zero_opportunities_is_zero(self):
        r = compute(10000, 0, 0.6, 0.0015, 0.085, 30)
        self.assertEqual(r["monthly_trading"], 0.0)

    def test_negative_input_rejected(self):
        with self.assertRaises(ValueError):
            compute(-100, 50, 0.6, 0.0015, 0.085, 30)

    def test_win_rate_over_one_rejected(self):
        with self.assertRaises(ValueError):
            compute(10000, 50, 1.5, 0.0015, 0.085, 30)


if __name__ == "__main__":
    unittest.main()
