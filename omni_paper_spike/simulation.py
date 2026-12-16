"""Paper-only simulation calculator for the pasted Omni-Sovereign math.

Every input is an ASSUMPTION, not a measurement. This script moves no
money, calls no exchange, and makes no live request. Its only job is
to make the arithmetic transparent, including the double-count flaw
in the paste (the same capital counted as both trading and staking
capital at the same time).

Standard library only.
"""

import argparse
import json


def compute(capital, opps_per_day, win_rate, net_spread, apy, days=30):
    """Return a breakdown dict. Raises ValueError on bad inputs."""
    for name, value in [
        ("capital", capital),
        ("opps_per_day", opps_per_day),
        ("win_rate", win_rate),
        ("net_spread", net_spread),
        ("apy", apy),
        ("days", days),
    ]:
        if value < 0:
            raise ValueError(f"{name} must not be negative: {value}")
    if win_rate > 1:
        raise ValueError(f"win_rate must be <= 1: {win_rate}")

    winning_trades_per_day = opps_per_day * win_rate
    per_trade = capital * net_spread
    daily = per_trade * winning_trades_per_day
    monthly_trading = daily * days
    # The paste's staking figure is capital * APY / 12 (simple monthly
    # slice), not monthly compounding. Report it that way, honestly.
    monthly_staking_simple = capital * apy / 12

    naive_combined = monthly_trading + monthly_staking_simple

    # Split-capital version: capital is allocated once. 50/50 is an
    # illustrative split, not a recommendation.
    half = capital / 2
    split_trading = half * net_spread * winning_trades_per_day * days
    split_staking = half * apy / 12
    split_combined = split_trading + split_staking

    return {
        "label": "HYPOTHETICAL — assumptions only, not a forecast",
        "inputs": {
            "capital": capital,
            "opportunities_per_day": opps_per_day,
            "win_rate": win_rate,
            "net_spread": net_spread,
            "apy": apy,
            "days": days,
        },
        "per_winning_trade": per_trade,
        "winning_trades_per_day": winning_trades_per_day,
        "daily_trading": daily,
        "monthly_trading": monthly_trading,
        "monthly_staking_simple": monthly_staking_simple,
        "naive_combined_monthly": naive_combined,
        "warning": (
            "naive_combined double-counts the same capital as both "
            "trading capital and staked capital. Use split_combined "
            "if the same capital must be allocated once."
        ),
        "split_capital_50_50": {
            "trading_capital": half,
            "staking_capital": half,
            "monthly_trading": split_trading,
            "monthly_staking": split_staking,
            "combined_monthly": split_combined,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capital", type=float, default=10000)
    parser.add_argument("--opps", type=float, default=50)
    parser.add_argument("--win-rate", type=float, default=0.6)
    parser.add_argument("--spread", type=float, default=0.0015)
    parser.add_argument("--apy", type=float, default=0.085)
    parser.add_argument("--days", type=int, default=30)
    args = parser.parse_args()
    result = compute(
        args.capital, args.opps, args.win_rate, args.spread, args.apy, args.days
    )
    print(json.dumps(result, indent=2))
    print()
    print("Real paper-engine contrast (measured, not assumed):")
    print("- 2026-10-23 window: 87 quotes, 0 net-positive routes.")
    print("- 2026-10-31 smoke: 14 quotes, 0 net-positive routes.")
    print("See ../arbitrage/run_report.md and ../arbitrage/smoke_report.md.")


if __name__ == "__main__":
    main()
