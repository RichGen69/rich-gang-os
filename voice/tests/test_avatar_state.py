import json, os, sys, unittest
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))
from rich_gang_os.voice.livekit_worker import build_avatar_state_bytes, build_avatar_state_message, broadcast_avatar_state
from rich_gang_os.voice.liveavatar_bridge import attach_liveavatar_to_session
from rich_gang_os.voice.webrtc_transport import register_avatar_channel_handler, get_avatar_channel_handlers, clear_avatar_channel_handlers, avatar_channel_handlers

class TestAvatarState(unittest.TestCase):
    def test_message_shape_and_json_serializable(self):
        msg = build_avatar_state_message("listening")
        self.assertEqual(msg["type"], "avatar_state")
        self.assertEqual(msg["state"], "listening")
        self.assertIn("ts", msg)
        json.dumps(msg)  # must not raise

    def test_viseme_extra_keys_preserved_and_serializable(self):
        msg = build_avatar_state_message("speaking", extra={"viseme": "AA", "weight": 0.5, "emotion": "neutral"})
        self.assertEqual(msg["viseme"], "AA")
        self.assertEqual(msg["weight"], 0.5)
        data = build_avatar_state_bytes("speaking", extra={"viseme": "AA"})
        parsed = json.loads(data.decode("utf-8"))
        self.assertEqual(parsed["viseme"], "AA")
        # compact JSON: no spaces after separators in the state field encoding
        self.assertNotIn(b'", "', data)

    def test_webrtc_avatar_handler_registry(self):
        clear_avatar_channel_handlers()
        register_avatar_channel_handler("test", lambda ch, m: None)
        self.assertIn("test", get_avatar_channel_handlers())
        clear_avatar_channel_handlers()
        self.assertEqual(get_avatar_channel_handlers(), {})

class TestBroadcastAndBridge(unittest.IsolatedAsyncioTestCase):
    async def test_broadcast_publishes_compact_json_to_room(self):
        captured = []
        class FakeRoom:
            # test double — not a real LiveKit room
            def publish_data(self, data):
                captured.append(data)
        payload = await broadcast_avatar_state(FakeRoom(), "thinking")
        self.assertEqual(payload["state"], "thinking")
        self.assertEqual(len(captured), 1)
        parsed = json.loads(captured[0].decode("utf-8"))
        self.assertEqual(parsed["type"], "avatar_state")

    async def test_bridge_with_factory_double(self):
        # test doubles — not real LiveAvatar / LiveKit objects
        started = {}
        class FakeAvatar:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
            async def start(self, agent_session=None, room=None):
                started["agent_session"] = agent_session
                started["room"] = room
        class FakeSession:
            room = "room_obj"
        avatar = await attach_liveavatar_to_session(FakeSession(), "room1", avatar_id="av1", api_key="k1", avatar_session_factory=lambda **kw: FakeAvatar(**kw))
        self.assertEqual(avatar.kwargs["mode"], "lite")
        self.assertEqual(avatar.kwargs["avatar_id"], "av1")
        self.assertEqual(started["room"], "room_obj")

if __name__ == "__main__":
    unittest.main()
