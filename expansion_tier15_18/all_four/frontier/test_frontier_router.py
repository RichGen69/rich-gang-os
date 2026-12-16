"""Tests for frontier_router_fixed.py — doubles only, no live calls.

The fake transport records what it was asked for and returns a
canned string. That canned string is test data, labelled as such
here, and is never presented as a provider response.
"""

import unittest

from frontier_router_fixed import (
    FRONTIER_MODELS,
    FrontierRouter,
    MissingKeyError,
    TransportNotConfigured,
    UnknownTaskError,
)


class FakeTransport:
    def __init__(self):
        self.calls = []

    def post(self, provider, model_id, prompt):
        self.calls.append((provider, model_id, prompt))
        return "FAKE_TRANSPORT_RESPONSE (test double only)"


class TestFrontierRouter(unittest.TestCase):
    def test_missing_key_names_env_var_and_makes_no_call(self):
        transport = FakeTransport()
        router = FrontierRouter(transport=transport, env={})
        with self.assertRaises(MissingKeyError) as ctx:
            router.chat("reasoning", "hello")
        self.assertIn("ANTHROPIC_API_KEY", str(ctx.exception))
        self.assertEqual(transport.calls, [])

    def test_no_transport_fails_explicitly_even_with_key(self):
        router = FrontierRouter(transport=None, env={"ANTHROPIC_API_KEY": "test-only"})
        with self.assertRaises(TransportNotConfigured):
            router.chat("reasoning", "hello")

    def test_unknown_task_rejected(self):
        router = FrontierRouter(transport=FakeTransport(), env={"ANTHROPIC_API_KEY": "x"})
        with self.assertRaises(UnknownTaskError):
            router.chat("not-a-task", "hello")

    def test_routed_call_uses_paste_config_and_returns_transport_result(self):
        transport = FakeTransport()
        router = FrontierRouter(transport=transport, env={"OPENAI_API_KEY": "test-only"})
        result = router.chat("fast", "ping")
        self.assertEqual(result, "FAKE_TRANSPORT_RESPONSE (test double only)")
        self.assertEqual(transport.calls, [("openai", "gpt-6.1-sol", "ping")])

    def test_all_paste_model_ids_flagged_unverified(self):
        for cfg in FRONTIER_MODELS.values():
            self.assertEqual(cfg.status, "UNVERIFIED_PASTE_ID")


if __name__ == "__main__":
    unittest.main()
