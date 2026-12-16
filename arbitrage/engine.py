"""Logistics-aware cross-venue spread engine — OBSERVATION + PAPER ONLY.

The spread that matters is NET of the cost and time of moving the
asset between venues:

    net_per_unit = (sell_bid - buy_ask)                     gross spread
                   - buy_ask  * taker_fee[buy_venue]        buy leg fee
                   - sell_bid * taker_fee[sell_venue]       sell leg fee
                   - withdrawal_fee_native[buy_venue] * buy_ask   logistics

evaluated at a standard size (venues.json: standard_size_usd), because
the withdrawal fee is fixed per withdrawal, not per unit.

Transfer time is reported with each route as an exposure window
(estimate, from venues.json) — it is never converted into a money
figure.

PAPER EXECUTION ONLY. There is no capital, no exchange account, and
no API key in this environment. A route with net > 0 at the standard
size is an OBSERVED OPPORTUNITY; the engine records a PAPER fill at
the observed prices in opportunities.jsonl. A paper fill is not a
trade, and an observed spread is not a profit promise — by the time
an asset actually moved venues (the transfer-time window), the
spread may be gone. Every artifact this engine writes is labelled
PAPER.

This engine is fresh code (2026-10-23). It shares nothing with the
Tier-8 arbitrage daemon that failed verification in the Rich Gang AI
workspace; no claim from that daemon is reused.

Usage:
    python3 engine.py --cycles 8 --interval 15
    python3 engine.py --cycles 1            # single observation cycle
Outputs (in this directory):
    observations.jsonl   one line per cycle (quotes + route summary)
    opportunities.jsonl  one line per net-positive route (+ PAPER fill)
    run_report.md        summary of a full observation window
    smoke_report.md      summary of a single-cycle smoke run (--report)
    (Since 2026-10-30 the report file is chosen by --report, so a
    smoke run can never overwrite a full-window report again.)
"""
from __future__ import annotations

import argparse
import itertools
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from collectors import collect_cycle

HERE = Path(__file__).resolve().parent
CONFIG = json.loads((HERE / "venues.json").read_text())
VENUES = CONFIG["venues"]
SIZE_USD = float(CONFIG["standard_size_usd"])


def evaluate_routes(quotes: list[dict]) -> list[dict]:
    """All ordered (buy, sell) venue routes per base asset, fully costed."""
    by_base: dict[str, dict[str, dict]] = {}
    for q in quotes:
        by_base.setdefault(q["base"], {})[q["venue"]] = q

    routes = []
    for base, venue_quotes in sorted(by_base.items()):
        for buy_v, sell_v in itertools.permutations(sorted(venue_quotes), 2):
            bq, sq = venue_quotes[buy_v], venue_quotes[sell_v]
            buy_ask, sell_bid = bq["ask"], sq["bid"]
            gross = sell_bid - buy_ask
            buy_fee = buy_ask * VENUES[buy_v]["taker_fee"]
            sell_fee = sell_bid * VENUES[sell_v]["taker_fee"]

            wd_native = VENUES[buy_v]["withdrawal_fee_native"].get(base)
            qty = SIZE_USD / buy_ask  # standard-size quantity
            if wd_native is None:
                logistics_usd = None
                net_per_unit = None
                net_usd = None
            else:
                logistics_usd = wd_native * buy_ask
                net_per_unit = gross - buy_fee - sell_fee - logistics_usd
                net_usd = net_per_unit * qty

            routes.append({
                "base": base,
                "buy_venue": buy_v,
                "sell_venue": sell_v,
                "buy_ask_usd": buy_ask,
                "sell_bid_usd": sell_bid,
                "gross_per_unit_usd": gross,
                "gross_bps": (gross / buy_ask * 10_000) if buy_ask else None,
                "buy_fee_per_unit_usd": buy_fee,
                "sell_fee_per_unit_usd": sell_fee,
                "withdrawal_fee_native": wd_native,
                "logistics_cost_per_unit_usd": logistics_usd,
                "transfer_time_min_estimate": VENUES[buy_v]
                    ["transfer_time_min_estimate"].get(base),
                "standard_size_usd": SIZE_USD,
                "quantity_at_standard_size": qty,
                "net_per_unit_usd": net_per_unit,
                "net_usd_at_standard_size": net_usd,
                "logistics_unquantified": wd_native is None,
            })
    return routes


