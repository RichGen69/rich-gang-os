"""Append-only settled-profit ledger for the RichGen operator agent.

One rule governs this file: NOTHING is invented. The ledger starts
EMPTY and only gains events that are recorded with full evidence.
An event is a *settled, realized* profit — never a paper gain, never
a target, never a landing-page figure.

Each event records, in integer minor units of ONE asset (e.g. cents
for USDC, lamports for SOL — the asset is named on the event, and all
three money fields of one event MUST be in that asset's minor units):

    net_profit = proceeds - cost_basis - direct_costs

where direct costs are the fees/spreads actually paid to make that
profit (venue taker fees, program fee if any, conversion spread).
Rent/compute are NOT included unless Richard says they are (open
question in PAYOUT_RAIL_DESIGN.md).

An event only counts toward the payout split if it is converted
(`converted: true`) AND carries conversion evidence (a transaction
signature, venue receipt reference, or other verifiable pointer).
An event recorded with `converted: false` is kept in the ledger but
EXCLUDED from the split — it is not profit "actually made and
converted" yet.

Tamper-evidence: events form a SHA-256 hash chain. Each event stores
`prev_hash` (the hash of the previous event, or the all-zero genesis
hash for the first) and `hash` (SHA-256 of the canonical JSON of the
event without its own `hash` field). `load()` verifies the whole
chain and raises on any break.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

LEDGER_VERSION = 1
GENESIS_HASH = "0" * 64


class LedgerValidationError(ValueError):
    """A proposed event failed validation and was NOT recorded."""


def _canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def _event_hash(event: dict) -> str:
    body = {k: v for k, v in event.items() if k != "hash"}
    return hashlib.sha256(_canonical(body)).hexdigest()


def _require_str(event: dict, field: str) -> str:
    value = event.get(field)
    if not isinstance(value, str) or not value.strip():
        raise LedgerValidationError(
            f"event field '{field}' must be a non-empty string")
    return value.strip()


def _require_nonneg_int(event: dict, field: str) -> int:
    value = event.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LedgerValidationError(
            f"event field '{field}' must be a non-negative integer "
            f"(minor units); got {value!r}")
    return value


def validate_event(event: dict) -> dict:
    """Validate a proposed settled-profit event. Returns a normalized
    copy (no id/hash fields — those are assigned on record). Raises
    LedgerValidationError on any failure; nothing is recorded."""
    if not isinstance(event, dict):
        raise LedgerValidationError("event must be an object")
    normalized = {
        "source": _require_str(event, "source"),
        "asset": _require_str(event, "asset"),
        "proceeds_minor": _require_nonneg_int(event, "proceeds_minor"),
        "cost_basis_minor": _require_nonneg_int(event, "cost_basis_minor"),
        "direct_costs_minor": _require_nonneg_int(event, "direct_costs_minor"),
    }
    converted = event.get("converted")
    if not isinstance(converted, bool):
        raise LedgerValidationError(
            "event field 'converted' must be a boolean")
    normalized["converted"] = converted
    if converted:
        # Converted profit must point at verifiable evidence.
        normalized["conversion_evidence"] = _require_str(
            event, "conversion_evidence")
    else:
        # Explicit UNCONVERTED flag: keep the event, exclude it from
        # the split. Evidence must be absent or empty.
        evidence = event.get("conversion_evidence")
        if evidence not in (None, ""):
            raise LedgerValidationError(
                "unconverted event must not carry conversion_evidence")
        normalized["conversion_evidence"] = None
    event_time = _require_str(event, "event_time")
    try:
        parsed = datetime.fromisoformat(event_time)
    except ValueError:
        raise LedgerValidationError(
            f"event field 'event_time' is not ISO-8601: {event_time!r}")
    if parsed.tzinfo is None:
        raise LedgerValidationError(
            "event field 'event_time' must carry a timezone offset")
    normalized["event_time"] = parsed.astimezone(timezone.utc).isoformat()
    return normalized


def net_profit_minor(event: dict) -> int:
    """Realized net profit of one event, in its asset's minor units.
    May be negative (a loss)."""
    return (event["proceeds_minor"]
            - event["cost_basis_minor"]
            - event["direct_costs_minor"])


class ProfitLedger:
    """Append-only ledger stored as one JSON file:
    {"version": 1, "events": [...]}. Events are never edited or
    deleted; a correction is a new event (e.g. a reversal), never a
    rewrite — the hash chain makes rewrites detectable."""

    def __init__(self, path: Path | str):
        self.path = Path(path)
        if self.path.exists():
            self._events = self._load_from_disk()
        else:
            self._events = []

    def _load_from_disk(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text())
        except (json.JSONDecodeError, OSError) as exc:
            raise LedgerValidationError(f"ledger file unreadable: {exc}")
        if not isinstance(data, dict) or data.get("version") != LEDGER_VERSION:
            raise LedgerValidationError(
                f"ledger file is not version {LEDGER_VERSION}")
        events = data.get("events")
        if not isinstance(events, list):
            raise LedgerValidationError("ledger file has no 'events' list")
        prev = GENESIS_HASH
        for index, event in enumerate(events):
            if not isinstance(event, dict):
                raise LedgerValidationError(f"event {index} is not an object")
            if event.get("id") != index:
                raise LedgerValidationError(
                    f"event {index} has wrong id {event.get('id')!r}")
            if event.get("prev_hash") != prev:
                raise LedgerValidationError(
                    f"hash chain broken at event {index}: prev_hash mismatch")
            if event.get("hash") != _event_hash(event):
                raise LedgerValidationError(
                    f"hash chain broken at event {index}: hash mismatch")
            prev = event["hash"]
        return events

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps({"version": LEDGER_VERSION, "events": self._events},
                       indent=1))

    def record(self, event: dict) -> dict:
        """Validate and append one settled-profit event. Returns the
        recorded event (with id, recorded_at, prev_hash, hash)."""
        normalized = validate_event(event)
        recorded = dict(normalized)
        recorded["id"] = len(self._events)
        recorded["recorded_at"] = datetime.now(timezone.utc).isoformat()
        recorded["prev_hash"] = (
            self._events[-1]["hash"] if self._events else GENESIS_HASH)
        recorded["hash"] = _event_hash(recorded)
        self._events.append(recorded)
        self._save()
        return recorded

    @property
    def events(self) -> list[dict]:
        return [dict(e) for e in self._events]

    def __len__(self) -> int:
        return len(self._events)
