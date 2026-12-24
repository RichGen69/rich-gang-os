"""RichGen operator agent — runs and automates the RichGen token
site and its operations, in PAPER mode only.

What this agent does today (all read-only or local computation):
  (a) Site health monitor: read-only GETs of the two live RichGen
      pages, reporting up/down plus what the page itself claims.
      EVERY figure a page claims is labelled UNVERIFIED DEMO — the
      Deploypad and Replit pages show demo numbers, not proven
      on-chain state. Both pages are JS-rendered shells, so a static
      fetch often sees NO figures at all; that is reported honestly
      as an empty list, not filled in from memory. The agent never
      connects a wallet, never clicks, never signs, never enters
      information.
  (b) Payout engine: the locked split, computed exactly over the
      local settled-profit ledger (ledger.py): net profit only,
      2% base (200 bps), 3% (300 bps) if the first settled AND
      converted profit lands inside deployed_at + 3600s, tier locks
      for the life of the vault, losses pay nothing, unconverted
      profit is excluded, gross volume is NEVER the split basis.
      All arithmetic is integer minor units; the agent share is
      floored and the remainder stays with Richard.
  (c) Staking ops tracker: records stake events and flags
      high-value stakes once a threshold is configured. The
      threshold is UNSET by default — no invented number. Until
      Richard sets it, nothing is flagged high-value.
  (d) Scheduler: operates inside a configurable 10–12h/day window
      (default 09:00–19:00 America/Chicago). Outside the window it
      idles with TIME_OFF status. There is no 24/7 operation.

What it does NOT do: move value, convert anything, trade, deploy,
or approve anything. Every real-value action is refused by the
approval gate (approval_gate.py) in paper mode, and the agent can
only draft an approval REQUEST for Richard to sign.

Locked deal (Richard, 2026-11-15): Solana payout rail; agents 2%
of net profit actually made and converted, 3% in the first hour
after deployment; Richard keeps 98%/97%. Self-funding rule: no
outside money; everything stays free until real profit exists.
"""
from __future__ import annotations

import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

from approval_gate import ApprovalGate  # noqa: E402
from ledger import ProfitLedger, net_profit_minor  # noqa: E402

# Richard's receiving wallet (public address only). Receiving ONLY —
# never a deploy payer. No private key exists here.
RICHARD_WALLET = "6xeAcsjkTsQz8FGMTDhTUu6DTvKP2p1gKxfrEmtGBGca"

# Live RichGen pages (read-only monitoring targets).
DEPLOYPAD_URL = "https://crypto-staking-nft.deploypad.app/"
REPLIT_URL = "https://rich-gen-deploy--33richchosen.replit.app"

BASE_BPS = 200          # 2% of net profit
FIRST_HOUR_BPS = 300    # 3% of net profit
FIRST_HOUR_SECONDS = 3600
MIN_WORK_HOURS = 10     # locked deal: agents work 10–12 hours a day
MAX_WORK_HOURS = 12

DEFAULT_TZ = "America/Chicago"
DEFAULT_START = time(9, 0)
DEFAULT_DURATION_HOURS = 10

# Keywords whose nearby numbers are page claims, not facts.
_CLAIM_KEYWORDS = ("tvl", "apy", "price", "staker", "member", "revenue",
                   "rich", "richgen", "talc", "talentcoin")


# ---------------------------------------------------------------- site health

