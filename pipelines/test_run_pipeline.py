"""Tests for pipelines/run_pipeline.py helpers (round-2).
Run: python3 -m unittest pipelines.test_run_pipeline
"""
import hashlib
import tempfile
import unittest
from pathlib import Path

from pipelines.run_pipeline import sha256_of, stage_timeout_s


class TestStageTimeout(unittest.TestCase):
    def test_default_and_explicit(self):
        self.assertEqual(stage_timeout_s({"id": "a"}), 3600)
        self.assertEqual(stage_timeout_s({"id": "a", "timeout_s": 30}), 30)

    def test_out_of_range_refused(self):
        for bad in (0, -1, 999_999, "30", True):
            with self.assertRaises(ValueError):
                stage_timeout_s({"id": "a", "timeout_s": bad})


class TestSha256Streaming(unittest.TestCase):
    def test_matches_hashlib_on_multi_chunk_file(self):
        data = b"x" * (2_500_000)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "artifact.bin"
            path.write_bytes(data)
            self.assertEqual(sha256_of(path),
                             hashlib.sha256(data).hexdigest())


if __name__ == "__main__":
    unittest.main()
