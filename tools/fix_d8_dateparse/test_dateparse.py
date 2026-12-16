"""Tests for the D8 fix: tolerant crt.sh date parsing + validator.

Shapes under test are the real-world formats crt.sh and CT tooling
emit. sample_crtsh.json is a verbatim slice (5 entries) of a live
`https://crt.sh/?q=example.com&output=json` response fetched from
this sandbox on 2026-10-23.
"""
import json
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dateparse import DateParseError, parse_timestamp  # noqa: E402
from validate_registry import classify_entry, validate  # noqa: E402

UTC = timezone.utc


class TestRealWorldShapes(unittest.TestCase):
    def test_crtsh_json_plain(self):
        # The exact not_before/not_after format in live crt.sh JSON.
        dt = parse_timestamp("2026-09-26T22:49:11")
        self.assertEqual(dt, datetime(2026, 9, 26, 22, 49, 11, tzinfo=UTC))

    def test_entry_timestamp_millis(self):
        # crt.sh entry_timestamp classic shape: millisecond fraction.
        dt = parse_timestamp("2018-05-17T19:48:36.297")
        self.assertEqual(dt.microsecond, 297000)
        self.assertEqual(dt.year, 2018)

    def test_nanosecond_fraction_truncated_not_rejected(self):
        dt = parse_timestamp("2021-03-31T13:03:20.123456789")
        self.assertEqual(dt.microsecond, 123456)

    def test_zulu_suffix(self):
        dt = parse_timestamp("2024-01-15T10:23:45Z")
        self.assertEqual(dt.tzinfo, UTC)
        self.assertEqual(dt.hour, 10)

    def test_fraction_with_offset_converts_to_utc(self):
        dt = parse_timestamp("2024-01-15T10:23:45.123+02:00")
        self.assertEqual(dt, datetime(2024, 1, 15, 8, 23, 45, 123000, tzinfo=UTC))

    def test_offset_without_colon(self):
        dt = parse_timestamp("2024-01-15T10:23:45+0000")
        self.assertEqual(dt, datetime(2024, 1, 15, 10, 23, 45, tzinfo=UTC))

    def test_negative_offset(self):
        dt = parse_timestamp("2024-01-15T10:23:45-05:00")
        self.assertEqual(dt, datetime(2024, 1, 15, 15, 23, 45, tzinfo=UTC))

    def test_space_separator(self):
        dt = parse_timestamp("2024-01-15 10:23:45")
        self.assertEqual(dt, datetime(2024, 1, 15, 10, 23, 45, tzinfo=UTC))

    def test_date_only(self):
        dt = parse_timestamp("2024-01-15")
        self.assertEqual(dt, datetime(2024, 1, 15, 0, 0, 0, tzinfo=UTC))

    def test_hh_mm_without_seconds(self):
        dt = parse_timestamp("2024-01-15T10:23")
        self.assertEqual(dt, datetime(2024, 1, 15, 10, 23, 0, tzinfo=UTC))

    def test_short_fraction_is_padded(self):
        dt = parse_timestamp("2024-01-15T10:23:45.3")
        self.assertEqual(dt.microsecond, 300000)

    def test_fraction_with_zulu(self):
        dt = parse_timestamp("2024-01-15T10:23:45.987654Z")
        self.assertEqual(dt.microsecond, 987654)

    def test_datetime_input_normalized(self):
        dt = parse_timestamp(datetime(2024, 1, 15, 10, 0, 0))
        self.assertEqual(dt.tzinfo, UTC)


class TestGarbageRejectedCleanly(unittest.TestCase):
    def test_garbage_raises_dateparseerror_not_crash(self):
        for bad in ("not a date", "", "   ", None, 12345, "2024-13-40T99:99:99",
                    "15/01/2024", "2024-01-15T25:00:00"):
            with self.assertRaises(DateParseError, msg=repr(bad)):
                parse_timestamp(bad)


class TestValidator(unittest.TestCase):
    def setUp(self):
        fixture = Path(__file__).parent / "sample_crtsh.json"
        self.entries = json.loads(fixture.read_text())
        self.now = datetime(2026, 10, 23, 0, 0, 0, tzinfo=UTC)

    def test_real_crtsh_sample_all_parse(self):
        summary = validate(self.entries, now=self.now)
        self.assertEqual(summary["counts"]["unparseable"], 0)
        self.assertEqual(summary["entries"], len(self.entries))

    def test_real_sample_domain_valid(self):
        summary = validate(self.entries, now=self.now)
        self.assertTrue(summary["domain_valid"])

    def test_subsecond_entry_timestamp_accepted(self):
        entry = dict(self.entries[0])
        entry["entry_timestamp"] = "2026-09-26T22:49:11.483912Z"
        result = classify_entry(entry, self.now)
        self.assertNotEqual(result["class"], "unparseable")

    def test_one_bad_entry_never_fails_the_run(self):
        # THE D8 REGRESSION TEST: a single bad/odd record must degrade
        # to a reported 'unparseable', not hard-fail the whole domain.
        entries = list(self.entries)
        bad = dict(entries[0])
        bad["not_after"] = "garbage!!"
        entries.append(bad)
        summary = validate(entries, now=self.now)
        self.assertEqual(summary["counts"]["unparseable"], 1)
        self.assertTrue(summary["domain_valid"])  # the good ones still count

    def test_expired_and_not_yet_valid_classes(self):
        entry = dict(self.entries[0])
        entry["not_before"] = "2020-01-01T00:00:00"
        entry["not_after"] = "2020-06-01T00:00:00.5Z"
        self.assertEqual(classify_entry(entry, self.now)["class"], "expired")
        entry["not_before"] = "2030-01-01T00:00:00+00:00"
        entry["not_after"] = "2030-06-01T00:00:00"
        self.assertEqual(classify_entry(entry, self.now)["class"], "not_yet_valid")


if __name__ == "__main__":
    unittest.main(verbosity=2)
