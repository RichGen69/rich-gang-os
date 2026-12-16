"""Tolerant ISO-8601 timestamp parsing — the D8 fix.

The defect (D8 in the 2026-10-23 paste's own defect table):
"date parsing breaks on crt.sh subsecond + timezone formats ->
hard-fails valid domains."

Real timestamp shapes emitted by crt.sh and certificate tooling include:

    2026-09-26T22:49:11                 (crt.sh JSON not_before/not_after)
    2018-05-17T19:48:36.297             (crt.sh entry_timestamp, millis)
    2021-03-31T13:03:20.123456789       (nanosecond fraction)
    2024-01-15T10:23:45Z                (Zulu suffix)
    2024-01-15T10:23:45.123+02:00       (fraction + numeric offset)
    2024-01-15T10:23:45+0000            (offset without colon)
    2024-01-15 10:23:45                 (space separator)
    2024-01-15                          (date only)

A strict parser (e.g. a fixed strptime format, or fromisoformat on
older Pythons) hard-fails several of these. This module parses the
whole family and normalizes everything to timezone-aware UTC
datetimes. Naive inputs are interpreted as UTC (certificate
timestamps are UTC by definition).

Unparseable input raises DateParseError with a reason — callers
decide policy; the validator in validate_registry.py reports and
continues instead of crashing the run (that crash WAS the defect).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

__all__ = ["DateParseError", "parse_timestamp"]


class DateParseError(ValueError):
    """Raised when a value cannot be parsed as a timestamp."""


# Core ISO-8601 shape with all the variations crt.sh / CT tooling emits.
_TS_RE = re.compile(
    r"""^
    (?P<date>\d{4}-\d{2}-\d{2})           # calendar date (required)
    (?:[Tt\ ]                            # separator: T, t, or space
        (?P<time>\d{2}:\d{2}(?::\d{2})?) # HH:MM with optional :SS
        (?:\.(?P<frac>\d+))?             # fractional seconds, any length
        (?P<tz>[Zz]|[+-]\d{2}:?\d{2})?   # Z or +/-HH:MM or +/-HHMM
    )?
    $""",
    re.VERBOSE,
)


def _parse_tz(tz: str | None) -> timezone:
    if tz is None or tz in ("Z", "z"):
        return timezone.utc
    sign = 1 if tz[0] == "+" else -1
    body = tz[1:].replace(":", "")
    hours, minutes = int(body[:2]), int(body[2:4])
    if hours > 23 or minutes > 59:
        raise DateParseError(f"invalid UTC offset: {tz!r}")
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def parse_timestamp(value: object) -> datetime:
    """Parse a timestamp into an aware datetime normalized to UTC.

    Accepts str (the full family above) and datetime (returned
    normalized). Raises DateParseError for anything else or for
    malformed values.
    """
    if isinstance(value, datetime):
        dt = value
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    if not isinstance(value, str):
        raise DateParseError(f"not a string: {type(value).__name__}")

    text = value.strip()
    if not text:
        raise DateParseError("empty timestamp")

    m = _TS_RE.match(text)
    if not m:
        raise DateParseError(f"unrecognized timestamp format: {value!r}")

    date_part = m.group("date")
    time_part = m.group("time") or "00:00:00"
    if time_part.count(":") == 1:
        time_part += ":00"  # HH:MM -> HH:MM:00

    frac = m.group("frac") or ""
    # Normalize the fraction to exactly 6 digits (microseconds):
    # short fractions are right-padded (.3 == .300000), long ones
    # (nanoseconds) are truncated — never a parse failure.
    micro = int((frac + "000000")[:6]) if frac else 0

    try:
        naive = datetime.strptime(f"{date_part}T{time_part}", "%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise DateParseError(f"invalid calendar value in {value!r}: {exc}") from exc

    aware = naive.replace(microsecond=micro, tzinfo=_parse_tz(m.group("tz")))
    return aware.astimezone(timezone.utc)