def _strip_tags(html: str) -> str:
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S | re.I)
    text = re.sub(r"<style.*?</style>", " ", text, flags=re.S | re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


MAX_PAGE_BYTES = 2_000_000
MAX_CLAIMED_FIGURES = 200


def extract_claimed_figures(html: str) -> list[dict]:
    """Pull the numbers a page displays near claim keywords. Each is
    returned labelled UNVERIFIED DEMO: the page's own claim, not a
    verified fact. Never presented as real."""
    text = _strip_tags(html)
    figures = []
    # Pattern A: "Label: value" — label is the 1–3 words right
    # before the colon (e.g. "TVL: $47.83M", "RICH price: $0.0487").
    for match in re.finditer(
            r"([A-Za-z]+(?: [A-Za-z]+){0,2})\s*:\s*"
            r"(\$?[\d,]+(?:\.\d+)?\s*(?:%|M|B|K)?)",
            text):
        label = match.group(1).strip()
        if any(kw in label.lower() for kw in _CLAIM_KEYWORDS):
            figures.append({
                "label": label,
                "value": re.sub(r"\s+", "", match.group(2)),
                "status": "UNVERIFIED DEMO",
            })
    # Pattern B: "Keyword value" with no colon (e.g. "TVL $47.83M").
    for match in re.finditer(
            r"\b(TVL|APY|price|stakers?|members?|revenue)\b\s+"
            r"(\$?[\d,]+(?:\.\d+)?\s*(?:%|M|B|K)?)",
            text, flags=re.I):
        figures.append({
            "label": match.group(1),
            "value": re.sub(r"\s+", "", match.group(2)),
            "status": "UNVERIFIED DEMO",
        })
    # De-duplicate by (label, value), keep first occurrence order.
    # Capped: a hostile page must not grow the report without bound.
    seen, unique = set(), []
    for fig in figures[:MAX_CLAIMED_FIGURES * 4]:
        key = (fig["label"].lower(), fig["value"])
        if key not in seen:
            seen.add(key)
            unique.append(fig)
            if len(unique) >= MAX_CLAIMED_FIGURES:
                break
    return unique


def check_site(url: str, timeout: int = 15) -> dict:
    """Read-only GET of one RichGen page. Reports up/down, HTTP
    status, and the page's own claimed figures (UNVERIFIED DEMO).
    Never connects a wallet, clicks, or submits anything."""
    checked_at = datetime.now(timezone.utc).isoformat()
    # http/https only: urllib would otherwise happily open file://
    # and other schemes, turning a health check into a local read.
    scheme = urllib.parse.urlparse(url).scheme.lower()
    if scheme not in ("http", "https"):
        return {
            "url": url, "reachable": False, "http_status": None,
            "final_url": url, "checked_at": checked_at,
            "claimed_figures": [],
            "error": f"refused non-http(s) URL scheme: {scheme or '(none)'}",
        }
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or not 0 < timeout <= 120:
        return {
            "url": url, "reachable": False, "http_status": None,
            "final_url": url, "checked_at": checked_at,
            "claimed_figures": [],
            "error": f"refused out-of-range timeout: {timeout!r}",
        }
    request = urllib.request.Request(
        url, headers={"User-Agent": "RichGenOperator/1.0 (read-only health check)"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:
            # Bounded read: a hostile/broken endpoint streaming
            # gigabytes must not OOM the operator.
            html = resp.read(MAX_PAGE_BYTES + 1).decode(
                "utf-8", errors="replace")
            return {
                "url": url,
                "reachable": True,
                "http_status": resp.status,
                "final_url": resp.geturl(),
                "checked_at": checked_at,
                "claimed_figures": extract_claimed_figures(html),
                "error": None,
            }
    except urllib.error.HTTPError as exc:
        return {
            "url": url, "reachable": False, "http_status": exc.code,
            "final_url": url, "checked_at": checked_at,
            "claimed_figures": [], "error": f"HTTP {exc.code}",
        }
    except Exception as exc:  # noqa: BLE001 — any fetch failure = down
        return {
            "url": url, "reachable": False, "http_status": None,
            "final_url": url, "checked_at": checked_at,
            "claimed_figures": [], "error": f"{type(exc).__name__}: {exc}",
        }


# ---------------------------------------------------------------- payout engine

class PayoutEngine:
    """Computes the locked split over settled-profit ledger events.

    deployed_at: the vault's deployment time (epoch-aware datetime).
    None means NOT DEPLOYED — there is no first-hour window yet and
    the tier can never rise above 2% until a deployment exists.
    """

    def __init__(self, deployed_at: datetime | None = None):
        if deployed_at is not None and deployed_at.tzinfo is None:
            raise ValueError("deployed_at must be timezone-aware")
        self.deployed_at = deployed_at
        self.tier_locked_3pct = False

    @property
    def tier_bps(self) -> int:
        return FIRST_HOUR_BPS if self.tier_locked_3pct else BASE_BPS

    def _in_first_hour(self, event_time: datetime) -> bool:
        if self.deployed_at is None:
            return False
        return (self.deployed_at <= event_time
                <= self.deployed_at + timedelta(seconds=FIRST_HOUR_SECONDS))

    def compute(self, event: dict) -> dict:
        """Split for ONE ledger event. Returns the shares and the
        reason. Never splits gross volume; never splits unconverted
        profit; never pays on a loss."""
        net = net_profit_minor(event)
        event_time = datetime.fromisoformat(event["event_time"])
        if event_time.tzinfo is None:
            raise ValueError("event_time must carry a timezone offset")
        if not event["converted"]:
            return self._result(event, net, self.tier_bps, 0,
                                "EXCLUDED_UNCONVERTED")
        if net <= 0:
            return self._result(event, net, self.tier_bps, 0,
                                "LOSS_NO_PAYOUT")
        if not self.tier_locked_3pct and self._in_first_hour(event_time):
            self.tier_locked_3pct = True
        # The locked 3% tier applies to profit earned at/after
        # deployment. A pre-deployment-timestamped event recorded
        # late (after the lock) must not retroactively earn the
        # first-hour rate on profit that predates the vault.
        bps = self.tier_bps
        if self.deployed_at is not None and event_time < self.deployed_at:
            bps = BASE_BPS
        agent_share = net * bps // 10000
        return self._result(event, net, bps, agent_share,
                            "SETTLED_CONVERTED")

    @staticmethod
    def _result(event: dict, net: int, tier_bps: int,
                agent_share: int, status: str) -> dict:
        return {
            "event_id": event["id"],
            "asset": event["asset"],
            "net_profit_minor": net,
            "tier_bps": tier_bps,
            "agent_share_minor": agent_share,
            # Remainder stays with Richard; the split is exact.
            "richard_share_minor": net - agent_share if net > 0 else 0,
            "status": status,
        }

    def compute_all(self, events: list[dict]) -> dict:
        """Split for the whole ledger, in recorded order (order
        matters: the first-hour tier locks on the FIRST qualifying
        event). Totals count settled+converted profit only."""
        results = [self.compute(e) for e in events]
        settled = [r for r in results if r["status"] == "SETTLED_CONVERTED"]
        return {
            "per_event": results,
            "totals": {
                "events_total": len(events),
                "events_settled_converted": len(settled),
                "net_profit_minor": sum(r["net_profit_minor"] for r in settled),
                "agent_share_minor": sum(r["agent_share_minor"] for r in settled),
                "richard_share_minor": sum(r["richard_share_minor"] for r in settled),
            },
            "tier_bps": self.tier_bps,
            "tier_locked_3pct": self.tier_locked_3pct,
        }


# ---------------------------------------------------------------- staking tracker

class StakingTracker:
    """Records stake events and flags high-value stakes. The
    high-value threshold is UNSET by default — no invented number.
    Until Richard sets it, nothing is flagged high-value."""

    def __init__(self):
        self.stakes: list[dict] = []
        self.high_value_threshold_minor: int | None = None

    def set_high_value_threshold(self, amount_minor: int) -> None:
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) \
                or amount_minor <= 0:
            raise ValueError("threshold must be a positive integer (minor units)")
        self.high_value_threshold_minor = amount_minor

    def record_stake(self, *, staker: str, asset: str, amount_minor: int,
                     event_time: str) -> dict:
        if not isinstance(staker, str) or not staker.strip() \
                or len(staker) > 256:
            raise ValueError("staker must be a non-empty string <=256 chars")
        if not isinstance(asset, str) or not asset.strip() \
                or len(asset) > 64:
            raise ValueError("asset must be a non-empty string <=64 chars")
        if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) \
                or amount_minor < 0:
            raise ValueError("amount_minor must be a non-negative integer")
        parsed = datetime.fromisoformat(event_time)
        if parsed.tzinfo is None:
            raise ValueError("event_time must carry a timezone offset")
        stake = {
            "id": len(self.stakes),
            "staker": staker.strip(),
            "asset": asset.strip(),
            "amount_minor": amount_minor,
            "event_time": parsed.astimezone(timezone.utc).isoformat(),
            "status": "RECORDED",
        }
        stake["high_value"] = self.is_high_value(stake)
        self.stakes.append(stake)
        return stake

    def is_high_value(self, stake: dict) -> bool:
        if self.high_value_threshold_minor is None:
            return False
        return stake["amount_minor"] >= self.high_value_threshold_minor

    def high_value_stakes(self) -> list[dict]:
        return [s for s in self.stakes if s["high_value"]]


# ---------------------------------------------------------------- operating window

class OperatingWindow:
    """10–12 hours a day, with time off. Default 09:00–19:00 in
    Richard's timezone. Outside the window the operator idles with
    TIME_OFF status — there is no 24/7 operation."""

    def __init__(self, start: time = DEFAULT_START,
                 duration_hours: int = DEFAULT_DURATION_HOURS,
                 tz_name: str = DEFAULT_TZ):
        if isinstance(duration_hours, bool) \
                or not isinstance(duration_hours, int) \
                or duration_hours < MIN_WORK_HOURS \
                or duration_hours > MAX_WORK_HOURS:
            raise ValueError(
                f"duration_hours must be {MIN_WORK_HOURS}–{MAX_WORK_HOURS} "
                f"(locked deal); got {duration_hours}")
        self.start = start
        self.duration = timedelta(hours=duration_hours)
        self.tz = ZoneInfo(tz_name)
        self.tz_name = tz_name

    def is_on_duty(self, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            # astimezone() on a naive value silently assumes the
            # host's local zone; refuse instead of guessing.
            raise ValueError("now must be timezone-aware")
        now = now.astimezone(self.tz)
        # Most recent window start at or before now.
        start_today = datetime.combine(now.date(), self.start, tzinfo=self.tz)
        window_start = start_today if now >= start_today else (
            start_today - timedelta(days=1))
        return window_start <= now < window_start + self.duration

    def status(self, now: datetime | None = None) -> str:
        return "ON_DUTY" if self.is_on_duty(now) else "TIME_OFF"


# ---------------------------------------------------------------- the operator

class RichGenOperator:
    """One operator cycle: check the sites, read the ledger, compute
    the split, flag high-value stakes, report. Paper mode only:
    nothing here moves value, and the approval gate refuses any
    attempt to do so."""

    def __init__(self, ledger_path: Path | str,
                 deployed_at: datetime | None = None,
                 window: OperatingWindow | None = None,
                 gate: ApprovalGate | None = None):
        self.ledger = ProfitLedger(ledger_path)
        self.engine = PayoutEngine(deployed_at)
        self.stakes = StakingTracker()
        self.window = window or OperatingWindow()
        self.gate = gate or ApprovalGate(mode="paper")

    def run_cycle(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        if now.tzinfo is None:
            raise ValueError("now must be timezone-aware")
        duty = self.window.status(now)
        sites = [check_site(DEPLOYPAD_URL), check_site(REPLIT_URL)]
        payouts = self.engine.compute_all(self.ledger.events)
        return {
            "operator": "richgen-operator",
            "mode": "PAPER",
            "cycle_at": now.isoformat(),
            "duty_status": duty,
            "window": {
                "tz": self.window.tz_name,
                "start": self.window.start.isoformat(),
                "duration_hours": self.window.duration.total_seconds() / 3600,
            },
            "sites": sites,
            "ledger": {
                "events": len(self.ledger),
                "payouts": payouts,
            },
            "stakes": {
                "recorded": len(self.stakes.stakes),
                "high_value_threshold_minor": (
                    self.stakes.high_value_threshold_minor),
                "high_value_count": len(self.stakes.high_value_stakes()),
            },
            "approval": {
                "gate": "RICHARD_APPROVAL_REQUIRED",
                "real_value_actions": "REFUSED_IN_PAPER_MODE",
            },
            "deployed": self.engine.deployed_at is not None,
            "deployed_at": (self.engine.deployed_at.isoformat()
                            if self.engine.deployed_at else None),
        }

    def request_value_action(self, *, action: str, params: dict,
                             run_id: str) -> dict:
        """Draft an approval REQUEST for Richard to sign. The agent
        can draft; it can never sign or self-approve."""
        return self.gate.draft_request(action=action, params=params,
                                       run_id=run_id)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(
        description="RichGen operator agent (PAPER mode only)")
    parser.add_argument("--ledger", default=str(
        Path(__file__).resolve().parent / "ledger.json"))
    args = parser.parse_args()
    operator = RichGenOperator(args.ledger)
    print(json.dumps(operator.run_cycle(), indent=1))


if __name__ == "__main__":
    main()