def run(cycles: int, interval: float, report_name: str = "run_report.md") -> dict:
    obs_path = HERE / "observations.jsonl"
    opp_path = HERE / "opportunities.jsonl"
    started = datetime.now(timezone.utc)
    venues_reached: set[str] = set()
    total_quotes = 0
    total_errors: list[dict] = []
    opportunities: list[dict] = []

    for cycle in range(1, cycles + 1):
        snapshot = collect_cycle()
        routes = evaluate_routes(snapshot["quotes"])
        total_quotes += len(snapshot["quotes"])
        total_errors.extend(snapshot["errors"])
        venues_reached |= {q["venue"] for q in snapshot["quotes"]}

        cycle_opps = []
        for r in routes:
            if r["net_usd_at_standard_size"] is not None and r["net_usd_at_standard_size"] > 0:
                opp = {
                    "kind": "PAPER_OPPORTUNITY",
                    "paper": True,
                    "cycle": cycle,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                    **r,
                    "paper_fill": {
                        "paper": True,
                        "action": f"PAPER buy {r['quantity_at_standard_size']:.8f} {r['base']} "
                                  f"on {r['buy_venue']} at {r['buy_ask_usd']:.2f}, "
                                  f"transfer, PAPER sell on {r['sell_venue']} "
                                  f"at {r['sell_bid_usd']:.2f}",
                        "hypothetical_net_usd": r["net_usd_at_standard_size"],
                        "warning": "Observed spread, not a guaranteed fill. "
                                   "Prices move during the transfer window.",
                    },
                }
                cycle_opps.append(opp)
                opportunities.append(opp)

        with obs_path.open("a") as f:
            f.write(json.dumps({
                "kind": "cycle",
                "cycle": cycle,
                "at": datetime.now(timezone.utc).isoformat(),
                "usdt_usd_rate": snapshot["usdt_usd"],
                "quotes": snapshot["quotes"],
                "errors": snapshot["errors"],
                "routes_evaluated": len(routes),
                "best_net_usd": max(
                    (r["net_usd_at_standard_size"] for r in routes
                     if r["net_usd_at_standard_size"] is not None),
                    default=None,
                ),
                "opportunities_this_cycle": len(cycle_opps),
            }) + "\n")
        with opp_path.open("a") as f:
            for opp in cycle_opps:
                f.write(json.dumps(opp) + "\n")

        print(f"cycle {cycle}/{cycles}: quotes={len(snapshot['quotes'])} "
              f"errors={len(snapshot['errors'])} routes={len(routes)} "
              f"opportunities={len(cycle_opps)}", flush=True)
        if cycle < cycles:
            time.sleep(interval)

    summary = {
        "started": started.isoformat(),
        "ended": datetime.now(timezone.utc).isoformat(),
        "cycles": cycles,
        "interval_s": interval,
        "venues_reached": sorted(venues_reached),
        "total_quotes": total_quotes,
        "total_errors": total_errors,
        "opportunities": opportunities,
        "standard_size_usd": SIZE_USD,
    }
    _write_report(summary, report_name)
    return summary


def _write_report(s: dict, report_name: str = "run_report.md") -> None:
    lines = [
        "# Arbitrage Observation Run — PAPER ONLY",
        "",
        "No capital, no exchange accounts, no API keys exist in this "
        "environment. Nothing was traded. Opportunities below are "
        "observed spreads with a hypothetical PAPER fill at observed "
        "prices — not profit promises.",
        "",
        f"- Window: {s['started']} → {s['ended']}",
        f"- Cycles: {s['cycles']} (interval {s['interval_s']}s)",
        f"- Venues reached: {', '.join(s['venues_reached']) or 'NONE'}",
        f"- Quotes observed: {s['total_quotes']}",
        f"- Collection errors: {len(s['total_errors'])}",
        f"- Standard size for net math: ${s['standard_size_usd']:,.0f}",
        f"- Net-positive routes observed: {len(s['opportunities'])}",
        "",
    ]
    if s["opportunities"]:
        lines.append("## Opportunities (PAPER)")
        for o in s["opportunities"]:
            lines.append(
                f"- cycle {o['cycle']}: **{o['base']}** buy {o['buy_venue']} "
                f"@ {o['buy_ask_usd']:.2f} → sell {o['sell_venue']} "
                f"@ {o['sell_bid_usd']:.2f} | gross {o['gross_bps']:.1f} bps, "
                f"fees/unit {o['buy_fee_per_unit_usd'] + o['sell_fee_per_unit_usd']:.4f}, "
                f"logistics/unit {o['logistics_cost_per_unit_usd']:.4f} "
                f"(withdraw {o['withdrawal_fee_native']} {o['base']}, "
                f"~{o['transfer_time_min_estimate']} min est.) | "
                f"**net ${o['net_usd_at_standard_size']:.2f}** at standard size"
            )
    else:
        lines += [
            "## Opportunities",
            "",
            "None. No route was net-positive after taker fees and "
            "withdrawal logistics at the standard size during this "
            "window. That is the honest result for this window — "
            "cross-venue spreads on major pairs are usually thinner "
            "than the fee + logistics stack, which is exactly what "
            "this engine exists to measure.",
        ]
    if s["total_errors"]:
        lines += ["", "## Collection errors (recorded, not hidden)"]
        seen = set()
        for e in s["total_errors"]:
            key = (e["venue"], e["pair"])
            if key not in seen:
                seen.add(key)
                lines.append(f"- {e['venue']} {e['pair']}: {e['error']}")
    (HERE / report_name).write_text("\n".join(lines) + "\n")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", type=int, default=8)
    ap.add_argument("--interval", type=float, default=15)
    ap.add_argument("--report", default="run_report.md",
                    help="report file to write (smoke runs: smoke_report.md)")
    args = ap.parse_args()
    run(args.cycles, args.interval, args.report)
