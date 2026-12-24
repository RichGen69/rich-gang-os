"""Tests: Ed25519 RFC 8032 known-answer vectors + the approval gate.

The crypto is pinned to the RFC 8032 Section 7.1 test vectors — if
those fail, nothing built on top of it can be trusted. The gate
tests then cover the full decision matrix: valid pass, and every
denial class (missing, tampered params, wrong key, wrong run,
expired, replayed nonce, forged signature).
"""
import json
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import ed25519_rfc8032 as ed  # noqa: E402
from approval import (  # noqa: E402
    NonceStore, build_request, key_fingerprint, params_hash,
    sign_request, verify_artifact,
)

# RFC 8032, Section 7.1, TEST 1 (empty message) and TEST 2 (1-byte msg).
RFC_SK1 = bytes.fromhex("9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60")
RFC_PK1 = bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
RFC_SIG1 = bytes.fromhex(
    "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
    "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
RFC_SK2 = bytes.fromhex("4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb")
RFC_PK2 = bytes.fromhex("3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c")
RFC_MSG2 = bytes.fromhex("72")
# TEST 2 signature as printed in RFC 8032 Section 7.1 (verified against
# rfc-editor.org's copy of the RFC during this build — an earlier draft
# of this file carried a mis-transcribed 68-byte value; signatures are
# 64 bytes, and the value below is the RFC's own).
RFC_SIG2 = bytes.fromhex(
    "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
    "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00")


class TestRFC8032Vectors(unittest.TestCase):
    def test_vector_1_publickey(self):
        self.assertEqual(ed.publickey(RFC_SK1), RFC_PK1)

    def test_vector_1_signature(self):
        self.assertEqual(ed.sign(b"", RFC_SK1, RFC_PK1), RFC_SIG1)
        self.assertTrue(ed.verify(RFC_SIG1, b"", RFC_PK1))

    def test_vector_2(self):
        self.assertEqual(ed.publickey(RFC_SK2), RFC_PK2)
        self.assertEqual(ed.sign(RFC_MSG2, RFC_SK2, RFC_PK2), RFC_SIG2)
        self.assertTrue(ed.verify(RFC_SIG2, RFC_MSG2, RFC_PK2))

    def test_tamper_fails(self):
        self.assertFalse(ed.verify(RFC_SIG1, b"tampered", RFC_PK1))
        bad = bytearray(RFC_SIG1)
        bad[10] ^= 1
        self.assertFalse(ed.verify(bytes(bad), b"", RFC_PK1))
        self.assertFalse(ed.verify(RFC_SIG1, b"", RFC_PK2))


class TestApprovalGate(unittest.TestCase):
    def setUp(self):
        self.sk = RFC_SK1
        self.pk = RFC_PK1
        self.tmp = Path(__file__).parent / "state" / "test_nonces.json"
        self.tmp.parent.mkdir(parents=True, exist_ok=True)
        if self.tmp.exists():
            self.tmp.unlink()
        self.store = NonceStore(self.tmp)
        self.now = datetime(2026, 10, 23, 12, 0, 0, tzinfo=timezone.utc)
        self.req = build_request(
            workflow_id="arbitrage_execution", run_id="run-test-1",
            gate_step="human_approval",
            action="paper_execute_arbitrage",
            params={"base": "BTC", "buy_venue": "kraken", "sell_venue": "okx",
                    "size_usd": 1000},
            now=self.now)

    def tearDown(self):
        if self.tmp.exists():
            self.tmp.unlink()

    def _verify(self, artifact, req=None, now=None):
        return verify_artifact(artifact, req or self.req, self.pk,
                               self.store, now=now or self.now)

    def test_valid_artifact_passes_and_consumes_nonce(self):
        art = sign_request(self.req, self.sk, self.pk)
        ok, reason = self._verify(art)
        self.assertTrue(ok, reason)
        self.assertTrue(self.store.is_used(self.req["nonce"]))

    def test_replay_is_denied(self):
        art = sign_request(self.req, self.sk, self.pk)
        self.assertTrue(self._verify(art)[0])
        ok, reason = self._verify(art)
        self.assertFalse(ok)
        self.assertIn("single-use", reason)

    def test_no_artifact_is_denied(self):
        ok, reason = self._verify(None)
        self.assertFalse(ok)
        self.assertIn("no approval artifact", reason)

    def test_tampered_params_denied(self):
        art = sign_request(self.req, self.sk, self.pk)
        art["params"] = {**art["params"], "size_usd": 10_000_000}
        art["params_hash"] = params_hash(art["action"], art["params"])
        ok, reason = self._verify(art)
        self.assertFalse(ok)  # signature no longer covers these params

    def test_wrong_run_denied(self):
        art = sign_request(self.req, self.sk, self.pk)
        other = build_request(
            workflow_id="arbitrage_execution", run_id="run-OTHER",
            gate_step="human_approval", action=self.req["action"],
            params=self.req["params"], now=self.now)
        other["nonce"] = self.req["nonce"]  # isolate the run_id mismatch
        ok, reason = self._verify(art, req=other)
        self.assertFalse(ok)
        self.assertIn("run_id", reason)

    def test_expired_denied(self):
        art = sign_request(self.req, self.sk, self.pk)
        later = self.now + timedelta(minutes=31)
        ok, reason = self._verify(art, now=later)
        self.assertFalse(ok)
        self.assertIn("expired", reason)

    def test_wrong_key_denied(self):
        art = sign_request(self.req, RFC_SK2, RFC_PK2)
        ok, reason = self._verify(art)
        self.assertFalse(ok)
        self.assertIn("fingerprint", reason)

    def test_forged_signature_denied(self):
        art = sign_request(self.req, self.sk, self.pk)
        sig = bytearray(__import__("base64").b64decode(art["signature_b64"]))
        sig[0] ^= 1
        art["signature_b64"] = __import__("base64").b64encode(bytes(sig)).decode()
        ok, reason = self._verify(art)
        self.assertFalse(ok)
        self.assertIn("signature", reason)

    def test_artifact_json_roundtrip(self):
        art = sign_request(self.req, self.sk, self.pk)
        art2 = json.loads(json.dumps(art))
        self.assertEqual(art2["approved_by_fingerprint"], key_fingerprint(self.pk))
        self.assertTrue(self._verify(art2)[0])



class TestApprovalRound2(unittest.TestCase):
    """Round-2: atomic nonce consumption, ttl/params validation."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.store_path = Path(self.tmp.name) / "used_nonces.json"
        self.sk = bytes(range(32))
        self.pk = ed.publickey(self.sk)

    def tearDown(self):
        self.tmp.cleanup()

    def _request(self, **kw):
        return build_request(workflow_id="wf", run_id="r1",
                             gate_step="gate", action="pay",
                             params={"amount": 5}, **kw)

    def test_ttl_out_of_range_refused(self):
        for bad in (0, -5, 10_000, 1.5, True):
            with self.assertRaises(ValueError):
                self._request(ttl_minutes=bad)

    def test_params_int_key_ambiguity_refused(self):
        # {1: "a"} and {"1": "a"} hash identically under json.dumps;
        # an approval must never bind to ambiguous params.
        with self.assertRaises(ValueError):
            params_hash("pay", {1: "a"})
        with self.assertRaises(ValueError):
            params_hash("pay", {"amount": float("nan")})

    def test_concurrent_stores_cannot_both_consume(self):
        # Two NonceStore instances (two processes in production)
        # verifying the same artifact: exactly one may pass.
        req = self._request()
        artifact = sign_request(req, self.sk, self.pk)
        store_a = NonceStore(self.store_path)
        store_b = NonceStore(self.store_path)
        ok_a, _ = verify_artifact(artifact, req, self.pk, store_a)
        ok_b, reason_b = verify_artifact(artifact, req, self.pk, store_b)
        self.assertTrue(ok_a)
        self.assertFalse(ok_b)
        self.assertIn("nonce", reason_b)

    def test_legacy_list_nonce_store_still_read(self):
        self.store_path.write_text(json.dumps(["deadbeef"]))
        store = NonceStore(self.store_path)
        self.assertTrue(store.is_used("deadbeef"))
        self.assertFalse(store.consume("deadbeef"))
        self.assertTrue(store.consume("cafe",
                                      expires_at="2999-01-01T00:00:00+00:00"))

    def test_expired_nonces_pruned_not_grown_forever(self):
        store = NonceStore(self.store_path)
        self.assertTrue(store.consume(
            "old", expires_at="2020-01-01T00:00:00+00:00"))
        self.assertTrue(store.consume(
            "new", expires_at="2999-01-01T00:00:00+00:00"))
        data = json.loads(self.store_path.read_text())
        self.assertNotIn("old", data)
        self.assertIn("new", data)

    def test_malformed_nonce_store_raises_clearly(self):
        self.store_path.write_text("{not json")
        with self.assertRaises(ValueError):
            NonceStore(self.store_path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
