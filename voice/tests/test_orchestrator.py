import os, sys, unittest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from rich_gang_os.voice.session_orchestrator import build_session_request, create_liveavatar_session
from rich_gang_os.voice.config import ConfigError

# --- test doubles (labelled as such): NOT httpx, NOT a real provider ---
class FakeResponse:
    """Test double for an httpx response — local fake, no network."""
    def __init__(self):
        self._raised = False
    def raise_for_status(self):
        self._raised = True
    def json(self):
        return {"session_id": "sess_test", "livekit_url": "wss://example.invalid", "livekit_token": "token_test"}

class FakeClient:
    """Test double for httpx.AsyncClient — local fake, no network."""
    captured = None
    async def __aenter__(self):
        return self
    async def __aexit__(self, *exc):
        return False
    async def post(self, url, headers=None, json=None, timeout=None):
        FakeClient.captured = {"url": url, "headers": headers, "json": json, "timeout": timeout}
        return FakeResponse()

class TestOrchestrator(unittest.IsolatedAsyncioTestCase):
    def test_build_request_shape(self):
        req = build_session_request("room1", "avatar1", "key_test")
        self.assertEqual(req["url"], "https://api.liveavatar.com/v1/sessions/start")
        self.assertEqual(req["headers"]["Authorization"], "Bearer key_test")
        self.assertEqual(req["headers"]["Content-Type"], "application/json")
        self.assertEqual(req["json"], {"mode": "lite", "avatar_id": "avatar1", "room_name": "room1"})
        self.assertEqual(req["timeout"], 10.0)

    async def test_create_session_with_mock_transport(self):
        # Mock httpx transport locally via a test double client factory (see above).
        FakeClient.captured = None
        result = await create_liveavatar_session("room1", "avatar1", api_key="key_test", client_factory=lambda: FakeClient())
        self.assertEqual(result["session_id"], "sess_test")
        cap = FakeClient.captured
        self.assertIsNotNone(cap)
        self.assertEqual(cap["url"], "https://api.liveavatar.com/v1/sessions/start")
        self.assertEqual(cap["json"]["mode"], "lite")
        self.assertEqual(cap["timeout"], 10.0)
        self.assertEqual(cap["headers"]["Authorization"], "Bearer key_test")

    async def test_missing_key_names_env_var(self):
        # Ensure env does not supply a key in this test environment
        old = os.environ.pop("LIVEAVATAR_API_KEY", None)
        try:
            with self.assertRaises(ConfigError) as cm:
                await create_liveavatar_session("room1", "avatar1", client_factory=lambda: FakeClient())
            self.assertIn("LIVEAVATAR_API_KEY", str(cm.exception))
        finally:
            if old is not None:
                os.environ["LIVEAVATAR_API_KEY"] = old

if __name__ == "__main__":
    unittest.main()
