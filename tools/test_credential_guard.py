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
        # (not "x"*20: xxxx is a recognised placeholder shape)
        fake = 'api_key = "' + "q7" * 10 + '"'
        self.assertIn("generic_secret_assign", credential_guard.scan_text(fake))

    def test_clean_text(self):
        self.assertEqual(credential_guard.scan_text("hello world\n"), [])

    def test_repo_tracked_files_clean(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        findings = credential_guard.scan_repo(root)
        self.assertEqual(findings, [], f"secret findings in tracked files: {findings}")


if __name__ == "__main__":
    unittest.main()


class TestScanTextRound2(unittest.TestCase):
    """Round-2 pattern classes. Fixtures assembled at runtime."""

    def test_stripe_and_google_and_jwt_flagged(self):
        stripe = "sk_" + "live_" + "A1" * 12
        google = "AIza" + "B2_-" * 8 + "xyz"
        jwt = "eyJ" + "a" * 12 + "." + "b" * 12 + "." + "c" * 12
        self.assertIn("stripe_key", credential_guard.scan_text(stripe))
        self.assertIn("google_api_key", credential_guard.scan_text(google))
        self.assertIn("jwt", credential_guard.scan_text(jwt))

    def test_url_credentials_flagged_placeholder_not(self):
        fake = "postgres://svc:" + "hunter2hunter2" + "@db.internal:5432/x"
        self.assertIn("url_credentials", credential_guard.scan_text(fake))
        ok = "postgres://svc:" + "<password>" + "@db.example.com/x"
        self.assertNotIn("url_credentials", credential_guard.scan_text(ok))

    def test_env_style_unquoted_assignment_flagged(self):
        fake = "API_KEY=" + "aB3dE6gH9jK2mN5pQ8sT"
        self.assertIn("generic_secret_assign",
                      credential_guard.scan_text(fake))
        fake2 = "PRIVATE_KEY=" + "ef" * 32
        self.assertIn("evm_private_key_assign",
                      credential_guard.scan_text(fake2))

    def test_camelcase_private_key_flagged(self):
        fake = '"privateKey": "' + "12" * 32 + '"'
        self.assertIn("evm_private_key_assign",
                      credential_guard.scan_text(fake))

    def test_identifier_and_env_name_not_flagged(self):
        self.assertEqual(
            credential_guard.scan_text("api_key=resolved_key_value"), [])
        self.assertEqual(
            credential_guard.scan_text(
                '"livekit_api_key": "LIVEKIT_API_KEY",'), [])
        self.assertEqual(
            credential_guard.scan_text(
                'api_key = "your-api-key-here-please"'), [])

    def test_mnemonic_and_base58_secret_flagged(self):
        words = " ".join(["abandon"] * 11 + ["about"])
        fake = 'mnemonic = "' + words + '"'
        self.assertIn("mnemonic_assign", credential_guard.scan_text(fake))
        b58 = "secret_key = \"" + "7" * 4 + "z" * 80 + "\""
        self.assertIn("solana_secret_base58_assign",
                      credential_guard.scan_text(b58))

    def test_encrypted_pem_and_asia_flagged(self):
        fake = "-----BEGIN " + "ENCRYPTED PRIVATE KEY-----"
        self.assertIn("private_key_block", credential_guard.scan_text(fake))
        fake2 = "ASIA" + "Z9" * 8
        self.assertIn("aws_access_key", credential_guard.scan_text(fake2))

    def test_keypair_array_trailing_comma_flagged(self):
        fake = "[" + ",".join(str(i % 256) for i in range(64)) + ",]"
        self.assertIn("solana_keypair_array",
                      credential_guard.scan_text(fake))


class TestScanRepoRound2(unittest.TestCase):
    def _repo(self, files):
        import subprocess
        import tempfile
        root = tempfile.mkdtemp()
        subprocess.check_call(["git", "init", "-q", root])
        for rel, content in files.items():
            path = os.path.join(root, rel)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as fh:
                fh.write(content)
        subprocess.check_call(["git", "-C", root, "add", "-A"])
        return root

    def test_suspicious_filename_flagged_even_if_content_clean(self):
        root = self._repo({".env": "DEBUG=1\n", "ok.py": "x = 1\n",
                           ".env.example": "API_KEY=\n"})
        findings = credential_guard.scan_repo(root)
        self.assertIn((".env", "suspicious_filename"), findings)
        self.assertNotIn((".env.example", "suspicious_filename"), findings)

    def test_staged_secret_flagged_after_worktree_cleaned(self):
        # The index is what gets committed; cleaning only the
        # worktree copy must not hide a staged secret.
        secret = 'api_key = "' + "q7" * 12 + '"\n'
        root = self._repo({"cfg.py": secret})
        with open(os.path.join(root, "cfg.py"), "w") as fh:
            fh.write("api_key = None\n")
        findings = credential_guard.scan_repo(root)
        self.assertIn(("cfg.py", "generic_secret_assign"), findings)

    def test_oversized_blob_reported_not_skipped(self):
        root = self._repo({"big.txt": "a" * 5000})
        old = credential_guard.MAX_SCAN_BYTES
        credential_guard.MAX_SCAN_BYTES = 1000
        try:
            findings = credential_guard.scan_repo(root)
        finally:
            credential_guard.MAX_SCAN_BYTES = old
        self.assertIn(("big.txt", "oversized_file_unscanned"), findings)
