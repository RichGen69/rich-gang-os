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

import fcntl
import hashlib
import json
import os
import tempfile
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

LEDGER_VERSION = 1
GENESIS_HASH = "0" * 64

# Bounds (round-2 audit): a ledger event is money evidence, not a
# blob store. Caps keep a corrupt/hostile file from exhausting
# memory and keep absurd magnitudes out of the payout math.
MAX_LEDGER_BYTES = 64_000_000
MAX_MINOR_UNITS = 2**127
MAX_FIELD_CHARS = 1024
# Settled profit cannot be timestamped in the future (clock-skew
# allowance only). A future-dated event could otherwise lock the
# 3% first-hour tier before any real profit exists.
MAX_FUTURE_SKEW = timedelta(days=1)

_EVENT_FIELDS = {
    "source", "asset", "proceeds_minor", "cost_basis_minor",
    "direct_costs_minor", "converted", "conversion_evidence",
    "event_time", "id", "recorded_at", "prev_hash", "hash",
}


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
    if len(value) > MAX_FIELD_CHARS:
        raise LedgerValidationError(
            f"event field '{field}' exceeds {MAX_FIELD_CHARS} chars")
    return value.strip()


def _require_nonneg_int(event: dict, field: str) -> int:
    value = event.get(field)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise LedgerValidationError(
            f"event field '{field}' must be a non-negative integer "
            f"(minor units); got {value!r}")
    if value > MAX_MINOR_UNITS:
        raise LedgerValidationError(
            f"event field '{field}' exceeds sane minor-unit bound")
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
            if self.path.stat().st_size > MAX_LEDGER_BYTES:
                raise LedgerValidationError(
                    f"ledger file exceeds {MAX_LEDGER_BYTES} bytes")
            data = json.loads(self.path.read_text())
        except LedgerValidationError:
            raise
        except (ValueError, OSError) as exc:
            # ValueError covers JSONDecodeError and Python's int
            # digit-limit rejection of absurd magnitudes.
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
            # The hash chain is tamper-evidence, not authenticity:
            # anyone can recompute hashes. Re-validate the schema
            # so a hand-crafted chain cannot smuggle negative
            # amounts, naive times, or converted-without-evidence
            # events into the payout engine.
            if set(event) != _EVENT_FIELDS:
                raise LedgerValidationError(
                    f"event {index} has unexpected fields: "
                    f"{sorted(set(event) ^ _EVENT_FIELDS)}")
            normalized = validate_event(event)
            for field, value in normalized.items():
                if event[field] != value:
                    raise LedgerValidationError(
                        f"event {index} field '{field}' is not in "
                        f"normalized form")
            try:
                recorded_at = datetime.fromisoformat(event["recorded_at"])
            except (TypeError, ValueError):
                raise LedgerValidationError(
                    f"event {index} recorded_at is not ISO-8601")
            if recorded_at.tzinfo is None:
                raise LedgerValidationError(
                    f"event {index} recorded_at must carry a timezone")
            event_time = datetime.fromisoformat(event["event_time"])
            if event_time > recorded_at + MAX_FUTURE_SKEW:
                raise LedgerValidationError(
                    f"event {index} is timestamped after it was "
                    f"recorded (future-dated settled profit)")
            prev = event["hash"]
        return events

    @contextmanager
    def _locked(self):
        """Exclusive inter-process lock beside the ledger file, so
        two operator processes cannot fork the hash chain or lose
        each other's events (last-writer-wins)."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with open(lock_path, "a+") as lock_fh:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(lock_fh, fcntl.LOCK_UN)

    def _save(self) -> None:
        """Atomic replace: a crash mid-write must not truncate the
        only copy of the ledger. Write temp in same dir, fsync,
        os.replace, fsync dir."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(
            {"version": LEDGER_VERSION, "events": self._events}, indent=1)
        fd, tmp = tempfile.mkstemp(
            dir=self.path.parent, prefix=self.path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        dir_fd = os.open(self.path.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)

    def record(self, event: dict) -> dict:
        """Validate and append one settled-profit event. Returns the
        recorded event (with id, recorded_at, prev_hash, hash).

        Under the file lock the on-disk state is reloaded first, so
        a second ProfitLedger instance/process recording in between
        is chained onto, never overwritten. On save failure the
        in-memory append is rolled back (no phantom chain head)."""
        normalized = validate_event(event)
        now = datetime.now(timezone.utc)
        if datetime.fromisoformat(normalized["event_time"]) \
                > now + MAX_FUTURE_SKEW:
            raise LedgerValidationError(
                "event_time is in the future; settled profit cannot "
                "be timestamped ahead of recording")
        with self._locked():
            if self.path.exists():
                self._events = self._load_from_disk()
            # Exact-duplicate guard: recording the identical settled
            # event twice (same source/asset/amounts/evidence/time)
            # would pay the split twice on one profit.
            for existing in self._events:
                if all(existing[k] == v for k, v in normalized.items()):
                    raise LedgerValidationError(
                        "exact duplicate of event "
                        f"{existing['id']}; refusing to double-record "
                        "one settled profit")
            recorded = dict(normalized)
            recorded["id"] = len(self._events)
            recorded["recorded_at"] = now.isoformat()
            recorded["prev_hash"] = (
                self._events[-1]["hash"] if self._events else GENESIS_HASH)
            recorded["hash"] = _event_hash(recorded)
            self._events.append(recorded)
            try:
                self._save()
            except BaseException:
                self._events.pop()
                raise
            return recorded

    @property
    def events(self) -> list[dict]:
        return [dict(e) for e in self._events]

    def __len__(self) -> int:
        return len(self._events)
