"""Tests for unified.py — doubles only, no live calls, no spend.

Fake adapters return labelled test strings. Nothing here is a
provider response, a stream frame, or a vault balance.
"""

import unittest

from unified import (
    ApprovalDenied,
    LocalInferenceUnavailable,
    UnifiedSession,
)


class FakeFrontierRouter:
    def chat(self, task_type, prompt):
        return f"FAKE_FRONTIER_RESPONSE (test double only) for {task_type}"


class FakeStreamAdapter:
    def status(self):
        return {"state": "streaming", "frames": "FAKE_ADAPTER_STATUS (test double only)"}


def accept_test_approval(approval):
    return approval == {"test_approval": True}


class TestUnifiedSession(unittest.TestCase):
    def test_defaults_are_edge_standard_fortress_on_vault_unaudited(self):
        s = UnifiedSession()
        h = s.health()
        self.assertEqual(h["cognition"], "edge")
        self.assertEqual(h["presentation"], "standard")
        self.assertEqual(h["fortress_layer"], "always_on")
        self.assertFalse(h["vault"]["deployed"])
        self.assertFalse(h["vault"]["audited"])
        self.assertIsNone(h["vault"]["balance_usdc"])

    def test_edge_chat_never_returns_a_simulated_answer(self):
        s = UnifiedSession()
        with self.assertRaises(LocalInferenceUnavailable):
            s.chat("reasoning", "hello")

    def test_cloud_mode_switch_requires_approval_and_stays_edge_without_it(self):
        s = UnifiedSession()
        with self.assertRaises(ApprovalDenied):
            s.set_cognition("frontier")
        self.assertEqual(s.cognition, "edge")
        with self.assertRaises(ApprovalDenied):
            s.set_presentation("photoreal")
        self.assertEqual(s.presentation, "standard")

    def test_approved_cloud_switch_then_frontier_chat_uses_injected_router(self):
        s = UnifiedSession(frontier_router=FakeFrontierRouter(),
                           approval_verifier=accept_test_approval)
        s.set_cognition("frontier", approval={"test_approval": True})
        self.assertEqual(
            s.chat("reasoning", "hello"),
            "FAKE_FRONTIER_RESPONSE (test double only) for reasoning",
        )

    def test_photoreal_without_host_is_unavailable_not_fake_frames(self):
        s = UnifiedSession(approval_verifier=accept_test_approval)
        s.set_presentation("photoreal", approval={"test_approval": True})
        status = s.stream_status()
        self.assertEqual(status["state"], "unavailable")
        self.assertIsNone(status["frames"])

    def test_photoreal_with_adapter_reports_adapter_status(self):
        s = UnifiedSession(stream_adapter=FakeStreamAdapter(),
                           approval_verifier=accept_test_approval)
        s.set_presentation("photoreal", approval={"test_approval": True})
        self.assertEqual(s.stream_status()["state"], "streaming")

    def test_halt_is_immediate_and_lift_is_protected(self):
        s = UnifiedSession()
        self.assertTrue(s.halt()["halted"])
        with self.assertRaises(ApprovalDenied):
            s.protected_action("halt_lift")
        self.assertTrue(s.halted)

    def test_vault_deploy_is_protected_and_denied_by_default(self):
        s = UnifiedSession()
        with self.assertRaises(ApprovalDenied):
            s.protected_action("vault_deploy")

    def test_no_silent_fallback_frontier_without_router(self):
        s = UnifiedSession(approval_verifier=accept_test_approval)
        s.set_cognition("frontier", approval={"test_approval": True})
        with self.assertRaises(Exception) as ctx:
            s.chat("reasoning", "hello")
        self.assertIn("No live call was made", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
