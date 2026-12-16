# D8 fix — crt.sh date parsing (validate_registry)

**The defect (D8, from the 2026-10-23 paste's own defect table):**
"validate_registry.py date parsing breaks on crt.sh subsecond +
timezone formats → hard-fails valid domains."

**The fix, delivered here:**

- `dateparse.py` — a tolerant ISO-8601 parser covering the real
  format family crt.sh / CT tooling emits: plain seconds
  (`2026-09-26T22:49:11`), millisecond and **nanosecond fractions**
  (truncated to microseconds, never rejected), `Z` suffix, numeric
  offsets with or without colon, fraction + offset combined, space
  separator, `HH:MM` without seconds, and date-only. Everything
  normalizes to aware UTC. Garbage raises a typed `DateParseError`
  with a reason.
- `validate_registry.py` — a crt.sh JSON validator in the named
  tool's shape: classifies each entry valid_now / not_yet_valid /
  expired / **unparseable (reported with the reason)**. One bad
  record degrades to a per-entry result; it can no longer hard-fail
  the domain or crash the run — that crash *was* the defect.
- `sample_crtsh.json` — a verbatim 5-entry slice of a live
  `crt.sh/?q=example.com&output=json` response fetched from this
  sandbox on 2026-10-23, used as the test fixture.
- `test_dateparse.py` — **19 tests**, all passing: every real-world
  shape above, garbage handling, the real fixture end-to-end, and
  the D8 regression test (`test_one_bad_entry_never_fails_the_run`).

    python3 -m unittest test_dateparse
    python3 validate_registry.py sample_crtsh.json
