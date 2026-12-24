#!/usr/bin/env python3
"""Tests for tools/credential_guard.py. Run: python3 -m unittest tools.test_credential_guard
(or discover from tools/). Fake fixtures are assembled at runtime so
this file itself never contains a literal secret-shaped string that
the scanner would flag in the repo scan.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import credential_guard


class TestScanText(unittest.TestCase):
    def test_solana_keypair_array_flagged(self):
        fake = "[" + ",".join(str(i % 256) for i in range(64)) + "]"
        self.assertIn("solana_keypair_array", credential_guard.scan_text(fake))

    def test_short_byte_array_not_flagged(self):
        fake = "[" + ",".join(str(i) for i in range(32)) + "]"
        self.assertNotIn("solana_keypair_array", credential_guard.scan_text(fake))

    def test_evm_key_assignment_flagged(self):
        fake = 'OWNER_KEY = "0x' + "ab" * 32 + '"'
        self.assertIn("evm_private_key_assign", credential_guard.scan_text(fake))

    def test_bare_hash_not_flagged(self):
        fake = '"audit_raw": "0x' + "cd" * 32 + '"'
        self.assertNotIn("evm_private_key_assign", credential_guard.scan_text(fake))

    def test_private_key_block_flagged(self):
        fake = "-----BEGIN " + "PRIVATE KEY-----"
        self.assertIn("private_key_block", credential_guard.scan_text(fake))

    def test_generic_secret_assignment_flagged(self):
        fake = 'api_key = "' + "x" * 20 + '"'
        self.assertIn("generic_secret_assign", credential_guard.scan_text(fake))

    def test_clean_text(self):
        self.assertEqual(credential_guard.scan_text("hello world\n"), [])

    def test_repo_tracked_files_clean(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        findings = credential_guard.scan_repo(root)
        self.assertEqual(findings, [], f"secret findings in tracked files: {findings}")


if __name__ == "__main__":
    unittest.main()
