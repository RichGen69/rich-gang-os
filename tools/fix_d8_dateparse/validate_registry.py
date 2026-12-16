"""crt.sh registry validator — with the D8 date-parsing defect fixed.

Reads crt.sh JSON output (the `?q=<domain>&output=json` shape) and
classifies every certificate entry by its validity window:

    valid_now       not_before <= now <= not_after
    not_yet_valid   now < not_before
    expired         now > not_after
    unparseable     a date field could not be parsed (reported WITH
                    the reason; the run continues)

THE D8 FIX: the original tool's date parsing hard-failed the whole
run on crt.sh's subsecond / timezone timestamp formats, producing
false negatives for valid domains. Here every date goes through
dateparse.parse_timestamp (the tolerant ISO-8601 parser) and a bad
field degrades to a per-entry "unparseable" result — one odd record
can never fail the domain or crash the run.

Usage:
    python3 validate_registry.py sample_crtsh.json
    curl -s "https://crt.sh/?q=example.com&output=json" | \\
        python3 validate_registry.py -

Exit code: 0 if every entry parsed (whatever its validity class),
2 if any entry was unparseable, 1 on usage/IO errors.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dateparse import DateParseError, parse_timestamp  # noqa: E402

CLASSES = ("valid_now", "not_yet_valid", "expired", "unparseable")


def classify_entry(entry: dict, now: datetime) -> dict:
    """Classify one crt.sh entry. Never raises on bad date fields."""
    result = {
        "common_name": entry.get("common_name"),
        "serial_number": entry.get("serial_number"),
        "class": None,
        "detail": None,
    }
    try:
        not_before = parse_timestamp(entry.get("not_before"))
        not_after = parse_timestamp(entry.get("not_after"))
        # entry_timestamp is optional in crt.sh JSON; if present it
        # must parse too (it is the classic subsecond field), but its
        # absence is normal and not an error.
        if entry.get("entry_timestamp") is not None:
            parse_timestamp(entry["entry_timestamp"])
    except DateParseError as exc:
        result["class"] = "unparseable"
        result["detail"] = str(exc)
        return result

    if now < not_before:
        result["class"] = "not_yet_valid"
    elif now > not_after:
        result["class"] = "expired"
    else:
        result["class"] = "valid_now"
    result["detail"] = (
        f"{not_before.isoformat()} .. {not_after.isoformat()}"
    )
    return result


def validate(entries: list, now: datetime | None = None) -> dict:
    """Validate a list of crt.sh entries; returns a summary dict."""
    now = now or datetime.now(timezone.utc)
    results = [classify_entry(e, now) for e in entries]
    counts = {c: 0 for c in CLASSES}
    for r in results:
        counts[r["class"]] += 1
    return {
        "checked_at": now.isoformat(),
        "entries": len(results),
        "counts": counts,
        "domain_valid": counts["valid_now"] > 0,
        "results": results,
    }


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: validate_registry.py <crtsh.json | ->", file=sys.stderr)
        return 1
    try:
        raw = sys.stdin.read() if argv[1] == "-" else Path(argv[1]).read_text()
        entries = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"error: cannot load crt.sh JSON: {exc}", file=sys.stderr)
        return 1
    if not isinstance(entries, list):
        print("error: crt.sh JSON must be a list of entries", file=sys.stderr)
        return 1

    summary = validate(entries)
    print(json.dumps(summary, indent=2))
    return 2 if summary["counts"]["unparseable"] else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
