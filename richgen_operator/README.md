# RichGen Operator Agent

**Status: PAPER MODE ONLY — built, tested, not deployed, no real funds.**

The operator agent that runs and automates the RichGen token site
and its operations. It monitors, computes, tracks, and drafts —
it never moves value.

## What it does

| Piece | File | What it does |
|---|---|---|
| Operator loop | `richgen_operator.py` | One cycle: site health checks, ledger read, split computation, stake flags, duty status. `RichGenOperator.run_cycle()` returns a JSON summary. |
| Payout engine | `richgen_operator.py` (`PayoutEngine`) | The locked split, exactly: net profit only, 2% base (200 bps), 3% (300 bps) if the first settled AND converted profit lands inside `deployed_at + 3600s`, tier locks for the life of the vault, losses pay nothing, unconverted profit excluded, gross volume never split. Integer minor-unit math; the agent share is floored and the remainder stays with Richard. |
| Site health monitor | `richgen_operator.py` (`check_site`) | Read-only GETs of the two live RichGen pages (Deploypad staking page + Replit app). Reports up/down, HTTP status, and the figures the page itself claims — **every claimed figure is labelled `UNVERIFIED DEMO`**. Never connects a wallet, never clicks, never signs, never enters information. |
| Settled-profit ledger | `ledger.py` + `ledger.json` | Append-only, hash-chained (SHA-256) log of settled profit events. Starts EMPTY. An event needs source, asset, proceeds/cost-basis/direct-costs in integer minor units, a timezone-aware event time, and — if converted — conversion evidence. Unconverted events are kept but excluded from the split. Tampering breaks the chain and is detected on load. |
| Approval gate | `approval_gate.py` | Reuses the existing `workflows/approval.py` (Ed25519, RFC 8032) — crypto is NOT reimplemented, and signing is NOT exposed. In paper mode every real-value action is refused with a named reason, even with a valid artifact. The agent can only **draft** an approval request for Richard to sign out-of-band. Live mode cannot be constructed today (raises `RuntimeError`). |
| Staking tracker | `richgen_operator.py` (`StakingTracker`) | Records stake events; flags high-value stakes once a threshold is configured. The threshold is **UNSET by default — no invented number**; until Richard sets it, nothing is flagged high-value. |
| Scheduler | `richgen_operator.py` (`OperatingWindow`) | 10–12 hours a day (default 09:00–19:00 America/Chicago). Outside the window the agent idles with `TIME_OFF` status. No 24/7 operation. |

## How to run it

```bash
cd ~/workspace/rich_gang_os/richgen_operator
python3 -m unittest discover -s tests -v   # 40 tests
python3 richgen_operator.py                # one paper-mode cycle, JSON summary
python3 richgen_operator.py --ledger /path/to/ledger.json
```

Recording a settled profit event (from Python):

```python
from ledger import ProfitLedger
ledger = ProfitLedger("ledger.json")
ledger.record({
    "source": "venue-settlement-2026-11-15",
    "asset": "USDC",
    "proceeds_minor": 1_000_000,      # $10,000.00
    "cost_basis_minor": 900_000,      # $9,000.00
    "direct_costs_minor": 50_000,     # $500.00 fees/spread
    "converted": True,
    "conversion_evidence": "tx:5x…",  # real reference, required
    "event_time": "2026-11-15T12:00:00+00:00",
})
# net profit $500.00 -> agent 2% = $10.00, Richard $490.00
```

Requesting a real-value action (drafts only — never executes):

```python
operator.request_value_action(
    action="payout", params={"amount_minor": 1000}, run_id="run-001")
# -> an approval REQUEST bound to action+params by hash, for
#    Richard to sign with the operator key this agent never holds.
```

## Locked deal (Richard, 2026-11-15)

Solana payout rail. Agents 2% of **net profit actually made and
converted** (not gross volume), 3% if they make money within the
first hour after deployment; Richard keeps 98% / 97%. Agents work
10–12 hours a day with time off. Staking handles high-value
stakes (threshold undefined). **Self-funding rule:** no outside
money; everything stays free until real profit exists.

## Honest limits — what it CANNOT do yet

- **No program to operate.** The v2 Anchor program is a trade
  vault (7 instructions): it records gross volume + accrued fees
  only, holds/moves no tokens, and has NO net-profit recording,
  NO split, NO distribution, NO agent wallet registry, NO
  conversion hook, NO withdrawal/claim, and NO staking program.
  The local validator test for v2 runs separately; its result is
  not assumed here.
- **No deployment, no audit.** Nothing here is deployed or
  audited. Mainnet deploy needs a professional audit, a deploy
  signer Richard controls, a funded fee budget, and his explicit
  approval for that exact audited build. The payer plan was
  cancelled, so the deploy signer question is genuinely open.
- **No earning source.** What the agents earn FROM is still
  unnamed; asset in, convert-into, payout destinations, and the
  high-value threshold are all still Richard's open questions
  (see `../solana_anchor_devnet/PAYOUT_RAIL_DESIGN.md`, section e).
- **No agent wallets.** No agent payout addresses exist on
  record; none are invented. The split computes shares, but
  there is nowhere to send an agent's share yet.
- **Page figures are not real — and a static fetch can't even see
  them.** The Deploypad and Replit pages are JavaScript-rendered
  shells; a read-only GET sees the shell, not the rendered
  numbers. The monitor reports the figures visible in the raw
  HTML only (often none), labels any it finds `UNVERIFIED DEMO`,
  and never feeds them into the ledger or the split. Seeing the
  rendered figures needs a browser check, which this agent does
  not drive.
- **No self-approval.** Human approval is supreme. The agent
  requests; Richard approves, per action, through the existing
  `RICHARD_APPROVAL_REQUIRED` mechanism.

## Earning sources

The six earning sources for the staking + token work are designed
in `../solana_anchor_devnet/EARNING_SOURCES.md` and registered as
data in `earning_sources.json` (one entry per source: name, status,
gate summary, ledger source tag). All six are `not_earning` today
— $0, no revenue figures, no projections. The ledger tags each
settled-profit event with its source; the split is identical for
all six (net profit only, 2% base / 3% first hour). This file
changes no code: the registry is data the operator reads, and
the README points at it.
